"""Gestão de Itens: botão "Atualizar do Mega" (n8n + importação em segundo plano, um clique por vez).
python -m tests.test_gestao_itens_botao"""
import io
import time
import urllib.error
from datetime import datetime

from app import config, gestao_itens as g

D = lambda dia, h, m: datetime(2026, 12, dia, h, m, tzinfo=g.BRT)   # noqa: E731  21/12/2026 = segunda

# janela do n8n da hora cheia: dia útil, minuto 59 ao 02, das 7h às 19h
assert g.bloqueio(D(21, 9, 59)) and g.bloqueio(D(21, 10, 0)) and g.bloqueio(D(21, 10, 2))
assert "10h" in g.bloqueio(D(21, 9, 59)) and "10:03" in g.bloqueio(D(21, 10, 1))
assert g.bloqueio(D(21, 6, 59)) and g.bloqueio(D(21, 19, 2))
assert not g.bloqueio(D(21, 10, 3)) and not g.bloqueio(D(21, 9, 58)) and not g.bloqueio(D(21, 19, 59))
assert not g.bloqueio(D(21, 6, 58)) and not g.bloqueio(D(21, 20, 0)) and not g.bloqueio(D(26, 10, 0))   # 26 = sábado

# resposta do n8n: só 200 segue
config.GESTAO_ITENS_N8N_URL, config.GESTAO_ITENS_N8N_TOKEN = "http://n8n/webhook/x", "tk"
pedidos = []


class Resp(io.BytesIO):
    status = 200
    def __enter__(self): return self
    def __exit__(self, *a): pass


def responde(cod):
    def urlopen(req, timeout):
        pedidos.append((req.get_header("X-painel-token"), timeout))
        if cod != 200:
            raise urllib.error.HTTPError(req.full_url, cod, "x", {}, None)
        return Resp(b"")
    g.urllib.request.urlopen = urlopen


responde(200)
g._chamar_n8n()
assert pedidos == [("tk", 90)], pedidos
for cod, txt in ((403, "token"), (500, "falhou")):
    responde(cod)
    try:
        g._chamar_n8n()
        raise AssertionError(cod)
    except g.ErroImportacao as e:
        assert txt in str(e) and "Nada foi importado" in str(e), e

# fluxo do clique
chamadas = []
g._chamar_n8n = lambda: chamadas.append("n8n")
g._importar = lambda: chamadas.append("imp") or "3 novos"
LIVRE = D(21, 10, 30)


def esperar():
    for _ in range(100):
        if not g.situacao()["rodando"]:
            return g.situacao()
        time.sleep(0.02)
    raise AssertionError("não terminou")


s = g.disparar("helio", D(21, 10, 0))                       # hora cheia: não começa
assert not s["comecou"] and "10:03" in s["bloqueio"] and chamadas == [], s
s = g.disparar("helio", LIVRE)
assert s["comecou"] and s["quem"] == "helio"
s = esperar()
assert chamadas == ["n8n", "imp"] and s["ok"] and s["msg"] == "3 novos" and s["espera"] > 0, (chamadas, s)

s = g.disparar("outro", LIVRE)                               # dentro dos 5 min: não roda de novo
assert not s["comecou"] and not s["bloqueio"] and chamadas == ["n8n", "imp"] and s["quem"] == "helio", s

g._estado["inicio"] -= g.INTERVALO_S + 1                    # passou o intervalo; n8n falha: não importa
def falha():
    raise g.ErroImportacao("A consulta ao Mega falhou no n8n. Nada foi importado.")
g._chamar_n8n = falha
g.disparar("helio", LIVRE)
s = esperar()
assert s["ok"] is False and "n8n" in s["msg"] and chamadas == ["n8n", "imp"], s

print("ok")
