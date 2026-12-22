"""Configurações lidas do .env (ver .env.example)."""
import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def _bool(nome: str, padrao: bool = False) -> bool:
    v = os.getenv(nome)
    if v is None:
        return padrao
    return v.strip().lower() in ("1", "true", "sim", "yes", "on")


def _lista(nome: str) -> list[str]:
    return [x.strip().lower() for x in os.getenv(nome, "").split(",") if x.strip()]


# Banco
DATABASE_URL = os.getenv("DATABASE_URL", "mysql+pymysql://painel_app:senha@localhost/painel_engenharia?charset=utf8mb4")

# Sessão
SECRET_KEY = os.getenv("SECRET_KEY", "troque-esta-chave")
INATIVIDADE_MIN = int(os.getenv("INATIVIDADE_MIN", "30"))     # desloga quem ficar parado
SESSAO_MAX_HORAS = int(os.getenv("SESSAO_MAX_HORAS", "12"))   # limite absoluto da sessão
COOKIE_SEGURO = _bool("COOKIE_SEGURO", True)                   # True quando acessado por HTTPS (NPM)

# AD / LDAP
AUTH_MODE = os.getenv("AUTH_MODE", "ldap")                     # ldap | dev (dev = aceita qualquer senha, só para teste local)
LDAP_SERVER = os.getenv("LDAP_SERVER", "ldap://FAO1AD01")
LDAP_DOMAIN = os.getenv("LDAP_DOMAIN", "grupo.local")
LDAP_BASE_DN = os.getenv("LDAP_BASE_DN", "DC=grupo,DC=local")
LDAP_GRUPO_ACESSO = os.getenv("LDAP_GRUPO_ACESSO", "")         # opcional: CN do grupo que pode entrar
LDAP_GRUPO_ADMIN = os.getenv("LDAP_GRUPO_ADMIN", "")           # opcional: CN do grupo que vira admin

# Perfis
ADMIN_USERS = _lista("ADMIN_USERS")                            # usuários do AD que são admin desde o início
PERFIL_PADRAO = os.getenv("PERFIL_PADRAO", "leitor")           # perfil de quem entra pela 1ª vez

# Arquivos
DATA_DIR = Path(os.getenv("DATA_DIR", str(BASE_DIR / "data")))
STATIC_DIR = BASE_DIR / "app" / "static"

# Bancos (IndexedDB) que o perfil "editor" pode gravar. Os demais só admin.
# Pode ser alterado na tela de admin; isto é só o valor inicial.
POLITICA_INICIAL = {"faoliva-pps": "editor"}

# Alertas por e-mail do Plano de Suprimentos (app/alertas.py). O envio é feito por um Apps Script (deploy/alertas-apps-script.gs).
ALERTAS_URL = os.getenv("ALERTAS_URL", "").strip()                    # URL /exec do Apps Script publicado como app da Web
ALERTAS_TOKEN = os.getenv("ALERTAS_TOKEN", "").strip()                # o mesmo TOKEN das propriedades do script
ALERTAS_REDIRECIONAR = os.getenv("ALERTAS_REDIRECIONAR", "").strip()  # teste: tudo vai para este e-mail, e não para os responsáveis
ALERTAS_COPIA = os.getenv("ALERTAS_COPIA", "").strip()                # cópia (CC) de todos os alertas; vazio = sem cópia
ALERTAS_SEM_EMAIL_PARA = os.getenv("ALERTAS_SEM_EMAIL_PARA", "").strip()   # quem recebe os itens sem responsável/e-mail; vazio = ninguém
ALERTAS_IGNORAR_OBRAS = _lista("ALERTAS_IGNORAR_OBRAS") or ["concluida"]  # status de obra que não gera alerta
ALERTAS_LINK = os.getenv("ALERTAS_LINK", "").strip()                  # link do painel no e-mail (ex.: https://painelfaoliva.faoliva.com.br/#suprimentos)

# Painel Custos de TI (app/ti.py): planilha alimentada pelo n8n com os dados do MEGA, em CSV
TI_PLANILHA_URL = os.getenv("TI_PLANILHA_URL", "").strip()
TI_RECEITA_URL = os.getenv("TI_RECEITA_URL", "").strip()     # aba de receita bruta (Ano | Jan ... Dez), mesma planilha

# Gestão de Itens / Suprimentos (app/gestao_itens.py): aba que o n8n alimenta com a view do MEGA, em CSV
GESTAO_ITENS_PLANILHA_URL = os.getenv("GESTAO_ITENS_PLANILHA_URL", "").strip()
# botão "Atualizar do Mega": Webhook do fluxo do n8n (roda a view e regrava a aba) e o token que ele confere
GESTAO_ITENS_N8N_URL = os.getenv("GESTAO_ITENS_N8N_URL", "").strip()
GESTAO_ITENS_N8N_TOKEN = os.getenv("GESTAO_ITENS_N8N_TOKEN", "").strip()

PERFIS = {
    "admin": "Administrador",
    "editor": "Planejamento / Apontamento",
    "leitor": "Somente leitura",
}
