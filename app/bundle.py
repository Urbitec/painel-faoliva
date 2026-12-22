"""Ajustes que o servidor aplica no HTML de cada painel antes de publicar.

Liga o armazenamento ao servidor, troca o login fixo "Admin" pelo nível da pessoa no painel
(Admin > Acessos) e usa as bibliotecas locais. Quem monta os painéis não precisa mudar nada no jeito de trabalhar.
(A publicação em si fica em modulos.py; a tabela "versoes" só é lida na migração.)
"""
import base64
import gzip
import json
import re
from pathlib import Path

from sqlalchemy import select

from . import config
from .db import engine, versoes

# --- padrões -------------------------------------------------------------

# login fixo de administrador dentro dos painéis:  $('x').value.trim()===ADMIN_USER && $('y').value===ADMIN_PASS
RX_ADMIN = re.compile(
    r"""\$\(\s*(["'])\w+\1\s*\)\.value\.trim\(\)\s*===\s*ADMIN_USER\s*&&\s*\$\(\s*(["'])\w+\2\s*\)\.value\s*===\s*ADMIN_PASS""")
# painéis em React (ex.: Fluxo): if (loginUser === 'Admin' && loginPass === 'orçamento')
RX_ADMIN_REACT = re.compile(
    r"""[\w$.]+\s*===?\s*(['"])Admin\1\s*&&\s*[\w$.]+\s*===?\s*(['"])or(?:ç|c)amento\2"""
)
RX_ADMIN_PASS = re.compile(r"""ADMIN_PASS\s*=\s*(["'])[^"']*\1""")
# Plano de Suprimentos / Gestão de Itens: quem tem "Preenchimento" no portal entra no painel como o perfil
# que preenche (sup / comp), sem a senha interna do painel. Vai no começo de restaurarSessao().
RX_RESTAURAR = re.compile(r"""function restaurarSessao\(\)\s*\{(?=\s*let u = null; try \{ u = JSON\.parse\(sessionStorage\.getItem\('(faoliva_\w+_user)'\))""")
PERFIL_PREENCHE = {"faoliva_sup_user": "sup", "faoliva_gi_user": "comp"}
RX_MODO_TESTE = re.compile(r"\bconst MODO_TESTE\s*=\s*true\b")   # Gestão de Itens: "todo mundo é admin" (fase de testes)
RX_CDN = re.compile(r"""https://cdnjs\.cloudflare\.com/ajax/libs/([\w.\-]+)/([\w.\-]+)/([\w.\-]+\.js)""")

# textos que falavam "neste navegador" e agora o dado fica no servidor
TEXTOS = [
    ("✓ Salvo neste navegador", "✓ Salvo no servidor"),
    ("Cada PPS é salvo separadamente neste navegador.", "Cada PPS fica salvo no servidor e é o mesmo para toda a equipe."),
    (" · editado neste navegador", " · com lançamentos no servidor"),
    ("Lançamentos anteriores deste navegador foram substituídos.", "Lançamentos anteriores do servidor foram substituídos."),
]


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


def _restaurar_preenche(m: re.Match) -> str:
    perfil = PERFIL_PREENCHE.get(m.group(1))
    if not perfil:
        return m.group(0)
    return (m.group(0) + " if (window.__PE && window.__PE.nivel === 'editor'){ entrar({ id:window.__PE.usuario, "
            f"nome:window.__PE.nome, perfil:'{perfil}', obras:null }}); return; }}")


def preparar_painel(html: str) -> tuple[str, dict]:
    info = {}
    html, n = RX_ADMIN.subn("(window.__PE&&window.__PE.admin())", html)
    html, n2 = RX_ADMIN_REACT.subn("(window.__PE&&window.__PE.admin())", html)
    n += n2
    # arquivo que saiu do servidor (app.exportar) e voltou: mesmo login pelo portal
    html = html.replace("(window.__PE!==undefined?!!(window.__PE&&window.__PE.admin()):true)", "(window.__PE&&window.__PE.admin())")
    info["login_admin_trocado"] = n or int("(window.__PE&&window.__PE.admin())" in html   # arquivo que já passou pelo servidor
                                           or "window.__PE !== undefined" in html)        # painel que já usa o login do portal
    html = RX_ADMIN_PASS.sub("ADMIN_PASS=''", html)
    if "__PE.nivel === 'editor'" not in html:
        html, info["preenchimento"] = RX_RESTAURAR.subn(_restaurar_preenche, html)
    html, info["modo_teste_desligado"] = RX_MODO_TESTE.subn("const MODO_TESTE = false", html)
    html, n = RX_CDN.subn(_vendor_url, html)
    info["bibliotecas_locais"] = n
    for a, b in TEXTOS:
        html = html.replace(a, b)
    usa_idb = "indexedDB.open" in html
    info["salva_dados"] = usa_idb
    html = _injetar_head(html, '<script src="/api/boot.js"></script><script src="/static/pe-shim.js?v=__V__"></script>')
    html = _injetar_fim_body(html, '<script src="/static/pe-pos.js?v=__V__"></script>')
    return html, info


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


def versao_ativa() -> int | None:
    with engine.connect() as c:
        r = c.execute(select(versoes.c.id).where(versoes.c.ativa.is_(True))).first()
    return r.id if r else None


