"""Alertas por e-mail do Plano de Suprimentos.

A rotina lê a base do Plano de Suprimentos gravada no servidor e calcula as datas como o painel:
    Neces. compra    = Neces. obra − Lead time
    Início processo  = Neces. compra − Solicitação + compra

Avisos (um e-mail por item e por responsável, no e-mail cadastrado em Base de dados → Responsáveis e e-mails):
    ini5   faltam 5 dias para o início do processo     (só se o processo ainda não começou)
    ini0   no dia do início do processo                (só se o processo ainda não começou)
    cmp5   faltam 5 dias para a necessidade de compra
    cmp0   no dia da necessidade de compra
    obra10 faltam 10 dias para a necessidade da obra
Nada é enviado para item com Compra real (processo finalizado), item fora do quadro ou obra concluída.
Cada aviso sai uma vez só (tabela alertas_suprimentos). Se a rotina ficou dias sem rodar, ela recupera
esses dias, mas só manda aviso de evento que ainda não passou (com os dias que faltam de verdade).

    venv/bin/python -m app.alertas                      # rotina do dia (é o que o timer roda)
    venv/bin/python -m app.alertas --simular            # mostra o que sairia hoje, sem enviar
    venv/bin/python -m app.alertas --simular --dia 2027-01-04
"""
import hashlib
import html as H
import json
import logging
import re
import sys
import unicodedata
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta

from sqlalchemy import desc, func, select
from sqlalchemy.exc import IntegrityError

from . import config, kv
from .db import alertas as A, alertas_execucoes as EX, engine, init

log = logging.getLogger("painel.alertas")

BANCO, STORE, CHAVE = "faoliva_controle_suprimentos", "kv", "base"
REMETENTE = "Plano de Suprimentos"
MAX_RECUPERAR = 7        # dias sem rodar que a rotina recupera
LOTE = 40                # e-mails por chamada ao Apps Script

# tipo: (data de referência, dias antes, rótulo da data, rótulo curto)
TIPOS = {
    "ini5": ("inicio", 5, "Início do processo", "Início do processo (−5 dias)"),
    "ini0": ("inicio", 0, "Início do processo", "Início do processo (no dia)"),
    "cmp5": ("compra", 5, "Necessidade de compra", "Necessidade de compra (−5 dias)"),
    "cmp0": ("compra", 0, "Necessidade de compra", "Necessidade de compra (no dia)"),
    "obra10": ("obra", 10, "Necessidade obra", "Necessidade obra (−10 dias)"),
}


class ErroAlertas(RuntimeError):
    pass


# ------------------------------------------------------------------ regras (iguais às do painel)

_PAL_VAZIAS = {"de", "da", "do", "das", "dos", "e", "para", "com", "em", "a", "o", "na", "no", "nas", "nos"}


def chave_nome(s) -> str:
    """Mesma chave do painel (chaveNome): sem acento, minúsculo, sem 'de/da/do…'."""
    s = unicodedata.normalize("NFD", str(s or ""))
    s = "".join(ch for ch in s if not unicodedata.combining(ch)).lower()
    return " ".join(w for w in re.sub(r"[^a-z0-9]+", " ", s).strip().split(" ") if w and w not in _PAL_VAZIAS)


def _num(v) -> int:
    try:
        return int(round(float(v)))
    except (TypeError, ValueError):
        return 0


def _data(iso):
    try:
        return date.fromisoformat(str(iso)[:10]) if iso else None
    except ValueError:
        return None


def datas(it: dict) -> dict:
    nec_obra = _data(it.get("necObra"))
    if not nec_obra:
        return {}
    nec_compra = nec_obra - timedelta(days=_num(it.get("lead")))
    inicio = nec_compra - timedelta(days=_num(it.get("solic")))
    return {"obra": nec_obra, "compra": nec_compra, "inicio": inicio}


def pessoas(it: dict) -> list[str]:
    """Responsáveis do item ("A, B") mais os sub-responsáveis (lista), sem repetir."""
    lista = str(it.get("pessoas") or "").split(",") + [str(p) for p in it.get("subResp") or []]
    return list(dict.fromkeys(p.strip() for p in lista if p.strip()))


def ler_base() -> dict:
    base, _ = kv.ler(BANCO, STORE, CHAVE)
    if not base or not isinstance(base.get("itens"), dict):
        raise ErroAlertas("O Plano de Suprimentos ainda não tem base salva no servidor.")
    return base


