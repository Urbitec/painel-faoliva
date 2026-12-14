"""Armazenamento dos dados dos painéis (o que eles guardavam no IndexedDB do navegador).

O navegador não manda o documento inteiro a cada gravação: manda só o que mudou
(lista de operações). Assim dois encarregados apontando ao mesmo tempo em itens
diferentes não apagam o lançamento um do outro.

Operações:
  {"o": "s", "p": [caminho], "v": valor}   -> define valor (p = [] substitui tudo)
  {"o": "d", "p": [caminho]}               -> apaga
  {"o": "a", "p": [caminho], "v": [itens]} -> acrescenta itens ao fim de uma lista
"""
import gzip
import json
import logging
from datetime import datetime

from sqlalchemy import and_, select
from sqlalchemy.exc import IntegrityError

from .db import engine, kv, kv_log, politica

_VAZIO = object()
log = logging.getLogger("painel.kv")


def _gz(obj) -> bytes:
    return gzip.compress(json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), 6)


def _ungz(b: bytes):
    return json.loads(gzip.decompress(b).decode("utf-8"))


class OpInvalida(ValueError):
    pass


def _filho(cont, seg, criar_como=None):
    if isinstance(cont, list):
        # o navegador só manda índices dentro da lista; o teto impede um índice gigante de lotar a memória
        if not isinstance(seg, int) or isinstance(seg, bool) or seg < 0 or seg > len(cont) + 10000:
            raise OpInvalida("índice inválido")
        while len(cont) <= seg:
            cont.append(None)
        if cont[seg] is None and criar_como is not None:
            cont[seg] = criar_como()
        return cont[seg]
    if isinstance(cont, dict):
        k = str(seg)
        if (k not in cont or not isinstance(cont[k], (dict, list))) and criar_como is not None:
            cont[k] = criar_como()
        return cont.get(k)
    raise OpInvalida("caminho passa por um valor simples")


def aplicar(doc, ops: list):
    for op in ops:
        tipo, p = op.get("o"), op.get("p")
        if not isinstance(p, list):
            raise OpInvalida("caminho ausente")
        if tipo == "a" and not isinstance(op.get("v") or [], list):
            raise OpInvalida("acréscimo sem lista")
        if not p:
            if tipo == "s":
                doc = op.get("v")
            elif tipo == "d":
                doc = None
            elif tipo == "a":
                doc = (doc if isinstance(doc, list) else []) + list(op.get("v") or [])
            else:
                raise OpInvalida(f"operação desconhecida: {tipo}")
            continue
        if doc is None or not isinstance(doc, (dict, list)):
            doc = [] if p and isinstance(p[0], int) else {}
        cont = doc
        for i, seg in enumerate(p[:-1]):
            prox = p[i + 1]
            cont = _filho(cont, seg, criar_como=(list if isinstance(prox, int) else dict))
        ult = p[-1]
        if tipo == "s":
            if isinstance(cont, list):
                _filho(cont, ult)
                cont[ult] = op.get("v")
            else:
                cont[str(ult)] = op.get("v")
        elif tipo == "d":
            if isinstance(cont, list):
                if isinstance(ult, int) and 0 <= ult < len(cont):
                    cont.pop(ult)
            else:
                cont.pop(str(ult), None)
        elif tipo == "a":
            alvo = cont[ult] if isinstance(cont, list) else cont.get(str(ult))
            if not isinstance(alvo, list):
                alvo = []
                if isinstance(cont, list):
                    cont[ult] = alvo
                else:
                    cont[str(ult)] = alvo
            alvo.extend(op.get("v") or [])
        else:
            raise OpInvalida(f"operação desconhecida: {tipo}")
    return doc


def _resumo(ops: list) -> str:
    def cam(p):
        return ".".join(str(x) for x in p) or "(tudo)"
    partes = [cam(o["p"]) for o in ops[:4]]
    r = "; ".join(partes) + (f" … (+{len(ops) - 4})" if len(ops) > 4 else "")
    return r[:500]


