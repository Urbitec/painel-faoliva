"""Login com usuário e senha do próprio Painel + sessão com tempo de inatividade.

Só entra quem está cadastrado (Admin > Acessos). No primeiro acesso a pessoa cria a senha; se esquecer,
um Master apaga a senha em Admin > Acessos e ela cria outra no próximo login.
"""
import hashlib
import hmac
import logging
import os
import time
from datetime import datetime

from fastapi import HTTPException, Request
from sqlalchemy import select

from . import config
from .db import engine, usuarios

log = logging.getLogger("painel.auth")

ORDEM = {"leitor": 0, "admin": 2}   # perfil global: admin = Master
SENHA_MIN = 8

# Tentativas de login erradas por usuário: freia quem chuta senha.
# Fica na memória do processo: o serviço roda com 1 worker. Se aumentar os workers, o limite multiplica —
# aí o contador precisa ir para o banco.
TENTATIVAS_MAX, JANELA_S = 5, 15 * 60
_falhas: dict[str, list[float]] = {}


def _recentes(username: str) -> list[float]:
    agora = time.time()
    lst = [t for t in _falhas.get(username, []) if agora - t < JANELA_S]
    if lst:
        _falhas[username] = lst
    else:
        _falhas.pop(username, None)
    return lst


class ErroLogin(Exception):
    pass


class SenhaErrada(ErroLogin):
    pass


class PrimeiroAcesso(ErroLogin):
    """A pessoa ainda não tem senha: a tela pede para repetir a senha digitada e cria."""


def _scrypt(senha: str, sal: bytes) -> bytes:
    return hashlib.scrypt(senha.encode("utf-8"), salt=sal, n=2 ** 14, r=8, p=1, dklen=32)


def hash_senha(senha: str) -> str:
    sal = os.urandom(16)
    return f"scrypt${sal.hex()}${_scrypt(senha, sal).hex()}"


def confere_senha(senha: str, guardado: str) -> bool:
    try:
        tipo, sal, h = guardado.split("$")
        return tipo == "scrypt" and hmac.compare_digest(_scrypt(senha, bytes.fromhex(sal)).hex(), h)
    except ValueError:
        return False


def normalizar(username) -> str:
    un = str(username or "").strip().lower()
    if "\\" in un:
        un = un.split("\\", 1)[1]
    return un.split("@", 1)[0]


def autenticar(username, senha, confirmar=None) -> dict:
    """confirmar: só no primeiro acesso (a senha repetida). Levanta PrimeiroAcesso se faltar."""
    username = normalizar(username)
    senha = senha if isinstance(senha, str) else ""
    if not username or len(username) > 100:
        raise ErroLogin("Informe o usuário.")
    if len(_recentes(username)) >= TENTATIVAS_MAX:
        raise ErroLogin("Muitas tentativas erradas. Espere 15 minutos e tente de novo.")
    with engine.begin() as c:
        u = c.execute(select(usuarios).where(usuarios.c.username == username)).mappings().first()
        if not u or not u["ativo"]:
            raise ErroLogin("Este usuário não tem acesso ao Painel F A Oliva. Fale com a TI.")
        if not u["senha_hash"]:
            if confirmar is None:
                raise PrimeiroAcesso("Primeiro acesso: a senha que você digitou será a sua senha do Painel.")
            if len(senha) < SENHA_MIN:
                raise ErroLogin(f"A senha precisa ter pelo menos {SENHA_MIN} caracteres.")
            if len(senha) > 200:
                raise ErroLogin("Senha longa demais.")
            if senha != confirmar:
                raise ErroLogin("As duas senhas não são iguais. Digite de novo.")
            # só grava se ninguém criou a senha no meio-tempo
            if not c.execute(usuarios.update().where(usuarios.c.username == username, usuarios.c.senha_hash.is_(None))
                             .values(senha_hash=hash_senha(senha), ultimo_login=datetime.now())).rowcount:
                raise ErroLogin("A senha deste usuário acabou de ser criada. Entre com ela.")
            log.info("primeiro acesso: %s criou a senha", username)
        else:
            if not senha or len(senha) > 200 or not confere_senha(senha, u["senha_hash"]):
                _falhas.setdefault(username, []).append(time.time())
                raise SenhaErrada("Usuário ou senha inválidos.")
            _falhas.pop(username, None)
            c.execute(usuarios.update().where(usuarios.c.username == username).values(ultimo_login=datetime.now()))
    return {"username": username, "nome": u["nome"] or username, "perfil": u["perfil"]}


# ---------- sessão ----------

def abrir_sessao(request: Request, user: dict):
    agora = int(time.time())
    request.session.clear()
    request.session.update({"u": user["username"], "ini": agora, "ult": agora})


def usuario_atual(request: Request, renovar: bool = True) -> dict | None:
    s = request.session
    u = s.get("u")
    if not u:
        return None
    agora = int(time.time())
    if agora - s.get("ult", 0) > config.INATIVIDADE_MIN * 60 or agora - s.get("ini", 0) > config.SESSAO_MAX_HORAS * 3600:
        s.clear()
        return None
    with engine.connect() as c:
        row = c.execute(select(usuarios).where(usuarios.c.username == u)).mappings().first()
    if not row or not row["ativo"]:
        s.clear()
        return None
    if renovar and agora - s.get("ult", 0) > 20:   # evita regravar o cookie a cada requisição
        s["ult"] = agora
    return {"username": row["username"], "nome": row["nome"], "email": row["email"], "perfil": row["perfil"]}


def exigir(request: Request, perfil_minimo: str = "leitor", renovar: bool = True) -> dict:
    u = usuario_atual(request, renovar=renovar)
    if not u:
        raise HTTPException(401, "Sessão expirada. Entre de novo.")
    if ORDEM.get(u["perfil"], 0) < ORDEM[perfil_minimo]:
        raise HTTPException(403, "Seu perfil não tem permissão para isso.")
    return u
