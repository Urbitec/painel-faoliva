"""Acessos por módulo (planilha "Acessos Portal FA").

Cada pessoa tem um nível em cada módulo da planilha:
    nenhum  Sem acesso: o painel some do portal e o servidor não entrega nem o painel nem os dados
    leitor  Somente leitura
    editor  Preenchimento (Plano de Suprimentos e Gestão de Itens) ou Planejamento/Apontamento (PPS)
    admin   Administrador do módulo (atualiza a base, apaga, restaura)
Sem linha na tabela = o padrão do módulo: leitor, ou nenhum nas áreas fechadas (Comercial, Financeiro),
que só abrem para quem for liberado ali. Diretoria (usuarios.perfil = 'diretoria') abre tudo, sempre como
Somente leitura, e não abre o Admin. Master também vê as áreas fechadas (Somente leitura, se não tiver outro nível ali).
Grupos (aba Grupos do Admin): cada grupo dá um nível em alguns módulos; quem está em vários fica com o maior.
A linha da pessoa na tabela acessos é a exceção e vale mais que o grupo. Ordem: exceção > grupos > padrão.
A senha é a da rede (AD): quem não está aqui entra no primeiro login
como Somente leitura em tudo; para tirar, Bloqueado. Master (usuarios.perfil = 'admin') abre o Admin do portal:
acessos, versões e painéis ocultos. O nível nos módulos é à parte, mesmo para o Master.
Gestor (usuarios.perfil = 'gestor'): abre o Admin e muda tudo nele, menos tornar alguém Master ou mexer no perfil
de um Master; nos painéis é uma pessoa comum (áreas fechadas e painéis ocultos continuam escondidos).

Painel novo que não está em MODULOS: só leitura, e Master grava. Para liberar, inclua aqui.
Planning Board ("todo") também fecha por padrão, mas o card de Planejamento continua.
Painel novo em Comercial ou Financeiro: inclua em "paineis" e "bancos" do módulo ANTES de publicar
(a publicação recusa painel dessas áreas que não está aqui, para os dados não ficarem abertos a todos).

Carga da planilha (troca os níveis de quem está nela; quem não está volta ao padrão de cada módulo):
    venv/bin/python -m app.acessos carregar deploy/acessos_planilha.csv --simular
    venv/bin/python -m app.acessos carregar deploy/acessos_planilha.csv
Tirar as exceções iguais ao padrão (a carga antiga gravava todas e elas escondiam o grupo):
    venv/bin/python -m app.acessos limpar --simular
    venv/bin/python -m app.acessos limpar
"""
import csv
import json
import re
import sys
from datetime import datetime

from sqlalchemy import select

from .db import acessos as A, engine, grupos as G, usuarios as U, usuarios_grupos as UG

MODULOS = [
    {"id": "orcamento", "nome": "4 quadros", "area": "Orçamento/Custo", "editor": None,
     "paineis": ["custo", "fluxo", "comparativo", "indices"],
     "bancos": ["faoliva-custo", "faoliva-painel", "faoliva-comparativo-bd", "faoliva-fluxo-base", "fa_oliva_indices"]},
    {"id": "plan", "nome": "Painel de Planejamento", "area": "Planejamento", "editor": None,
     "paineis": ["plan"], "bancos": ["faoliva_planejamento"]},
    {"id": "pps", "nome": "Planejamento Semanal PPS", "area": "Planejamento", "editor": "Planejamento/Apontamento",
     "paineis": ["pps"], "bancos": ["faoliva-pps"]},
    {"id": "todo", "nome": "Planning Board", "area": "Planejamento", "editor": "Preenchimento", "padrao": "nenhum",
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
     "paineis": ["vendas"], "bancos": ["faoliva-comercial"]},   # base que o n8n manda (app/comercial.py)
    {"id": "financeiro", "nome": "Financeiro", "area": "Financeiro", "editor": None, "area_id": "financeiro", "padrao": "nenhum",
     "paineis": [], "bancos": []},
]
PERFIS = ("leitor", "diretoria", "gestor", "admin")   # usuarios.perfil: comum, Diretoria, Gestor, Master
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


def _maior(niveis_dos_grupos) -> dict:
    """Maior nível de cada módulo entre os grupos (só os módulos que algum grupo define)."""
    d = {}
    for nv in niveis_dos_grupos:
        for m, n in nv.items():
            if n in NIVEIS and ORDEM[n] > ORDEM.get(d.get(m), -2):
                d[m] = n
    return d


def _definidos(c, username: str) -> dict:
    """Nível de cada módulo que não fica no padrão: a exceção da pessoa ou, sem ela, o maior dos grupos dela."""
    d = _maior(json.loads(t or "{}") for (t,) in c.execute(
        select(G.c.niveis).join(UG, UG.c.grupo == G.c.id).where(UG.c.username == username)))
    d.update({r.modulo: r.nivel for r in c.execute(select(A.c.modulo, A.c.nivel).where(A.c.username == username))
              if r.nivel in NIVEIS})
    return d


def _perfil(username: str) -> str | None:
    with engine.connect() as c:
        return c.execute(select(U.c.perfil).where(U.c.username == username)).scalar()


