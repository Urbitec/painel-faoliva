# Painel F A Oliva — guia para quem cria os painéis

O site da Engenharia agora roda no servidor da F A Oliva, com login pelo usuário
da rede. **Vocês podem continuar trabalhando exatamente como hoje**: montar os
painéis e mandar o arquivo único `Painel_Engenharia_FA_Oliva_XX.html` para a TI.
A TI publica e o site atualiza para todo mundo.

Para isso continuar funcionando sozinho, só peço que mantenham estes padrões
(são os que vocês já usam):

1. **Um HTML único** com o portal (tela de áreas) e os painéis compactados dentro,
   como na versão 20. Para criar um painel novo, é só incluir em `PANELS` e na
   área certa em `AREAS`, do mesmo jeito dos atuais.

2. **Guardar dados com IndexedDB**, como hoje (`indexedDB.open(...)`, `put`, `get`,
   `delete`). No servidor isso passa a ser salvo para todos automaticamente.
   - Usem um nome de banco próprio para cada painel novo (ex.: `faoliva-desenvolvimento`).
   - Não usem `localStorage` para dados que outras pessoas precisam ver
     (ele continua só no navegador de cada um).

3. **Login de administrador** no mesmo formato de hoje:
   `$('usuario').value.trim()===ADMIN_USER && $('senha').value===ADMIN_PASS`.
   No servidor esse login é trocado pelo acesso de Administrador daquele painel
   (Admin → Acessos do portal) — a pessoa nem vê a tela de senha.

4. **Planilha embutida no PPS:** quando a equipe estiver apontando pelo sistema,
   evitem mandar HTML com planilha PPS nova embutida — o PPS substitui os
   lançamentos do sistema pela planilha. A importação de planilha nova deve ser
   feita no próprio sistema, em **Base de dados → Importar planilha**.

5. (Opcional) Se um painel quiser atualizar sozinho quando outra pessoa salvar,
   pode criar uma função global `peAtualizar(info)`: ela é chamada com
   `{banco, store, chave}` quando os dados mudarem no servidor. Sem ela, aparece um
   aviso "Outra pessoa atualizou estes dados — Recarregar".

Bibliotecas externas (xlsx, html2canvas, jspdf do cdnjs) são servidas pelo próprio
servidor; podem continuar usando os mesmos links.

Dúvidas: TI.
