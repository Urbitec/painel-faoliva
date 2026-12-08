"""Publicação do pacote HTML ("Painel_Engenharia_FA_Oliva_XX.html").

O pacote vem com o portal (tela de áreas) e cada painel compactado dentro dele.
Aqui separamos os painéis em arquivos, ligamos o armazenamento ao servidor,
trocamos o login fixo "Admin" pelo perfil do AD e guardamos tudo como uma versão.
Quem monta os painéis não precisa mudar nada no jeito de trabalhar.
"""
import base64
import gzip
import json
import re
import shutil
from datetime import datetime
from pathlib import Path

from sqlalchemy import select

from . import config
from .db import engine, versoes

# --- padrões -------------------------------------------------------------

RX_PAINEL = re.compile(r"""(\w+)\s*:\s*\{([^{}]*?)data\s*:\s*(["'])([A-Za-z0-9+/=]{200,})\3""", re.S)
RX_NOME = re.compile(r"""nome\s*:\s*(["'])(.*?)\1""")
RX_UNPACK = re.compile(r"(async\s+function\s+unpack\s*\(\s*(\w+)\s*\)\s*\{)")

# login fixo de administrador dentro dos painéis:  $('x').value.trim()===ADMIN_USER && $('y').value===ADMIN_PASS
RX_ADMIN = re.compile(
    r"""\$\(\s*(["'])\w+\1\s*\)\.value\.trim\(\)\s*===\s*ADMIN_USER\s*&&\s*\$\(\s*(["'])\w+\2\s*\)\.value\s*===\s*ADMIN_PASS""")
RX_ADMIN_PASS = re.compile(r"""ADMIN_PASS\s*=\s*(["'])[^"']*\1""")
RX_CDN = re.compile(r"""https://cdnjs\.cloudflare\.com/ajax/libs/([\w.\-]+)/([\w.\-]+)/([\w.\-]+\.js)""")

# textos que falavam "neste navegador" e agora o dado fica no servidor
TEXTOS = [
    ("✓ Salvo neste navegador", "✓ Salvo no servidor"),
    ("Cada PPS é salvo separadamente neste navegador.", "Cada PPS fica salvo no servidor e é o mesmo para toda a equipe."),
    (" · editado neste navegador", " · com lançamentos no servidor"),
    ("Lançamentos anteriores deste navegador foram substituídos.", "Lançamentos anteriores do servidor foram substituídos."),
]


class ErroPacote(ValueError):
    pass


def _injetar_head(html: str, trecho: str) -> str:
    m = re.search(r"<head[^>]*>", html, re.I)
    if m:
        return html[:m.end()] + trecho + html[m.end():]
    return trecho + html


def _injetar_fim_body(html: str, trecho: str) -> str:
    i = html.lower().rfind("</body>")
    return html[:i] + trecho + html[i:] if i >= 0 else html + trecho


def _vendor_url(m: re.Match) -> str:
    nome, ver, arq = m.groups()
    local = config.STATIC_DIR / "vendor" / nome / ver / arq
    return f"/static/vendor/{nome}/{ver}/{arq}" if local.exists() else m.group(0)


def preparar_painel(html: str) -> tuple[str, dict]:
    info = {}
    html, n = RX_ADMIN.subn("(window.__PE&&window.__PE.admin())", html)
    html, n2 = RX_ADMIN_REACT.subn("(window.__PE&&window.__PE.admin())", html)
    n += n2
    # arquivo que saiu do servidor (app.exportar) e voltou: mesmo login pelo AD
    html = html.replace("(window.__PE!==undefined?!!(window.__PE&&window.__PE.admin()):true)", "(window.__PE&&window.__PE.admin())")
    info["login_admin_trocado"] = n or int("(window.__PE&&window.__PE.admin())" in html)   # arquivo que já passou pelo servidor
    html = RX_ADMIN_PASS.sub("ADMIN_PASS=''", html)
    html, n = RX_CDN.subn(_vendor_url, html)
    info["bibliotecas_locais"] = n
    for a, b in TEXTOS:
        html = html.replace(a, b)
    usa_idb = "indexedDB.open" in html
    info["salva_dados"] = usa_idb
    html = _injetar_head(html, '<script src="/api/boot.js"></script><script src="/static/pe-shim.js?v=__V__"></script>')
    html = _injetar_fim_body(html, '<script src="/static/pe-pos.js?v=__V__"></script>')
    return html, info


