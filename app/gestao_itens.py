"""Gestão de Itens (Suprimentos): importa do MEGA, sozinho, os itens das RMs em aberto.

O n8n roda a view no MEGA e grava o resultado numa aba do Google Sheets (19 colunas, com os mesmos nomes da
planilha de Suprimentos: Filial ... Dt Necessidade e Cotação ... Grupo). Esta rotina lê a aba em CSV e aplica
na base do painel (banco "faoliva_gestao_itens", store "kv", chave "base") as mesmas regras do botão
"Importar do Mega" da tela:

    item novo            -> entra em aberto
    item que continua    -> atualiza pedido, comprador, cotação, datas... (programação, planos e lead time não mudam)
    item confirmado que voltou para a lista -> reabre
    item que saiu da lista -> confirmado ("saiu da importação")
    item com Devolvido = S -> devolvido (Suprimentos devolveu ao solicitante); devolvido que a lista ainda não
                              tinha não entra; se for aprovado de novo, volta a aberto (menos o devolvido à mão
                              no painel, que só o botão da tela desfaz)

Diferenças em relação ao botão (por rodar de hora em hora, sem ninguém olhando):
  * só grava o que mudou, campo a campo: não apaga programações, urgências, lead times e comentários que a equipe
    estiver lançando ao mesmo tempo;
  * um item só é confirmado quando falta em DUAS leituras seguidas (o n8n pode estar regravando a aba bem na
    hora). A data de confirmação é o dia em que ele faltou pela primeira vez;
  * a planilha vazia ou com menos da metade dos itens em aberto não é aplicada (use --forcar se for verdade);
  * no histórico de importações da tela fica uma linha por dia ("Mega (automático)"), atualizada a cada rodada.

A chave de cada item é a mesma da tela: Projeto|RM|Codigo Item|Qt. Conv (repetidos ganham #2, #3... na ordem
das linhas, por isso a view tem que vir sempre na mesma ordem: ORDER BY projeto, RM, sequência do item).

Botão "Atualizar do Mega" da tela (POST /api/gestao-itens/atualizar): chama o Webhook do n8n
(GESTAO_ITENS_N8N_URL, token GESTAO_ITENS_N8N_TOKEN), que regrava a aba, e só importa se ele responder 200.
Um clique por vez para todos, no máximo um a cada 5 min, e nunca do minuto 59 ao 02 em dia útil das 7h às 19h
(o n8n regrava sozinho na hora cheia). Botão e timer dividem uma trava em arquivo: não importam juntos.

    venv/bin/python -m app.gestao_itens              # importa agora
    venv/bin/python -m app.gestao_itens --simular    # mostra o que mudaria, sem gravar
    venv/bin/python -m app.gestao_itens --forcar     # aceita a planilha mesmo que tenha encolhido muito
"""
import csv
import io
import re
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.request
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from . import config, kv
from .db import init

BANCO, STORE, CHAVE = "faoliva_gestao_itens", "kv", "base"
ESTADO = (BANCO, "_importador", "ausentes")      # itens que faltaram na última leitura (fora do que a tela lê)
USUARIO = "importador-mega"
NOME = "Mega (automático)"
BRT = timezone(timedelta(hours=-3))              # Brasília (sem horário de verão desde 2019)

# colunas aceitas (iguais às da tela: CAB em importarMega), já normalizadas
CAB = {
    "filial": ["filial"], "nomeFilial": ["nome filial"], "projeto": ["projeto"],
    "obra": ["descricao projeto", "descricao do projeto"], "rm": ["rm", "requisicao"],
    "cod": ["codigo item", "cod item", "codigo do item", "cod item"],
    "desc": ["descricao item", "descricao do item"], "un": ["un conv", "unidade", "un"], "qt": ["qt conv", "quantidade", "qtde"],
    "dtSol": ["dt solicitacao", "data solicitacao", "data de solicitacao"],
    "dtAprov": ["dt aprovacao", "data aprovacao", "data de aprovacao"],
    "dtNec": ["dt necessidade", "data necessidade", "data de necessidade"],
    "cotacao": ["cotacao", "qc"], "pedido": ["pedido de compra", "pedido"], "comprador": ["comprador"],
    "solicitante": ["solicitante"], "espec": ["especificacao"], "motivo": ["motivo"], "grupo": ["grupo"],
    "indObrasErp": ["ind obras"], "indComprasErp": ["ind compras"], "devolvido": ["devolvido"],
    "dtConf": ["dt confirmacao", "data confirmacao", "data de confirmacao", "dt confirmacao pedido",
               "confirmacao do pedido", "data confirmacao pedido"],
}
NUMEROS = {"filial", "projeto", "rm", "cod", "qt", "cotacao", "pedido", "indObrasErp", "indComprasErp"}
OBRIGATORIAS = ["obra", "rm", "cod", "desc", "dtAprov", "dtNec"]
CAMPOS = [k for k in CAB if k not in ("dtConf", "devolvido")]   # o que a importação grava em cada item
FECHADOS = ("confirmado", "devolvido")


