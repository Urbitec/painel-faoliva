/* pe-pos.js — ajustes que rodam depois do código de cada painel.
 * Hoje: Planejamento Semanal (PPS) recarrega sozinho quando outro usuário aponta. */
(function () {
  'use strict';
  if (!window.__PE) return;

  /* ---------- PPS ---------- */
  function ehPPS() {
    try { return typeof S === 'object' && S && 'k' in S && typeof idbGet === 'function' && typeof render === 'function' && typeof OBRAS === 'object'; }
    catch (e) { return false; }
  }
  if (ehPPS()) {
    var esperando = null;
    var ocupado = function () {
      var m = document.getElementById('modal');
      if (m && !m.classList.contains('hidden')) return true;
      var a = document.activeElement;
      return !!(a && /^(INPUT|SELECT|TEXTAREA)$/.test(a.tagName) && a.type !== 'button');
    };
    var recarregar = function (chave) {
      esperando = null;
      if (!S.k || chave !== 'base:' + S.k) return;
      if (ocupado()) { esperando = setTimeout(function () { recarregar(chave); }, 4000); return; }
      idbGet(S.k).then(function (v) {
        if (!v || !S.k || chave !== 'base:' + S.k) return;
        var o = S.k.split('|')[0], t = S.k.split('|')[1];
        if (!v.restricoes) v.restricoes = [];
        if (!v.locais) v.locais = { torres: [], pavs: 0, areas: {} };
        if (!v.locais.areas) v.locais.areas = {};
        v.obra = OBRAS[o].nome; v.tipo = t;
        var y = (document.getElementById('main') || document.scrollingElement || document.body).scrollTop;
        S.b = v; render();
        try { (document.getElementById('main') || document.scrollingElement).scrollTop = y; } catch (e) { }
        if (typeof toast === 'function') toast('Atualizado com lançamentos de outros usuários.');
      });
    };
    window.addEventListener('pe:remoto', function (ev) {
      var d = ev.detail;
      if (d.banco !== 'faoliva-pps') return;
      d.tratado = true;
      if (!S.k) return;               // tela de escolha de obra: nada aberto
      if (esperando) clearTimeout(esperando);
      recarregar(d.chave);
    });
  }
})();
