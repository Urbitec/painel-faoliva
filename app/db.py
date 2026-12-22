"""Tabelas e conexão (SQLAlchemy Core). As tabelas são criadas sozinhas na primeira subida."""
from datetime import datetime

from sqlalchemy import (Boolean, Column, DateTime, Index, Integer, LargeBinary, MetaData, String, Table, Text,
                        UniqueConstraint, create_engine, inspect, text)
from sqlalchemy.dialects import mysql

from . import config

BLOB = LargeBinary().with_variant(mysql.LONGBLOB(), "mysql", "mariadb")
TEXTO = Text().with_variant(mysql.LONGTEXT(), "mysql", "mariadb")

meta = MetaData()

usuarios = Table(
    "usuarios", meta,
    Column("username", String(100), primary_key=True),
    Column("nome", String(200)),
    Column("email", String(200)),
    Column("perfil", String(20), nullable=False, default="leitor"),   # admin = Master (abre o Admin do portal)
    Column("ativo", Boolean, nullable=False, default=True),
    Column("senha_hash", String(200)),                     # sem uso: login voltou para o AD (coluna já criada no banco)
    Column("criado_em", DateTime, default=datetime.now),
    Column("ultimo_login", DateTime),
)

# Cada registro = uma chave do IndexedDB de um painel (banco / store / chave)
kv = Table(
    "kv", meta,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("banco", String(100), nullable=False),
    Column("store", String(100), nullable=False),
    Column("chave", String(255), nullable=False),
    Column("valor", BLOB, nullable=False),          # JSON gzip
    Column("versao", Integer, nullable=False, default=1),
    Column("atualizado_em", DateTime, default=datetime.now),
    Column("atualizado_por", String(100)),
    UniqueConstraint("banco", "store", "chave", name="uq_kv"),
    mysql_engine="InnoDB",
)

# Histórico: quem alterou o quê (auditoria do apontamento)
kv_log = Table(
    "kv_log", meta,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("banco", String(100), nullable=False, index=True),
    Column("store", String(100), nullable=False),
    Column("chave", String(255), nullable=False),
    Column("versao", Integer, nullable=False),
    Column("usuario", String(100), index=True),
    Column("em", DateTime, default=datetime.now, index=True),
    Column("qtd_ops", Integer),
    Column("resumo", String(500)),
    Column("ops", BLOB),                            # JSON gzip das alterações
)

# Nível de cada pessoa em cada módulo (app/acessos.py): leitor | editor | admin. Sem linha = leitor.
acessos = Table(
    "acessos", meta,
    Column("username", String(100), primary_key=True),
    Column("modulo", String(30), primary_key=True),
    Column("nivel", String(10), nullable=False),
    mysql_engine="InnoDB",
)

# Grupos de acesso: nível por módulo (niveis = JSON {modulo: nivel}) e quem está em cada grupo
grupos = Table(
    "grupos", meta,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("nome", String(100), nullable=False, unique=True),
    Column("niveis", Text, nullable=False, default="{}"),
    mysql_engine="InnoDB",
)
usuarios_grupos = Table(
    "usuarios_grupos", meta,
    Column("username", String(100), primary_key=True),
    Column("grupo", Integer, primary_key=True),
    mysql_engine="InnoDB",
)

# Versões publicadas do pacote HTML
versoes = Table(
    "versoes", meta,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("arquivo", String(255)),
    Column("publicado_por", String(100)),
    Column("publicado_em", DateTime, default=datetime.now),
    Column("ativa", Boolean, nullable=False, default=False),
    Column("resumo", TEXTO),                        # JSON com painéis e avisos
)

# Painéis (agrupados por área) e a versão que está no ar de cada um
paineis = Table(
    "paineis", meta,
    Column("key", String(50), primary_key=True),          # pps, plan, custo…
    Column("area", String(30), nullable=False),           # ver app/areas.py
    Column("nome", String(200)),
    Column("ico", String(30)),
    Column("descricao", Text),
    Column("tags", Text),                                 # JSON
    Column("ordem", Integer, default=99),
    Column("mantido_ti", Boolean, nullable=False, default=False),   # arquivo da Engenharia não troca sem confirmar
    Column("oculto", Boolean, nullable=False, default=False),       # só administradores veem/abrem
    Column("oculto_por", String(100)),                    # quem ocultou (vazio quando visível)
    Column("oculto_em", DateTime),
    Column("versao_id", Integer),                         # painel_versoes.id no ar
    Column("atualizado_em", DateTime, default=datetime.now),
    mysql_engine="InnoDB",
)

# Histórico de versões de cada painel (arquivo em DATA_DIR/paineis/<key>/<numero>.html)
painel_versoes = Table(
    "painel_versoes", meta,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("painel", String(50), nullable=False, index=True),
    Column("numero", Integer, nullable=False),
    Column("arquivo", String(255)),
    Column("publicado_por", String(100)),
    Column("publicado_em", DateTime, default=datetime.now),
    Column("origem", String(20)),                          # publicar | migracao
    Column("hash", String(40)),
    Column("resumo", TEXTO),
    mysql_engine="InnoDB",
)

