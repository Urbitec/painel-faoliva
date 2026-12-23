"""Login pelo AD (simulado) só para quem está em Acessos; nível por módulo (planilha); Master no Admin.
python -m tests.test_acessos      (usa um SQLite temporário; não mexe no banco do servidor)"""
import os
import tempfile
from pathlib import Path

TMP = Path(tempfile.mkdtemp())
os.environ.update(DATABASE_URL=f"sqlite:///{TMP / 'pe.db'}", DATA_DIR=str(TMP / "data"), SECRET_KEY="teste", COOKIE_SEGURO="0")

from sqlalchemy import select  # noqa: E402

from app import acessos, auth, bundle  # noqa: E402
from app.db import engine, init, usuarios  # noqa: E402

# AD simulado: a senha certa de todo mundo é "rede-ok"
def ad_falso(username, senha):
    if senha != "rede-ok":
        raise auth.SenhaErrada("Usuário ou senha inválidos.")
    return {"nome": username.replace(".", " ").title() + " (AD)", "email": username + "@faoliva.com.br"}


auth._ldap_autenticar = ad_falso
CSV = str(Path(__file__).resolve().parent.parent / "deploy" / "acessos_planilha.csv")
init()
with engine.begin() as c:   # alguém que entrava pelo AD e não está na planilha
    c.execute(usuarios.insert().values(username="fulano.antigo", nome="Fulano", perfil="editor", ativo=True))

# ---------- carga da planilha
r = acessos.carregar(CSV, simular=True)
with engine.connect() as c:
    assert c.execute(select(usuarios.c.username)).all() == [("fulano.antigo",)], "simulação não grava"
r = acessos.carregar(CSV)
assert len(r["novos"]) == 62 and r["fora"] == ["fulano.antigo"], r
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
assert U("lorena.jesus")["perfil"] == "leitor"
assert U("fulano.antigo")["ativo"] and U("fulano.antigo")["perfil"] == "leitor"   # fora da planilha: leitura em tudo
assert acessos.nivel_painel(U("fulano.antigo"), "pps") == "leitor"

# ---------- login
def erro(f, tipo=auth.ErroLogin):
    try:
        f()
    except tipo as e:
        return str(e)
    raise AssertionError("devia recusar")


assert auth.autenticar("Amanda.Cicaglioni@faoliva.com.br", "rede-ok")["username"] == "amanda.cicaglioni"
assert auth.autenticar("GRUPO\\amanda.cicaglioni", "rede-ok")["nome"] == "Amanda Cicaglioni (AD)"   # nome vem do AD
assert U("amanda.cicaglioni")["email"] == "amanda.cicaglioni@faoliva.com.br" and U("amanda.cicaglioni")["ultimo_login"]
assert "inválidos" in erro(lambda: auth.autenticar("amanda.cicaglioni", "errada"), auth.SenhaErrada)
novo = auth.autenticar("ninguem.aqui", "rede-ok")                                   # está no AD, não na planilha
assert novo["perfil"] == "leitor" and U("ninguem.aqui")["nome"] == "Ninguem Aqui (AD)"
assert all(acessos.nivel_painel(novo, p) == "leitor" for p in ("custo", "pps", "suprimentos", "ti"))
assert acessos.areas_sem_acesso(novo) == {"comercial", "financeiro"}   # áreas fechadas: Sem acesso por padrão
assert acessos.nivel_painel(novo, "todo") == "nenhum" and "todo" in acessos.paineis_sem_acesso(novo)   # Planning Board fechado
acessos.salvar("ninguem.aqui", {"ativo": False}, "felipe.santos")
assert "bloqueado" in erro(lambda: auth.autenticar("ninguem.aqui", "rede-ok"))
assert "inválidos" in erro(lambda: auth.autenticar("ninguem.aqui", "errada"), auth.SenhaErrada)   # AD vem antes
for _ in range(4):
    erro(lambda: auth.autenticar("amanda.cicaglioni", "errada!!"), auth.SenhaErrada)