def _ativo(base: dict, it: dict) -> bool:
    if it.get("fora") or it.get("compraReal"):
        return False
    st = ((base.get("obras") or {}).get(it.get("obra")) or {}).get("status") or ""
    return st.lower() not in config.ALERTAS_IGNORAR_OBRAS


def alertas_do_dia(base: dict, dia: date) -> list[dict]:
    """Avisos que caem neste dia. Um por item, tipo e destinatário (pessoa sem e-mail = email '')."""
    emails = base.get("emails") or {}
    obras = base.get("obras") or {}
    saida = []
    for iid, it in (base.get("itens") or {}).items():
        if not isinstance(it, dict) or not _ativo(base, it):
            continue
        d = datas(it)
        if not d:
            continue
        for tipo, (ref, antes, _, _) in TIPOS.items():
            if tipo.startswith("ini") and it.get("inicioReal"):
                continue                                   # processo já começou
            if d[ref] - timedelta(days=antes) != dia:
                continue
            comum = {"item_id": str(it.get("id") or iid), "tipo": tipo, "data_ref": d[ref].isoformat(),
                     "data_aviso": dia.isoformat(), "obra": it.get("obra") or "",
                     "obra_nome": (obras.get(it.get("obra")) or {}).get("nome") or it.get("obra") or "",
                     "insumo": str(it.get("nome") or "").strip(), "datas": {k: v.isoformat() for k, v in d.items()}}
            vistos, sem = set(), []
            for p in pessoas(it):
                em = str(emails.get(chave_nome(p)) or "").strip()
                if not em:
                    sem.append(p)
                elif em.lower() not in vistos:
                    vistos.add(em.lower())
                    saida.append({**comum, "pessoa": p, "email": em})
            if sem or not pessoas(it):
                saida.append({**comum, "pessoa": ", ".join(sem) if sem else "", "email": ""})
    saida.sort(key=lambda a: (a["data_ref"], a["obra"], a["insumo"], a["tipo"]))
    return saida


# ------------------------------------------------------------------ e-mail

def _dbr(iso: str) -> str:
    return f"{iso[8:10]}/{iso[5:7]}/{iso[0:4]}"


def textos(a: dict, hoje: date) -> tuple[str, list[str]]:
    """(assunto, linhas do corpo) com os textos pedidos pela Engenharia."""
    n = (date.fromisoformat(a["data_ref"]) - hoje).days
    faltam = f"Falta {n} dia" if n == 1 else f"Faltam {n} dias"
    ins, ob = a["insumo"], a["obra_nome"]
    t = a["tipo"]
    if t == "ini5":
        ass, linhas = f"{faltam} para o início do processo", [
            f"{faltam} para a necessidade do início do processo de compra do insumo {ins}, obra {ob}.",
            "Organize-se para o início do processo."]
    elif t == "ini0":
        ass, linhas = "Hoje: início do processo de compra", [
            f"Hoje temos o início do processo de compra do insumo {ins}, obra {ob}.",
            "Organize-se para uma boa negociação."]
    elif t == "cmp5":
        ass, linhas = f"{faltam} para a necessidade de compra", [
            f"{faltam} para a necessidade de compra do insumo {ins}, obra {ob}.",
            "Organize-se para concluir o processo de compra."]
    elif t == "cmp0":
        ass, linhas = "Hoje: prazo para concluir a compra", [
            f"Hoje temos o início do prazo para conclusão da compra do insumo {ins}, obra {ob}.",
            "Organize-se para concluir o processo de compra."]
    else:
        ass, linhas = f"{faltam} para a necessidade da obra", [
            f"{faltam} para a obra {ob} necessitar do insumo {ins}.",
            "Verifique o processo de compra."]
    return f"{REMETENTE} | {ass} · {ins} · {ob}", linhas


