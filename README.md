# Painel F A Oliva

Portal dos painéis da Engenharia (Orçamento/Custo, Planejamento, Suprimentos…) com
login do AD, acesso por módulo e os dados guardados no servidor.

## Como funciona (resumo)

O pessoal da Engenharia continua montando os painéis do jeito deles, agora **um arquivo por
área**, e manda para a TI. A TI publica no servidor (`python -m app.publicar <area> arquivo.html`)
e só aquela área muda. O servidor:

1. separa cada painel que vem dentro do HTML;
2. troca o armazenamento do navegador (IndexedDB) pelo **servidor** — todo mundo vê
   os mesmos dados, e o apontamento feito no celular aparece para todos;
3. troca o login fixo `Admin / orçamento` dos painéis pelo **nível da pessoa naquele painel** (Admin → Acessos);
4. guarda a versão de cada painel — se algo der errado, volta só aquele painel com um clique.

Gravação é por campo (merge): dois encarregados apontando itens diferentes ao mesmo
tempo não apagam um ao outro. Quem está com o PPS aberto recebe os lançamentos dos
outros em até ~15 s. Toda gravação fica em **Admin → Atividade** (quem, quando, o quê).

### PPS: backup das semanas congeladas

No PPS, **❄ Congelar** grava o plano da reunião dentro da semana; **Descongelar** apaga esse
plano. Por isso o servidor guarda uma cópia de cada congelamento (tabela `pps_congelados`),
no momento em que a base é gravada — não depende do código do painel, então continua
funcionando quando a Engenharia mandar um HTML novo. A cópia nunca é apagada.

No PPS, a aba **❄ Congelados** (ou o botão **❄ Ver congelados** ao lado do Congelar) lista
todas as semanas congeladas: quando, por quem e a situação (valendo / descongelada /
congelada de novo). **← Voltar para a planilha atual** volta para a Planilha.

**Backup completo / restauração.** Cada congelamento guarda também o **PPS inteiro** da obra
naquele momento (todas as semanas e meses, apontamentos, restrições, cadastro, locais).
**Abrir** mostra o PPS como estava, em todas as abas, só para ver (nada é gravado). Dali o
administrador pode **↺ Restaurar este backup**: o PPS volta inteiro para aquele momento. Antes,
o estado atual é guardado em **Restaurações** (fim da aba ❄ Congelados), de onde dá para ver e
desfazer. **Plano da semana** mostra só o plano congelado comparado com a planilha de hoje (com Excel).
Congelamentos feitos antes do backup completo são remontados pelo histórico de gravações; se
não der para montar com certeza, aparecem como "Só o plano".

Semanas que já estavam congeladas antes desta função existir são registradas na primeira vez
que alguém abre a aba (o autor vem do histórico em Admin → Atividade, quando houver).

### Perfis

| Perfil | Pode |
|---|---|
| Somente leitura | ver todos os painéis (padrão do 1º acesso) |
| Planejamento / Apontamento | lançar no PPS (plano, apontamento, restrições) |
| Administrador | atualizar a base de todos os painéis, cadastro do PPS, tela Admin |

Em **Admin → Quem pode editar** dá para liberar outros painéis para o perfil
Planejamento / Apontamento.

### Ocultar um painel

Em **Admin → Versões**, o botão **Ocultar** tira o painel do portal enquanto a área atualiza
os dados. Painel oculto: some da tela inicial, da área e do "Ir para" para quem não é
Administrador, e o endereço direto (`/p/<painel>`) responde "não encontrado". Administradores
continuam vendo e abrindo, com a etiqueta **oculto**. **Mostrar para todos** libera de novo.
Fica registrado quem ocultou e quando (passe o mouse na etiqueta).

## Estrutura

