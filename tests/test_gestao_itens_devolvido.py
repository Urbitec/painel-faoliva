"""Gestão de Itens: itens devolvidos por Suprimentos.  python -m tests.test_gestao_itens_devolvido"""
from app import gestao_itens as g

CAB = ("Filial,Nome Filial,Projeto,Descrição Projeto,RM,Codigo Item,Descrição Item,Un. Conv,Qt. Conv,Dt Solicitação,"
       "Dt Aprovação,Dt Necessidade,Cotação,Pedido de Compra,Comprador,Solicitante,Especificação,Motivo,Grupo,Seq,Devolvido")


def planilha(*linhas):   # (rm, cod, devolvido)
    return "\n".join([CAB] + [f"24,X,293,OBRA,{rm},{cod},Item,UN,1,2026-12-09,2026-12-09,2026-12-20,,,,,,,,1,{d}"
                              for rm, cod, d in linhas]) + "\n"


def rodar(itens, *linhas):
    ls, tc = g.ler(planilha(*linhas))
    ops, _, r = g.operacoes({"itens": itens}, ls, tc, {}, "2026-12-21")
    return {o["p"][1]: o["v"] for o in ops if o["p"][-1] == "status"}, ops, r


# devolvido no Mega: o item que o painel tinha (mesmo já confirmado pela saída da lista) vira devolvido
st, ops, r = rodar({"293|1|1|1": {"id": "293|1|1|1", "status": "aberto"},
                    "293|2|2|1": {"id": "293|2|2|1", "status": "confirmado", "confPor": "saiu da importação"}},
                   (1, 1, "S"), (2, 2, "S"))
assert st == {"293|1|1|1": "devolvido", "293|2|2|1": "devolvido"} and r["devol"] == 2, st
assert not any(o["p"][-1] == "devolvido" for o in ops)                   # a coluna não vira campo do item

# devolvido que o painel não tinha não entra; confirmado à mão não muda
st, ops, r = rodar({"293|4|4|1": {"id": "293|4|4|1", "status": "confirmado", "confPor": "fulano"}}, (3, 3, "S"), (4, 4, "S"))
assert st == {} and r["novos"] == 0 and not any(o["p"][1] == "293|3|3|1" for o in ops), ops

# aprovado de novo: volta a aberto; devolvido à mão no painel só o botão desfaz
st, _, r = rodar({"293|5|5|1": {"id": "293|5|5|1", "status": "devolvido"},
                  "293|6|6|1": {"id": "293|6|6|1", "status": "devolvido", "devolvidoPor": "helio"}}, (5, 5, ""), (6, 6, ""))
assert st == {"293|5|5|1": "aberto"} and r["reab"] == 1, st

print("ok")