def _nivel(u: dict, modulo: dict | None) -> str:
    if u["perfil"] == "diretoria":
        return "leitor"
    if not modulo:
        return "admin" if u["perfil"] == "admin" else "leitor"
    with engine.connect() as c:
        n = _definidos(c, u["username"]).get(modulo["id"])
    return n or _padrao(modulo, u["perfil"])


def nivel_painel(u: dict, painel: str) -> str:
    return _nivel(u, POR_PAINEL.get(painel))


def nivel_banco(u: dict, banco: str) -> str:
    return _nivel(u, POR_BANCO.get(banco))


def _modulos_sem_acesso(u: dict) -> list:
    if u["perfil"] == "diretoria":
        return []
    with engine.connect() as c:
        tem = _definidos(c, u["username"])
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
        gs = c.execute(select(G).order_by(G.c.nome)).mappings().all()
        ug = c.execute(select(UG)).all()
    exc = {}
    for r in ns:
        if r.modulo in POR_ID and r.nivel in NIVEIS:
            exc.setdefault(r.username, {})[r.modulo] = r.nivel
    grupos = [{"id": g["id"], "nome": g["nome"], "niveis": json.loads(g["niveis"] or "{}")} for g in gs]
    por_g = {g["id"]: g for g in grupos}
    de_u = {}
    for r in ug:
        if r.grupo in por_g:
            de_u.setdefault(r.username, []).append(r.grupo)
    for g in grupos:
        g["membros"] = sorted(un for un, ids in de_u.items() if g["id"] in ids)

    def pessoa(u):
        perfil = u["perfil"] if u["perfil"] in PERFIS else "leitor"
        dg = _maior(por_g[i]["niveis"] for i in de_u.get(u["username"], []))
        base = {m["id"]: dg.get(m["id"], _padrao(m, perfil)) for m in MODULOS}   # sem a exceção
        e = exc.get(u["username"], {})
        return {"username": u["username"], "nome": u["nome"] or u["username"], "master": perfil == "admin", "perfil": perfil,
                "ativo": bool(u["ativo"]), "ultimo_login": u["ultimo_login"], "grupos": de_u.get(u["username"], []),
                "base": base, "pelo_grupo": [m for m in dg if m in POR_ID], "excecoes": e,
                "niveis": {m: e.get(m, n) for m, n in base.items()}}

    return {"modulos": [{k: m[k] for k in ("id", "nome", "area", "editor")} for m in MODULOS],
            "grupos": grupos, "usuarios": [pessoa(u) for u in us]}


def _validar_niveis(niveis, vazio_ok: bool = True) -> dict:
    """vazio_ok: "" ou None tiram o módulo (exceção da pessoa ou nível do grupo)."""
    if not isinstance(niveis, dict):
        raise ErroAcesso("Níveis inválidos.")
    for mid, n in niveis.items():
        if mid not in POR_ID:
            raise ErroAcesso(f"Módulo desconhecido: {mid}.")
        if vazio_ok and n in ("", None):
            continue
        if n not in NIVEIS or (n == "editor" and not POR_ID[mid]["editor"]):
            raise ErroAcesso(f"Nível inválido em {POR_ID[mid]['nome']}.")
    return niveis


def _gravar_niveis(c, username: str, niveis: dict):
    for mid, n in niveis.items():
        c.execute(A.delete().where(A.c.username == username, A.c.modulo == mid))
        if n:
            c.execute(A.insert().values(username=username, modulo=mid, nivel=n))


def salvar(username: str, dados: dict, quem: str) -> None:
    """Cria ou altera uma pessoa. dados (todos opcionais): nome, perfil (leitor, diretoria, admin = Master), ativo,
    niveis {modulo: nivel; "" tira a exceção e volta ao grupo/padrão}, grupos [ids] (troca a lista inteira)."""
    username = (username or "").strip().lower()
    if not RX_USUARIO.match(username):
        raise ErroAcesso("Usuário inválido. Use o do e-mail, sem o @ (ex.: joao.silva).")
    niveis = _validar_niveis(dados.get("niveis") or {})
    if "perfil" in dados and dados["perfil"] not in PERFIS:
        raise ErroAcesso("Perfil inválido.")
    grupos = dados.get("grupos")
    if grupos is not None and (not isinstance(grupos, list)
                               or not all(isinstance(g, int) and not isinstance(g, bool) for g in grupos)):
        raise ErroAcesso("Grupos inválidos.")
    if username == quem and (dados.get("perfil", "admin") not in ("admin", _perfil(quem)) or dados.get("ativo") is False):
        raise ErroAcesso("Você não pode mudar o seu próprio perfil nem bloquear o seu usuário.")
    if _perfil(quem) != "admin" and "perfil" in dados and "admin" in (dados["perfil"], _perfil(username)):
        raise ErroAcesso("Só um Master pode tornar alguém Master ou mudar o perfil de um Master.")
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
        if grupos is not None:
            ids = set(grupos)
            if len({r.id for r in c.execute(select(G.c.id).where(G.c.id.in_(ids)))}) != len(ids):
                raise ErroAcesso("Grupo não existe (recarregue a página).")
            c.execute(UG.delete().where(UG.c.username == username))
            for g in sorted(ids):
                c.execute(UG.insert().values(username=username, grupo=g))


