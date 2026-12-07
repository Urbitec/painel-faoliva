"""Áreas do Painel Engenharia (cards da tela inicial).

Quem decide as áreas é a TI: para criar/renomear uma área, edite aqui e reinicie o serviço.
Os painéis de cada área vêm dos arquivos publicados (python -m app.publicar <area> arquivo.html).
"""

AREAS = [
    {"id": "orcamento", "nome": "Orçamento/Custo", "c": "#3B5B8C", "t": "#E6ECF5",
     "desc": "Custo das obras comparado entre empreendimentos, acompanhamento mensal do custo de cada obra e fluxo de caixa."},
    {"id": "planejamento", "nome": "Planejamento", "c": "#6E9F5A", "t": "#E8F1E3",
     "desc": "Programação semanal da produção no canteiro e planejamento geral das obras."},
    {"id": "suprimentos", "nome": "Suprimentos/Contratos", "c": "#E8A33D", "t": "#FBEEDB",
     "desc": "Atendimento dos pedidos das obras, prazos de entrega e custo das compras e contratações."},
    {"id": "desenvolvimento", "nome": "Desenvolvimento", "c": "#D2003F", "t": "#FCE8EE",
     "desc": "Estudos e indicadores de novos empreendimentos."},
]

IDS = [a["id"] for a in AREAS]


def nome(area_id: str) -> str:
    for a in AREAS:
        if a["id"] == area_id:
            return a["nome"]
    return area_id
