"""Base do painel Custos de TI: lê a planilha que o n8n alimenta com os dados do MEGA e grava no servidor.

Os painéis (paineis/ti.html e ti_indicadores.html) leem o resultado pelo mesmo caminho dos outros:
banco "faoliva-ti", chaves "notas" e "receita" (esta da aba de receita bruta, TI_RECEITA_URL).
Só grava o que mudou, então pode rodar de hora em hora (deploy/painel-ti.timer).

    venv/bin/python -m app.ti              # importa agora
    venv/bin/python -m app.ti --forcar     # aceita mesmo que a planilha tenha encolhido muito
"""
import csv
import io
import re
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta

from . import config, kv
from .db import init

BANCO, STORE, CHAVE = "faoliva-ti", "base", "notas"
CAMPOS = ["emissao", "lancamento", "vencimento", "nf", "ap", "usuario", "empresa", "fornecedor", "produto",
          "classe", "tipo", "unidade", "qtd", "valor", "igp"]   # ordem dos valores de cada linha
COLUNAS = ["ID", "Data Emissao", "Data Lancamento", "Data Vencimento", "Nota Fiscal", "Codigo AP", "Usuario",
           "Nome Filial", "Nome Fornecedor", "Nome Produto", "Nome Classe", "Classificacao", "Unidade",
           "Quantidade", "Valor Produto", "Valor IGP", "IGP Hoje"]
MESES = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]


class ErroTI(RuntimeError):
    pass


def numero(s: str) -> float:
    s = s.strip()
    return float(s.replace(".", "").replace(",", ".") if "," in s else s or 0)


def _linha(r: dict) -> list:
    def t(k):
        return " ".join(r[k].split())
    # emissão e vencimento são meia-noite de Brasília (o dia já está certo); o lançamento tem hora, em UTC
    lanc = datetime.strptime(r["Data Lancamento"][:19], "%Y-%m-%dT%H:%M:%S") - timedelta(hours=2 if r["Data Lancamento"][11:19] == "02:00:00" else 3)
    # "Valor Nota" se repete em cada item da nota: o que soma certo é "Valor Produto"
    return [r["Data Emissao"][:10], lanc.date().isoformat(), r["Data Vencimento"][:10], t("Nota Fiscal"), t("Codigo AP"),
            t("Usuario").lower(), t("Nome Filial"), t("Nome Fornecedor"), t("Nome Produto"), t("Nome Classe"),
            t("Classificacao"), t("Unidade"), numero(r["Quantidade"]), round(numero(r["Valor Produto"]), 2),
            round(numero(r["Valor IGP"]), 6)]


def montar(texto: str) -> dict:
    """CSV da planilha -> {"campos", "igp_hoje", "linhas": {id: [valores]}}"""
    leitor = csv.DictReader(io.StringIO(texto, newline=""))
    faltam = [c for c in COLUNAS if c not in (leitor.fieldnames or [])]
    if faltam:
        raise ErroTI(f"A planilha não veio como esperado (faltam as colunas: {', '.join(faltam)}). "
                     "Confira o link em TI_PLANILHA_URL e se a planilha continua compartilhada.")
    linhas, vezes, igp = {}, {}, 0.0
    for n, r in enumerate(leitor, start=2):
        try:
            i = vezes[r["ID"]] = vezes.get(r["ID"], 0) + 1      # nota com vários itens repete o ID
            linhas[f"{r['ID']}#{i}"] = _linha(r)
            igp = max(igp, numero(r["IGP Hoje"]))
        except (ValueError, AttributeError, TypeError) as e:
            raise ErroTI(f"Linha {n} da planilha com valor inválido: {e}") from e
    return {"campos": CAMPOS, "igp_hoje": igp, "linhas": linhas}


def mudancas(atual: dict | None, novo: dict) -> list:
    """Operações do kv (ver kv.py) que levam a base atual à nova. Vazio = nada mudou."""
    if not atual or atual.get("campos") != novo["campos"]:
        return [{"o": "s", "p": [], "v": novo}]
    a, b = atual["linhas"], novo["linhas"]
    ops = [{"o": "d", "p": ["linhas", k]} for k in a if k not in b]
    ops += [{"o": "s", "p": ["linhas", k], "v": v} for k, v in b.items() if a.get(k) != v]
    if atual.get("igp_hoje") != novo["igp_hoje"]:
        ops.append({"o": "s", "p": ["igp_hoje"], "v": novo["igp_hoje"]})
    return ops


