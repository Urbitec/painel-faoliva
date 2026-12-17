"""Carga única da receita bruta (IGP) da planilha antiga de TI × Receita no painel Indicadores de TI.

    venv/bin/python deploy/receita_ti_2025_2026.py

Grava só estes meses (sobrescreve o que estiver digitado neles); os outros meses ficam como estão.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import kv  # noqa: E402
from app.db import init  # noqa: E402

RECEITA = {
    "2025": [35879, 48578, 52206, 60122, 35301, 32121, 38254, 31705, 51248, 90024, 33997, 43937],   # total 553.372
    "2026": [13479, 4600, 65226, 30899, 7341, 31737, 77619, 56491, 17310, 25848],                  # total 330.550 (nov/dez em aberto)
}
assert sum(RECEITA["2025"]) == 553372 and sum(RECEITA["2026"]) == 330550   # confere com o TOTAL da planilha

init()
ops = [{"o": "s", "p": [ano, f"{m:02d}"], "v": v} for ano, vs in RECEITA.items() for m, v in enumerate(vs, start=1)]
kv.gravar("faoliva-ti", "base", "receita", ops, "carga-planilha-receita", None)
print(f"Receita gravada: {len(ops)} meses.")
