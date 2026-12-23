"""Sub-responsáveis recebem os alertas:  python -m tests.test_alertas_pessoas"""
from datetime import date

from app import alertas


def test_sub_responsaveis_recebem_alerta():
    it = {"id": "1", "nome": "Teste", "obra": "o1", "necObra": "2027-01-31", "lead": 0, "solic": 0,
          "pessoas": "Ana Silva, Bia Souza", "subResp": ["Carla Lima", "Ana Silva", ""]}
    assert alertas.pessoas(it) == ["Ana Silva", "Bia Souza", "Carla Lima"]
    base = {"itens": {"1": it}, "obras": {"o1": {"nome": "Obra"}},
            "emails": {alertas.chave_nome("Ana Silva"): "ana@x", alertas.chave_nome("Carla Lima"): "carla@x"}}
    r = alertas.alertas_do_dia(base, date(2027, 1, 21))          # obra10
    assert sorted(a["email"] for a in r) == ["", "ana@x", "carla@x"]   # Bia sem e-mail


if __name__ == "__main__":
    test_sub_responsaveis_recebem_alerta()
    print("ok")