class ErroImportacao(RuntimeError):
    pass


# ------------------------------------------------------------------ leitura da planilha

def nh(s) -> str:
    """Cabeçalho normalizado como na tela: sem acento, minúsculo, '.' e '_' viram espaço."""
    s = unicodedata.normalize("NFD", "" if s is None else str(s))
    s = "".join(c for c in s if not unicodedata.combining(c)).lower().strip()
    return re.sub(r"\s+", " ", re.sub(r"[._]", " ", s)).strip()


def data(v) -> str | None:
    """dd/mm/aaaa, aaaa-mm-dd ou ISO do n8n (2026-12-01T03:00:00.000Z, em UTC) -> 'aaaa-mm-dd' de Brasília."""
    s = ("" if v is None else str(v)).strip()
    if not s:
        return None
    m = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{2,4})", s)
    if m:
        a = m.group(3) if len(m.group(3)) == 4 else "20" + m.group(3)
        return f"{a}-{int(m.group(2)):02d}-{int(m.group(1)):02d}"
    m = re.match(r"^\d{4}-\d{2}-\d{2}", s)
    if not m:
        return None
    if re.search(r"T\d{2}:\d{2}.*(Z|[+-]\d{2}:?\d{2})$", s):          # tem fuso: converte para Brasília
        try:
            return datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(BRT).date().isoformat()
        except ValueError:
            pass
    return m.group(0)


def numero(v):
    """Número como a planilha (pt-BR) exporta: 45 / 45,5 / 1.234,5 / 1.234. Texto que não é número volta como texto."""
    s = ("" if v is None else str(v)).strip()
    if not s:
        return None
    t = s.replace(" ", "")
    if "," in t:
        t = t.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"-?\d{1,3}(\.\d{3})+", t):                    # 1.234 é milhar
        t = t.replace(".", "")
    try:
        n = float(t)
    except ValueError:
        return s
    return int(n) if n.is_integer() else n


def texto(v):
    s = ("" if v is None else str(v)).replace("_x000D_", "").replace("\r", "").strip()
    return s or None


def ler(texto_csv: str) -> tuple[list[dict], bool]:
    """CSV da aba -> (linhas no formato da tela, tem coluna de confirmação)."""
    R = list(csv.reader(io.StringIO(texto_csv, newline="")))
    hi = next((i for i, r in enumerate(R[:20])
               if any(nh(c) == "rm" for c in r) and any(nh(c) in CAB["cod"] for c in r)), -1)
    if hi < 0:
        raise ErroImportacao("A planilha não veio como esperado: não achei as colunas RM e Codigo Item. "
                             "Confira o link em GESTAO_ITENS_PLANILHA_URL e se a aba continua compartilhada.")
    H = [nh(c) for c in R[hi]]
    col = {}
    for k, nomes in CAB.items():
        i = next((i for i, h in enumerate(H) if h in nomes), None)
        if i is not None:
            col[k] = i
    faltam = [k for k in OBRIGATORIAS if k not in col]
    if faltam:
        raise ErroImportacao(f"Faltam colunas na planilha: {', '.join(faltam)}.")
    linhas = []
    for r in R[hi + 1:]:
        v = lambda k: r[col[k]] if col[k] < len(r) else None    # noqa: E731
        if texto(v("rm")) is None:
            continue
        o = {}
        for k in col:
            o[k] = data(v(k)) if k.startswith("dt") else numero(v(k)) if k in NUMEROS else texto(v(k))
        linhas.append(o)
    return linhas, "dtConf" in col


# ------------------------------------------------------------------ regras (iguais às da tela)

def _js(v) -> str:
    """Como o JavaScript escreve o valor dentro da chave (`${x}`)."""
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        v = round(float(v), 6)
        return str(int(v)) if v.is_integer() and abs(v) < 1e21 else repr(v)
    return str(v)


def chave(o: dict) -> str:
    return f"{_js(o.get('projeto'))}|{_js(o.get('rm'))}|{_js(o.get('cod'))}|{_js(o.get('qt'))}"


