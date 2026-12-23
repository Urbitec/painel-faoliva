/* pe-shell.js — roda no portal (tela de áreas).
 * - busca cada painel no servidor em vez de abrir o que vinha dentro do HTML
 * - mostra o usuário logado, link de Admin e Sair
 * - desloga por inatividade */
(function () {
  'use strict';
  var PE = window.__PE;
  if (!PE) return;

  window.__peUnpack = async function (key) {
    var r = await fetch('/p/' + encodeURIComponent(key), { credentials: 'same-origin' });
    if (r.status === 401) { location.href = '/login?motivo=expirou'; throw new Error('sessão expirada'); }
    if (!r.ok) throw new Error('Painel indisponível (' + r.status + ')');
    return await r.text();
  };

  /* ---------- ícone da aba ---------- */
  if (!document.querySelector('link[rel~="icon"]')) {
    [['icon', '/favicon.ico'], ['apple-touch-icon', '/apple-touch-icon.png']].forEach(function (x) {
      var l = document.createElement('link'); l.rel = x[0]; l.href = x[1]; document.head.appendChild(l);
    });
  }

  /* ---------- usuário no topo ---------- */
  function chip() {
    var css = document.createElement('style');
    css.textContent =
      '.pe-user{display:flex;align-items:center;gap:10px;font-size:12px;color:#5F6670;white-space:nowrap}' +
      '.pe-user b{color:#262B31;font-weight:700}.pe-user .pf{font-size:11px;background:#F0F2F5;border-radius:999px;padding:2px 8px;font-weight:700;color:#3A4048}' +
      '.pe-user a{color:#D2003F;font-weight:700;text-decoration:none;border:1px solid #E3E6EA;border-radius:6px;padding:4px 10px;background:#fff}' +
      '.pe-user a:hover{border-color:#D2003F}' +
      '@media (max-width:820px){.pe-user .pf,.pe-user .nm{display:none}}';
    document.head.appendChild(css);
    var d = document.createElement('div'); d.className = 'pe-user';
    var nome = (PE.nome || PE.usuario).split(' ').slice(0, 2).join(' ');
    d.innerHTML = '<span class="nm"><b></b></span><span class="pf"></span>' + (PE.admin() || PE.verAdmin ? '<a href="/admin">Admin</a>' : '') + '<a href="/logout">Sair</a>';
    d.querySelector('b').textContent = nome; d.querySelector('.pf').textContent = PE.perfilNome; if (!PE.perfilNome) d.querySelector('.pf').remove();
    var head = document.querySelector('header .head');
    if (head) {
      var dt = head.querySelector('.date');
      var box = document.createElement('div'); box.style.cssText = 'display:flex;align-items:center;gap:18px';
      if (dt) { dt.parentNode.insertBefore(box, dt); box.appendChild(dt); } else head.appendChild(box);
      box.appendChild(d);
    } else {
      d.style.cssText = 'position:fixed;top:8px;right:12px;z-index:9999;background:#fff;padding:4px 8px;border-radius:8px';
      document.body.appendChild(d);
    }
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', chip); else chip();

  /* ---------- inatividade ---------- */
  var limite = (PE.inatividadeMin || 30) * 60000;
  var ultAtv = Date.now(), ultPing = Date.now();
  window.__peAtividade = function () {
    var agora = Date.now(); ultAtv = agora;
    if (agora - ultPing > 60000) {
      ultPing = agora;
      fetch('/api/ping', { method: 'POST', credentials: 'same-origin' }).then(function (r) { if (r.status === 401) location.href = '/login?motivo=expirou'; }).catch(function () { });
    }
  };
  ['pointerdown', 'keydown', 'touchstart', 'wheel'].forEach(function (t) { window.addEventListener(t, window.__peAtividade, { passive: true, capture: true }); });
  setInterval(function () {
    if (Date.now() - ultAtv < limite) return;
    var pend = false;
    document.querySelectorAll('iframe').forEach(function (f) { try { if (f.contentWindow.__peShim && f.contentWindow.__peShim.pendente()) pend = true; } catch (e) { } });
    if (pend) return;   // espera terminar de salvar
    location.href = '/logout?motivo=inatividade';
  }, 20000);
})();
