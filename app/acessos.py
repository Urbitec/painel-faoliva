"""Acessos por módulo (planilha "Acessos Portal FA").

Cada pessoa tem um nível em cada módulo da planilha:
    nenhum  Sem acesso: o painel some do portal e o servidor não entrega nem o painel nem os dados
    leitor  Somente leitura
    editor  Preenchimento (Plano de Suprimentos e Gestão de Itens) ou Planejamento/Apontamento (PPS)
    admin   Administrador do módulo (atualiza a base, apaga, restaura)
Sem linha na tabela = o padrão do módulo: leitor, ou nenhum nas áreas fechadas (Comercial, Financeiro),
que só abrem para quem for liberado ali. Diretoria (usuarios.perfil = 'diretoria') abre tudo, sempre como
Somente leitura, e não abre o Admin. Master também vê as áreas fechadas (Somente leitura, se não tiver outro nível ali).
A senha é a da rede (AD): quem não está aqui entra no primeiro login
como Somente leitura em tudo; para tirar, Bloqueado. Master (usuarios.perfil = 'admin') abre o Admin do portal:
acessos, versões e painéis ocultos. O nível nos módulos é à parte, mesmo para o Master.

Painel novo que não está em MODULOS: só leitura, e Master grava. Para liberar, inclua aqui.
Planning Board ("todo") também fecha por padrão, mas o card de Planejamento continua.
Painel novo em Comercial ou Financeiro: inclua em "paineis" e "bancos" do módulo ANTES de publicar
(a publicação recusa painel dessas áreas que não está aqui, para os dados não ficarem abertos a todos).

Carga da planilha (troca os níveis de quem está nela; quem não está volta ao padrão de cada módulo):
    venv/bin/python -m app.acessos carregar deploy/acessos_planilha.csv --simular
    venv/bin/python -m app.acessos carregar deploy/acessos_planilha.csv
"""
import csv
import re
import sys
from datetime import datetime

from sqlalchemy import select

from .db import acessos as A, engine, usuarios as U

MODULOS = [
    {"id": "orcamento", "nome": "3 quadros", "area": "Orçamento/Custo", "editor": None,
     "paineis": ["custo", "fluxo", "comparativo"],
     "bancos": ["faoliva-custo", "faoliva-painel", "faoliva-comparativo-bd", "faoliva-fluxo-base"]},
    {"id": "plan", "nome": "Painel de Planejamento", "area": "Planejamento", "editor": None,
     "paineis": ["plan"], "bancos": ["faoliva_planejamento"]},
    {"id": "pps", "nome": "Planejamento Semanal PPS", "area": "Planejamento", "editor": "Planejamento/Apontamento",
     "paineis": ["pps"], "bancos": ["faoliva-pps"]},
    {"id": "todo", "nome": "Planning Board", "area": "Planejamento", "editor": None, "padrao": "nenhum",
     "paineis": ["todo"], "bancos": ["faoliva_todo_planejamento"]},   # só a equipe de planejamento, liberada no Admin
    {"id": "suprimentos", "nome": "Plano de Suprimentos", "area": "Suprimentos/Contratos", "editor": "Preenchimento",
     "paineis": ["suprimentos", "controle"], "bancos": ["faoliva_controle_suprimentos", "faoliva_suprimentos"]},
    {"id": "gestaoitens", "nome": "Gestão de Itens", "area": "Suprimentos/Contratos", "editor": "Preenchimento",
     "paineis": ["gestaoitens"], "bancos": ["faoliva_gestao_itens"]},
    {"id": "maoobra", "nome": "Gestão de Mão de Obra", "area": "Mão de Obra/Diário de Obra", "editor": None,
     "paineis": ["maoobra"], "bancos": ["faoliva_mao_de_obra"]},
    {"id": "diario", "nome": "Indicadores Diário de Obras", "area": "Mão de Obra/Diário de Obra", "editor": None,
     "paineis": ["diario"], "bancos": ["faoliva_diario_obras", "faoliva-diario-obras"]},
    {"id": "ti", "nome": "TI", "area": "TI", "editor": None, "paineis": ["ti", "ti_indicadores"], "bancos": ["faoliva-ti"]},
    # áreas fechadas: o card some do portal de quem está Sem acesso (o padrão)
    {"id": "comercial", "nome": "Comercial", "area": "Comercial", "editor": None, "area_id": "comercial", "padrao": "nenhum",
     "paineis": [], "bancos": []},
    {"id": "financeiro", "nome": "Financeiro", "area": "Financeiro", "editor": None, "area_id": "financeiro", "padrao": "nenhum",
     "paineis": [], "bancos": []},
]
PERFIS = ("leitor", "diretoria", "admin")       # usuarios.perfil: comum, Diretoria, Master
NIVEIS = ("nenhum", "leitor", "editor", "admin")
ORDEM = {n: i - 1 for i, n in enumerate(NIVEIS)}     # nenhum -1, leitor 0, editor 1, admin 2
POR_ID = {m["id"]: m for m in MODULOS}
POR_PAINEL = {p: m for m in MODULOS for p in m["paineis"]}
POR_BANCO = {b: m for m in MODULOS for b in m["bancos"]}
RX_USUARIO = re.compile(r"^[a-z0-9][a-z0-9._-]{1,99}$")