def prever(itens: dict, linhas: list[dict], tem_conf: bool) -> dict:
    cnt, vistos = {}, set()
    R = {"novos": [], "atual": [], "reab": [], "conf": [], "sairam": [], "devol": []}
    for o in linhas:
        k = chave(o)
        cnt[k] = cnt.get(k, 0) + 1
        if cnt[k] > 1:
            k += f"#{cnt[k]}"
        o["id"] = k
        vistos.add(k)
        a = itens.get(k)
        if tem_conf and o.get("dtConf"):
            R["conf"].append(o)
        elif o.get("devolvido") == "S":
            if not a:
                continue                        # devolvido que a lista não tinha: não entra
            if a.get("status") == "devolvido" or (a.get("status") == "confirmado"
                                                  and a.get("confPor") != "saiu da importação"):
                R["atual"].append(o)            # já devolvido, ou confirmado à mão: só atualiza
            else:
                R["devol"].append(o)
        elif not a:
            R["novos"].append(o)
        elif a.get("status") == "confirmado" or (a.get("status") == "devolvido" and not a.get("devolvidoPor")):
            R["reab"].append(o)                 # devolvido à mão no painel (devolvidoPor) só o botão desfaz
        else:
            R["atual"].append(o)
    R["sairam"] = [a for a in itens.values() if a.get("status") != "confirmado" and a.get("id") not in vistos]
    return R


def _grava(itens: dict, o: dict, ref: str, ops: list, status_novo: str = "aberto") -> dict:
    """Operações que levam o item ao que a tela gravaria (grava() de aplicar()). Devolve o item como fica."""
    k, a = o["id"], itens.get(o["id"])
    novo = {k2: o[k2] for k2 in CAMPOS if k2 in o}
    if "indComprasErp" not in o:
        novo["indComprasErp"] = novo["indObrasErp"] = None
    novo["refErp"] = novo["ultimaImp"] = ref
    if not a:
        a = {"id": k, "visto": [ref], "origem": "Mega", **novo, "status": status_novo}
        ops.append({"o": "s", "p": ["itens", k], "v": a})
        return a
    a = dict(a)
    for c, v in novo.items():
        if c not in a or a[c] != v:
            ops.append({"o": "s", "p": ["itens", k, c], "v": v})
            a[c] = v
    visto = a.get("visto") if isinstance(a.get("visto"), list) else []
    if ref not in visto:
        ops.append({"o": "a", "p": ["itens", k, "visto"], "v": [ref]})
        a["visto"] = visto + [ref]
    return a


def _define(k: str, a: dict, campos: dict, ops: list):
    for c, v in campos.items():
        if a.get(c) != v or c not in a:
            ops.append({"o": "s", "p": ["itens", k, c], "v": v})


def operacoes(base: dict, linhas: list[dict], tem_conf: bool, ausentes: dict, hoje: str) -> tuple[list, dict, dict]:
    """-> (operações na base, novo estado de ausentes, resumo)."""
    itens = base.get("itens") or {}
    R = prever(itens, linhas, tem_conf)
    ops = []
    for o in R["novos"]:
        _grava(itens, o, hoje, ops)
    for o in R["atual"]:
        _grava(itens, o, hoje, ops)
    for o in R["reab"]:
        a = _grava(itens, o, hoje, ops)
        _define(o["id"], a, {"status": "aberto", "fechadoEm": None}, ops)
    for o in R["devol"]:
        a = _grava(itens, o, hoje, ops)
        _define(o["id"], a, {"status": "devolvido", "fechadoEm": None}, ops)
    for o in R["conf"]:
        a = _grava(itens, o, hoje, ops, status_novo=None)
        if a.get("status") != "confirmado":
            _define(o["id"], a, {"status": "confirmado", "fechadoEm": o["dtConf"], "confPor": "data do Mega"}, ops)
    novo_aus, fechados = {}, []
    for a in R["sairam"]:
        k = a["id"]
        if k in ausentes:                       # já tinha faltado na leitura anterior: confirma
            _define(k, a, {"status": "confirmado", "fechadoEm": ausentes[k], "confPor": "saiu da importação"}, ops)
            fechados.append(a)
        else:
            novo_aus[k] = hoje
    resumo = {"novos": len(R["novos"]), "atual": len(R["atual"]), "reab": len(R["reab"]), "devol": len(R["devol"]),
              "fechados": len(fechados) + len(R["conf"]), "aguardando": len(novo_aus), "R": R, "lista_fechados": fechados}
    return ops, novo_aus, resumo


