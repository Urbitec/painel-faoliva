"""Importação da base de TI:  python -m tests.test_ti"""
import csv
import io

from app import kv, ti


def planilha(*linhas):
    base = {c: "x" for c in ti.COLUNAS} | {
        "ID": "24-1-9", "Data Emissao": "2026-12-01T03:00:00.000Z", "Data Lancamento": "2026-12-02T01:30:00.000Z",
        "Data Vencimento": "2019-01-05T02:00:00.000Z", "Usuario": "GIANDER.MEGA", "Quantidade": "1",
        "Valor Produto": "32077,8", "Valor IGP": "155,4156977", "IGP Hoje": "206,94"}
    s = io.StringIO()
    w = csv.DictWriter(s, ti.COLUNAS); w.writeheader(); w.writerows(base | x for x in linhas)
    return s.getvalue()


assert [ti.numero(x) for x in ("32077,8", "1.234,5", "12.5", "7", "")] == [32077.8, 1234.5, 12.5, 7, 0]

a = ti.montar(planilha({}, {"Valor Produto": "10"}))
assert list(a["linhas"]) == ["24-1-9#1", "24-1-9#2"]                  # itens da mesma nota não se apagam
v = dict(zip(a["campos"], a["linhas"]["24-1-9#1"]))
assert (v["emissao"], v["lancamento"], v["vencimento"]) == ("2026-12-01", "2026-12-01", "2019-01-05")
assert (v["usuario"], v["valor"]) == ("giander.mega", 32077.8)

b = ti.montar(planilha({"Valor Produto": "11"}, {"ID": "novo"}))
assert ti.mudancas(a, a) == []
assert ti.mudancas(None, a)[0]["p"] == []
assert kv.aplicar(a, ti.mudancas(a, b)) == b                          # muda, inclui e apaga

r = ti.montar_receita("Ano,Jan,Fev,Mar,Abr,Mai,Jun,Jul,Ago,Set,Out,Nov,Dez\n"
                      '2.025,"35.879",48578,"R$ 52.206,50",,,,,,,,,\n,,,,,,,,,,,,\n2026,13.479,,,,,,,,,,,\n')
assert r == {"2025": {"01": 35879, "02": 48578, "03": 52206.5}, "2026": {"01": 13479}}, r

for ruim in ("<html>login</html>", "Ano,Jan\n2025,1\n", "Ano,Jan,Fev,Mar,Abr,Mai,Jun,Jul,Ago,Set,Out,Nov,Dez\n2025,abc,,,,,,,,,,,\n"):
    try:
        ti.montar_receita(ruim)
        raise SystemExit(f"aceitou aba de receita inválida: {ruim!r}")
    except ti.ErroTI:
        pass

try:
    ti.montar("<html>login</html>")
    raise SystemExit("aceitou uma página que não é a planilha")
except ti.ErroTI:
    pass
print("ok")
