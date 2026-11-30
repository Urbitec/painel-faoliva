# Painel Engenharia — F A Oliva

Portal dos painéis da Engenharia (Orçamento/Custo, Planejamento, Suprimentos…) com
login do AD e os dados guardados no servidor.

## Como funciona (resumo)

O pessoal da Engenharia continua montando os painéis do jeito deles: um HTML único
(`Painel_Engenharia_FA_Oliva_XX.html`). Para atualizar o site, o administrador sobe
esse arquivo em **Admin → Publicar versão**. O servidor:

1. separa cada painel que vem dentro do HTML;
2. troca o armazenamento do navegador (IndexedDB) pelo **servidor** — todo mundo vê
   os mesmos dados, e o apontamento feito no celular aparece para todos;
3. troca o login fixo `Admin / orçamento` dos painéis pelo **perfil do AD**;
4. guarda a versão — se algo der errado, reativa a anterior com um clique.

Gravação é por campo (merge): dois encarregados apontando itens diferentes ao mesmo
tempo não apagam um ao outro. Quem está com o PPS aberto recebe os lançamentos dos
outros em até ~15 s. Toda gravação fica em **Admin → Atividade** (quem, quando, o quê).

### Perfis

| Perfil | Pode |
|---|---|
| Somente leitura | ver todos os painéis (padrão do 1º acesso) |
| Planejamento / Apontamento | lançar no PPS (plano, apontamento, restrições) |
| Administrador | atualizar a base de todos os painéis, cadastro do PPS, tela Admin |

Em **Admin → Quem pode editar** dá para liberar outros painéis para o perfil
Planejamento / Apontamento.

## Estrutura

```
app/
  main.py        rotas (páginas, login, API dos dados, admin)
  auth.py        login no AD (ldap3) + sessão com inatividade
  kv.py          dados dos painéis: merge por campo + histórico
  bundle.py      publicação do HTML (separa painéis, aplica ajustes, versiona)
  db.py          tabelas (criadas sozinhas na 1ª subida)
  publicar.py    publicar pela linha de comando
  static/
    pe-shim.js   roda dentro de cada painel: IndexedDB -> servidor, login admin -> AD
    pe-pos.js    ajustes pós-painel (PPS recarrega com lançamentos de outros)
    pe-shell.js  roda no portal: busca painéis, usuário/sair, inatividade
    login.html, admin.html, vendor/ (xlsx, html2canvas, jspdf locais)
deploy/painel-engenharia.service
```

## Instalação no FAO1APP01

Mesmo padrão do facilities (`/opt/chamados-api`). Porta sugerida **8030** — confira
se está livre com `sudo ss -ltnp | grep 8030`.

```bash
# 1) banco
sudo mariadb <<'SQL'
CREATE DATABASE painel_engenharia CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE USER 'painel_app'@'localhost' IDENTIFIED BY 'SENHA_FORTE';
GRANT ALL PRIVILEGES ON painel_engenharia.* TO 'painel_app'@'localhost';
FLUSH PRIVILEGES;
SQL

# 2) código
sudo mkdir -p /opt/painel-engenharia && sudo chown master:master /opt/painel-engenharia
cd /opt/painel-engenharia
#    (copiar o conteúdo deste pacote para cá, ou git clone do repositório)
python3 -m venv venv
venv/bin/pip install -r requirements.txt

# 3) configuração
cp .env.example .env
python3 -c "import secrets;print(secrets.token_hex(32))"   # cola em SECRET_KEY
nano .env      # senha do banco, ADMIN_USERS=seu.usuario, LDAP_*

# 4) primeira versão dos painéis
venv/bin/python -m app.publicar ~/Desktop/Painel_Engenharia_FA_Oliva_20.html

# 5) serviço
sudo cp deploy/painel-engenharia.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now painel-engenharia
sudo systemctl status painel-engenharia
journalctl -u painel-engenharia -f      # logs
```

### Teste antes do domínio

Com `COOKIE_SEGURO=0` no `.env` dá para entrar por `http://IP-DO-FAO1APP01:8030`.
Depois de colocar no Nginx Proxy Manager, volte para `COOKIE_SEGURO=1` e reinicie.

### Nginx Proxy Manager

- Domínio sugerido: `engenharia.faoliva.com.br` (cadastrar no DNS) →
  `http://IP-DO-FAO1APP01:8030`, com Let's Encrypt e *Force SSL*.
- O HTML publicado tem ~5 MB. Se o upload em Admin der erro 413, em **Advanced** coloque
  `client_max_body_size 50m;`
- Se o sistema não deve ficar aberto para a internet, use uma *Access List* só com a rede
  interna/VPN (como foi feito no facilities).

### Atualizar os painéis

Admin → Publicar versão → arrastar o HTML novo. Pronto. Leia os avisos que aparecerem.

**Atenção ao PPS:** o próprio PPS usa a planilha que vem embutida no HTML quando ela é
mais nova que os lançamentos salvos. Se a equipe passar a apontar pelo sistema, a planilha
nova deve ser importada em **PPS → Base de dados → Importar planilha** (com perfil Admin),
e não embutida num HTML novo. O publicador avisa quando um HTML novo vai substituir
lançamentos do sistema.

### Atualizar o código (este sistema)

```bash
cd /opt/painel-engenharia && cp -r app app_old_$(date +%F)   # backup
# copiar os arquivos novos / git pull
venv/bin/pip install -r requirements.txt
sudo systemctl restart painel-engenharia
```

### Backup

Os dados ficam todos no MariaDB (`painel_engenharia`) e as versões em `data/`:

```bash
mysqldump -u painel_app -p painel_engenharia | gzip > /backup/painel_engenharia_$(date +%F).sql.gz
tar czf /backup/painel_engenharia_data_$(date +%F).tgz -C /opt/painel-engenharia data
```

## Teste local (sem AD)

```bash
export DATABASE_URL=sqlite:////tmp/pe.db AUTH_MODE=dev COOKIE_SEGURO=0 ADMIN_USERS=felipe DATA_DIR=/tmp/pe-data
python -m app.publicar Painel_Engenharia_FA_Oliva_20.html
uvicorn app.main:app --port 8030
```

`AUTH_MODE=dev` aceita qualquer senha — **nunca usar no servidor**.