def montar(a: dict, hoje: date) -> dict:
    assunto, linhas = textos(a, hoje)
    sem_email = not a["email"]
    if a["pessoa"] and not sem_email:
        ola = f"Olá {a['pessoa'].split()[0]},"
    else:
        ola = "Olá,"
    aviso_sem = None
    if sem_email:
        aviso_sem = (f"Este item não tem e-mail cadastrado para o responsável ({a['pessoa']})." if a["pessoa"]
                     else "Este item está sem responsável no Plano de Suprimentos.")
    d = a["datas"]
    detalhes = [("Obra", a["obra_nome"]), ("Insumo", a["insumo"]),
                ("Início do processo", _dbr(d["inicio"])), ("Necessidade de compra", _dbr(d["compra"])),
                ("Necessidade obra", _dbr(d["obra"]))]
    if sem_email or a["pessoa"]:
        detalhes.append(("Responsável", a["pessoa"] or "(sem responsável)"))

    para, cc = a["email"] or config.ALERTAS_SEM_EMAIL_PARA, config.ALERTAS_COPIA
    if config.ALERTAS_REDIRECIONAR:
        assunto = f"[TESTE · seria para {para or 'ninguém'}] {assunto}"
        para, cc = config.ALERTAS_REDIRECIONAR, ""

    texto = "\n".join([ola, ""] + ([aviso_sem, ""] if aviso_sem else []) + linhas + ["", REMETENTE, "", "—"]
                      + [f"{k}: {v}" for k, v in detalhes]
                      + ([f"Abrir o painel: {config.ALERTAS_LINK}"] if config.ALERTAS_LINK else []))
    e = H.escape
    corpo = "".join(f"<p style=\"margin:0 0 6px\">{e(x)}</p>" for x in linhas)
    tab = "".join(f"<tr><td style=\"padding:3px 14px 3px 0;color:#5F6670\">{e(k)}</td><td style=\"padding:3px 0\"><b>{e(v)}</b></td></tr>"
                  for k, v in detalhes)
    link = (f"<p style=\"margin:16px 0 0\"><a href=\"{e(config.ALERTAS_LINK)}\" style=\"color:#D2003F;font-weight:700\">"
            f"Abrir o Plano de Suprimentos</a></p>") if config.ALERTAS_LINK else ""
    html = f"""<div style="font-family:Segoe UI,Arial,sans-serif;font-size:14px;color:#262B31;max-width:600px">
<div style="border-top:4px solid #D2003F;padding:18px 0 4px">
<p style="margin:0 0 12px">{e(ola)}</p>
{f'<p style="margin:0 0 12px;color:#A80032">{e(aviso_sem)}</p>' if aviso_sem else ''}{corpo}
<p style="margin:14px 0 0"><b>{REMETENTE}.</b></p>
<table style="margin-top:16px;border-top:1px solid #E3E6EA;padding-top:10px;font-size:13px;border-collapse:collapse">{tab}</table>{link}
<p style="margin:18px 0 0;font-size:11px;color:#8A9099">E-mail automático do Painel F A Oliva.</p>
</div></div>"""
    return {"para": para, "cc": cc, "assunto": assunto, "texto": texto, "html": html, "nome": REMETENTE}


