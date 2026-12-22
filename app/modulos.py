"""Versões por painel, agrupadas por área.

Cada painel (pps, plan, custo…) tem o próprio histórico de versões. A TI publica por área:

    python -m app.publicar planejamento arquivo.html

e só os painéis daquela área podem mudar. Dentro da área, só ganha versão nova o painel
que veio no arquivo e que mudou.

Arquivos: DATA_DIR/paineis/<painel>/<numero>.html (já preparados para o servidor).
"""
import base64
import gzip
import hashlib
import json
import re
import shutil
from datetime import datetime
from pathlib import Path

from sqlalchemy import desc, func, select

from . import acessos, areas as AREAS_CFG
from . import bundle, config
from .db import engine, painel_versoes as PV, paineis as P, versoes as V_ANTIGAS

# ------------------------------------------------------------------ leitura do arquivo enviado

RX_B64 = re.compile(r"""data\s*:\s*(["'])([A-Za-z0-9+/=]{200,})\1""")
RX_INICIO_PAINEL = re.compile(r"""(\w+)\s*:\s*\{\s*nome\s*:""")
RX_AREA = re.compile(r"""\{\s*id\s*:\s*['"](\w+)['"][^{}]*?paineis\s*:\s*\[([^\]]*)\]""", re.S)
RX_STR = r"""(['"`])((?:\\.|(?!\1).)*?)\1"""


class ErroPublicar(ValueError):
    pass


def _fim_objeto(s: str, i: int) -> int:
    """Índice do '}' que fecha o '{' em s[i] (pula textos entre aspas)."""
    prof, q, j = 0, None, i
    while j < len(s):
        ch = s[j]
        if q:
            if ch == "\\":
                j += 2
                continue
            if ch == q:
                q = None
        elif ch in "'\"`":
            q = ch
        elif ch == "{":
            prof += 1
        elif ch == "}":
            prof -= 1
            if prof == 0:
                return j
        j += 1
    return -1


def _campo(obj: str, nome: str):
    m = re.search(r"\b" + nome + r"\s*:\s*" + RX_STR, obj, re.S)
    return m.group(2).replace("\\'", "'").replace('\\"', '"') if m else None


def _meta(obj: str) -> dict:
    sem_dados = RX_B64.sub("", obj)
    tags = []
    mt = re.search(r"\btags\s*:\s*\[(.*?)\]", sem_dados, re.S)
    if mt:
        tags = [x[1] for x in re.findall(RX_STR, mt.group(1), re.S)]
    return {"nome": _campo(sem_dados, "nome"), "ico": _campo(sem_dados, "ico") or "barras",
            "desc": _campo(sem_dados, "desc") or "", "tags": tags,
            "soon": bool(re.search(r"\bsoon\s*:\s*true", sem_dados))}


def ler_pacote(texto: str) -> dict:
    """Lê um portal (pacote completo ou só de uma área).

    Devolve {'paineis': {key: {meta..., 'html': str|None}}, 'areas': {key: area}, 'ordem': {key: n}, 'logo': bytes|None}.
    'html' é None quando o painel veio sem conteúdo (portal já separado ou painel "em breve")."""
    paineis = {}
    for m in RX_INICIO_PAINEL.finditer(texto):
        ini = texto.index("{", m.start())
        fim = _fim_objeto(texto, ini)
        if fim < 0:
            continue
        obj = texto[ini:fim + 1]
        meta = _meta(obj)
        b = RX_B64.search(obj)
        html = None
        if b:
            try:
                html = gzip.decompress(base64.b64decode(b.group(2))).decode("utf-8")
            except Exception as e:  # noqa: BLE001
                raise ErroPublicar(f"Não consegui abrir o painel '{m.group(1)}' de dentro do arquivo ({e}).") from e
        paineis[m.group(1)] = {**meta, "html": html}
    area_de, ordem = {}, {}
    for m in RX_AREA.finditer(texto):
        for i, k in enumerate(re.findall(r"""['"](\w+)['"]""", m.group(2))):
            area_de[k] = m.group(1)
            ordem[k] = i
    logo = None
    lg = re.search(r'class="logo-box"><img src="data:image/png;base64,([A-Za-z0-9+/=]+)"', texto)
    if lg:
        logo = base64.b64decode(lg.group(1))
    return {"paineis": paineis, "areas": area_de, "ordem": ordem, "logo": logo}


def _titulo(html: str) -> str | None:
    m = re.search(r"<title>(.*?)</title>", html, re.S | re.I)
    if not m:
        return None
    return re.split(r"\s*\|\s*", m.group(1).strip())[0] or None


def _descricao(html: str) -> str:
    m = re.search(r'<meta name="description" content="([^"]*)"', html, re.I)
    return m.group(1) if m else ""


