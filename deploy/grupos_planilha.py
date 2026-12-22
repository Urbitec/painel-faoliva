"""Grupos da planilha "Acessos Portal FA" (dez/2026): cria os grupos e coloca cada pessoa nos dela.
Rodar no servidor, na pasta do painel (rodar de novo não duplica nada):
    venv/bin/python deploy/grupos_planilha.py --simular     # só mostra o que muda
    venv/bin/python deploy/grupos_planilha.py
Quem já está em outros grupos continua neles. A exceção igual ao que o grupo (ou o padrão) já dá é tirada:
a pessoa passa a ficar "pelo grupo". Exceção diferente continua e aparece no fim.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import acessos  # noqa: E402
from app.db import init  # noqa: E402

GRUPOS = {   # nome: (nível por módulo, pessoas)
    "Planejamento e Orçamento – Administração": (
        {m: "admin" for m in ("orcamento", "plan", "pps", "todo", "suprimentos", "gestaoitens", "maoobra", "diario")},
        ["carolina.gallo", "gregory.lacerda", "helio.pereira", "jaqueline.alvarenga", "vinicius.honorio"]),
    "Planejamento – Apontamento": (
        {"pps": "editor", "todo": "editor"},
        ["eliza.santos", "eduarda.gomes", "gabriel.trevisan", "sara.muniz"]),
    "Mão de Obra e Diário – Administração": (
        {"maoobra": "admin", "diario": "admin"},
        ["eliza.santos", "eduarda.gomes"]),
    "Obra – Apontamento PPS": (
        {"pps": "editor"},
        ["alessandro.inacio", "andrigo.felix", "guilherme.lotierzo", "jeasmine.rosa", "joao.calil", "kaiky.brequini",
         "kaue.teixeira", "marcos.silva", "marina.fregolon", "mayara.gomes", "paula.vale", "rafael.magno",
         "rikhard.almeida", "vitor.rodrigues"]),
    "Suprimentos – Preenchimento": (
        {"suprimentos": "editor", "gestaoitens": "editor"},
        ["amanda.cicaglioni", "isamara.silva", "ludmila.oliveira", "sara.silva", "valeria.oliveira"]),
    "Suprimentos – Administração": (
        {"suprimentos": "admin"},
        ["ludmila.oliveira", "valeria.oliveira"]),
    "TI": (
        {"ti": "admin"},
        ["bruno.souza", "felipe.santos", "giander.mega", "gregory.lacerda"]),
}


def rodar(simular: bool) -> list[str]:
    L = acessos.listar()
    existentes = {g["nome"]: g for g in L["grupos"]}
    us = {u["username"]: u for u in L["usuarios"]}
    niveis_g = {g["id"]: g["niveis"] for g in L["grupos"]}
    ids = {}
    for nome, (nv, _) in GRUPOS.items():
        gid = existentes.get(nome, {}).get("id")
        if not simular:   # niveis exatos: módulo fora da lista sai do grupo
            gid = acessos.salvar_grupo(gid, {"nome": nome, "niveis": {m: nv.get(m, "") for m in acessos.POR_ID}})
        ids[nome] = gid if gid is not None else nome
        niveis_g[ids[nome]] = nv
    novos_de = {}
    for nome, (_, pessoas) in GRUPOS.items():
        for un in pessoas:
            novos_de.setdefault(un, set()).add(ids[nome])

    saida, mudam, restam = [], [], []
    for un in sorted(set(us) | set(novos_de)):
        u = us.get(un)
        if not u:
            saida.append(f"novo (ainda não entrou): {un}")
        perfil = u["perfil"] if u else "leitor"
        grupos = set(u["grupos"] if u else []) | novos_de.get(un, set())
        dg = acessos._maior(niveis_g[g] for g in grupos)
        base = {m: dg.get(m, acessos._padrao(acessos.POR_ID[m], perfil)) for m in acessos.POR_ID}
        exc = u["excecoes"] if u else {}
        tirar = {m: "" for m, n in exc.items() if n == base[m]}
        restam += [f"{un}: {acessos.POR_ID[m]['nome']} = {n}" for m, n in exc.items() if m not in tirar]
        antes = u["niveis"] if u else {}
        mudam += [f"{un}: {acessos.POR_ID[m]['nome']} {antes.get(m, '-')} -> {base[m]}"
                  for m in acessos.POR_ID if m not in exc and antes.get(m) != base[m] and perfil != "diretoria"]
        if not simular and (grupos != set(u["grupos"] if u else []) or tirar):
            acessos.salvar(un, {"grupos": sorted(grupos), "niveis": tirar}, "planilha")
    saida.append(f"Grupos: {len(GRUPOS)} ({sum(1 for n in GRUPOS if n in existentes)} já existiam)")
    saida.append(f"Mudam de nível ({len(mudam)}):" + "".join("\n  " + x for x in mudam))
    saida.append(f"Exceções que continuam ({len(restam)}):" + "".join("\n  " + x for x in restam))
    return saida


if __name__ == "__main__":
    init()
    simular = "--simular" in sys.argv
    print(("SIMULAÇÃO (nada foi gravado)\n" if simular else "") + "\n".join(rodar(simular)))