# Backup das semanas congeladas do PPS: uma linha por congelamento (nunca é apagada)
pps_congelados = Table(
    "pps_congelados", meta,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("chave", String(50), nullable=False),          # obra|tipo  (ex.: sap|geral)
    Column("semana", String(10), nullable=False),         # segunda-feira da semana (AAAA-MM-DD)
    Column("cong", String(10)),                           # data gravada pelo PPS ao congelar
    Column("assinatura", String(40), nullable=False),     # identifica este plano (sha1)
    Column("situacao", String(20), nullable=False, default="congelada"),  # congelada | descongelada | substituida
    Column("origem", String(20), nullable=False, default="congelar"),     # congelar | registro_inicial
    Column("congelado_por", String(100)),
    Column("registrado_em", DateTime, default=datetime.now),
    Column("encerrado_em", DateTime),                     # quando foi descongelada / substituída
    Column("encerrado_por", String(100)),
    Column("qtd_pacotes", Integer),
    Column("dados", BLOB, nullable=False),                # JSON gzip: plano, itens da semana, nomes dos pacotes
    Column("completo", BLOB),                             # JSON gzip: o PPS inteiro da obra naquele momento
                                                          # (NULL = ainda não montado; vazio = não deu para montar)
    Index("ix_congelado_chave", "chave", "semana"),
    mysql_engine="InnoDB",
)

# Restaurações do PPS: guarda como estava ANTES de restaurar, para poder desfazer
pps_restauracoes = Table(
    "pps_restauracoes", meta,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("chave", String(50), nullable=False, index=True),   # obra|tipo
    Column("origem", String(20), nullable=False),              # congelado | desfazer
    Column("ref_id", Integer),                                 # pps_congelados.id ou pps_restauracoes.id
    Column("descricao", String(300)),
    Column("restaurado_por", String(100)),
    Column("em", DateTime, default=datetime.now),
    Column("antes", BLOB, nullable=False),                     # JSON gzip: o PPS inteiro antes de restaurar
    mysql_engine="InnoDB",
)

# Alertas por e-mail do Plano de Suprimentos: um registro por aviso (item, tipo, data, e-mail). Evita repetir.
alertas = Table(
    "alertas_suprimentos", meta,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("chave", String(40), nullable=False, unique=True),      # sha1(item|tipo|data_ref|email|modo)
    Column("item_id", String(100), nullable=False, index=True),
    Column("tipo", String(10), nullable=False),                    # ini5 | ini0 | cmp5 | cmp0 | obra10
    Column("data_ref", String(10), nullable=False),                # data do evento (início, compra ou neces. obra)
    Column("data_aviso", String(10), nullable=False),              # dia em que o aviso deveria sair
    Column("obra", String(20)),
    Column("insumo", String(300)),
    Column("pessoa", String(200)),
    Column("email", String(300), nullable=False, default=""),     # para quem saiu ("" = sem e-mail cadastrado)
    Column("modo", String(10), nullable=False, default="real"),    # real | teste (redirecionado)
    Column("status", String(12), nullable=False),                  # enviando | enviado | erro | sem_email
    Column("erro", String(500)),
    Column("criado_em", DateTime, default=datetime.now, index=True),
    Column("enviado_em", DateTime),
    mysql_engine="InnoDB",
)

# Cada execução da rotina de alertas (para recuperar dias em que o servidor ficou desligado)
alertas_execucoes = Table(
    "alertas_execucoes", meta,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("dia", String(10), nullable=False, index=True),
    Column("em", DateTime, default=datetime.now),
    Column("quem", String(100)),
    Column("resumo", String(500)),
    mysql_engine="InnoDB",
)

engine = create_engine(config.DATABASE_URL, pool_pre_ping=True, pool_recycle=3600, future=True)


def _colunas_novas():
    """create_all não acrescenta coluna em tabela que já existe: faz aqui."""
    cols = {c["name"] for c in inspect(engine).get_columns("pps_congelados")}
    if "completo" not in cols:
        tipo = "LONGBLOB" if engine.dialect.name in ("mysql", "mariadb") else "BLOB"
        with engine.begin() as c:
            c.execute(text(f"ALTER TABLE pps_congelados ADD COLUMN completo {tipo} NULL"))
    cols = {c["name"] for c in inspect(engine).get_columns("paineis")}
    with engine.begin() as c:
        if "oculto_por" not in cols:
            c.execute(text("ALTER TABLE paineis ADD COLUMN oculto_por VARCHAR(100) NULL"))
        if "oculto_em" not in cols:
            c.execute(text("ALTER TABLE paineis ADD COLUMN oculto_em DATETIME NULL"))
    if "senha_hash" not in {c["name"] for c in inspect(engine).get_columns("usuarios")}:
        with engine.begin() as c:
            c.execute(text("ALTER TABLE usuarios ADD COLUMN senha_hash VARCHAR(200) NULL"))


def init():
    meta.create_all(engine)
    _colunas_novas()
