"""Publica um pacote HTML pela linha de comando (útil na primeira instalação).

    python -m app.publicar /caminho/Painel_Engenharia_FA_Oliva_20.html
"""
import sys
from pathlib import Path

from . import bundle
from .db import init


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    init()
    arq = Path(sys.argv[1])
    r = bundle.publicar(arq.read_bytes(), arq.name, "cli")
    print(f"Versão {r['id']} publicada e no ar.")
    for p in r["paineis"]:
        print(f"  - {p['nome']} ({p['key']}, {p['kb']} KB) login admin trocado: {p['login_admin_trocado']}, "
              f"bibliotecas locais: {p['bibliotecas_locais']}, salva dados: {p['salva_dados']}")
    for a in r["avisos"]:
        print("  ATENÇÃO:", a)


if __name__ == "__main__":
    main()
