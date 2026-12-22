"""Acessos sem AD: senha criada no primeiro acesso, nível por módulo (planilha), Master no Admin.
python -m tests.test_acessos      (usa um SQLite temporário; não mexe no banco do servidor)"""
import os
import tempfile
from pathlib import Path

TMP = Path(tempfile.mkdtemp())
os.environ.update(DATABASE_URL=f"sqlite:///{TMP / 'pe.db'}", DATA_DIR=str(TMP / "data"), SECRET_KEY="teste", COOKIE_SEGURO="0")

from sqlalchemy import select  # noqa: E402

from app import acessos, auth, bundle  # noqa: E402
from app.db import engine, init, usuarios  # noqa: E402

CSV = str(Path(__file__).resolve().parent.parent / "deploy" / "acessos_planilha.csv")
init()
with engine.begin() as c:   # alguém que entrava pelo AD e não está na planilha
    c.execute(usuarios.insert().values(username="fulano.antigo", nome="Fulano", perfil="editor", ativo=True))

# ---------- carga da planilha
r = acessos.carregar(CSV, simular=True)
with engine.connect() as c:
    assert c.execute(select(usuarios.c.username)).all() == [("fulano.antigo",)], "simulação não grava"
r = acessos.carregar(CSV)
assert len(r["novos"]) == 62 and r["bloqueados"] == ["fulano.antigo"], r
assert sorted(r["masters"]) == ["felipe.santos", "giander.mega", "helio.pereira", "jaqueline.alvarenga", "vinicius.honorio"]
U = lambda un: dict(engine.connect().execute(select(usuarios).where(usuarios.c.username == un)).mappings().first())  # noqa: E731

amanda, helio, felipe = U("amanda.cicaglioni"), U("helio.pereira"), U("felipe.santos")
assert acessos.nivel_painel(amanda, "suprimentos") == "editor" and acessos.nivel_painel(amanda, "controle") == "editor"
assert acessos.nivel_painel(amanda, "gestaoitens") == "editor" and acessos.nivel_painel(amanda, "pps") == "leitor"
assert acessos.nivel_banco(amanda, "faoliva_controle_suprimentos") == "editor" and acessos.nivel_banco(amanda, "faoliva-ti") == "leitor"
assert acessos.nivel_painel(helio, "custo") == "admin" and acessos.nivel_painel(helio, "ti_indicadores") == "leitor"   # planilha: TI só leitura
assert acessos.nivel_painel(felipe, "pps") == "admin" and acessos.nivel_painel(felipe, "ti") == "admin"
assert acessos.nivel_banco(U("ludmila.oliveira"), "faoliva_controle_suprimentos") == "admin"
assert acessos.nivel_banco(amanda, "banco-que-nao-existe") == "leitor" and acessos.nivel_banco(felipe, "banco-que-nao-existe") == "admin"
assert U("lorena.jesus")["perfil"] == "leitor" and not U("fulano.antigo")["ativo"]

# ---------- login
def erro(f, tipo=auth.ErroLogin):
    try:
        f()
    except tipo as e:
        return str(e)
    raise AssertionError("devia recusar")


assert "Primeiro acesso" in erro(lambda: auth.autenticar("amanda.cicaglioni", "qualquer"), auth.PrimeiroAcesso)
assert "iguais" in erro(lambda: auth.autenticar("amanda.cicaglioni", "senha-boa-1", "senha-boa-2"))
assert "8 caracteres" in erro(lambda: auth.autenticar("amanda.cicaglioni", "curta", "curta"))
assert auth.autenticar("Amanda.Cicaglioni@faoliva.com.br", "senha-boa-1", "senha-boa-1")["username"] == "amanda.cicaglioni"
assert U("amanda.cicaglioni")["senha_hash"].startswith("scrypt$") and "senha-boa-1" not in U("amanda.cicaglioni")["senha_hash"]
assert auth.autenticar("amanda.cicaglioni", "senha-boa-1")["perfil"] == "leitor"
assert "inválidos" in erro(lambda: auth.autenticar("amanda.cicaglioni", "outra-senha", "outra-senha"), auth.SenhaErrada)  # já tem senha
assert "não tem acesso" in erro(lambda: auth.autenticar("ninguem.aqui", "x"))
assert "não tem acesso" in erro(lambda: auth.autenticar("fulano.antigo", "x"))
for _ in range(4):
    erro(lambda: auth.autenticar("amanda.cicaglioni", "errada!!"), auth.SenhaErrada)
assert "Muitas tentativas" in erro(lambda: auth.autenticar("amanda.cicaglioni", "senha-boa-1"))
auth._falhas.clear()

