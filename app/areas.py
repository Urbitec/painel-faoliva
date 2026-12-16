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
    {"id": "maoobra", "nome": "Mão de Obra/Diário de Obra", "c": "#4F9C9C", "t": "#E4F2F2",
     "desc": "Planejamento do efetivo das obras (planejado × replanejado no curto, médio e longo prazo) e indicadores do diário de obras."},
    {"id": "desenvolvimento", "nome": "Desenvolvimento", "c": "#D2003F", "t": "#FCE8EE",
     "desc": "Estudos e indicadores de novos empreendimentos."},
    {"id": "ti", "nome": "T.I.", "c": "#6C5BA7", "t": "#EDEAF6",
     "desc": "Indicadores e acompanhamento da Tecnologia da Informação."},
]

IDS = [a["id"] for a in AREAS]


def nome(area_id: str) -> str:
    for a in AREAS:
        if a["id"] == area_id:
            return a["nome"]
    return area_id
