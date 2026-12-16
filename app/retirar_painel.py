"""Tira um painel do ar (some do portal e o link direto dá 404). Os dados e o histórico de versões ficam.

    venv/bin/python -m app.retirar_painel controle

Para voltar: Admin → Versões → Histórico do painel → "Colocar no ar".
Uso típico: a Engenharia juntou dois painéis num só e o antigo não deve mais aparecer.
"""
import sys
from datetime import datetime

from sqlalchemy import select

from . import modulos
from .db import engine, init, paineis as P


def main():
    if len(sys.argv) != 2:
        print(__doc__); sys.exit(1)
    key = sys.argv[1].strip().lower()
    init()
    with engine.begin() as c:
        r = c.execute(select(P.c.key, P.c.nome, P.c.versao_id).where(P.c.key == key)).first()
        if not r:
            print(f"Painel '{key}' não existe."); sys.exit(1)
        if r.versao_id is None:
            print(f"{r.nome} [{key}] já está fora do ar."); return
        c.execute(P.update().where(P.c.key == key).values(versao_id=None, atualizado_em=datetime.now()))
    modulos._cache.clear()
    print(f"{r.nome} [{key}] saiu do ar. Para voltar: Admin → Versões → Histórico → Colocar no ar.")


if __name__ == "__main__":
    main()
