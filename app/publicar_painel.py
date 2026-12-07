"""Atalho: publica um painel avulso descobrindo a área sozinho.

    venv/bin/python -m app.publicar_painel pps paineis/pps.html

É o mesmo que:  venv/bin/python -m app.publicar planejamento paineis/pps.html --painel pps
"""
import sys

from sqlalchemy import select

from . import publicar
from .db import engine, init, paineis


def main():
    if len(sys.argv) < 3:
        print(__doc__); sys.exit(1)
    key = sys.argv[1].strip().lower()
    init()
    from . import modulos
    modulos.migrar()
    with engine.connect() as c:
        r = c.execute(select(paineis.c.area).where(paineis.c.key == key)).first()
    if not r:
        print(f"Painel '{key}' não existe ainda. Para painel novo use: python -m app.publicar <area> arquivo --painel {key}")
        sys.exit(1)
    publicar.main([r.area, sys.argv[2], "--painel", key] + sys.argv[3:])


if __name__ == "__main__":
    main()