class ErroAcesso(ValueError):
    pass


def _padrao(modulo: dict, perfil: str) -> str:
    """Nível de quem não tem linha no módulo. Master vê as áreas fechadas (como leitura) sem precisar ser liberado."""
    return "leitor" if perfil == "admin" else modulo.get("padrao", "leitor")


def _nivel(u: dict, modulo: dict | None) -> str:
    if u["perfil"] == "diretoria":
        return "leitor"
    if not modulo:
        return "admin" if u["perfil"] == "admin" else "leitor"
    with engine.connect() as c:
        n = c.execute(select(A.c.nivel).where(A.c.username == u["username"], A.c.modulo == modulo["id"])).scalar()
    return n if n in NIVEIS else _padrao(modulo, u["perfil"])


def nivel_painel(u: dict, painel: str) -> str:
    return _nivel(u, POR_PAINEL.get(painel))


def nivel_banco(u: dict, banco: str) -> str:
    return _nivel(u, POR_BANCO.get(banco))


def _modulos_sem_acesso(u: dict) -> list:
    if u["perfil"] == "diretoria":
        return []
    with engine.connect() as c:
        tem = {r.modulo: r.nivel for r in c.execute(select(A.c.modulo, A.c.nivel).where(A.c.username == u["username"]))}
    return [m for m in MODULOS if tem.get(m["id"], _padrao(m, u["perfil"])) == "nenhum"]


def paineis_sem_acesso(u: dict) -> set:
    """Painéis que somem do portal desta pessoa (módulos com nível "Sem acesso")."""
    return {p for m in _modulos_sem_acesso(u) for p in m["paineis"]}


def areas_sem_acesso(u: dict) -> set:
    """Áreas fechadas (Comercial, Financeiro) cujo card some do portal desta pessoa."""
    return {m["area_id"] for m in _modulos_sem_acesso(u) if m.get("area_id")}


def area_fechada_sem_painel(area: str, painel: str) -> bool:
    """Publicação: painel de área fechada que ainda não está em MODULOS (ficaria aberto a todos)."""
    return any(m.get("area_id") == area and painel not in m["paineis"] for m in MODULOS)


# ------------------------------------------------------------------ página Acessos do Admin

def listar() -> dict:
    with engine.connect() as c:
        us = c.execute(select(U).order_by(U.c.nome, U.c.username)).mappings().all()
        ns = c.execute(select(A)).all()
    por_u = {}
    for r in ns:
        por_u.setdefault(r.username, {})[r.modulo] = r.nivel
    return {
        "modulos": [{k: m[k] for k in ("id", "nome", "area", "editor")} for m in MODULOS],
        "usuarios": [{"username": u["username"], "nome": u["nome"] or u["username"], "master": u["perfil"] == "admin",
                      "perfil": u["perfil"] if u["perfil"] in PERFIS else "leitor", "ativo": bool(u["ativo"]), "ultimo_login": u["ultimo_login"],
                      "niveis": {m["id"]: por_u.get(u["username"], {}).get(m["id"], _padrao(m, u["perfil"])) for m in MODULOS}}
                     for u in us],
    }


def _validar_niveis(niveis) -> dict:
    if not isinstance(niveis, dict):
        raise ErroAcesso("Níveis inválidos.")
    for mid, n in niveis.items():
        if mid not in POR_ID:
            raise ErroAcesso(f"Módulo desconhecido: {mid}.")
        if n not in NIVEIS or (n == "editor" and not POR_ID[mid]["editor"]):
            raise ErroAcesso(f"Nível inválido em {POR_ID[mid]['nome']}.")
    return niveis


def _gravar_niveis(c, username: str, niveis: dict):
    for mid, n in niveis.items():
        c.execute(A.delete().where(A.c.username == username, A.c.modulo == mid))
        c.execute(A.insert().values(username=username, modulo=mid, nivel=n))


def salvar(username: str, dados: dict, quem: str) -> None:
    """Cria ou altera uma pessoa. dados: nome, perfil (leitor, diretoria, admin = Master), ativo, niveis {modulo: nivel} (todos opcionais)."""
    username = (username or "").strip().lower()
    if not RX_USUARIO.match(username):
        raise ErroAcesso("Usuário inválido. Use o do e-mail, sem o @ (ex.: joao.silva).")
    niveis = _validar_niveis(dados.get("niveis") or {})
    if "perfil" in dados and dados["perfil"] not in PERFIS:
        raise ErroAcesso("Perfil inválido.")
    if username == quem and (dados.get("perfil", "admin") != "admin" or dados.get("ativo") is False):
        raise ErroAcesso("Você não pode tirar o seu próprio acesso de Master nem bloquear o seu usuário.")
    valores = {}
    if "nome" in dados:
        valores["nome"] = str(dados["nome"] or "").strip()[:200] or username
    if "perfil" in dados:
        valores["perfil"] = dados["perfil"]
    if "ativo" in dados:
        valores["ativo"] = bool(dados["ativo"])
    with engine.begin() as c:
        if c.execute(select(U.c.username).where(U.c.username == username)).first():
            if valores:
                c.execute(U.update().where(U.c.username == username).values(**valores))
        else:
            c.execute(U.insert().values(username=username, nome=valores.get("nome", username),
                                        perfil=valores.get("perfil", "leitor"), ativo=valores.get("ativo", True),
                                        criado_em=datetime.now()))
        _gravar_niveis(c, username, niveis)