assert "Muitas tentativas" in erro(lambda: auth.autenticar("amanda.cicaglioni", "rede-ok"))
auth._falhas.clear()

# ---------- página Acessos
L = acessos.listar()
assert [m["id"] for m in L["modulos"]] == ["orcamento", "plan", "pps", "todo", "suprimentos", "gestaoitens", "maoobra", "diario", "ti", "comercial", "financeiro"]
assert next(u for u in L["usuarios"] if u["username"] == "amanda.cicaglioni")["ultimo_login"]
assert "Nível inválido" in erro(lambda: acessos.salvar("amanda.cicaglioni", {"niveis": {"ti": "editor"}}, "felipe.santos"), acessos.ErroAcesso)
assert "próprio" in erro(lambda: acessos.salvar("felipe.santos", {"perfil": "leitor"}, "felipe.santos"), acessos.ErroAcesso)
assert "Perfil inválido" in erro(lambda: acessos.salvar("amanda.cicaglioni", {"perfil": "rei"}, "felipe.santos"), acessos.ErroAcesso)
assert "inválido" in erro(lambda: acessos.salvar("a b", {}, "felipe.santos"), acessos.ErroAcesso)
acessos.salvar("novo.usuario", {"nome": "Novo Usuário", "ativo": True}, "felipe.santos")
acessos.salvar("novo.usuario", {"niveis": {"pps": "editor"}}, "felipe.santos")
assert acessos.nivel_painel(U("novo.usuario"), "pps") == "editor" and acessos.nivel_painel(U("novo.usuario"), "plan") == "leitor"
acessos.salvar("novo.usuario", {"niveis": {"comercial": "leitor"}}, "felipe.santos")
assert acessos.areas_sem_acesso(U("novo.usuario")) == {"financeiro"}

# ---------- Diretoria: abre tudo, só leitura, mesmo com nível Sem acesso ou editor na linha
acessos.salvar("dir.teste", {"nome": "Diretor", "perfil": "diretoria", "niveis": {"pps": "nenhum", "suprimentos": "editor"}}, "felipe.santos")
d = U("dir.teste")
assert all(acessos.nivel_painel(d, p) == "leitor" for p in ("pps", "suprimentos", "custo", "painel-novo"))
assert acessos.nivel_banco(d, "faoliva_controle_suprimentos") == "leitor" and not acessos.areas_sem_acesso(d) and not acessos.paineis_sem_acesso(d)
acessos.salvar("lorena.jesus", {"perfil": "diretoria"}, "felipe.santos")
r = acessos.carregar(CSV)                       # a planilha não tira a Diretoria (nem de quem está nela, nem de quem está fora)
assert U("lorena.jesus")["perfil"] == "diretoria" and U("dir.teste")["perfil"] == "diretoria" and "dir.teste" in r["fora"]
assert acessos.areas_sem_acesso(U("amanda.cicaglioni")) == {"comercial", "financeiro"}   # CSV sem as colunas novas: padrão
assert not acessos.areas_sem_acesso(U("helio.pereira")) and acessos.nivel_painel(U("helio.pereira"), "custo") == "admin"   # Master vê tudo
assert next(x for x in acessos.listar()["usuarios"] if x["username"] == "helio.pereira")["niveis"]["financeiro"] == "leitor"