def registro(base: dict, resumo: dict, hoje: str, agora: str) -> list:
    """Linha do dia em Importações (atualizada a cada rodada) + log da tela quando entra ou sai item."""
    ops = [{"o": "s", "p": ["origem"], "v": "editada"},          # base nova embutida no HTML não substitui esta
           {"o": "s", "p": ["salvoEm"], "v": agora}]
    imps = base.get("importacoes") if isinstance(base.get("importacoes"), list) else []
    ult = imps[-1] if imps else None
    novos, fech = resumo["novos"] + resumo["reab"], resumo["fechados"]
    if ult and ult.get("tipo") == "mega-auto" and ult.get("ref") == hoje:
        ops.append({"o": "s", "p": ["importacoes", len(imps) - 1], "v": {
            **ult, "em": agora, "novos": (ult.get("novos") or 0) + novos, "atual": resumo["atual"],
            "fechados": (ult.get("fechados") or 0) + fech}})
    else:
        ops.append({"o": "a", "p": ["importacoes"], "v": [{
            "em": agora, "ref": hoje, "arquivo": NOME, "u": NOME, "tipo": "mega-auto",
            "novos": novos, "atual": resumo["atual"], "fechados": fech, "contratos": None}]})
    if novos or fech or resumo["devol"]:
        ops.append({"o": "a", "p": ["log"], "v": [{
            "em": agora, "u": NOME, "acao": "importacao", "campo": "Importação do Mega", "insumo": NOME,
            "para": f"{novos} novos, {resumo['atual']} continuam, {fech} confirmados, {resumo['devol']} devolvidos"}]})
    return ops


# ------------------------------------------------------------------ rotina

def _baixar(url: str) -> str:
    try:
        with urllib.request.urlopen(url, timeout=120) as r:
            return r.read().decode("utf-8-sig")
    except (urllib.error.URLError, TimeoutError, ValueError) as e:
        raise ErroImportacao(f"Não consegui baixar a planilha: {e}") from e


@contextmanager
def _exclusivo(espera: int = 180):
    """Uma importação por vez entre processos: o timer do minuto 10 e o botão da tela (que inclui a regravação
    da aba pelo n8n) não rodam juntos. Quem chega depois espera; passou do tempo, desiste sem gravar nada."""
    try:
        import fcntl
    except ImportError:                           # Windows (só no desenvolvimento): sem trava entre processos
        yield
        return
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    with open(config.DATA_DIR / "gestao_itens.lock", "w") as f:
        fim = time.time() + espera
        while True:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.time() > fim:
                    raise ErroImportacao("Outra importação da Gestão de Itens está rodando. Tente de novo em instantes.") from None
                time.sleep(1)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def importar(forcar: bool = False, simular: bool = False, texto_csv: str | None = None, hoje: str | None = None) -> str:
    with _exclusivo():
        return _importar(forcar, simular, texto_csv, hoje)


def _importar(forcar: bool = False, simular: bool = False, texto_csv: str | None = None, hoje: str | None = None) -> str:
    if texto_csv is None:
        if not config.GESTAO_ITENS_PLANILHA_URL:
            raise ErroImportacao("Preencha GESTAO_ITENS_PLANILHA_URL no .env.")
        texto_csv = _baixar(config.GESTAO_ITENS_PLANILHA_URL)
    linhas, tem_conf = ler(texto_csv)
    base, _ = kv.ler(BANCO, STORE, CHAVE)
    if not base or not isinstance(base.get("itens"), dict):
        raise ErroImportacao("A Gestão de Itens ainda não tem base no servidor: abra o painel uma vez e rode de novo.")
    abertos = sum(1 for a in base["itens"].values() if a.get("status") not in FECHADOS)
    if not linhas or (len(linhas) < abertos * 0.5 and abertos >= 10 and not forcar):
        raise ErroImportacao(f"A planilha veio com {len(linhas)} linhas e há {abertos} itens em aberto. Nada foi alterado. "
                             "Se for isso mesmo, rode com --forcar.")
    hoje = hoje or datetime.now(BRT).date().isoformat()
    agora = datetime.now(BRT).strftime("%Y-%m-%dT%H:%M:%S")
    estado, _ = kv.ler(*ESTADO)
    ausentes = estado if isinstance(estado, dict) else {}
    ops, novo_aus, resumo = operacoes(base, linhas, tem_conf, ausentes, hoje)
    txt = (f"{len(linhas)} linhas: {resumo['novos']} novos, {resumo['reab']} reabertos, {resumo['atual']} continuam, "
           f"{resumo['devol']} devolvidos, {resumo['fechados']} confirmados, "
           f"{resumo['aguardando']} fora da lista aguardando a próxima leitura.")
    if simular:
        return "SIMULAÇÃO (nada gravado) — " + txt + f" {len(ops)} alterações."
    if ops:
        kv.gravar(BANCO, STORE, CHAVE, ops + registro(base, resumo, hoje, agora), USUARIO, None)
    if novo_aus != ausentes:
        kv.gravar(*ESTADO, [{"o": "s", "p": [], "v": novo_aus}], USUARIO, None)
    return txt if ops else "Nada mudou. " + txt