def processar(conteudo: str) -> dict:
    """Separa o pacote. Devolve {'shell': html, 'paineis': {key: {'nome','html','info'}}, 'logo': bytes|None}."""
    paineis = {}
    for m in RX_PAINEL.finditer(conteudo):
        key, meio, _, b64 = m.groups()
        nm = RX_NOME.search(meio)
        try:
            bruto = gzip.decompress(base64.b64decode(b64)).decode("utf-8")
        except Exception as e:  # noqa: BLE001
            raise ErroPacote(f"Não consegui abrir o painel '{key}' de dentro do pacote ({e}).") from e
        html, info = preparar_painel(bruto)
        paineis[key] = {"nome": nm.group(2) if nm else key, "html": html, "info": info}
    if not paineis:
        raise ErroPacote("Não encontrei painéis dentro do arquivo. É o HTML do Painel Engenharia?")

    # portal: tira os dados embutidos (ficam nos arquivos dos painéis) e busca cada painel no servidor
    shell = RX_PAINEL.sub(lambda m: m.group(0).replace(m.group(4), m.group(1)), conteudo)
    shell, n = RX_UNPACK.subn(lambda m: m.group(1) + f" if(window.__peUnpack) return window.__peUnpack({m.group(2)});", shell)
    if not n:
        raise ErroPacote("O formato do portal mudou (função unpack não encontrada). Chame a TI para ajustar o publicador.")
    shell = _injetar_head(shell, '<script src="/api/boot.js"></script>')
    shell = _injetar_fim_body(shell, '<script src="/static/pe-shell.js?v=__V__"></script>')

    logo = None
    lg = re.search(r'class="logo-box"><img src="data:image/png;base64,([A-Za-z0-9+/=]+)"', conteudo)
    if lg:
        logo = base64.b64decode(lg.group(1))
    return {"shell": shell, "paineis": paineis, "logo": logo}


def _dbr(s: str) -> str:
    return f"{s[8:10]}/{s[5:7]}/{s[0:4]}"


def _avisos_pps(html: str) -> list[str]:
    """O PPS usa a base embutida se ela for mais nova que a salva. Avisa antes de publicar."""
    m = re.search(r"const SEEDS_B64\s*=\s*(\{.*?\});", html, re.S)
    if not m:
        return []
    from . import kv
    nomes = {"sap": "Sapucaias", "bv": "Best View", "geral": "Geral", "ac": "Área Comum"}
    avisos = []
    try:
        seeds = json.loads(m.group(1))
    except ValueError:
        return []
    for k, b64 in seeds.items():
        try:
            seed = json.loads(gzip.decompress(base64.b64decode(b64)))
        except Exception:  # noqa: BLE001
            continue
        atual, _ = kv.ler("faoliva-pps", "base", "base:" + k)
        if not atual or atual.get("source") != "local" or not seed.get("savedAt"):
            continue
        if not atual.get("savedAt") or atual["savedAt"] > seed["savedAt"]:
            continue
        o, t = (k.split("|") + [""])[:2]
        avisos.append(f"PPS {nomes.get(o, o)} {nomes.get(t, t)}: este arquivo traz a planilha de {_dbr(seed['savedAt'])}, "
                      f"mais nova que os lançamentos do sistema ({_dbr(atual['savedAt'])}). Ao abrir, o PPS passa a usar a "
                      f"planilha e os lançamentos feitos no sistema depois dela serão substituídos. Se não for isso, "
                      f"reative a versão anterior.")
    return avisos


def pasta_versao(vid: int) -> Path:
    return config.DATA_DIR / "versoes" / str(vid)


def publicar(conteudo: bytes, arquivo: str, usuario: str, ativar: bool = True) -> dict:
    try:
        texto = conteudo.decode("utf-8")
    except UnicodeDecodeError as e:
        raise ErroPacote("O arquivo não é um HTML em UTF-8.") from e
    r = processar(texto)
    resumo = {
        "paineis": [{"key": k, "nome": p["nome"], "kb": round(len(p["html"]) / 1024), **p["info"]}
                    for k, p in r["paineis"].items()],
        "avisos": [],
    }
    for p in resumo["paineis"]:
        if p["salva_dados"] and not p["login_admin_trocado"] and "ADMIN_USER" in r["paineis"][p["key"]]["html"]:
            resumo["avisos"].append(f"{p['nome']}: login de administrador fora do padrão — conferir.")
    for k, p in r["paineis"].items():
        resumo["avisos"].extend(_avisos_pps(p["html"]))

    with engine.begin() as c:
        vid = c.execute(versoes.insert().values(arquivo=arquivo, publicado_por=usuario, publicado_em=datetime.now(),
                                                ativa=False, resumo=json.dumps(resumo, ensure_ascii=False))
                        ).inserted_primary_key[0]
    pasta = pasta_versao(vid)
    if pasta.exists():
        shutil.rmtree(pasta)
    (pasta / "p").mkdir(parents=True)
    (pasta / "shell.html").write_text(r["shell"], encoding="utf-8")
    for k, p in r["paineis"].items():
        (pasta / "p" / f"{k}.html").write_text(p["html"], encoding="utf-8")
    if r["logo"]:
        (pasta / "logo.png").write_bytes(r["logo"])
    (pasta / "original.html.gz").write_bytes(gzip.compress(conteudo))
    if ativar:
        ativar_versao(vid)
    return {"id": vid, **resumo}


