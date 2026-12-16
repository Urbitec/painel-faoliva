/**
 * Painel Engenharia — envio dos alertas do Plano de Suprimentos.
 *
 * Como publicar (uma vez):
 *  1. script.google.com → Novo projeto → nome "Painel Engenharia - Alertas" → cole este código.
 *  2. Configurações do projeto (engrenagem) → Propriedades do script → adicionar:
 *       TOKEN = (o mesmo valor de ALERTAS_TOKEN do .env do servidor)
 *  3. Implantar → Nova implantação → tipo "App da Web":
 *       Executar como: Eu  |  Quem pode acessar: Qualquer pessoa
 *     Autorize o envio de e-mails e copie a URL que termina em /exec → ALERTAS_URL no .env.
 *  4. Rode a função "teste" uma vez pelo editor para conferir que o e-mail chega.
 *
 * Os e-mails saem da conta que publicou o script. Mudou o código? Implantar → Gerenciar implantações →
 * editar → Nova versão (a URL continua a mesma).
 */
function doPost(e) {
  var d;
  try { d = JSON.parse(e.postData.contents); } catch (err) { return json_({ ok: false, erro: 'JSON inválido' }); }
  var token = PropertiesService.getScriptProperties().getProperty('TOKEN');
  if (!token || d.token !== token) return json_({ ok: false, erro: 'token inválido' });

  var resultados = (d.emails || []).map(function (m) {
    try {
      var op = { to: m.para, subject: m.assunto, body: m.texto, htmlBody: m.html, name: m.nome || 'Plano de Suprimentos' };
      if (m.cc) op.cc = m.cc;
      MailApp.sendEmail(op);
      return { ok: true };
    } catch (err) {
      return { ok: false, erro: String(err && err.message || err) };
    }
  });
  return json_({ ok: true, resultados: resultados, cota: MailApp.getRemainingDailyQuota() });
}

function json_(o) {
  return ContentService.createTextOutput(JSON.stringify(o)).setMimeType(ContentService.MimeType.JSON);
}

/** Rode pelo editor para testar: manda um e-mail para você mesmo. */
function teste() {
  MailApp.sendEmail(Session.getActiveUser().getEmail(), 'Teste · Plano de Suprimentos', 'Se chegou, o script está funcionando.');
}