# ------------------------------------------------------------------ botão "Atualizar do Mega" da tela

INTERVALO_S = 5 * 60                             # entre um clique e outro (não pesar o Mega)
_trava = threading.Lock()
_estado = {"rodando": False, "etapa": None, "inicio": None, "fim": None, "ok": None, "msg": None, "quem": None}


def bloqueio(agora: datetime | None = None) -> str | None:
    """Em dia útil, das 7h às 19h, o n8n regrava a aba sozinho na hora cheia; duas gravações juntas duplicam itens
    na planilha. Por isso o botão não começa do minuto 59 ao 02 dessas horas."""
    a = agora or datetime.now(BRT)
    if a.weekday() >= 5:
        return None
    if a.minute >= 59 and 6 <= a.hour <= 18:
        h = a.hour + 1
    elif a.minute <= 2 and 7 <= a.hour <= 19:
        h = a.hour
    else:
        return None
    return f"O Mega atualiza sozinho às {h}h. Clique de novo a partir de {h}:03."


def _chamar_n8n():
    """Pede ao n8n que rode a view e regrave a aba. Ele só responde quando a planilha terminou de gravar."""
    if not config.GESTAO_ITENS_N8N_URL:
        raise ErroImportacao("O botão ainda não foi configurado: falta GESTAO_ITENS_N8N_URL no .env do servidor.")
    req = urllib.request.Request(config.GESTAO_ITENS_N8N_URL, data=b"{}", method="POST",
                                 headers={"Content-Type": "application/json",
                                          "X-Painel-Token": config.GESTAO_ITENS_N8N_TOKEN})
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            r.read()
            if r.status != 200:
                raise ErroImportacao(f"O n8n respondeu {r.status}. Nada foi importado.")
    except urllib.error.HTTPError as e:
        motivo = {403: "o token não confere (GESTAO_ITENS_N8N_TOKEN no .env do servidor)",
                  500: "a consulta ao Mega falhou no n8n"}.get(e.code, f"o n8n respondeu {e.code}")
        raise ErroImportacao(f"{motivo[0].upper()}{motivo[1:]}. Nada foi importado.") from e
    except (urllib.error.URLError, TimeoutError, ValueError) as e:
        raise ErroImportacao(f"O n8n não respondeu em 90 s ({e}). Nada foi importado.") from e


def _rodar():
    try:
        _estado["etapa"] = "Aguardando outra importação"
        with _exclusivo():
            _estado["etapa"] = "Consultando o Mega"
            _chamar_n8n()                         # só segue com 200
            _estado["etapa"] = "Importando"
            _estado.update(ok=True, msg=_importar())
    except ErroImportacao as e:
        _estado.update(ok=False, msg=str(e))
    except Exception as e:  # noqa: BLE001  (o estado não pode ficar "rodando" para sempre)
        _estado.update(ok=False, msg=f"Erro inesperado: {e}")
    finally:
        _estado.update(rodando=False, etapa=None, fim=time.time())


def situacao() -> dict:
    d = {k: v for k, v in _estado.items()}
    d["espera"] = max(0, int(INTERVALO_S - (time.time() - _estado["inicio"]))) if _estado["inicio"] else 0
    return d


def disparar(quem: str, agora: datetime | None = None) -> dict:
    """Começa a atualização em segundo plano (o proxy corta requisições longas). Um clique por vez, para todos."""
    with _trava:
        motivo = None if _estado["rodando"] else bloqueio(agora)
        comecou = not _estado["rodando"] and not motivo and situacao()["espera"] == 0
        if comecou:
            _estado.update(rodando=True, etapa="Começando", inicio=time.time(), fim=None, ok=None, msg=None, quem=quem)
            threading.Thread(target=_rodar, daemon=True).start()
    return {**situacao(), "comecou": comecou, "bloqueio": motivo}


if __name__ == "__main__":
    init()
    try:
        print(importar("--forcar" in sys.argv[1:], "--simular" in sys.argv[1:]))
    except ErroImportacao as ex:
        print(f"ERRO: {ex}")
        sys.exit(1)