def _filtro(banco, store, chave):
    return and_(kv.c.banco == banco, kv.c.store == store, kv.c.chave == chave)


def ler(banco: str, store: str, chave: str):
    with engine.connect() as c:
        r = c.execute(select(kv.c.valor, kv.c.versao).where(_filtro(banco, store, chave))).first()
    if not r:
        return None, 0
    return _ungz(r.valor), r.versao


def versoes(bancos: list[str]) -> dict:
    with engine.connect() as c:
        rows = c.execute(select(kv.c.banco, kv.c.store, kv.c.chave, kv.c.versao).where(kv.c.banco.in_(bancos))).all()
    return {f"{r.banco}\x1f{r.store}\x1f{r.chave}": r.versao for r in rows}


def existe(banco, store, chave) -> bool:
    with engine.connect() as c:
        return c.execute(select(kv.c.id).where(_filtro(banco, store, chave))).first() is not None


def gravar(banco: str, store: str, chave: str, ops: list, usuario: str, base_versao: int | None, depois=None):
    """Aplica as operações com o registro travado. Devolve (nova_versao, houve_mudanca_de_outros).

    depois: objeto com .antes(doc_atual) e .depois(c, info_antes, doc_novo, usuario). Roda na mesma
    transação, com o registro ainda travado (backup dos congelados do PPS). Se falhar, a gravação vale,
    a não ser que o objeto tenha obrigatorio=True (aí a gravação inteira é desfeita)."""
    for tentativa in range(3):
        try:
            with engine.begin() as c:
                r = c.execute(select(kv.c.id, kv.c.valor, kv.c.versao).where(_filtro(banco, store, chave))
                              .with_for_update()).first()
                atual = _ungz(r.valor) if r else None
                ver_atual = r.versao if r else 0
                antes = depois.antes(atual) if depois else None   # antes de aplicar (aplicar altera no lugar)
                novo = aplicar(atual, ops)
                nova_ver = ver_atual + 1
                agora = datetime.now()
                if r:
                    c.execute(kv.update().where(kv.c.id == r.id).values(
                        valor=_gz(novo), versao=nova_ver, atualizado_em=agora, atualizado_por=usuario))
                else:
                    c.execute(kv.insert().values(banco=banco, store=store, chave=chave, valor=_gz(novo),
                                                 versao=nova_ver, atualizado_em=agora, atualizado_por=usuario))
                c.execute(kv_log.insert().values(banco=banco, store=store, chave=chave, versao=nova_ver,
                                                 usuario=usuario, em=agora, qtd_ops=len(ops),
                                                 resumo=_resumo(ops), ops=_gz(ops)))
                if depois and getattr(depois, "obrigatorio", False):
                    depois.depois(c, antes, novo, usuario)          # se falhar, nada é gravado (restauração)
                elif depois:
                    try:
                        with c.begin_nested():
                            depois.depois(c, antes, novo, usuario)
                    except Exception:  # noqa: BLE001
                        log.exception("falha no pós-gravação de %s/%s", banco, chave)
            outros = base_versao is not None and base_versao != ver_atual
            return nova_ver, outros
        except IntegrityError:
            if tentativa == 2:
                raise
    raise RuntimeError("não gravou")


def apagar(banco, store, chave, usuario):
    with engine.begin() as c:
        r = c.execute(select(kv.c.id, kv.c.versao).where(_filtro(banco, store, chave)).with_for_update()).first()
        if not r:
            return
        c.execute(kv.delete().where(kv.c.id == r.id))
        c.execute(kv_log.insert().values(banco=banco, store=store, chave=chave, versao=r.versao + 1, usuario=usuario,
                                         em=datetime.now(), qtd_ops=1, resumo="(chave apagada)", ops=_gz([])))


def politicas() -> dict:
    with engine.connect() as c:
        return {r.banco: r.perfil_minimo for r in c.execute(select(politica)).all()}


def pode_gravar(perfil: str, banco: str, pol: dict | None = None) -> bool:
    if perfil == "admin":
        return True
    pol = politicas() if pol is None else pol
    return perfil == "editor" and pol.get(banco) == "editor"
