"""Backup das semanas congeladas do PPS (Planejamento Semanal).

No PPS, "Congelar" grava o plano combinado na reunião dentro da própria semana
(semanas[AAAA-MM-DD].plano). "Descongelar" apaga esse plano, e um novo congelamento
substitui o anterior. Por isso guardamos aqui uma cópia de cada congelamento,
feita pelo servidor no momento em que a base é gravada:

  - nunca é apagada (nem se a semana for descongelada ou a base for substituída);
  - não depende do código do painel: vale para qualquer versão do HTML publicada.

Situações:
  congelada     -> o plano ainda está valendo no PPS
  descongelada  -> alguém descongelou a semana depois
  substituida   -> a semana foi congelada de novo com outro plano (há uma cópia mais nova)
"""
import gzip
import hashlib
import json
import logging
from datetime import datetime

from sqlalchemy import and_, desc, select

from .db import engine, kv as kv_t, kv_log, pps_congelados as T, usuarios

log = logging.getLogger("painel.congelados")

BANCO = "faoliva-pps"
STORE = "base"
PREFIXO = "base:"


def _gz(obj) -> bytes:
    return gzip.compress(json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), 6)


def _ungz(b: bytes):
    return json.loads(gzip.decompress(b).decode("utf-8"))


def _congeladas(doc) -> dict:
    """{semana: (assinatura, semana_dict)} das semanas com plano congelado no documento."""
    out = {}
    if not isinstance(doc, dict):
        return out
    for k, w in (doc.get("semanas") or {}).items():
        if isinstance(w, dict) and isinstance(w.get("plano"), dict):
            bruto = json.dumps({"plano": w["plano"], "cong": w.get("cong")}, sort_keys=True, ensure_ascii=False)
            out[k] = (hashlib.sha1(bruto.encode("utf-8")).hexdigest(), w)
    return out


def _ordem_linhas(doc, ids: set) -> list:
    """Mesma ordem da planilha do PPS: serviço (N1) e, abaixo, as atividades (N2)."""
    pacs = [p for p in (doc.get("pacotes") or []) if isinstance(p, dict) and "id" in p]
    por_id = {p["id"]: p for p in pacs}
    ordem = doc.get("ordem") or {}
    usados = set()
    for i in ids:
        p = por_id.get(i)
        if p:
            usados.add(i)
            if p.get("pai") is not None:
                usados.add(p["pai"])
    n1 = sorted((p for p in pacs if p.get("n") == 1 and p["id"] in usados),
                key=lambda p: ordem.get(f"n1:{p['id']}", p["id"]))
    linhas = []
    for p in n1:
        linhas.append(p["id"])
        filhos = sorted((f for f in pacs if f.get("pai") == p["id"] and f["id"] in usados),
                        key=lambda f: ordem.get(str(f["id"]), 1e6 + f["id"]))
        linhas.extend(f["id"] for f in filhos)
    # pacotes que não se encaixaram (sem pai conhecido) vão no fim
    linhas.extend(sorted(i for i in usados if i not in set(linhas)))
    return linhas


def _foto(chave: str, doc: dict, semana: str, w: dict) -> dict:
    plano = w.get("plano") or {}
    ids = set()
    for i in list(plano.keys()) + list((w.get("itens") or {}).keys()):
        try:
            ids.add(int(i))
        except (TypeError, ValueError):
            pass
    linhas = _ordem_linhas(doc, ids)
    por_id = {p["id"]: p for p in (doc.get("pacotes") or []) if isinstance(p, dict) and "id" in p}
    pacotes = {str(i): {k: por_id[i].get(k) for k in ("nome", "resp", "n", "pai")} for i in linhas if i in por_id}
    return {
        "chave": chave, "obra": doc.get("obra"), "tipo": doc.get("tipo"),
        "semana": semana, "cong": w.get("cong"),
        "plano": plano, "itens": w.get("itens") or {},
        "pacotes": pacotes, "linhas": linhas,
    }


def _quem_congelou(c, chave: str, semana: str):
    """Para congelamentos feitos antes deste backup existir: procura no histórico quem gravou o plano."""
    r = c.execute(select(kv_log.c.usuario, kv_log.c.em)
                  .where(and_(kv_log.c.banco == BANCO, kv_log.c.chave == PREFIXO + chave,
                              kv_log.c.resumo.like(f"%semanas.{semana}.plano%")))
                  .order_by(desc(kv_log.c.id)).limit(1)).first()
    return (r.usuario, r.em) if r else (None, None)