# ---------- grupos: maior nível entre os grupos; exceção da pessoa vale mais; excluir o grupo volta ao padrão
g1 = acessos.salvar_grupo(None, {"nome": "Planejamento", "niveis": {"todo": "editor", "pps": "editor"}})
g2 = acessos.salvar_grupo(None, {"nome": "Leitura PPS", "niveis": {"pps": "leitor", "comercial": "leitor"}})
assert "Já existe" in erro(lambda: acessos.salvar_grupo(None, {"nome": "Planejamento"}), acessos.ErroAcesso)
assert "nome" in erro(lambda: acessos.salvar_grupo(g1, {"nome": " "}), acessos.ErroAcesso)
acessos.salvar("grupo.teste", {"nome": "G", "grupos": [g1, g2]}, "felipe.santos")
gt = U("grupo.teste")
assert acessos.nivel_painel(gt, "todo") == "editor" and acessos.nivel_painel(gt, "pps") == "editor"   # o maior dos grupos
assert acessos.areas_sem_acesso(gt) == {"financeiro"} and "todo" not in acessos.paineis_sem_acesso(gt)
acessos.salvar("grupo.teste", {"niveis": {"pps": "nenhum", "ti": "leitor"}}, "felipe.santos")   # exceção vale mais que o grupo
assert acessos.nivel_painel(gt, "pps") == "nenhum"
L = next(x for x in acessos.listar()["usuarios"] if x["username"] == "grupo.teste")
assert L["excecoes"] == {"pps": "nenhum", "ti": "leitor"} and L["base"]["pps"] == "editor" and set(L["pelo_grupo"]) == {"todo", "pps", "comercial"}
assert next(g for g in acessos.listar()["grupos"] if g["id"] == g1)["membros"] == ["grupo.teste"]
assert acessos.limpar_excecoes(simular=True) >= 1 and acessos.limpar_excecoes() >= 1 and acessos.limpar_excecoes() == 0
assert next(x for x in acessos.listar()["usuarios"] if x["username"] == "grupo.teste")["excecoes"] == {"pps": "nenhum"}
acessos.salvar("grupo.teste", {"niveis": {"pps": ""}}, "felipe.santos")   # "" volta ao grupo
assert acessos.nivel_painel(gt, "pps") == "editor"
acessos.salvar_grupo(g1, {"niveis": {"pps": ""}})
assert acessos.nivel_painel(gt, "pps") == "leitor"
acessos.excluir_grupo(g1)
assert acessos.nivel_painel(gt, "todo") == "nenhum" and acessos.listar()["usuarios"] and len(acessos.listar()["grupos"]) == 1
assert "inválidos" in erro(lambda: acessos.salvar("grupo.teste", {"grupos": ["x"]}, "felipe.santos"), acessos.ErroAcesso)
assert "não existe" in erro(lambda: acessos.salvar("grupo.teste", {"grupos": [g1]}, "felipe.santos"), acessos.ErroAcesso)
assert "não existe" in erro(lambda: acessos.salvar_grupo(g1, {"niveis": {}}), acessos.ErroAcesso)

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

    def entrar(un, senha="rede-ok"):
        cl = TestClient(app)
        r = cl.post("/api/login", json={"username": un, "senha": senha})
        assert r.status_code == 200, r.text
        return cl

    with TestClient(app) as cl0:
        assert cl0.post("/api/login", json={"username": "sara.silva", "senha": "errada"}).status_code == 401
        assert cl0.post("/api/login", json={"username": "ninguem.aqui", "senha": "rede-ok"}).status_code == 401   # bloqueado
    a = entrar("amanda.cicaglioni")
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

    m = entrar("helio.pereira")
    assert m.get("/api/admin/acessos").status_code == 200 and '"master": true' in m.get("/api/boot.js").text
    assert '"nivel": "leitor"' in m.get("/api/boot.js?p=ti").text   # Master, mas TI só leitura (planilha)
    assert m.put("/api/admin/acessos/sara.silva", json={"niveis": {"pps": "editor"}}).status_code == 200
    assert put(m, "faoliva_controle_suprimentos", [{"o": "s", "p": [], "v": {"itens": []}}]).status_code == 200

    # Sem acesso (ex.: Financeiro): o painel some do portal, não abre nem pelo link e os dados não saem
    v = entrar("visitante.financeiro")
    assert not {"comercial", "financeiro"} & {x["id"] for x in v.get("/api/portal").json()}   # 1º login pelo AD: sem Comercial e Financeiro
    assert '"nivel": "leitor"' in v.get("/api/boot.js?p=suprimentos").text
    assert [p["key"] for a in v.get("/api/portal").json() for p in a["paineis"]] == ["suprimentos"]
    assert m.put("/api/admin/acessos/visitante.financeiro", json={"niveis": {"suprimentos": "nenhum", "pps": "nenhum"}}).status_code == 200
    assert all(not a["paineis"] for a in v.get("/api/portal").json())
    assert v.get("/p/suprimentos").status_code == 404
    kvq = {"banco": "faoliva_controle_suprimentos", "store": "kv", "chave": "base"}
    assert v.get("/api/kv", params=kvq).status_code == 403 and a.get("/api/kv", params=kvq).status_code == 200
    assert v.get("/api/kv/versoes", params={"bancos": "faoliva_controle_suprimentos"}).json() == {}
    assert put(v, "faoliva_controle_suprimentos", [{"o": "s", "p": ["itens", 0], "v": 1}]).status_code == 403
    assert "podeGravar" in v.get("/api/boot.js?p=suprimentos").text and '"nivel": "nenhum"' in v.get("/api/boot.js?p=suprimentos").text
    assert v.get("/api/pps/congelados", params={"chave": "sap|geral"}).status_code == 403
    assert v.get("/api/gestao-itens/atualizar").status_code == 200   # gestão de itens continua leitura
    # áreas fechadas: o card some; Diretoria vê tudo e não abre o Admin
    assert not {"comercial", "financeiro"} & {x["id"] for x in a.get("/api/portal").json()}
    assert "seguranca" in {x["id"] for x in a.get("/api/portal").json()}
    dr = entrar("dir.teste")
    assert {"comercial", "financeiro", "seguranca"} <= {x["id"] for x in dr.get("/api/portal").json()}
    assert '"perfilNome": "Diretoria"' in dr.get("/api/boot.js").text and dr.get("/api/admin/acessos").status_code == 403
    assert put(dr, "faoliva_controle_suprimentos", [{"o": "s", "p": ["itens", 0], "v": 1}]).status_code == 403
    assert "app/acessos.py" in erro(lambda: modulos.publicar("comercial", b"<html><body>x</body></html>", "v.html", "teste", painel="contratos"),
                                    modulos.ErroPublicar)
    modulos.publicar("comercial", b"<html><body>x</body></html>", "v.html", "teste", painel="vendas")   # cadastrado: publica
    gid = m.post("/api/admin/grupos", json={"nome": "Rota"}).json()["id"]
    assert m.put(f"/api/admin/grupos/{gid}", json={"niveis": {"suprimentos": "editor"}}).status_code == 200
    assert m.put(f"/api/admin/grupos/{gid}", json={"niveis": {"x": "editor"}}).status_code == 400
    assert v.post("/api/admin/grupos", json={"nome": "X"}).status_code == 403 and v.delete(f"/api/admin/grupos/{gid}").status_code == 403
    assert m.delete(f"/api/admin/grupos/{gid}").status_code == 200
    # Gestor: abre e muda o Admin, mas não vê as áreas fechadas nem mexe em Master
    assert m.put("/api/admin/acessos/gestor.teste", json={"nome": "Gestor", "perfil": "gestor"}).status_code == 200
    gs = entrar("gestor.teste")
    assert gs.get("/admin", follow_redirects=False).status_code == 200 and gs.get("/api/admin/acessos").status_code == 200
    assert '"verAdmin": true' in gs.get("/api/boot.js").text and '"master": false' in gs.get("/api/boot.js").text
    assert '"verAdmin": false' in a.get("/api/boot.js").text
    assert not {"comercial", "financeiro"} & {x["id"] for x in gs.get("/api/portal").json()}
    assert gs.put("/api/admin/acessos/sara.silva", json={"niveis": {"pps": "leitor"}}).status_code == 200
    assert gs.put("/api/admin/acessos/sara.silva", json={"perfil": "admin"}).status_code == 400
    assert gs.put("/api/admin/acessos/helio.pereira", json={"perfil": "leitor"}).status_code == 400
    assert gs.put("/api/admin/acessos/gestor.teste", json={"perfil": "admin"}).status_code == 400
    assert gs.get("/api/admin/exportar/comercial").status_code == 400   # baixar pode (a área ainda não tem painéis)
    print("rotas: ok")
else:
    print("rotas: puladas (sem httpx)")
print("ok")
