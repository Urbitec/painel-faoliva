"""Publica o arquivo de UMA área. Só os painéis dessa área mudam.

    venv/bin/python -m app.publicar <area> "<arquivo.html>" [opções]

Áreas: orcamento, planejamento, suprimentos, maoobra, desenvolvimento, comercial, financeiro, seguranca, ti

O arquivo pode ser:
  - o portal da Engenharia (completo ou só com a área): pega só os painéis da área;
  - um painel avulso: informe qual com --painel (ex.: --painel pps).

Opções:
  --painel KEY    painel avulso, ou só este painel de dentro do portal
  --simular       só mostra o que vai mudar, sem publicar

Painel que veio igual ao que está no ar não ganha versão nova.
Para voltar a versão de um painel: Admin → Versões.
"""
import sys
from pathlib import Path

from . import areas, modulos
from .db import init


def main(args=None):
    args = list(sys.argv[1:] if args is None else args)
    flags = {a for a in args if a == "--simular"}
    painel = None
    if "--painel" in args:
        i = args.index("--painel")
        if i + 1 >= len(args):
            print("Informe o painel depois de --painel."); sys.exit(1)
        painel = args[i + 1].strip().lower()
        del args[i:i + 2]
    pos = [a for a in args if not a.startswith("--")]
    if len(pos) != 2:
        print(__doc__); sys.exit(1)
    area, caminho = pos[0].strip().lower(), Path(pos[1])
    if area not in areas.IDS:
        print(f"Área '{area}' não existe. Use uma destas: {', '.join(areas.IDS)}"); sys.exit(1)
    if not caminho.exists():
        print(f"Arquivo não encontrado: {caminho}"); sys.exit(1)
    init()
    modulos.migrar()
    try:
        r = modulos.publicar(area, caminho.read_bytes(), caminho.name, "cli", painel=painel,
                             simular="--simular" in flags)
    except modulos.ErroPublicar as e:
        print(f"ERRO: {e}"); sys.exit(1)

    sim = "--simular" in flags
    print(f"{'SIMULAÇÃO — nada foi publicado. ' if sim else ''}Área: {areas.nome(area)}")
    for p in r["publicados"]:
        extra = " (painel novo)" if p.get("novo") else ""
        print(f"  {'vai publicar' if sim else 'publicado'}: {p['nome']} [{p['key']}]"
              + (f" → versão {p['numero']}" if p.get("numero") else "") + extra)
    for k in r["sem_mudanca"]:
        print(f"  sem mudança: {k} (igual ao que está no ar)")
    for k, motivo in r["ignorados"]:
        print(f"  ignorado: {k} — {motivo}")
    for a in r["avisos"]:
        print(f"  AVISO: {a}")
    if not r["publicados"]:
        print("Nada novo para publicar.")


if __name__ == "__main__":
    main()