def _valor(s: str) -> float:
    """Receita como a planilha exporta: 13.479 / 13479 / 13.479,25 / R$ 13.479"""
    s = re.sub(r"[R$\s]", "", s)
    if re.fullmatch(r"\d{1,3}(\.\d{3})+", s):     # 13.479 é milhar, não decimal
        s = s.replace(".", "")
    return numero(s)


def montar_receita(texto: str) -> dict:
    """CSV da aba de receita (Ano | Jan | Fev | ... | Dez, em IGP) -> {"2025": {"01": 35879.0, ...}}"""
    linhas = list(csv.reader(io.StringIO(texto, newline="")))
    cab = [c.strip().lower()[:3] for c in (linhas[0] if linhas else [])]
    if not cab or cab[0] != "ano" or any(m not in cab for m in MESES):
        raise ErroTI("A aba de receita não veio como esperado: a 1ª linha deve ser Ano, Jan, Fev, ..., Dez. "
                     "Confira o link em TI_RECEITA_URL (o gid tem que ser o da aba de receita).")
    rec = {}
    for n, l in enumerate(linhas[1:], start=2):
        l = dict(zip(cab, l))
        ano = l.get("ano", "").strip().replace(".", "")
        if not ano:
            continue
        if not re.fullmatch(r"(19|20)\d\d", ano):
            raise ErroTI(f"Linha {n} da aba de receita: ano inválido ({ano}).")
        for i, m in enumerate(MESES):
            try:
                v = _valor(l.get(m, ""))
            except ValueError as e:
                raise ErroTI(f"Linha {n} da aba de receita, {m}/{ano}: valor inválido ({l.get(m)}).") from e
            if v:
                rec.setdefault(ano, {})[f"{i + 1:02d}"] = v
    return rec


def _baixar(url: str) -> str:
    try:
        with urllib.request.urlopen(url, timeout=120) as r:
            return r.read().decode("utf-8-sig")
    except (urllib.error.URLError, TimeoutError, ValueError) as e:
        raise ErroTI(f"Não consegui baixar a planilha: {e}") from e


def importar_receita() -> str:
    if not config.TI_RECEITA_URL:
        return "Receita: TI_RECEITA_URL não preenchida no .env, nada feito."
    novo = montar_receita(_baixar(config.TI_RECEITA_URL))
    atual, _ = kv.ler(BANCO, STORE, "receita")
    if not novo and atual:      # aba vazia por engano não apaga a receita que já está no painel
        raise ErroTI("A aba de receita veio vazia. Nada foi alterado.")
    if novo == atual:
        return "Receita: nada mudou."
    kv.gravar(BANCO, STORE, "receita", [{"o": "s", "p": [], "v": novo}], "importador-ti", None)
    return f"Receita atualizada: {sum(len(m) for m in novo.values())} meses."


def importar(forcar: bool = False) -> str:
    if not config.TI_PLANILHA_URL:
        raise ErroTI("Preencha TI_PLANILHA_URL no .env.")
    novo = montar(_baixar(config.TI_PLANILHA_URL))
    atual, _ = kv.ler(BANCO, STORE, CHAVE)
    tem, vem = len((atual or {}).get("linhas") or {}), len(novo["linhas"])
    # o n8n pode estar reescrevendo a planilha bem na hora: não troca a base boa por uma pela metade
    if not vem or (vem < tem * 0.9 and not forcar):
        raise ErroTI(f"A planilha veio com {vem} linhas e a base tem {tem}. Nada foi alterado. "
                     "Se for isso mesmo, rode com --forcar.")
    ops = mudancas(atual, novo)
    if not ops:
        return f"Nada mudou ({vem} linhas)."
    kv.gravar(BANCO, STORE, CHAVE, ops, "importador-ti", None)
    return f"Base atualizada: {vem} linhas ({vem - tem:+d})."


if __name__ == "__main__":
    init()
    falhou = False
    for passo in (lambda: importar("--forcar" in sys.argv[1:]), importar_receita):   # uma falha não impede a outra
        try:
            print(passo())
        except ErroTI as ex:
            print(f"ERRO: {ex}"); falhou = True
    sys.exit(1 if falhou else 0)