def _preparar(html: str) -> tuple[str, dict]:
    if "/static/pe-shim.js" in html:           # já preparado (ex.: PPS mantido pela TI)
        return html, {"ja_preparado": True}
    return bundle.preparar_painel(html)


def _hash(html: str) -> str:
    return hashlib.sha1(html.encode("utf-8")).hexdigest()


# ------------------------------------------------------------------ registro

def pasta(key: str) -> Path:
    return config.DATA_DIR / "paineis" / key


def _painel(c, key):
    return c.execute(select(P).where(P.c.key == key)).mappings().first()


def _versao_ativa(c, key):
    return c.execute(select(PV).join(P, P.c.versao_id == PV.c.id).where(P.c.key == key)).mappings().first()


def _gravar_versao(c, key: str, html: str, arquivo: str, usuario: str, resumo: dict, quando=None, origem="publicar") -> int:
    n = (c.execute(select(func.max(PV.c.numero)).where(PV.c.painel == key)).scalar() or 0) + 1
    pasta(key).mkdir(parents=True, exist_ok=True)
    (pasta(key) / f"{n}.html").write_text(html, encoding="utf-8")
    vid = c.execute(PV.insert().values(painel=key, numero=n, arquivo=arquivo[:255], publicado_por=usuario,
                                       publicado_em=quando or datetime.now(), origem=origem, hash=_hash(html),
                                       resumo=json.dumps(resumo, ensure_ascii=False))).inserted_primary_key[0]
    c.execute(P.update().where(P.c.key == key).values(versao_id=vid, atualizado_em=datetime.now()))
    return n


def _salvar_logo(logo: bytes | None):
    if logo:
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
        (config.DATA_DIR / "logo.png").write_bytes(logo)


# ------------------------------------------------------------------ publicar

def publicar(area: str, conteudo: bytes, arquivo: str, usuario: str, painel: str | None = None,
             aceitar_ti: bool = False, simular: bool = False) -> dict:
    """Publica o arquivo de uma área. Só painéis dessa área mudam.

    painel: obrigatório quando o arquivo é um painel avulso (não um portal com painéis dentro).
    simular: só diz o que aconteceria, sem gravar."""
    if area not in AREAS_CFG.IDS:
        raise ErroPublicar(f"Área '{area}' não existe. Áreas: {', '.join(AREAS_CFG.IDS)}.")
    try:
        texto = conteudo.decode("utf-8")
    except UnicodeDecodeError as e:
        raise ErroPublicar("O arquivo não é um HTML em UTF-8.") from e
    if "<html" not in texto.lower():
        raise ErroPublicar("O arquivo não parece um HTML.")

    pac = ler_pacote(texto)
    com_html = {k: v for k, v in pac["paineis"].items() if v["html"]}
    with engine.connect() as c:
        reg = {r["key"]: dict(r) for r in c.execute(select(P)).mappings().all()}

    entradas = []     # (key, meta, html)
    ignorados = []    # (key, motivo)
    if com_html and not painel:
        for k, v in com_html.items():
            dono = reg[k]["area"] if k in reg else pac["areas"].get(k, area)
            if dono != area:
                ignorados.append((k, f"é da área {AREAS_CFG.nome(dono)}"))
                continue
            entradas.append((k, {**v, "ordem": pac["ordem"].get(k)}, v["html"]))
    else:
        if com_html and painel:
            if painel not in com_html:
                raise ErroPublicar(f"O arquivo tem os painéis {', '.join(com_html)}, mas não '{painel}'.")
            v = com_html[painel]
            entradas.append((painel, {**v, "ordem": pac["ordem"].get(painel)}, v["html"]))
        else:   # painel avulso (o próprio HTML do painel)
            if not painel:
                da_area = [k for k, r in reg.items() if r["area"] == area]
                if len(da_area) != 1:
                    raise ErroPublicar("Este arquivo é um painel avulso. Diga qual é com --painel "
                                       f"(painéis de {AREAS_CFG.nome(area)}: {', '.join(da_area) or 'nenhum ainda'}).")
                painel = da_area[0]
            if painel in reg and reg[painel]["area"] != area:
                raise ErroPublicar(f"O painel '{painel}' é da área {AREAS_CFG.nome(reg[painel]['area'])}, não de {AREAS_CFG.nome(area)}.")
            meta = {"nome": _titulo(texto) or painel, "ico": "barras", "desc": _descricao(texto), "tags": []}
            entradas.append((painel, meta, texto))
    for k, _, _ in entradas:
        if acessos.area_fechada_sem_painel(area, k):
            raise ErroPublicar(f"'{k}' é de {AREAS_CFG.nome(area)}, que só abre para quem for liberado: inclua o painel e "
                               "os bancos dele no módulo em app/acessos.py antes de publicar.")
    if not entradas:
        raise ErroPublicar(f"Nenhum painel de {AREAS_CFG.nome(area)} neste arquivo."
                           + (f" Veio: {', '.join(k + ' (' + m + ')' for k, m in ignorados)}." if ignorados else ""))

    publicados, sem_mudanca, avisos = [], [], []
    for k, meta, html_cru in entradas:
        html, info = _preparar(html_cru)
        if info.get("salva_dados") and not info.get("login_admin_trocado") and "ADMIN_USER" in html:
            avisos.append(f"{meta.get('nome') or k}: login de administrador fora do padrão — conferir.")
        avisos.extend(bundle._avisos_pps(html))
        with engine.connect() as c:
            at = _versao_ativa(c, k)
        if at and at["hash"] == _hash(html):
            sem_mudanca.append(k)
            continue
        publicados.append((k, meta, html, info))

    resultado = {"area": area, "publicados": [], "sem_mudanca": sem_mudanca, "ignorados": ignorados, "avisos": avisos}
    if simular:
        resultado["publicados"] = [{"key": k, "nome": m.get("nome") or k, "novo": k not in reg} for k, m, _, _ in publicados]
        return resultado

    with engine.begin() as c:
        for k, meta, html, info in publicados:
            campos = {"nome": meta.get("nome") or (reg.get(k) or {}).get("nome") or k, "ico": meta.get("ico") or "barras",
                      "descricao": meta.get("desc") or "", "tags": json.dumps(meta.get("tags") or [], ensure_ascii=False)}
            if meta.get("ordem") is not None:
                campos["ordem"] = meta["ordem"]
            if k in reg:
                # painel avulso não traz descrição: mantém a que já existe
                if not meta.get("desc"):
                    campos.pop("descricao"); campos.pop("tags")
                    if meta.get("ico") == "barras":
                        campos.pop("ico")
                c.execute(P.update().where(P.c.key == k).values(**campos))
            else:
                c.execute(P.insert().values(key=k, area=area, mantido_ti=False,
                                            ordem=campos.pop("ordem", 99), **campos))
            n = _gravar_versao(c, k, html, arquivo, usuario, {"info": info, "avisos": avisos})
            resultado["publicados"].append({"key": k, "nome": campos.get("nome", k), "numero": n, "novo": k not in reg})
    _salvar_logo(pac["logo"])
    if com_html:   # guarda o portal da Engenharia (sem os painéis) para gerar o arquivo de cada área depois
        modelo = RX_B64.sub(lambda m: 'data:""', texto)
        (config.DATA_DIR / "portal_engenharia.html").write_text(modelo, encoding="utf-8")
    _cache.clear()
    return resultado


