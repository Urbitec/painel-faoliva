"""Painel F A Oliva.

Portal dos painéis da Engenharia com login do AD e dados guardados no servidor.
"""
import json
import logging
import mimetypes
import re
import zlib
from contextlib import asynccontextmanager
from urllib.parse import quote

from fastapi import Body, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy import desc, func, select
from starlette.middleware.gzip import GZipMiddleware
from starlette.middleware.sessions import SessionMiddleware

from . import auth, bundle, config, congelados, kv, modulos
from .db import init, kv as kv_t, kv_log, politica, usuarios, engine

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("painel")

# Com a chave padrão qualquer um forja o cookie de sessão (e entra como admin).
if config.AUTH_MODE != "dev" and config.SECRET_KEY in ("", "troque-esta-chave", "TROCAR"):
    raise RuntimeError("Defina SECRET_KEY no .env (python3 -c \"import secrets;print(secrets.token_hex(32))\").")
if config.AUTH_MODE == "dev":
    log.warning("AUTH_MODE=dev: qualquer senha entra. Nunca use no servidor.")

MAX_CORPO = 64 * 1024 * 1024   # maior gravação aceita (já descompactada)
# o Windows pode registrar .js como text/plain e, com nosniff, o navegador recusa os scripts
mimetypes.add_type("text/javascript", ".js")

@asynccontextmanager
async def _vida(app):
    init()
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    try:
        feitos = modulos.migrar()
        if feitos:
            log.info("versionamento por painel: migrados %s", ", ".join(feitos))
    except Exception:  # noqa: BLE001
        log.exception("falha ao migrar para versões por painel")
    yield


app = FastAPI(title="Painel F A Oliva", docs_url=None, redoc_url=None, openapi_url=None, lifespan=_vida)
app.add_middleware(GZipMiddleware, minimum_size=1024)
app.add_middleware(SessionMiddleware, secret_key=config.SECRET_KEY, session_cookie="pe_sessao",
                   max_age=config.SESSAO_MAX_HORAS * 3600, same_site="lax", https_only=config.COOKIE_SEGURO)


@app.middleware("http")
async def cabecalhos(request: Request, call_next):
    resp = await call_next(request)
    p = request.url.path
    if p.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-store"
    elif "Cache-Control" not in resp.headers:
        resp.headers["Cache-Control"] = "no-cache"   # sempre confere se mudou (ETag), sem baixar de novo
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "same-origin"
    resp.headers["X-Frame-Options"] = "SAMEORIGIN"   # ninguém de fora embute o portal/admin (clickjacking)
    return resp


app.mount("/static", StaticFiles(directory=config.STATIC_DIR), name="static")


def _html_estatico(nome: str) -> HTMLResponse:
    return HTMLResponse((config.STATIC_DIR / nome).read_text(encoding="utf-8"))


def _servir_painel(request: Request, key: str) -> Response | None:
    corpo, etag = modulos.ler(key)
    if corpo is None:
        return None
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers={"ETag": etag})
    return Response(corpo, media_type="text/html; charset=utf-8", headers={"ETag": etag})


# ---------------- páginas ----------------

@app.get("/", include_in_schema=False)
def inicio(request: Request):
    u = auth.usuario_atual(request)
    if not u:
        return RedirectResponse("/login")
    if not any(a["paineis"] for a in modulos.portal(ver_ocultos=u["perfil"] == "admin")):
        return _html_estatico("sem_versao.html")
    return _html_estatico("portal.html")


@app.get("/api/portal")
def api_portal(request: Request):
    u = auth.exigir(request, renovar=False)
    return modulos.portal(ver_ocultos=u["perfil"] == "admin")


@app.get("/p/{key}", include_in_schema=False)
def painel(key: str, request: Request):
    u = auth.exigir(request)
    if not key.replace("_", "").replace("-", "").isalnum():
        raise HTTPException(404)
    if u["perfil"] != "admin" and modulos.oculto(key):   # nem pelo link direto
        raise HTTPException(404, "Painel não encontrado.")
    r = _servir_painel(request, key)
    if r is None:
        raise HTTPException(404, "Painel não encontrado.")
    return r


@app.get("/login", include_in_schema=False)
def pagina_login(request: Request):
    if auth.usuario_atual(request, renovar=False):
        return RedirectResponse("/")
    return _html_estatico("login.html")


