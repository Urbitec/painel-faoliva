"""Gera o arquivo de UMA área para mandar à Engenharia (ex.: o Vinicius editar).

    venv/bin/python -m app.exportar planejamento "$(xdg-user-dir DESKTOP)"

Sai no mesmo formato de portal que a Engenharia usa, só com os painéis da área, na versão que
está no ar. Os ajustes do servidor (login pelo portal, dados no servidor, bibliotecas locais) são
tirados, para o arquivo funcionar no computador deles como antes. Quando voltar editado:

    venv/bin/python -m app.publicar planejamento "arquivo_editado.html"

Também dá para baixar em Admin → Versões → "Baixar arquivo da área".
"""
import base64
import gzip
import json
import re
import sys
import unicodedata
from datetime import date
from pathlib import Path

from sqlalchemy import select

from . import areas as AREAS_CFG
from . import bundle, config, modulos
from .db import engine, init, paineis as P, painel_versoes as PV

RX_VENDOR = re.compile(r"/static/vendor/([\w.\-]+)/([\w.\-]+)/([\w.\-]+\.js)")
ADMIN_SERVIDOR = "(window.__PE&&window.__PE.admin())"
# no servidor usa o nível da pessoa no painel; aberto direto no computador (sem servidor) libera o administrador
ADMIN_LIVRE = "(window.__PE!==undefined?!!(window.__PE&&window.__PE.admin()):true)"


class ErroExportar(ValueError):
    pass


def limpar_painel(html: str) -> str:
    """Desfaz os ajustes do servidor (bundle.preparar_painel) para o painel funcionar sozinho."""
    html = html.replace('<script src="/api/boot.js"></script><script src="/static/pe-shim.js?v=__V__"></script>', "")
    html = html.replace('<script src="/static/pe-pos.js?v=__V__"></script>', "")
    html = RX_VENDOR.sub(lambda m: f"https://cdnjs.cloudflare.com/ajax/libs/{m.group(1)}/{m.group(2)}/{m.group(3)}", html)
    html = html.replace(ADMIN_SERVIDOR, ADMIN_LIVRE)
    for antes, depois in bundle.TEXTOS:
        html = html.replace(depois, antes)
    return html


def _modelo_portal() -> str:
    """Portal da Engenharia sem os painéis (guardado na publicação ou da versão geral antiga)."""
    cand = [config.DATA_DIR / "portal_engenharia.html"]
    pasta = config.DATA_DIR / "versoes"
    if pasta.exists():
        cand += sorted(pasta.glob("*/shell.html"), key=lambda p: int(p.parent.name) if p.parent.name.isdigit() else 0, reverse=True)
    for c in cand:
        if c.exists():
            t = c.read_text(encoding="utf-8")
            t = t.replace('<script src="/api/boot.js"></script>', "")
            t = re.sub(r'<script src="/static/pe-shell\.js[^"]*"></script>', "", t)
            t = re.sub(r"\s*if\(window\.__peUnpack\) return window\.__peUnpack\(\w+\);", "", t)
            return t
    raise ErroExportar("Não achei o modelo do portal da Engenharia no servidor. Publique um arquivo de área primeiro.")


def _js(v) -> str:
    return json.dumps(v, ensure_ascii=False)


def exportar(area: str) -> tuple[str, bytes]:
    if area not in AREAS_CFG.IDS:
        raise ErroExportar(f"Área '{area}' não existe. Áreas: {', '.join(AREAS_CFG.IDS)}.")
    with engine.connect() as c:
        rows = c.execute(select(P, PV.c.numero).join(PV, PV.c.id == P.c.versao_id)
                         .where(P.c.area == area).order_by(P.c.ordem, P.c.key)).mappings().all()
    if not rows:
        raise ErroExportar(f"A área {AREAS_CFG.nome(area)} ainda não tem painéis publicados.")
    pans = {}
    for r in rows:
        arq = modulos.pasta(r["key"]) / f"{r['numero']}.html"
        html = limpar_painel(arq.read_text(encoding="utf-8"))
        pans[r["key"]] = {"r": r, "b64": base64.b64encode(gzip.compress(html.encode("utf-8"), 9)).decode("ascii")}

    t = _modelo_portal()
    # 1) painéis: tira os de outras áreas, põe o conteúdo dos desta área
    spans = []
    for m in modulos.RX_INICIO_PAINEL.finditer(t):
        ini = t.index("{", m.start())
        fim = modulos._fim_objeto(t, ini)
        if fim > 0:
            spans.append((m.group(1), m.start(), ini, fim))
    vistos = set()
    for key, ini_key, ini, fim in reversed(spans):
        if key in pans:
            obj = t[ini:fim + 1]
            novo, n = re.subn(r"""data\s*:\s*(["'])[^"']*\1""", "data:" + _js(pans[key]["b64"]), obj, count=1)
            if not n:
                novo = obj[:1] + " data:" + _js(pans[key]["b64"]) + "," + obj[1:]
            t = t[:ini] + novo + t[fim + 1:]
            vistos.add(key)
        else:
            depois = re.match(r"\s*,", t[fim + 1:])
            t = t[:ini_key] + t[fim + 1 + (depois.end() if depois else 0):]
    # painéis desta área que o modelo não conhece (painel novo)
    novos = ""
    for key, p in pans.items():
        if key in vistos:
            continue
        r = p["r"]
        novos += (f"\n  {key}:{{ nome:{_js(r['nome'] or key)}, ico:{_js(r['ico'] or 'barras')}, data:{_js(p['b64'])},"
                  f"\n    desc:{_js(r['descricao'] or '')},\n    tags:{_js(json.loads(r['tags'] or '[]'))} }},")
    if novos:
        t, n = re.subn(r"(const\s+PANELS\s*=\s*\{)", lambda m: m.group(1) + novos, t, count=1)
        if not n:
            raise ErroExportar("O modelo do portal não tem a lista de painéis (PANELS).")
    # 2) áreas: só esta área tem painéis
    ordem = [r["key"] for r in rows]

    def area_sub(m):
        lista = ordem if m.group(1) == area else []
        txt = ",".join(_js(k).replace('"', "'") for k in lista)
        ini, fim = m.start(2) - m.start(0), m.end(2) - m.start(0)
        return m.group(0)[:ini] + txt + m.group(0)[fim:]
    t = modulos.RX_AREA.sub(area_sub, t)
    # 3) logo atual
    logo = config.DATA_DIR / "logo.png"
    if logo.exists():
        b = base64.b64encode(logo.read_bytes()).decode("ascii")
        t = re.sub(r'(class="logo-box"><img src=")[^"]*(")', lambda m: m.group(1) + "data:image/png;base64," + b + m.group(2), t, count=1)

    nome = unicodedata.normalize("NFKD", AREAS_CFG.nome(area)).encode("ascii", "ignore").decode()
    nome = re.sub(r"[^A-Za-z0-9]+", "_", nome).strip("_")
    return f"Painel_FA_Oliva_{nome}_{date.today().isoformat()}.html", t.encode("utf-8")


def main():
    if len(sys.argv) < 2:
        print(__doc__); sys.exit(1)
    area = sys.argv[1].strip().lower()
    destino = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(".")
    init()
    modulos.migrar()
    try:
        nome, dados = exportar(area)
    except ErroExportar as e:
        print(f"ERRO: {e}"); sys.exit(1)
    destino.mkdir(parents=True, exist_ok=True)
    arq = destino / nome
    arq.write_bytes(dados)
    print(f"Arquivo gerado: {arq}  ({len(dados) // 1024} KB)")


if __name__ == "__main__":
    main()
