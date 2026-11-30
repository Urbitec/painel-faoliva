"""Tabelas e conexão (SQLAlchemy Core). As tabelas são criadas sozinhas na primeira subida."""
from datetime import datetime

from sqlalchemy import (Boolean, Column, DateTime, Integer, LargeBinary, MetaData, String, Table, Text,
                        UniqueConstraint, create_engine)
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
    Column("perfil", String(20), nullable=False, default="leitor"),
    Column("ativo", Boolean, nullable=False, default=True),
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

# Quem pode gravar em cada banco: 'admin' ou 'editor'
politica = Table(
    "politica", meta,
    Column("banco", String(100), primary_key=True),
    Column("perfil_minimo", String(20), nullable=False, default="admin"),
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

engine = create_engine(config.DATABASE_URL, pool_pre_ping=True, pool_recycle=3600, future=True)


def init():
    meta.create_all(engine)
    with engine.begin() as c:
        for banco, perfil in config.POLITICA_INICIAL.items():
            if not c.execute(politica.select().where(politica.c.banco == banco)).first():
                c.execute(politica.insert().values(banco=banco, perfil_minimo=perfil))
