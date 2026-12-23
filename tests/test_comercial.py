"""Rota que o n8n usa para mandar a base do Comercial:  python -m tests.test_comercial"""
import os
import tempfile
from pathlib import Path

TMP = Path(tempfile.mkdtemp())
os.environ.update(DATABASE_URL=f"sqlite:///{TMP / 'pe.db'}", DATA_DIR=str(TMP / "data"), SECRET_KEY="teste",
                  COOKIE_SEGURO="0", AUTH_MODE="dev", COMERCIAL_TOKEN="segredo-teste")

from fastapi.testclient import TestClient  # noqa: E402

from app import acessos, comercial, config, kv  # noqa: E402
from app.db import init  # noqa: E402
from app.main import app  # noqa: E402

init()
n8n = TestClient(app)
envia = lambda corpo, token="segredo-teste", **q: n8n.post("/api/comercial/receber", json=corpo, params=q,  # noqa: E731
                                                          headers={"X-Painel-Token": token} if token else {})
linhas = [{"Empreendimento": "Belong", "Bloco": "BLOCO ÚNICO", "Unidade": str(i), "Situação": "Vendida"} for i in range(20)]

assert envia(linhas, token=None).status_code == 401 and envia(linhas, token="errado").status_code == 401
assert envia(linhas, token="segredo-tesTE").status_code == 401
r = envia(linhas)
assert r.status_code == 200 and "20 linhas" in r.json()["mensagem"], r.text
assert kv.ler(comercial.BANCO, comercial.STORE, comercial.CHAVE)[0]["linhas"] == linhas
assert "Nada mudou" in envia({"linhas": linhas}).json()["mensagem"]
assert envia(linhas[:5]).status_code == 400                                  # encolheu muito: não troca a base
assert kv.ler(comercial.BANCO, comercial.STORE, comercial.CHAVE)[0]["linhas"] == linhas
assert envia(linhas[:5], forcar=1).status_code == 200
for ruim in ([], {"x": 1}, [1, 2], [{"a": {"b": 1}}], [{"a": [1]}]):
    assert envia(ruim).status_code in (400, 422), ruim

# a base só abre para quem tem Comercial
comum = TestClient(app); assert comum.post("/api/login", json={"username": "fulano.comum", "senha": "x"}).status_code == 200
q = {"banco": comercial.BANCO, "store": comercial.STORE, "chave": comercial.CHAVE}
assert comum.get("/api/kv", params=q).status_code == 403
acessos.salvar("fulano.comum", {"niveis": {"comercial": "leitor"}}, "teste")
assert comum.get("/api/kv", params=q).status_code == 200

config.COMERCIAL_TOKEN = ""
assert envia(linhas).status_code == 503                                       # sem token no .env: rota desligada
print("ok")