```
app/
  main.py        rotas (páginas, login, API dos dados, admin)
  auth.py        login no AD (ldap3; fora de Admin > Acessos entra só leitura) + sessão com inatividade
  acessos.py     módulos da planilha de acessos e o nível de cada pessoa em cada um
  kv.py          dados dos painéis: merge por campo + histórico
  congelados.py  PPS: backup de cada semana congelada + PPS inteiro, restaurar/desfazer (aba ❄ Congelados)
  bundle.py      ajustes no HTML de cada painel (dados no servidor, login pelo portal, bibliotecas locais)
  db.py          tabelas (criadas sozinhas na 1ª subida)
  areas.py       as áreas do portal (nome, cor, descrição)
  modulos.py     versões por painel: publicar por área, voltar versão, portal, migração
  publicar.py    publicar o arquivo de uma área:  python -m app.publicar <area> arquivo.html
  publicar_painel.py  atalho para painel avulso (ex.: pps) a partir de paineis/
  ti.py          importa a base do painel Custos de TI (planilha do n8n/MEGA)
  exportar.py    gera o arquivo de uma área para a Engenharia alterar
paineis/
  pps.html       PPS mantido pela TI (publicar com app.publicar_painel)
  ti.html        Custos de TI, também mantido pela TI
  ti_indicadores.html  Indicadores de TI (TI × receita, crescimento, concentração…), mesma base
  static/
    pe-shim.js   roda dentro de cada painel: IndexedDB -> servidor, login admin -> nível no painel
    pe-pos.js    ajustes pós-painel (PPS: recarrega com lançamentos de outros, aba ❄ Congelados)
    pe-shell.js  roda no portal: busca painéis, usuário/sair, inatividade
    portal.html  tela de áreas (montada com /api/portal)
    login.html, admin.html, base.css (estilo comum), vendor/ (xlsx, html2canvas, jspdf locais)
deploy/painel-faoliva.service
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
sudo mkdir -p /opt/painel-faoliva && sudo chown master:master /opt/painel-faoliva
cd /opt/painel-faoliva
#    (copiar o conteúdo deste pacote para cá, ou git clone do repositório)
python3 -m venv venv
venv/bin/pip install -r requirements.txt

# 3) configuração
cp .env.example .env
python3 -c "import secrets;print(secrets.token_hex(32))"   # cola em SECRET_KEY (obrigatório: sem ela o serviço não sobe)
nano .env      # senha do banco, LDAP_*
venv/bin/python -m app.acessos carregar deploy/acessos_planilha.csv   # quem entra e o que pode (Master abre o Admin)

# 4) primeira versão dos painéis
for a in orcamento planejamento suprimentos desenvolvimento; do venv/bin/python -m app.publicar $a ~/Desktop/Painel_Engenharia_FA_Oliva_20.html; done

# 5) serviço
sudo cp deploy/painel-faoliva.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now painel-faoliva
sudo systemctl status painel-faoliva
journalctl -u painel-faoliva -f      # logs
```

### Teste antes do domínio

Com `COOKIE_SEGURO=0` no `.env` dá para entrar por `http://IP-DO-FAO1APP01:8030`.
Depois de colocar no Nginx Proxy Manager, volte para `COOKIE_SEGURO=1` e reinicie.

### Nginx Proxy Manager

- Domínio sugerido: `painelfaoliva.faoliva.com.br` (cadastrar no DNS) →
  `http://IP-DO-FAO1APP01:8030`, com Let's Encrypt e *Force SSL*.
- O HTML publicado tem ~5 MB. Se o upload em Admin der erro 413, em **Advanced** coloque
  `client_max_body_size 50m;`
- Se o sistema não deve ficar aberto para a internet, use uma *Access List* só com a rede
  interna/VPN (como foi feito no facilities).

### Atualizar os painéis (por área)

Cada **área** tem os seus painéis, e cada **painel** tem versões próprias. A Engenharia manda o
arquivo de uma área para a TI, e só a TI publica, no servidor:

```bash
cd /opt/painel-faoliva
venv/bin/python -m app.publicar planejamento "/caminho/arquivo.html"            # só Planejamento muda
venv/bin/python -m app.publicar planejamento "/caminho/arquivo.html" --simular  # mostra o que mudaria
```

Áreas: `orcamento`, `planejamento`, `suprimentos`, `maoobra`, `desenvolvimento`, `ti` (definidas em `app/areas.py`).

- O arquivo pode ser o portal da Engenharia (completo ou só com a área) ou um painel avulso
  (`--painel KEY`). Painel de outra área que vier junto é **ignorado**.
- Painel igual ao que está no ar não ganha versão nova.
- Painel novo numa área (ex.: o primeiro de Desenvolvimento) aparece sozinho no portal.
- O PPS com as melhorias da TI fica em `paineis/pps.html` e é publicado com
  `venv/bin/python -m app.publicar_painel pps paineis/pps.html`. Se a Engenharia mandar um arquivo
  de Planejamento com o PPS antigo dentro, publique com `--painel plan` para trocar só o outro painel.
- Para voltar a versão de **um** painel: **Admin → Versões** → Histórico → Colocar no ar.
- **Tirar um painel do ar** (ex.: a Engenharia juntou dois painéis num só):
  `venv/bin/python -m app.retirar_painel controle`. Dados e histórico ficam; para voltar,
  Admin → Versões → Histórico → Colocar no ar.
- **Mandar uma área para a Engenharia alterar** (ex.: Planejamento para o Vinicius):
  `venv/bin/python -m app.exportar planejamento "$(xdg-user-dir DESKTOP)"` ou **Admin → Versões →
  Baixar arquivo da área**. Sai no formato de portal deles, só com os painéis da área, na versão no
  ar e sem os ajustes do servidor (abre direto no computador). Quando voltar alterado, publique com
  `app.publicar planejamento`.

Na primeira subida desta versão, a versão geral que estava no ar vira a v1 de cada painel
(automático). Os arquivos ficam em `data/paineis/<painel>/<n>.html`.

O portal (tela "Escolha uma área") é montado pelo servidor (`app/static/portal.html`) a partir
dos painéis publicados.

### Alertas por e-mail do Plano de Suprimentos

Todo dia às 7h (`deploy/painel-alertas.timer`) o servidor lê a base do Plano de Suprimentos e avisa
os responsáveis (e-mail cadastrado no painel em Base de dados → Responsáveis e e-mails):

