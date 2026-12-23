"""Base do painel de Vendas (Comercial): o n8n lê a planilha (que continua privada) e manda as linhas ao portal.

    POST /api/comercial/receber        cabeçalho X-Painel-Token: <COMERCIAL_TOKEN do .env>
    corpo: [{"coluna": valor, ...}, ...]  ou  {"linhas": [...]}   (mande só as colunas que o painel usa)
    ?forcar=1 aceita uma lista que encolheu muito

Grava no banco "faoliva-comercial" (store "base", chave "linhas"), que só abre para quem tem Comercial
(acessos.py). Só grava se mudou. Se vier com menos de 90% das linhas que a base já tem, nada muda
(o n8n pode ter lido a planilha no meio de uma edição).
"""
from datetime import datetime

from . import kv

BANCO, STORE, CHAVE = "faoliva-comercial", "base", "linhas"
MAX_LINHAS = 200_000


class ErroComercial(ValueError):
    pass


def _validar(corpo) -> list:
    linhas = corpo.get("linhas") if isinstance(corpo, dict) else corpo
    if not isinstance(linhas, list) or not all(isinstance(x, dict) for x in linhas):
        raise ErroComercial('Mande uma lista de linhas: [{"coluna": valor, ...}, ...].')
    if not linhas:
        raise ErroComercial("Nenhuma linha recebida. Nada foi alterado.")
    if len(linhas) > MAX_LINHAS:
        raise ErroComercial(f"Linhas demais ({len(linhas)}; máximo {MAX_LINHAS}).")
    for n, x in enumerate(linhas, 1):
        if not all(isinstance(k, str) and (v is None or isinstance(v, (str, int, float, bool))) for k, v in x.items()):
            raise ErroComercial(f"Linha {n}: cada valor tem que ser texto, número ou vazio.")
    return linhas


def receber(corpo, forcar: bool = False) -> str:
    linhas = _validar(corpo)
    atual, _ = kv.ler(BANCO, STORE, CHAVE)
    tem, vem = len((atual or {}).get("linhas") or []), len(linhas)
    if vem < tem * 0.9 and not forcar:
        raise ErroComercial(f"Vieram {vem} linhas e a base tem {tem}. Nada foi alterado. "
                            "Se for isso mesmo, mande de novo com ?forcar=1.")
    if atual and atual.get("linhas") == linhas:
        return f"Nada mudou ({vem} linhas)."
    novo = {"linhas": linhas, "atualizado_em": datetime.now().isoformat(timespec="seconds")}
    kv.gravar(BANCO, STORE, CHAVE, [{"o": "s", "p": [], "v": novo}], "n8n-comercial", None)
    return f"Base atualizada: {vem} linhas ({vem - tem:+d})."
