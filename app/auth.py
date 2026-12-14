"""Login com usuário e senha da rede (AD) + sessão com tempo de inatividade."""
import logging
import time
from datetime import datetime

from fastapi import HTTPException, Request
from sqlalchemy import select

from . import config
from .db import engine, usuarios

log = logging.getLogger("painel.auth")

ORDEM = {"leitor": 0, "editor": 1, "admin": 2}

# Tentativas de login erradas por usuário: freia quem chuta senha e evita travar a conta no AD.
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


def _ldap_autenticar(username: str, senha: str) -> dict:
    """Faz bind no AD com o usuário e devolve nome/e-mail/grupos. Levanta ErroLogin se falhar."""
    from ldap3 import SIMPLE, Connection, Server
    from ldap3.core.exceptions import LDAPException
    from ldap3.utils.conv import escape_filter_chars

    if not senha:
        raise ErroLogin("Informe a senha.")
    upn = f"{username}@{config.LDAP_DOMAIN}"
    try:
        srv = Server(config.LDAP_SERVER, get_info=None, connect_timeout=5)
        con = Connection(srv, user=upn, password=senha, authentication=SIMPLE, receive_timeout=10)
        if not con.bind():
            raise SenhaErrada("Usuário ou senha inválidos.")
        con.search(config.LDAP_BASE_DN,
                   f"(&(objectClass=user)(sAMAccountName={escape_filter_chars(username)}))",
                   attributes=["displayName", "mail", "memberOf", "userAccountControl"])
        if not con.entries:
            raise ErroLogin("Usuário não encontrado no AD.")
        e = con.entries[0]
        uac = int(e.userAccountControl.value or 0)
        if uac & 2:
            raise ErroLogin("Usuário desativado no AD.")
        grupos = [str(g) for g in (e.memberOf.values if e.memberOf else [])]
        con.unbind()
    except ErroLogin:
        raise
    except LDAPException as ex:
        log.exception("Erro LDAP")
        raise ErroLogin("Não foi possível falar com o AD. Tente de novo ou chame a TI.") from ex

    def no_grupo(cn: str) -> bool:
        cn = cn.lower()
        return any(g.lower().startswith(f"cn={cn},") for g in grupos)

    if config.LDAP_GRUPO_ACESSO and not no_grupo(config.LDAP_GRUPO_ACESSO):
        raise ErroLogin("Seu usuário não tem acesso ao Painel Engenharia. Fale com a TI.")
    return {
        "nome": str(e.displayName.value or username),
        "email": str(e.mail.value or ""),
        "admin_ad": bool(config.LDAP_GRUPO_ADMIN and no_grupo(config.LDAP_GRUPO_ADMIN)),
    }


def autenticar(username: str, senha: str) -> dict:
    username = (username or "").strip().lower()
    if "\\" in username:
        username = username.split("\\", 1)[1]
    if "@" in username:
        username = username.split("@", 1)[0]
    if not username or len(username) > 100:
        raise ErroLogin("Informe o usuário.")
    if len(_recentes(username)) >= TENTATIVAS_MAX:
        raise ErroLogin("Muitas tentativas erradas. Espere 15 minutos e tente de novo.")

    if config.AUTH_MODE == "dev":
        info = {"nome": username.title(), "email": "", "admin_ad": False}
    else:
        try:
            info = _ldap_autenticar(username, senha)
        except SenhaErrada:
            _falhas.setdefault(username, []).append(time.time())
            raise
        _falhas.pop(username, None)

    with engine.begin() as c:
        u = c.execute(select(usuarios).where(usuarios.c.username == username)).mappings().first()
        perfil_ini = "admin" if (username in config.ADMIN_USERS or info["admin_ad"]) else config.PERFIL_PADRAO
        if not u:
            c.execute(usuarios.insert().values(username=username, nome=info["nome"], email=info["email"],
                                               perfil=perfil_ini, ativo=True, ultimo_login=datetime.now()))
            perfil = perfil_ini
        else:
            if not u["ativo"]:
                raise ErroLogin("Seu acesso ao Painel Engenharia foi bloqueado. Fale com a TI.")
            perfil = u["perfil"]
            if perfil_ini == "admin" and perfil != "admin":
                perfil = "admin"
            c.execute(usuarios.update().where(usuarios.c.username == username).values(
                nome=info["nome"], email=info["email"] or u["email"], perfil=perfil, ultimo_login=datetime.now()))
    return {"username": username, "nome": info["nome"], "perfil": perfil}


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