def ativar(key: str, versao_id: int):
    with engine.begin() as c:
        v = c.execute(select(PV.c.id, PV.c.numero).where(PV.c.id == versao_id, PV.c.painel == key)).first()
        if not v:
            raise ErroPublicar("Versão não encontrada para este painel.")
        if not (pasta(key) / f"{v.numero}.html").exists():
            raise ErroPublicar("O arquivo desta versão não existe mais no servidor.")
        c.execute(P.update().where(P.c.key == key).values(versao_id=v.id, atualizado_em=datetime.now()))
    _cache.clear()


def definir_ti(key: str, valor: bool):
    with engine.begin() as c:
        c.execute(P.update().where(P.c.key == key).values(mantido_ti=bool(valor)))


def ocultar(key: str, valor: bool, usuario: str):
    """Oculto: some do portal e só administradores abrem (ex.: enquanto a área atualiza os dados)."""
    with engine.begin() as c:
        if not _painel(c, key):
            raise ErroPublicar("Painel não encontrado.")
        c.execute(P.update().where(P.c.key == key).values(
            oculto=bool(valor), oculto_por=usuario if valor else None, oculto_em=datetime.now() if valor else None))


def oculto(key: str) -> bool:
    with engine.connect() as c:
        return bool(c.execute(select(P.c.oculto).where(P.c.key == key)).scalar())


# ------------------------------------------------------------------ servir

_cache: dict = {}


def ler(key: str):
    """(conteúdo, etag) da versão no ar do painel, ou (None, None)."""
    with engine.connect() as c:
        r = c.execute(select(P.c.versao_id, PV.c.numero).join(PV, PV.c.id == P.c.versao_id)
                      .where(P.c.key == key)).first()
    if not r:
        return None, None
    ch = (key, r.versao_id)
    if ch not in _cache:
        arq = pasta(key) / f"{r.numero}.html"
        if not arq.exists():
            return None, None
        # ?p=: o boot.js diz o nível da pessoa neste painel (o iframe srcdoc não tem endereço próprio)
        _cache[ch] = (arq.read_text(encoding="utf-8").replace("__V__", f"{key}{r.numero}")
                      .replace('/api/boot.js"', f'/api/boot.js?p={key}"').replace("/api/boot.js'", f"/api/boot.js?p={key}'")
                      .encode("utf-8"))
    return _cache[ch], f'"{key}-{r.versao_id}"'