@app.get("/logout", include_in_schema=False)
def sair(request: Request, motivo: str = ""):
    request.session.clear()
    return RedirectResponse("/login" + ("?motivo=" + quote(motivo) if motivo else ""))


@app.get("/admin", include_in_schema=False)
def pagina_admin(request: Request):
    u = auth.usuario_atual(request)
    if not u:
        return RedirectResponse("/login?next=/admin")
    if u["perfil"] != "admin":
        return RedirectResponse("/")
    return _html_estatico("admin.html")


@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    return FileResponse(config.STATIC_DIR / "favicon.ico", headers={"Cache-Control": "public, max-age=86400"})


@app.get("/apple-touch-icon.png", include_in_schema=False)
def apple_icon():
    return FileResponse(config.STATIC_DIR / "apple-touch-icon.png", headers={"Cache-Control": "public, max-age=86400"})


@app.get("/logo.png", include_in_schema=False)
def logo():
    if (config.DATA_DIR / "logo.png").exists():
        return FileResponse(config.DATA_DIR / "logo.png")
    vid = bundle.versao_ativa()
    if vid and (bundle.pasta_versao(vid) / "logo.png").exists():
        return FileResponse(bundle.pasta_versao(vid) / "logo.png")
    return FileResponse(config.STATIC_DIR / "logo.png")


# ---------------- sessão ----------------

@app.post("/api/login")
def api_login(request: Request, dados: dict = Body(...)):
    try:
        u = auth.autenticar(dados.get("username", ""), dados.get("senha", ""))
    except auth.ErroLogin as e:
        log.info("login recusado: %s (%s)", dados.get("username"), e)
        raise HTTPException(401, str(e)) from e
    auth.abrir_sessao(request, u)
    log.info("login: %s (%s)", u["username"], u["perfil"])
    return {"ok": True, "nome": u["nome"]}


@app.post("/api/ping")
def api_ping(request: Request):
    auth.exigir(request)  # usuário mexeu na tela: renova o tempo de inatividade
    return {"ok": True}


@app.get("/api/me")
def api_me(request: Request):
    return auth.exigir(request, renovar=False)


@app.get("/api/boot.js", include_in_schema=False)
def boot_js(request: Request):
    u = auth.usuario_atual(request, renovar=False)
    if not u:
        js = "window.__PE=null;try{(window.top||window).location.href='/login?motivo=expirou';}catch(e){}"
        return Response(js, media_type="application/javascript")
    pol = kv.politicas()
    dados = {
        "usuario": u["username"], "nome": u["nome"], "perfil": u["perfil"],
        "perfilNome": config.PERFIS.get(u["perfil"], u["perfil"]),
        "politica": pol, "inatividadeMin": config.INATIVIDADE_MIN,
    }
    js = ("window.__PE=" + json.dumps(dados, ensure_ascii=False) + ";"
          "window.__PE.admin=function(){return window.__PE.perfil==='admin';};"
          "window.__PE.podeGravar=function(b){var p=window.__PE.perfil;if(p==='admin')return true;"
          "return p==='editor'&&window.__PE.politica[b]==='editor';};")
    return Response(js, media_type="application/javascript")


# ---------------- dados dos painéis ----------------

@app.get("/api/kv")
def api_kv_ler(request: Request, banco: str, store: str, chave: str):
    auth.exigir(request, renovar=False)
    valor, ver = kv.ler(banco, store, chave)
    return {"versao": ver, "valor": valor}


@app.get("/api/kv/versoes")
def api_kv_versoes(request: Request, bancos: str = Query("")):
    auth.exigir(request, renovar=False)  # consulta automática não conta como atividade
    lista = [b for b in bancos.split(",") if b][:20]
    return kv.versoes(lista) if lista else {}