def publicar_painel(chave: str, conteudo: bytes, arquivo: str, usuario: str, ativar: bool = True) -> dict:
    """Publica só um painel (ex.: 'pps'): versão nova = cópia da versão ativa com esse painel trocado.

    Aceita o HTML do painel "cru" (como a Engenharia manda) ou um já preparado para o servidor
    (por exemplo, o PPS ajustado pela TI)."""
    try:
        texto = conteudo.decode("utf-8")
    except UnicodeDecodeError as e:
        raise ErroPacote("O arquivo não é um HTML em UTF-8.") from e
    base = versao_ativa()
    if not base:
        raise ErroPacote("Não há versão ativa. Publique o pacote completo primeiro.")
    origem = pasta_versao(base)
    existentes = sorted(x.stem for x in (origem / "p").glob("*.html"))
    if chave not in existentes:
        raise ErroPacote(f"O painel '{chave}' não existe na versão ativa. Painéis: {', '.join(existentes)}.")
    if "<html" not in texto.lower():
        raise ErroPacote("O arquivo não parece um HTML.")
    if "/static/pe-shim.js" in texto:
        html, info = texto, {"ja_preparado": True}
    else:
        html, info = preparar_painel(texto)

    with engine.connect() as c:
        r = c.execute(select(versoes.c.resumo).where(versoes.c.id == base)).first()
    ant = json.loads((r.resumo if r else None) or "{}")
    paineis = []
    for p in ant.get("paineis") or [{"key": k, "nome": k} for k in existentes]:
        if p.get("key") == chave:
            p = {**p, "kb": round(len(html) / 1024), **{k: v for k, v in info.items()}}
        paineis.append(p)
    resumo = {"paineis": paineis, "avisos": _avisos_pps(html), "painel_avulso": chave, "base": base}

    with engine.begin() as c:
        vid = c.execute(versoes.insert().values(arquivo=f"{chave}: {arquivo}", publicado_por=usuario,
                                                publicado_em=datetime.now(), ativa=False,
                                                resumo=json.dumps(resumo, ensure_ascii=False))).inserted_primary_key[0]
    pasta = pasta_versao(vid)
    if pasta.exists():
        shutil.rmtree(pasta)
    shutil.copytree(origem, pasta)
    (pasta / "p" / f"{chave}.html").write_text(html, encoding="utf-8")
    if ativar:
        ativar_versao(vid)
    return {"id": vid, **resumo}


def ativar_versao(vid: int):
    if not (pasta_versao(vid) / "shell.html").exists():
        raise ErroPacote("Arquivos desta versão não existem mais no servidor.")
    with engine.begin() as c:
        c.execute(versoes.update().values(ativa=False))
        c.execute(versoes.update().where(versoes.c.id == vid).values(ativa=True))
    _cache.clear()


def versao_ativa() -> int | None:
    with engine.connect() as c:
        r = c.execute(select(versoes.c.id).where(versoes.c.ativa.is_(True))).first()
    return r.id if r else None


_cache: dict = {}


def ler_arquivo(vid: int, nome: str) -> bytes | None:
    """Conteúdo do portal/painel da versão, com o número da versão nos links de script."""
    ch = (vid, nome)
    if ch not in _cache:
        caminho = pasta_versao(vid) / nome
        if not caminho.exists():
            return None
        _cache[ch] = caminho.read_text(encoding="utf-8").replace("__V__", str(vid)).encode("utf-8")
    return _cache[ch]


# Paineis em React (ex.: Fluxo): if (loginUser === 'Admin' && loginPass === 'orçamento')
RX_ADMIN_REACT = re.compile(
    r"""[\w$.]+\s*===?\s*(['"])Admin\1\s*&&\s*[\w$.]+\s*===?\s*(['"])or(?:ç|c)amento\2"""
)