def enviar(emails: list[dict]) -> list[dict]:
    """Manda para o Apps Script. Devolve um resultado por e-mail ({'ok': bool, 'erro': str})."""
    if not config.ALERTAS_URL or not config.ALERTAS_TOKEN:
        raise ErroAlertas("Alertas não configurados: preencha ALERTAS_URL e ALERTAS_TOKEN no .env.")
    saida = []
    for i in range(0, len(emails), LOTE):
        parte = emails[i:i + LOTE]
        corpo = json.dumps({"token": config.ALERTAS_TOKEN, "emails": parte}, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(config.ALERTAS_URL, data=corpo, method="POST",
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:      # o Apps Script redireciona; urllib segue
                resp = json.loads(r.read().decode("utf-8") or "{}")
        except (urllib.error.URLError, TimeoutError, ValueError) as ex:
            saida += [{"ok": False, "erro": f"Apps Script não respondeu: {ex}"[:500]}] * len(parte)
            continue
        if not resp.get("ok"):
            saida += [{"ok": False, "erro": str(resp.get("erro") or "Apps Script recusou")[:500]}] * len(parte)
            continue
        res = resp.get("resultados") or []
        saida += [res[j] if j < len(res) else {"ok": False, "erro": "sem resposta"} for j in range(len(parte))]
    return saida


# ------------------------------------------------------------------ registro (não repetir)

def _modo() -> str:
    return "teste" if config.ALERTAS_REDIRECIONAR else "real"


def _chave(a: dict, modo: str) -> str:
    return hashlib.sha1("|".join([a["item_id"], a["tipo"], a["data_ref"], a["email"].lower(), modo]).encode()).hexdigest()


def _reservar(a: dict, modo: str, status: str = "enviando") -> int | None:
    """Marca o aviso como 'enviando' (ou 'sem_email'). None = já saiu ou outra execução está mandando."""
    ch = _chave(a, modo)
    with engine.begin() as c:
        r = c.execute(select(A.c.id, A.c.status, A.c.criado_em).where(A.c.chave == ch)).first()
        if r:
            preso = r.status == "enviando" and r.criado_em and r.criado_em < datetime.now() - timedelta(hours=1)
            if r.status == "erro" or preso:
                n = c.execute(A.update().where(A.c.id == r.id, A.c.status == r.status)
                              .values(status=status, erro=None, criado_em=datetime.now())).rowcount
                return r.id if n == 1 else None
            return None
    try:
        with engine.begin() as c:
            return c.execute(A.insert().values(
                chave=ch, item_id=a["item_id"][:100], tipo=a["tipo"], data_ref=a["data_ref"], data_aviso=a["data_aviso"],
                obra=a["obra"][:20], insumo=a["insumo"][:300], pessoa=a["pessoa"][:200], email=a["email"][:300],
                modo=modo, status=status, criado_em=datetime.now())).inserted_primary_key[0]
    except IntegrityError:
        return None


def _marcar(rid: int, ok: bool, erro: str = "", para: str = ""):
    with engine.begin() as c:
        c.execute(A.update().where(A.c.id == rid).values(
            status="enviado" if ok else "erro", erro=None if ok else (erro or "erro")[:500],
            enviado_em=datetime.now() if ok else None, **({"email": para[:300]} if ok and para else {})))


def _ultima_execucao() -> date | None:
    with engine.connect() as c:
        d = c.execute(select(func.max(EX.c.dia))).scalar()
    return _data(d)


# ------------------------------------------------------------------ rotina

def pendentes(base: dict, hoje: date) -> list[dict]:
    """Avisos de hoje e dos dias em que a rotina não rodou (só eventos que ainda não passaram)."""
    ult = _ultima_execucao()
    ini = hoje if not ult or ult >= hoje else max(ult + timedelta(days=1), hoje - timedelta(days=MAX_RECUPERAR))
    lista, dia = [], ini
    while dia <= hoje:
        for a in alertas_do_dia(base, dia):
            if dia == hoje or a["data_ref"] >= hoje.isoformat():
                lista.append(a)
        dia += timedelta(days=1)
    return lista


def executar(hoje: date | None = None, simular: bool = False, quem: str = "timer") -> dict:
    hoje = hoje or date.today()
    base = ler_base()
    # simulação de outro dia: só os avisos daquele dia (a recuperação de dias perdidos vale para hoje)
    lista = pendentes(base, hoje) if hoje == date.today() else alertas_do_dia(base, hoje)
    modo = _modo()
    res = {"dia": hoje.isoformat(), "modo": modo, "simulacao": simular, "enviados": 0, "erros": 0,
           "sem_email": 0, "ja_enviados": 0, "avisos": []}

    if simular:
        for a in lista:
            m = montar(a, hoje)
            res["avisos"].append({**{k: a[k] for k in ("tipo", "data_ref", "obra", "insumo", "pessoa", "email")},
                                  "para": m["para"], "assunto": m["assunto"]})
        return res

    if not config.ALERTAS_URL or not config.ALERTAS_TOKEN:
        raise ErroAlertas("Alertas não configurados: preencha ALERTAS_URL e ALERTAS_TOKEN no .env.")

    fila = []   # (registro, a, e-mail montado)
    for a in lista:
        m = montar(a, hoje)
        if not m["para"]:                    # sem e-mail e ninguém configurado para receber esses itens
            if _reservar(a, modo, "sem_email"):
                res["sem_email"] += 1
                res["avisos"].append({**{k: a[k] for k in ("tipo", "data_ref", "obra", "insumo", "pessoa")}, "status": "sem_email"})
            continue
        rid = _reservar(a, modo)
        if rid is None:
            res["ja_enviados"] += 1
            continue
        fila.append((rid, a, m))

    if fila:
        try:
            resultados = enviar([m for _, _, m in fila])
        except Exception as ex:  # noqa: BLE001
            resultados = [{"ok": False, "erro": str(ex)}] * len(fila)
        for (rid, a, m), r in zip(fila, resultados):
            ok = bool(r.get("ok"))
            _marcar(rid, ok, r.get("erro") or "", m["para"])
            res["enviados" if ok else "erros"] += 1
            res["avisos"].append({**{k: a[k] for k in ("tipo", "data_ref", "obra", "insumo", "pessoa")},
                                  "para": m["para"], "status": "enviado" if ok else "erro", "erro": r.get("erro") or ""})

    resumo = f"{res['enviados']} enviados, {res['erros']} com erro, {res['sem_email']} sem e-mail ({modo})"
    with engine.begin() as c:
        c.execute(EX.insert().values(dia=hoje.isoformat(), em=datetime.now(), quem=quem[:100], resumo=resumo))
    log.info("alertas %s: %s", hoje.isoformat(), resumo)
    return res


# ------------------------------------------------------------------ tela do admin

def situacao(dias: int = 15) -> dict:
    hoje = date.today()
    cfg = {"configurado": bool(config.ALERTAS_URL and config.ALERTAS_TOKEN), "modo": _modo(),
           "redirecionar": config.ALERTAS_REDIRECIONAR, "copia": config.ALERTAS_COPIA,
           "sem_email_para": config.ALERTAS_SEM_EMAIL_PARA, "ignorar_obras": config.ALERTAS_IGNORAR_OBRAS,
           "link": config.ALERTAS_LINK, "tipos": {k: v[3] for k, v in TIPOS.items()}}
    with engine.connect() as c:
        execs = [dict(r) for r in c.execute(select(EX).order_by(desc(EX.c.id)).limit(10)).mappings().all()]
        hist = [dict(r) for r in c.execute(select(A).order_by(desc(A.c.id)).limit(300)).mappings().all()]
        feitos = {r.chave: r.status for r in c.execute(select(A.c.chave, A.c.status)
                                                        .where(A.c.data_aviso >= hoje.isoformat())).all()}
    for h in hist:
        h.pop("chave", None)
    try:
        base = ler_base()
    except ErroAlertas as ex:
        return {"config": cfg, "erro": str(ex), "execucoes": execs, "historico": hist, "proximos": [], "sem_email": [], "sem_responsavel": 0}

    modo = _modo()
    proximos = []
    for i in range(dias):
        d = hoje + timedelta(days=i)
        for a in alertas_do_dia(base, d):
            proximos.append({**{k: a[k] for k in ("tipo", "data_aviso", "data_ref", "obra", "insumo", "pessoa", "email")},
                             "status": feitos.get(_chave(a, modo), "")})
    # pessoas com itens em aberto e sem e-mail; itens em aberto sem responsável
    emails = base.get("emails") or {}
    sem, sem_resp = {}, 0
    for it in (base.get("itens") or {}).values():
        if not isinstance(it, dict) or not _ativo(base, it) or not datas(it):
            continue
        ps = pessoas(it)
        if not ps:
            sem_resp += 1
        for p in ps:
            if not str(emails.get(chave_nome(p)) or "").strip():
                sem[p] = sem.get(p, 0) + 1
    return {"config": cfg, "execucoes": execs, "historico": hist, "proximos": proximos,
            "sem_email": [{"pessoa": p, "itens": n} for p, n in sorted(sem.items())], "sem_responsavel": sem_resp}


def main(args=None):
    args = list(sys.argv[1:] if args is None else args)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    dia = None
    if "--dia" in args:
        i = args.index("--dia")
        dia = _data(args[i + 1] if i + 1 < len(args) else "")
        if not dia:
            print("Use --dia AAAA-MM-DD"); sys.exit(1)
    simular = "--simular" in args
    if dia and not simular:
        print("--dia só vale com --simular (a rotina de verdade usa a data de hoje)."); sys.exit(1)
    init()
    try:
        r = executar(dia, simular=simular, quem="cli" if sys.stdin.isatty() else "timer")
    except ErroAlertas as ex:
        print(f"ERRO: {ex}"); sys.exit(1)
    print(f"{'SIMULAÇÃO — nada foi enviado. ' if simular else ''}Dia {_dbr(r['dia'])} · modo {r['modo']}")
    for a in r["avisos"]:
        st = a.get("status") or "sairia"
        para = a.get("para") or "(sem e-mail)"
        print(f"  [{st}] {TIPOS[a['tipo']][3]} · {a['obra']} · {a['insumo'][:50]} → {para}"
              + (f" · {a['erro']}" if a.get("erro") else ""))
    if not simular:
        print(f"{r['enviados']} enviados, {r['erros']} com erro, {r['sem_email']} sem e-mail, {r['ja_enviados']} já enviados antes.")
    elif not r["avisos"]:
        print("Nenhum aviso para este dia.")
    if r.get("erros"):
        sys.exit(2)


if __name__ == "__main__":
    main()