@app.put("/api/kv")
async def api_kv_gravar(request: Request):
    u = auth.exigir(request)
    corpo = await request.body()
    try:
        if request.headers.get("content-encoding") == "gzip":
            z = zlib.decompressobj(wbits=31)   # com teto: um gzip pequeno não pode virar GBs na memória
            corpo = z.decompress(corpo, MAX_CORPO)
            if z.unconsumed_tail:
                raise HTTPException(413, "Gravação grande demais.")
        if len(corpo) > MAX_CORPO:
            raise HTTPException(413, "Gravação grande demais.")
        d = json.loads(corpo)
    except (zlib.error, ValueError) as e:
        raise HTTPException(400, "Requisição inválida.") from e
    if not isinstance(d, dict):
        raise HTTPException(400, "Requisição inválida.")
    banco, store, chave, ops = d.get("banco"), d.get("store"), d.get("chave"), d.get("ops") or []
    if not (banco and store and chave is not None) or not isinstance(ops, list) or not all(isinstance(o, dict) for o in ops):
        raise HTTPException(400, "Requisição inválida.")
    chave = str(chave)
    if not kv.pode_gravar(u["perfil"], banco):
        raise HTTPException(403, "Seu perfil é somente leitura neste painel.")
    if u["perfil"] != "admin" and any(not o.get("p") for o in ops) and kv.existe(banco, store, chave):
        raise HTTPException(403, "Substituir a base inteira é só para o administrador.")
    if not ops:
        _, ver = kv.ler(banco, store, chave)
        return {"versao": ver, "outros": False}
    try:
        pos = congelados.GanchoGravacao(chave) if (banco == congelados.BANCO and store == congelados.STORE) else None
        ver, outros = kv.gravar(banco, store, chave, ops, u["username"], d.get("base_versao"), depois=pos)
    except kv.OpInvalida as e:
        raise HTTPException(400, f"Alteração inválida: {e}") from e
    return {"versao": ver, "outros": outros}


@app.delete("/api/kv")
def api_kv_apagar(request: Request, banco: str, store: str, chave: str):
    u = auth.exigir(request)
    if u["perfil"] != "admin":
        raise HTTPException(403, "Só o administrador pode apagar a base.")
    kv.apagar(banco, store, chave, u["username"])
    return {"ok": True}


# ---------------- Gestão de Itens: botão "Atualizar do Mega" ----------------

@app.get("/api/gestao-itens/atualizar")
def api_gi_situacao(request: Request):
    auth.exigir(request, renovar=False)
    from . import gestao_itens
    return gestao_itens.situacao()


@app.post("/api/gestao-itens/atualizar")
def api_gi_atualizar(request: Request):
    u = auth.exigir(request)
    from . import gestao_itens
    if not kv.pode_gravar(u["perfil"], gestao_itens.BANCO):
        raise HTTPException(403, "Seu perfil é somente leitura neste painel.")
    log.info("gestão de itens: atualização do Mega pedida por %s", u["username"])
    return gestao_itens.disparar(u["username"])


# ---------------- PPS: backup das semanas congeladas ----------------

@app.get("/api/pps/congelados")
def api_congelados(request: Request, chave: str):
    auth.exigir(request, renovar=False)
    if not chave or len(chave) > 50:
        raise HTTPException(400, "Informe a obra/PPS.")
    try:
        congelados.sincronizar(chave)      # registra congelamentos que já existiam antes do backup
    except Exception:  # noqa: BLE001
        log.exception("sincronizar congelados %s", chave)
    return congelados.listar(chave)


@app.get("/api/pps/congelados/{cid}")
def api_congelado(cid: int, request: Request):
    auth.exigir(request, renovar=False)
    d = congelados.obter(cid)
    if not d:
        raise HTTPException(404, "Congelamento não encontrado.")
    return d


@app.get("/api/pps/congelados/{cid}/completo")
def api_congelado_completo(cid: int, request: Request):
    """O PPS inteiro como estava ao congelar (para ver na tela, sem gravar)."""
    auth.exigir(request, renovar=False)
    linha, doc = congelados.completo(cid)
    if not linha:
        raise HTTPException(404, "Congelamento não encontrado.")
    if doc is None:
        raise HTTPException(404, "Este congelamento não tem backup completo.")
    return {"id": linha.id, "chave": linha.chave, "semana": linha.semana, "registrado_em": linha.registrado_em,
            "congelado_por": linha.congelado_por, "doc": doc}