def portal(ver_ocultos: bool = False, esconder: set = frozenset(), areas_fora: set = frozenset()) -> list:
    """Painéis do portal. Ocultos só entram para administrador (ver_ocultos), marcados como oculto.
    esconder: painéis em que a pessoa está "Sem acesso" (Admin > Acessos); areas_fora: áreas fechadas sem acesso."""
    q = select(P).where(P.c.versao_id.isnot(None)).order_by(P.c.ordem, P.c.key)
    if not ver_ocultos:
        q = q.where(P.c.oculto.is_(False))
    with engine.connect() as c:
        rows = c.execute(q).mappings().all()
    por_area = {}
    for r in rows:
        if r["key"] in esconder:
            continue
        por_area.setdefault(r["area"], []).append({"key": r["key"], "nome": r["nome"], "ico": r["ico"],
                                                  "desc": r["descricao"] or "", "tags": json.loads(r["tags"] or "[]"),
                                                  "oculto": bool(r["oculto"])})
    return [{**a, "paineis": por_area.get(a["id"], [])} for a in AREAS_CFG.AREAS if a["id"] not in areas_fora]


def admin() -> list:
    with engine.connect() as c:
        ps = c.execute(select(P).order_by(P.c.ordem, P.c.key)).mappings().all()
        vs = c.execute(select(PV.c.id, PV.c.painel, PV.c.numero, PV.c.arquivo, PV.c.publicado_por, PV.c.publicado_em,
                              PV.c.origem, PV.c.resumo).order_by(desc(PV.c.id))).mappings().all()
    por_painel = {}
    for v in vs:
        d = dict(v)
        d["avisos"] = (json.loads(d.pop("resumo") or "{}").get("avisos") or [])
        por_painel.setdefault(v["painel"], []).append(d)
    saida = []
    for a in AREAS_CFG.AREAS:
        lista = []
        for p in ps:
            if p["area"] != a["id"]:
                continue
            hist = por_painel.get(p["key"], [])[:30]
            lista.append({"key": p["key"], "nome": p["nome"], "mantido_ti": bool(p["mantido_ti"]), "oculto": bool(p["oculto"]),
                          "oculto_por": p["oculto_por"], "oculto_em": p["oculto_em"],
                          "versao_id": p["versao_id"], "versoes": hist})
        saida.append({"id": a["id"], "nome": a["nome"], "c": a["c"], "paineis": lista})
    return saida


# ------------------------------------------------------------------ migração da versão única antiga

def migrar():
    """Primeira subida desta versão: a versão no ar (pacote inteiro) vira a v1 de cada painel."""
    with engine.connect() as c:
        if c.execute(select(func.count()).select_from(P)).scalar():
            return None
        ant = c.execute(select(V_ANTIGAS).where(V_ANTIGAS.c.ativa.is_(True))).mappings().first()
    if not ant:
        return None
    origem = bundle.pasta_versao(ant["id"])
    if not (origem / "p").exists():
        return None
    meta = ler_pacote((origem / "shell.html").read_text(encoding="utf-8")) if (origem / "shell.html").exists() else \
        {"paineis": {}, "areas": {}, "ordem": {}}
    feitos = []
    with engine.begin() as c:
        for arq in sorted((origem / "p").glob("*.html")):
            k = arq.stem
            m = meta["paineis"].get(k, {})
            area = meta["areas"].get(k) or ("planejamento" if k == "pps" else "desenvolvimento")
            c.execute(P.insert().values(key=k, area=area, nome=m.get("nome") or k, ico=m.get("ico") or "barras",
                                        descricao=m.get("desc") or "", tags=json.dumps(m.get("tags") or [], ensure_ascii=False),
                                        ordem=meta["ordem"].get(k, 99), mantido_ti=False, oculto=False))
            _gravar_versao(c, k, arq.read_text(encoding="utf-8"), f"no ar antes da separação por área (versão geral #{ant['id']})",
                           ant["publicado_por"] or "migração", {"migrado_da_versao": ant["id"]},
                           quando=ant["publicado_em"], origem="migracao")
            feitos.append(k)
    if (origem / "logo.png").exists() and not (config.DATA_DIR / "logo.png").exists():
        shutil.copy(origem / "logo.png", config.DATA_DIR / "logo.png")
    return feitos