# ---------- página Acessos
L = acessos.listar()
assert [m["id"] for m in L["modulos"]] == ["orcamento", "plan", "pps", "suprimentos", "gestaoitens", "maoobra", "diario", "ti"]
assert next(u for u in L["usuarios"] if u["username"] == "amanda.cicaglioni")["tem_senha"]
assert "Nível inválido" in erro(lambda: acessos.salvar("amanda.cicaglioni", {"niveis": {"ti": "editor"}}, "felipe.santos"), acessos.ErroAcesso)
assert "próprio" in erro(lambda: acessos.salvar("felipe.santos", {"master": False}, "felipe.santos"), acessos.ErroAcesso)
assert "inválido" in erro(lambda: acessos.salvar("a b", {}, "felipe.santos"), acessos.ErroAcesso)
acessos.salvar("novo.usuario", {"nome": "Novo Usuário", "ativo": True}, "felipe.santos")
acessos.salvar("novo.usuario", {"niveis": {"pps": "editor"}}, "felipe.santos")
assert acessos.nivel_painel(U("novo.usuario"), "pps") == "editor" and acessos.nivel_painel(U("novo.usuario"), "plan") == "leitor"
acessos.apagar_senha("amanda.cicaglioni")
assert U("amanda.cicaglioni")["senha_hash"] is None

# ---------- painéis de Suprimentos: Preenchimento entra como quem preenche; modo de teste desligado
trecho = ("const MODO_TESTE = true;\nfunction restaurarSessao(){\n  let u = null; try { u = JSON.parse(sessionStorage.getItem('%s') || 'null'); } catch(e){}\n}"
          "<script>indexedDB.open('x')</script>")
gi, info = bundle.preparar_painel("<html><head></head><body>" + trecho % "faoliva_gi_user" + "</body></html>")
assert info["preenchimento"] == 1 and info["modo_teste_desligado"] == 1 and "perfil:'comp'" in gi and "MODO_TESTE = false" in gi
sup, info = bundle.preparar_painel("<html><head></head><body>" + trecho % "faoliva_sup_user" + "</body></html>")
assert "perfil:'sup'" in sup and bundle.preparar_painel(sup)[0].count("__PE.nivel === 'editor'") == 1   # não injeta duas vezes

# ---------- rotas (precisa do httpx, que só existe no ambiente de teste local)
try:
    from fastapi.testclient import TestClient
except Exception:  # noqa: BLE001
    TestClient = None
if TestClient:
    from app import kv, modulos
    from app.main import app
    modulos.publicar("suprimentos", ("<html><head></head><body>" + trecho % "faoliva_sup_user" + "</body></html>").encode(),
                     "teste.html", "teste", painel="suprimentos")
    kv.gravar("faoliva_controle_suprimentos", "kv", "base", [{"o": "s", "p": [], "v": {"itens": []}}], "teste", None)

    def entrar(un, senha):
        cl = TestClient(app)
        r = cl.post("/api/login", json={"username": un, "senha": senha})
        if r.status_code == 409:
            r = cl.post("/api/login", json={"username": un, "senha": senha, "confirmar": senha})
        assert r.status_code == 200, r.text
        return cl

    with TestClient(app) as cl0:
        assert cl0.post("/api/login", json={"username": "sara.silva", "senha": "abcdefgh1"}).status_code == 409
    a = entrar("amanda.cicaglioni", "senha-nova-9")
    assert "/api/boot.js?p=suprimentos" in a.get("/p/suprimentos").text
    b = a.get("/api/boot.js?p=suprimentos").text
    assert '"nivel": "editor"' in b and '"master": false' in b
    assert '"nivel": "leitor"' in a.get("/api/boot.js?p=pps").text and '"nivel": "leitor"' in a.get("/api/boot.js").text
    put = lambda cl, banco, ops: cl.put("/api/kv", json={"banco": banco, "store": "kv", "chave": "base", "ops": ops})  # noqa: E731
    assert put(a, "faoliva_controle_suprimentos", [{"o": "s", "p": ["itens", 0], "v": {"x": 1}}]).status_code == 200
    assert put(a, "faoliva_controle_suprimentos", [{"o": "s", "p": [], "v": {}}]).status_code == 403   # base inteira: só admin
    assert put(a, "faoliva-pps", [{"o": "s", "p": ["x"], "v": 1}]).status_code == 403
    assert a.delete("/api/kv", params={"banco": "faoliva_controle_suprimentos", "store": "kv", "chave": "base"}).status_code == 403
    assert a.get("/api/admin/acessos").status_code == 403 and a.get("/admin", follow_redirects=False).status_code in (302, 307)
    assert a.post("/api/pps/congelados/1/restaurar").status_code == 403

    m = entrar("helio.pereira", "senha-do-helio")
    assert m.get("/api/admin/acessos").status_code == 200 and '"master": true' in m.get("/api/boot.js").text
    assert '"nivel": "leitor"' in m.get("/api/boot.js?p=ti").text   # Master, mas TI só leitura (planilha)
    assert m.put("/api/admin/acessos/sara.silva", json={"niveis": {"pps": "editor"}}).status_code == 200
    assert m.delete("/api/admin/acessos/amanda.cicaglioni/senha").status_code == 200
    assert put(m, "faoliva_controle_suprimentos", [{"o": "s", "p": [], "v": {"itens": []}}]).status_code == 200
    print("rotas: ok")
else:
    print("rotas: puladas (sem httpx)")
print("ok")