# ------------------------------------------------------------------ carga da planilha

def ler_csv(caminho: str) -> list[dict]:
    """CSV com ';': usuario;nome;master;<um nível por módulo>. Módulo sem coluna fica no padrão dele."""
    with open(caminho, encoding="utf-8-sig", newline="") as f:
        linhas = list(csv.reader(f, delimiter=";"))
    cab = [x.strip() for x in linhas[0]] if linhas else []
    if cab[:3] != ["usuario", "nome", "master"] or any(x not in POR_ID for x in cab[3:]) or len(set(cab)) != len(cab):
        raise ErroAcesso("Cabeçalho do CSV deve ser usuario;nome;master; e depois módulos de: " + ";".join(POR_ID))
    saida, vistos = [], set()
    for i, ln in enumerate(linhas[1:], start=2):
        if not any(x.strip() for x in ln):
            continue
        if len(ln) != len(cab):
            raise ErroAcesso(f"Linha {i}: {len(ln)} colunas, esperava {len(cab)}.")
        d = dict(zip(cab, (x.strip() for x in ln)))
        un = d["usuario"].lower()
        if not RX_USUARIO.match(un):
            raise ErroAcesso(f"Linha {i}: usuário inválido '{d['usuario']}'.")
        if un in vistos:
            continue        # a planilha repete gente; vale a primeira linha
        vistos.add(un)
        try:
            niveis = _validar_niveis({m: d[m] for m in cab[3:]})
        except ErroAcesso as e:
            raise ErroAcesso(f"Linha {i}: {e}") from e
        saida.append({"username": un, "nome": d["nome"] or un, "master": d["master"] == "1", "niveis": niveis})
    return saida


def carregar(caminho: str, simular: bool = False) -> dict:
    pessoas = ler_csv(caminho)
    res = {"novos": [], "atualizados": [], "fora": [], "masters": [p["username"] for p in pessoas if p["master"]]}
    if not res["masters"]:
        raise ErroAcesso("Nenhum Master na planilha: ninguém conseguiria abrir o Admin.")
    with engine.connect() as c:
        tx = c.begin()
        existentes = {r.username: r.perfil for r in c.execute(select(U.c.username, U.c.perfil)).all()}
        for p in pessoas:   # Diretoria se marca no Admin; a planilha não tira
            perfil = "admin" if p["master"] else "diretoria" if existentes.get(p["username"]) == "diretoria" else "leitor"
            if p["username"] in existentes:
                c.execute(U.update().where(U.c.username == p["username"]).values(perfil=perfil, ativo=True))
                res["atualizados"].append(p["username"])
            else:
                c.execute(U.insert().values(username=p["username"], nome=p["nome"], perfil=perfil, ativo=True,
                                            criado_em=datetime.now()))
                res["novos"].append(p["username"])
            c.execute(A.delete().where(A.c.username == p["username"]))
            _gravar_niveis(c, p["username"], p["niveis"])
        na_planilha = {p["username"] for p in pessoas}
        for un, perfil in existentes.items():
            if un not in na_planilha:   # fora da planilha: Somente leitura em tudo (bloquear é à mão, em Acessos)
                c.execute(U.update().where(U.c.username == un).values(perfil="diretoria" if perfil == "diretoria" else "leitor"))
                c.execute(A.delete().where(A.c.username == un))
                res["fora"].append(un)
        tx.rollback() if simular else tx.commit()
    return res


def main(argv: list[str]) -> int:
    if len(argv) < 2 or argv[0] != "carregar":
        print(__doc__)
        return 2
    from .db import init
    init()
    try:
        r = carregar(argv[1], simular="--simular" in argv)
    except (ErroAcesso, OSError) as e:
        print("Erro:", e)
        return 1
    print(("SIMULAÇÃO (nada foi gravado)\n" if "--simular" in argv else "") +
          f"Novos: {len(r['novos'])}\nJá existiam (níveis trocados pelos da planilha): {len(r['atualizados'])}\n"
          f"Master: {', '.join(r['masters'])}\n"
          f"Fora da planilha (ficam no padrão: Somente leitura, e Sem acesso em Comercial e Financeiro): {', '.join(r['fora']) or 'ninguém'}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