@app.post("/api/pps/congelados/{cid}/restaurar")
def api_congelado_restaurar(cid: int, request: Request):
    u = auth.exigir(request, "admin")
    try:
        return congelados.restaurar_congelado(cid, u["username"])
    except LookupError as e:
        raise HTTPException(404, str(e)) from e
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@app.get("/api/pps/restauracoes")
def api_restauracoes(request: Request, chave: str):
    auth.exigir(request, renovar=False)
    return congelados.listar_restauracoes(chave)


@app.get("/api/pps/restauracoes/{rid}/antes")
def api_restauracao_antes(rid: int, request: Request):
    """O PPS como estava antes de uma restauração (para ver na tela)."""
    auth.exigir(request, renovar=False)
    linha, doc = congelados.estado_antes(rid)
    if not linha:
        raise HTTPException(404, "Restauração não encontrada.")
    if doc is None:
        raise HTTPException(404, "Não havia PPS gravado antes desta restauração.")
    return {"id": linha.id, "chave": linha.chave, "em": linha.em, "doc": doc}


@app.post("/api/pps/restauracoes/{rid}/desfazer")
def api_restauracao_desfazer(rid: int, request: Request):
    u = auth.exigir(request, "admin")
    try:
        return congelados.desfazer_restauracao(rid, u["username"])
    except LookupError as e:
        raise HTTPException(404, str(e)) from e
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


# ---------------- administração ----------------

def _admin(request: Request):
    return auth.exigir(request, "admin")


@app.get("/api/admin/usuarios")
def adm_usuarios(request: Request):
    _admin(request)
    with engine.connect() as c:
        rows = c.execute(select(usuarios).order_by(usuarios.c.nome)).mappings().all()
    return {"usuarios": [dict(r) for r in rows], "perfis": config.PERFIS}


@app.patch("/api/admin/usuarios/{username}")
def adm_usuario_alterar(username: str, request: Request, dados: dict = Body(...)):
    eu = _admin(request)
    valores = {}
    if "perfil" in dados:
        if dados["perfil"] not in config.PERFIS:
            raise HTTPException(400, "Perfil inválido.")
        if username == eu["username"] and dados["perfil"] != "admin":
            raise HTTPException(400, "Você não pode tirar o seu próprio acesso de administrador.")
        valores["perfil"] = dados["perfil"]
    if "ativo" in dados:
        if username == eu["username"] and not dados["ativo"]:
            raise HTTPException(400, "Você não pode bloquear o seu próprio usuário.")
        valores["ativo"] = bool(dados["ativo"])
    if valores:
        with engine.begin() as c:
            c.execute(usuarios.update().where(usuarios.c.username == username).values(**valores))
    return {"ok": True}


@app.post("/api/admin/usuarios")
def adm_usuario_novo(request: Request, dados: dict = Body(...)):
    """Pré-cadastra um usuário do AD com um perfil (antes do 1º login)."""
    _admin(request)
    un = (dados.get("username") or "").strip().lower()
    perfil = dados.get("perfil", "leitor")
    if not un or perfil not in config.PERFIS:
        raise HTTPException(400, "Informe o usuário da rede e o perfil.")
    with engine.begin() as c:
        if c.execute(select(usuarios.c.username).where(usuarios.c.username == un)).first():
            c.execute(usuarios.update().where(usuarios.c.username == un).values(perfil=perfil, ativo=True))
        else:
            c.execute(usuarios.insert().values(username=un, nome=dados.get("nome") or un, perfil=perfil, ativo=True))
    return {"ok": True}


# Publicar versão nova: só pela TI, no servidor (python -m app.publicar <area> arquivo.html)


@app.get("/api/admin/paineis")
def adm_paineis(request: Request):
    _admin(request)
    return modulos.admin()


@app.post("/api/admin/paineis/{key}/versoes/{vid}/ativar")
def adm_painel_ativar(key: str, vid: int, request: Request):
    u = _admin(request)
    try:
        modulos.ativar(key, vid)
    except modulos.ErroPublicar as e:
        raise HTTPException(400, str(e)) from e
    log.info("painel %s: versão %s colocada no ar por %s", key, vid, u["username"])
    return {"ok": True}