def salvar_grupo(gid: int | None, dados: dict) -> int:
    """Cria (gid None) ou altera um grupo. dados: nome, niveis {modulo: nivel; "" tira o módulo do grupo}."""
    nome = str(dados.get("nome") or "").strip()[:100]
    if (gid is None or "nome" in dados) and not nome:
        raise ErroAcesso("Dê um nome ao grupo.")
    niveis = _validar_niveis(dados.get("niveis") or {})
    with engine.begin() as c:
        atual = {}
        if gid is not None:
            r = c.execute(select(G.c.niveis).where(G.c.id == gid)).first()
            if not r:
                raise ErroAcesso("Grupo não existe (recarregue a página).")
            atual = json.loads(r.niveis or "{}")
        if nome and c.execute(select(G.c.id).where(G.c.nome == nome, G.c.id != (gid or 0))).first():
            raise ErroAcesso(f"Já existe o grupo {nome}.")
        for m, n in niveis.items():
            if n:
                atual[m] = n
            else:
                atual.pop(m, None)
        v = {"niveis": json.dumps(atual)} | ({"nome": nome} if nome else {})
        if gid is None:
            return c.execute(G.insert().values(**v)).inserted_primary_key[0]
        c.execute(G.update().where(G.c.id == gid).values(**v))
    return gid


def excluir_grupo(gid: int) -> None:
    """Quem estava no grupo volta às exceções dele, aos outros grupos e ao padrão."""
    with engine.begin() as c:
        c.execute(UG.delete().where(UG.c.grupo == gid))
        c.execute(G.delete().where(G.c.id == gid))


def limpar_excecoes(simular: bool = False) -> int:
    """Tira as exceções iguais ao padrão do módulo: não mudam nada hoje, mas esconderiam o nível do grupo."""
    with engine.connect() as c:
        tx = c.begin()
        perfil = {r.username: r.perfil for r in c.execute(select(U.c.username, U.c.perfil))}
        n = 0
        for r in c.execute(select(A)).all():
            if r.modulo in POR_ID and r.nivel == _padrao(POR_ID[r.modulo], perfil.get(r.username, "leitor")):
                c.execute(A.delete().where(A.c.username == r.username, A.c.modulo == r.modulo))
                n += 1
        tx.rollback() if simular else tx.commit()
    return n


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
            niveis = _validar_niveis({m: d[m] for m in cab[3:]}, vazio_ok=False)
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
            antes = existentes.get(p["username"])   # Diretoria e Gestor se marcam no Admin; a planilha não tira
            perfil = "admin" if p["master"] else antes if antes in ("diretoria", "gestor") else "leitor"
            if p["username"] in existentes:
                c.execute(U.update().where(U.c.username == p["username"]).values(perfil=perfil, ativo=True))
                res["atualizados"].append(p["username"])
            else:
                c.execute(U.insert().values(username=p["username"], nome=p["nome"], perfil=perfil, ativo=True,
                                            criado_em=datetime.now()))
                res["novos"].append(p["username"])
            c.execute(A.delete().where(A.c.username == p["username"]))   # igual ao padrão não vira exceção: deixa o grupo valer
            _gravar_niveis(c, p["username"], {m: n for m, n in p["niveis"].items() if n != _padrao(POR_ID[m], perfil)})
        na_planilha = {p["username"] for p in pessoas}
        for un, perfil in existentes.items():
            if un not in na_planilha:   # fora da planilha: Somente leitura em tudo (bloquear é à mão, em Acessos)
                c.execute(U.update().where(U.c.username == un).values(perfil=perfil if perfil in ("diretoria", "gestor") else "leitor"))
                c.execute(A.delete().where(A.c.username == un))
                res["fora"].append(un)
        tx.rollback() if simular else tx.commit()
    return res


def main(argv: list[str]) -> int:
    if not argv or argv[0] not in ("carregar", "limpar") or (argv[0] == "carregar" and len(argv) < 2):
        print(__doc__)
        return 2
    from .db import init
    init()
    if argv[0] == "limpar":
        n = limpar_excecoes(simular="--simular" in argv)
        print(("SIMULAÇÃO (nada foi gravado)\n" if "--simular" in argv else "") + f"Exceções iguais ao padrão tiradas: {n}")
        return 0
    try:
        r = carregar(argv[1], simular="--simular" in argv)
    except (ErroAcesso, OSError) as e:
        print("Erro:", e)
        return 1
    print(("SIMULAÇÃO (nada foi gravado)\n" if "--simular" in argv else "") +
          f"Novos: {len(r['novos'])}\nJá existiam (níveis trocados pelos da planilha): {len(r['atualizados'])}\n"
          f"Master: {', '.join(r['masters'])}\n"
          f"Fora da planilha (ficam nos grupos e no padrão: Somente leitura, e Sem acesso nos módulos fechados): {', '.join(r['fora']) or 'ninguém'}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