def registrar(c, chave_kv: str, assin_antes: dict, depois, usuario: str):
    """Chamado dentro da gravação da base (mesma transação e mesma trava do registro).

    assin_antes = {semana: assinatura} do que estava congelado antes da gravação.
    Compara com o documento gravado e registra as mudanças."""
    if not chave_kv.startswith(PREFIXO):
        return
    chave = chave_kv[len(PREFIXO):]
    agora = datetime.now()
    cong_depois = _congeladas(depois)
    ativos = c.execute(select(T.c.id, T.c.semana, T.c.assinatura)
                       .where(and_(T.c.chave == chave, T.c.situacao == "congelada"))).all()
    ativo_por_sem = {}
    for r in ativos:
        ativo_por_sem.setdefault(r.semana, []).append(r)

    # 1) o que deixou de valer: descongelada ou congelada de novo com outro plano
    for sem, rows in ativo_por_sem.items():
        atual = cong_depois.get(sem)
        for r in rows:
            if atual and atual[0] == r.assinatura:
                continue
            c.execute(T.update().where(T.c.id == r.id).values(
                situacao="substituida" if atual else "descongelada", encerrado_em=agora, encerrado_por=usuario))

    # 2) o que passou a valer e ainda não tem cópia
    for sem, (assin, w) in cong_depois.items():
        if any(r.assinatura == assin for r in ativo_por_sem.get(sem, [])):
            continue
        novo = assin_antes.get(sem) != assin                 # não estava assim antes desta gravação
        if novo:
            por, quando, origem = usuario, agora, "congelar"
        else:                                                # já estava congelada antes do backup existir
            por, quando = _quem_congelou(c, chave, sem)
            quando, origem = quando or agora, "registro_inicial"
        foto = _foto(chave, depois, sem, w)
        c.execute(T.insert().values(
            chave=chave, semana=sem, cong=w.get("cong"), assinatura=assin, situacao="congelada", origem=origem,
            congelado_por=por, registrado_em=quando, qtd_pacotes=len(foto["plano"]), dados=_gz(foto)))
        log.info("PPS %s: semana %s congelada (%s, %s)", chave, sem, origem, por)


def sincronizar(chave: str):
    """Registra congelamentos que já existiam na base antes do backup (chamado ao abrir a lista)."""
    with engine.begin() as c:
        r = c.execute(select(kv_t.c.valor).where(and_(kv_t.c.banco == BANCO, kv_t.c.store == STORE,
                                                      kv_t.c.chave == PREFIXO + chave)).with_for_update()).first()
        if not r:
            return
        doc = _ungz(r.valor)
        registrar(c, PREFIXO + chave, assinaturas(doc), doc, None)


def assinaturas(doc) -> dict:
    return {k: v[0] for k, v in _congeladas(doc).items()}


class GanchoGravacao:
    """Usado por kv.gravar para a chave da base de cada PPS."""

    def __init__(self, chave_kv: str):
        self.chave_kv = chave_kv

    def antes(self, doc):
        return assinaturas(doc)

    def depois(self, c, info, novo, usuario):
        registrar(c, self.chave_kv, info or {}, novo, usuario)


def _nomes(c, logins: set) -> dict:
    logins = {x for x in logins if x}
    if not logins:
        return {}
    rows = c.execute(select(usuarios.c.username, usuarios.c.nome).where(usuarios.c.username.in_(logins))).all()
    return {r.username: r.nome or r.username for r in rows}


def listar(chave: str) -> list:
    with engine.connect() as c:
        rows = c.execute(select(T.c.id, T.c.semana, T.c.cong, T.c.situacao, T.c.origem, T.c.congelado_por,
                                T.c.registrado_em, T.c.encerrado_em, T.c.encerrado_por, T.c.qtd_pacotes)
                         .where(T.c.chave == chave).order_by(desc(T.c.semana), desc(T.c.id))).mappings().all()
        nomes = _nomes(c, {r["congelado_por"] for r in rows} | {r["encerrado_por"] for r in rows})
    out = []
    for r in rows:
        d = dict(r)
        d["congelado_por_nome"] = nomes.get(d["congelado_por"], d["congelado_por"])
        d["encerrado_por_nome"] = nomes.get(d["encerrado_por"], d["encerrado_por"])
        out.append(d)
    return out


def obter(cid: int) -> dict | None:
    with engine.connect() as c:
        r = c.execute(select(T).where(T.c.id == cid)).mappings().first()
        if not r:
            return None
        d = dict(r)
        nomes = _nomes(c, {d["congelado_por"], d["encerrado_por"]})
    d["dados"] = _ungz(d["dados"])
    d["congelado_por_nome"] = nomes.get(d["congelado_por"], d["congelado_por"])
    d["encerrado_por_nome"] = nomes.get(d["encerrado_por"], d["encerrado_por"])
    return d