@app.get("/api/admin/exportar/{area}")
def adm_exportar(area: str, request: Request):
    _admin(request)
    from . import exportar
    try:
        nome, dados = exportar.exportar(area)
    except exportar.ErroExportar as e:
        raise HTTPException(400, str(e)) from e
    return Response(dados, media_type="text/html; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{nome}"'})


@app.patch("/api/admin/paineis/{key}")
def adm_painel_alterar(key: str, request: Request, dados: dict = Body(...)):
    u = _admin(request)
    if "mantido_ti" in dados:
        modulos.definir_ti(key, dados["mantido_ti"])
    if "oculto" in dados:
        try:
            modulos.ocultar(key, bool(dados["oculto"]), u["username"])
        except modulos.ErroPublicar as e:
            raise HTTPException(404, str(e)) from e
        log.info("painel %s: %s por %s", key, "ocultado" if dados["oculto"] else "visível de novo", u["username"])
    return {"ok": True}


@app.get("/api/admin/alertas")
def adm_alertas(request: Request):
    _admin(request)
    from . import alertas
    return alertas.situacao()


@app.post("/api/admin/alertas/rodar")
def adm_alertas_rodar(request: Request, dados: dict = Body(default={})):
    u = _admin(request)
    from . import alertas
    try:
        r = alertas.executar(simular=bool(dados.get("simular")), quem=u["username"])
    except alertas.ErroAlertas as e:
        raise HTTPException(400, str(e)) from e
    if not r["simulacao"]:
        log.info("alertas rodados por %s: %s enviados, %s erros", u["username"], r["enviados"], r["erros"])
    return r


@app.get("/api/admin/politica")
def adm_politica(request: Request):
    _admin(request)
    with engine.connect() as c:
        bancos = [r.banco for r in c.execute(select(kv_t.c.banco).distinct()).all()]
    pol = kv.politicas()
    todos = sorted(set(bancos) | set(pol))
    return [{"banco": b, "perfil_minimo": pol.get(b, "admin")} for b in todos]


@app.put("/api/admin/politica")
def adm_politica_salvar(request: Request, dados: dict = Body(...)):
    _admin(request)
    b, p = dados.get("banco"), dados.get("perfil_minimo")
    if not b or p not in ("admin", "editor"):
        raise HTTPException(400, "Dados inválidos.")
    with engine.begin() as c:
        if c.execute(select(politica).where(politica.c.banco == b)).first():
            c.execute(politica.update().where(politica.c.banco == b).values(perfil_minimo=p))
        else:
            c.execute(politica.insert().values(banco=b, perfil_minimo=p))
    return {"ok": True}


@app.get("/api/admin/atividade")
def adm_atividade(request: Request, limite: int = 200, usuario: str = "", banco: str = ""):
    _admin(request)
    q = select(kv_log.c.id, kv_log.c.banco, kv_log.c.store, kv_log.c.chave, kv_log.c.versao, kv_log.c.usuario,
               kv_log.c.em, kv_log.c.qtd_ops, kv_log.c.resumo).order_by(desc(kv_log.c.id)).limit(max(1, min(limite, 1000)))
    if usuario:
        q = q.where(kv_log.c.usuario == usuario)
    if banco:
        q = q.where(kv_log.c.banco == banco)
    with engine.connect() as c:
        return [dict(r) for r in c.execute(q).mappings().all()]


@app.get("/api/admin/kv")
def adm_kv(request: Request):
    _admin(request)
    with engine.connect() as c:
        rows = c.execute(select(kv_t.c.banco, kv_t.c.store, kv_t.c.chave, kv_t.c.versao, kv_t.c.atualizado_em,
                                kv_t.c.atualizado_por, func.length(kv_t.c.valor).label("bytes"))
                         .order_by(kv_t.c.banco, kv_t.c.chave)).mappings().all()
    return [dict(r) for r in rows]


@app.get("/api/admin/kv/baixar")
def adm_kv_baixar(request: Request, banco: str, store: str, chave: str):
    _admin(request)
    valor, ver = kv.ler(banco, store, chave)
    if valor is None:
        raise HTTPException(404)
    nome = re.sub(r"[^\w.-]", "_", f"{banco}_{chave}_v{ver}.json", flags=re.A)
    return Response(json.dumps(valor, ensure_ascii=False), media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="{nome}"'})


@app.exception_handler(HTTPException)
async def erro_http(request: Request, exc: HTTPException):
    return JSONResponse({"detail": exc.detail}, status_code=exc.status_code, headers=getattr(exc, "headers", None))