| Aviso | Quando | Para de sair quando |
|---|---|---|
| Início do processo | 5 dias antes e no dia | tem Início real ou Compra real |
| Necessidade de compra | 5 dias antes e no dia | tem Compra real |
| Necessidade obra | 10 dias antes | tem Compra real |

Datas calculadas como no painel: Neces. compra = Neces. obra − Lead time; Início processo =
Neces. compra − Solicitação + compra. Item fora do quadro e obra concluída não geram aviso.
Cada aviso sai uma vez só (tabela `alertas_suprimentos`). Se o servidor ficou desligado, a rotina
recupera até 7 dias, mas só avisa evento que ainda não passou.

O e-mail sai por um Apps Script (`deploy/alertas-apps-script.gs`, instruções no próprio arquivo).
Configuração no `.env` (`ALERTAS_*`, ver `.env.example`). Com `ALERTAS_REDIRECIONAR` preenchido
tudo vai para esse e-mail (modo teste).

```bash
venv/bin/python -m app.alertas --simular                    # o que sairia hoje, sem enviar
venv/bin/python -m app.alertas --simular --dia 2027-01-04   # o que sairia num dia
venv/bin/python -m app.alertas                              # roda de verdade (o timer faz isso)
sudo cp deploy/painel-alertas.service deploy/painel-alertas.timer /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now painel-alertas.timer
journalctl -u painel-alertas -n 50                          # log das execuções
```

Tela **Admin → Alertas por e-mail**: próximos 15 dias, quem está sem e-mail, enviados e "Rodar agora".

### Comercial (Vendas)

A planilha do Comercial é **privada** (sem link público). O n8n, que já tem acesso ao Google, lê a planilha e manda
as linhas para `POST /api/comercial/receber` com o cabeçalho `X-Painel-Token: <COMERCIAL_TOKEN do .env>`; corpo
`[{"coluna": valor, ...}, ...]`. Mande só as colunas que o painel usa. Sem `COMERCIAL_TOKEN` a rota fica desligada.
A base fica no banco `faoliva-comercial`, que só abre para quem tem Comercial (e Diretoria). Se vierem menos de 90%
das linhas que a base já tem, nada muda (`?forcar=1` aceita).

Painel `paineis/vendas.html` (colunas Empreendimento, Bloco, Unidade, Medida Apt, Status, Data Lancamento, Data Base, Situacao):

```bash
venv/bin/python -m app.publicar comercial paineis/vendas.html --painel vendas
```

### Custos e Indicadores de TI

O n8n puxa as notas do MEGA para uma planilha Google. De hora em hora (`deploy/painel-ti.timer`) o servidor
lê essa planilha (`TI_PLANILHA_URL` no `.env`, formato CSV) e grava só o que mudou; os dois painéis da área TI leem do servidor.
Se a planilha vier com menos de 90% das linhas que a base já tem, nada é alterado (o n8n pode estar no meio da escrita).

A receita bruta (em IGP) vem de outra aba da mesma planilha (`TI_RECEITA_URL`, o mesmo link com o `gid` dessa aba),
importada junto: 1ª linha `Ano | Jan | Fev | ... | Dez`, uma linha por ano. O índice TI ÷ receita só considera
meses com receita lançada. Aba vazia não apaga a receita que já está no painel.

```bash
venv/bin/python -m app.ti                                             # importa agora (--forcar aceita planilha que encolheu)
venv/bin/python -m app.publicar ti paineis/ti.html --painel ti        # publica o painel de custos
venv/bin/python -m app.publicar ti paineis/ti_indicadores.html --painel ti_indicadores   # e o de indicadores
sudo cp deploy/painel-ti.service deploy/painel-ti.timer /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now painel-ti.timer
journalctl -u painel-ti -n 20                                         # log das importações
venv/bin/python -m tests.test_ti                                      # teste da importação
```

### Atualizar o código (este sistema)

```bash
cd /opt/painel-faoliva && cp -r app app_old_$(date +%F)   # backup
# copiar os arquivos novos / git pull
venv/bin/pip install -r requirements.txt
sudo systemctl restart painel-faoliva
```

### Backup

Os dados ficam todos no MariaDB (`painel_engenharia`) e as versões em `data/`:

```bash
mysqldump -u painel_app -p painel_engenharia | gzip > /backup/painel_engenharia_$(date +%F).sql.gz
tar czf /backup/painel_engenharia_data_$(date +%F).tgz -C /opt/painel-faoliva data
```

## Teste local

```bash
export DATABASE_URL=sqlite:////tmp/pe.db AUTH_MODE=dev COOKIE_SEGURO=0 DATA_DIR=/tmp/pe-data
python -m app.acessos carregar deploy/acessos_planilha.csv
for a in orcamento planejamento suprimentos; do python -m app.publicar $a Painel_Engenharia_FA_Oliva_20.html; done
uvicorn app.main:app --port 8030
```

`AUTH_MODE=dev` aceita qualquer senha para quem está em Acessos — **nunca usar no servidor**.
