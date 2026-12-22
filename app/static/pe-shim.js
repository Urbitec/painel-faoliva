/* pe-shim.js — Painel F A Oliva
 *
 * Os painéis foram feitos para guardar os dados no IndexedDB do navegador.
 * Este arquivo troca esse IndexedDB por um que guarda no SERVIDOR, sem precisar
 * mudar o código dos painéis:
 *  - get  -> busca no servidor (sempre a versão mais nova)
 *  - put  -> manda só o que mudou (merge por campo: dois usuários apontando
 *            itens diferentes ao mesmo tempo não se apagam)
 *  - de tempos em tempos confere se outra pessoa alterou e avisa o painel
 *  - o login "Admin" dos painéis passa a usar o nível da pessoa neste painel (Admin > Acessos)
 */
(function () {
  'use strict';
  var PE = window.__PE;
  if (!PE) return;
  var SEP = '\u001f';
  var POLL_MS = 15000;

  /* ---------------- utilidades ---------------- */
  function irLogin() { try { (window.top || window).location.href = '/login?motivo=expirou'; } catch (e) { location.href = '/login?motivo=expirou'; } }
  function b64(buf) {
    var u = new Uint8Array(buf), s = '';
    for (var i = 0; i < u.length; i += 0x8000) s += String.fromCharCode.apply(null, u.subarray(i, i + 0x8000));
    return btoa(s);
  }
  function enc(v) {
    if (v === undefined || typeof v === 'function') return null;
    if (v === null || typeof v !== 'object') return (typeof v === 'number' && !isFinite(v)) ? null : v;
    if (v instanceof Date) return { $d: isNaN(v) ? null : v.toISOString() };
    if (v instanceof ArrayBuffer) return { $b: b64(v) };   // ex.: arquivo original anexado (Plano de Suprimentos)
    if (Array.isArray(v)) { var a = new Array(v.length); for (var i = 0; i < v.length; i++) a[i] = enc(v[i]); return a; }
    var o = {};
    for (var k in v) if (Object.prototype.hasOwnProperty.call(v, k)) { var x = v[k]; if (x === undefined || typeof x === 'function') continue; o[k] = enc(x); }
    return o;
  }
  function dec(v) {
    if (v === null || typeof v !== 'object') return v;
    if (Array.isArray(v)) { var a = new Array(v.length); for (var i = 0; i < v.length; i++) a[i] = dec(v[i]); return a; }
    var ks = Object.keys(v);
    if (ks.length === 1 && ks[0] === '$d') return v.$d === null ? new Date(NaN) : new Date(v.$d);
    if (ks.length === 1 && ks[0] === '$b' && typeof v.$b === 'string') return Uint8Array.from(atob(v.$b), function (c) { return c.charCodeAt(0); }).buffer;
    var o = {}; for (var j = 0; j < ks.length; j++) o[ks[j]] = dec(v[ks[j]]); return o;
  }
  function igual(a, b) {
    if (a === b) return true;
    if (a === null || b === null || typeof a !== 'object' || typeof b !== 'object') return false;
    var aa = Array.isArray(a); if (aa !== Array.isArray(b)) return false;
    if (aa) { if (a.length !== b.length) return false; for (var i = 0; i < a.length; i++) if (!igual(a[i], b[i])) return false; return true; }
    var ka = Object.keys(a); if (ka.length !== Object.keys(b).length) return false;
    for (var j = 0; j < ka.length; j++) { var k = ka[j]; if (!Object.prototype.hasOwnProperty.call(b, k) || !igual(a[k], b[k])) return false; }
    return true;
  }
  /* diferença entre o que o painel tinha (a) e o que tem agora (b) */
  function diff(a, b, p, ops) {
    if (a === b) return;
    var oa = a !== null && typeof a === 'object', ob = b !== null && typeof b === 'object';
    if (oa && ob && Array.isArray(a) === Array.isArray(b)) {
      if (Array.isArray(a)) {
        if (a.length === b.length) { for (var i = 0; i < a.length; i++) diff(a[i], b[i], p.concat([i]), ops); return; }
        if (b.length > a.length) {
          var prefixo = true; for (var j = 0; j < a.length; j++) if (!igual(a[j], b[j])) { prefixo = false; break; }
          if (prefixo) { ops.push({ o: 'a', p: p, v: b.slice(a.length) }); return; }
        }
        ops.push({ o: 's', p: p, v: b }); return;
      }
      var k;
      for (k in a) if (Object.prototype.hasOwnProperty.call(a, k) && !Object.prototype.hasOwnProperty.call(b, k)) ops.push({ o: 'd', p: p.concat([k]) });
      for (k in b) if (Object.prototype.hasOwnProperty.call(b, k)) {
        if (Object.prototype.hasOwnProperty.call(a, k)) diff(a[k], b[k], p.concat([k]), ops);
        else ops.push({ o: 's', p: p.concat([k]), v: b[k] });
      }
      return;
    }
    if (!oa && !ob && a === b) return;
    ops.push({ o: 's', p: p, v: b });
  }
  function qs(o) { return Object.keys(o).map(function (k) { return encodeURIComponent(k) + '=' + encodeURIComponent(o[k]); }).join('&'); }
  async function api(metodo, url, corpo) {
    var op = { method: metodo, headers: {}, credentials: 'same-origin' };
    if (corpo !== undefined) {
      var txt = JSON.stringify(corpo);
      op.headers['Content-Type'] = 'application/json';
      if (txt.length > 60000 && window.CompressionStream) {
        op.body = await new Response(new Blob([txt]).stream().pipeThrough(new CompressionStream('gzip'))).arrayBuffer();
        op.headers['Content-Encoding'] = 'gzip';
      } else op.body = txt;
    }
    var r = await fetch(url, op);
    if (r.status === 401) { irLogin(); throw Object.assign(new Error('sessão expirada'), { status: 401 }); }
    var d = null; try { d = await r.json(); } catch (e) { }
    if (!r.ok) throw Object.assign(new Error((d && d.detail) || ('erro ' + r.status)), { status: r.status });
    return d;
  }

  /* ---------------- aviso de status (canto da tela) ---------------- */
  var pill = null, pillT = null, banner = null;
  function status(txt, tipo, ms) {
    if (!document.body) return;
    if (!pill) {
      pill = document.createElement('div');
      pill.style.cssText = 'position:fixed;right:12px;bottom:12px;z-index:2147483000;font:600 12px "Segoe UI",Roboto,Arial,sans-serif;padding:6px 12px;border-radius:999px;box-shadow:0 4px 14px rgba(0,0,0,.15);transition:opacity .3s;pointer-events:none';
      document.body.appendChild(pill);
    }
    var cor = { ok: ['#E7F4EC', '#1F7A3E'], info: ['#EEF1F5', '#3A4048'], erro: ['#FCE8EE', '#A80032'] }[tipo || 'info'];
    pill.style.background = cor[0]; pill.style.color = cor[1]; pill.textContent = txt; pill.style.opacity = '1';
    clearTimeout(pillT); if (ms) pillT = setTimeout(function () { pill.style.opacity = '0'; }, ms);
  }
  function avisoAtualizacao() {
    if (banner || !document.body) return;
    banner = document.createElement('div');
    banner.style.cssText = 'position:fixed;left:50%;top:10px;transform:translateX(-50%);z-index:2147483000;background:#262B31;color:#fff;font:600 12.5px "Segoe UI",Roboto,Arial,sans-serif;padding:8px 10px 8px 14px;border-radius:8px;box-shadow:0 6px 20px rgba(0,0,0,.25);display:flex;gap:10px;align-items:center';
    banner.innerHTML = '<span>Outra pessoa atualizou estes dados.</span>';
    var b = document.createElement('button'); b.textContent = 'Recarregar';
    b.style.cssText = 'background:#D2003F;color:#fff;border:0;border-radius:6px;padding:5px 10px;font:inherit;cursor:pointer';
    b.onclick = function () { location.reload(); };
    banner.appendChild(b); document.body.appendChild(banner);
  }

  /* ---------------- estado por chave ---------------- */
  var E = {};            // chave completa -> {banco,store,chave,shadow,ver,latest,dirty,inflight,carregado,bloqueado,remoto}
  var bancosLidos = {};
  var avisouLeitura = {};
  function ent(banco, store, chave) {
    var K = banco + SEP + store + SEP + chave;
    return E[K] || (E[K] = { K: K, banco: banco, store: store, chave: chave, shadow: undefined, ver: 0, latest: undefined, dirty: false, inflight: false, carregado: false, bloqueado: false, espera: 0 });
  }
  function pendente() { for (var K in E) if (E[K].dirty || E[K].inflight) return true; return false; }

  async function lerServidor(e) {
    var ultimoErro;
    for (var t = 0; t < 3; t++) {
      try {
        var d = await api('GET', '/api/kv?' + qs({ banco: e.banco, store: e.store, chave: e.chave }));
        e.shadow = d.valor === null ? undefined : d.valor; e.ver = d.versao; e.carregado = true; e.bloqueado = false; e.remoto = false;
        if (!e.dirty && !e.inflight) e.latest = e.shadow;   // não perde o que foi gravado enquanto buscava
        return e.latest;
      } catch (err) {
        ultimoErro = err; if (err.status === 401 || err.status === 403) break;
        await new Promise(function (r) { setTimeout(r, 800 * (t + 1)); });
      }
    }
    e.bloqueado = true;  // sem saber o que tem no servidor não deixamos gravar (evita sobrescrever)
    status('Sem conexão com o servidor — recarregue a página', 'erro');
    throw ultimoErro;
  }

  async function obter(banco, store, chave) {
    bancosLidos[banco] = 1;
    var e = ent(banco, store, chave);
    if (e.dirty || e.inflight) return dec(e.latest);
    return dec(await lerServidor(e));
  }

  function gravarLocal(banco, store, chave, valor) {
    var e = ent(banco, store, chave);
    e.latest = enc(valor); e.dirty = true;
    agendar(e, 50);
  }

  function agendar(e, ms) { clearTimeout(e.t); e.t = setTimeout(function () { enviar(e); }, ms); }

  async function enviar(e) {
    if (e.inflight || !e.dirty) return;
    if (!PE.podeGravar(e.banco)) {
      e.dirty = false;
      if (PE.avisarLeitura && !avisouLeitura[e.banco]) {
        avisouLeitura[e.banco] = 1; status('Seu acesso a este painel é somente leitura: alterações não são salvas', 'erro', 6000);
      }
      return;
    }
    if (!e.carregado) {    // painel gravou sem ter lido antes: busca o que existe para comparar
      try { await lerServidor(e); } catch (err) { agendar(e, 10000); return; }
    }
    if (e.bloqueado) return;
    var ops = []; diff(e.shadow, e.latest, [], ops);
    if (!ops.length) { e.dirty = false; return; }
    var enviado = e.latest;
    e.inflight = true; e.dirty = false;
    status('Salvando…', 'info');
    try {
      var r = await api('PUT', '/api/kv', { banco: e.banco, store: e.store, chave: e.chave, base_versao: e.ver, ops: ops });
      e.shadow = enviado; e.ver = r.versao; e.espera = 0;
      if (r.outros) e.remoto = true;
      status('✓ Salvo no servidor', 'ok', 2500);
    } catch (err) {
      if (err.status === 403) { status(err.message, 'erro', 7000); }
      else if (err.status === 400) { status('Erro ao salvar: ' + err.message, 'erro', 8000); }
      else if (err.status !== 401) {
        e.dirty = true; e.espera = Math.min((e.espera || 2500) * 2, 30000);
        status('Sem conexão — tentando salvar de novo…', 'erro');
        agendar(e, e.espera);
      }
    } finally {
      e.inflight = false;
      if (e.dirty) agendar(e, e.espera || 50);
    }
  }

  async function apagar(banco, store, chave) {
    var e = ent(banco, store, chave);
    e.latest = undefined; e.dirty = false;
    if (!PE.admin()) return;   // só o admin apaga no servidor
    try { await api('DELETE', '/api/kv?' + qs({ banco: banco, store: store, chave: chave })); e.shadow = undefined; e.ver = 0; e.carregado = true; }
    catch (err) { status('Não foi possível apagar no servidor: ' + err.message, 'erro', 6000); }
  }

  /* ---------------- outros usuários alteraram? ---------------- */
  async function conferir() {
    if (document.hidden) return;
    var bs = Object.keys(bancosLidos); if (!bs.length) return;
    var v; try { v = await api('GET', '/api/kv/versoes?' + qs({ bancos: bs.join(',') })); } catch (e) { return; }
    for (var K in E) {
      var e = E[K]; if (!e.carregado || e.dirty || e.inflight) continue;
      var sv = v[K]; if (sv === undefined) continue;
      if (sv !== e.ver || e.remoto) {
        e.remoto = false; e.ver = sv;      // não mexe no shadow: o painel ainda tem os dados antigos
        var info = { banco: e.banco, store: e.store, chave: e.chave, tratado: false };
        try { if (typeof window.peAtualizar === 'function') { window.peAtualizar(info); info.tratado = true; } } catch (x) { console.error(x); }
        try { window.dispatchEvent(new CustomEvent('pe:remoto', { detail: info })); } catch (x) { console.error(x); }
        if (!info.tratado) avisoAtualizacao();
      }
    }
  }
  setInterval(conferir, POLL_MS);
  document.addEventListener('visibilitychange', function () { if (!document.hidden) conferir(); });
  window.addEventListener('beforeunload', function (ev) { if (pendente()) { ev.preventDefault(); ev.returnValue = ''; } });

  /* ---------------- IndexedDB "falso" ---------------- */
  function Alvo() { this._l = {}; }
  Alvo.prototype.addEventListener = function (t, f) { (this._l[t] = this._l[t] || []).push(f); };
  Alvo.prototype.removeEventListener = function (t, f) { var l = this._l[t]; if (l) this._l[t] = l.filter(function (x) { return x !== f; }); };
  function disparar(alvo, tipo, extra) {
    var ev = { type: tipo, target: alvo, currentTarget: alvo, preventDefault: function () { }, stopPropagation: function () { } };
    if (extra) for (var k in extra) ev[k] = extra[k];
    var h = alvo['on' + tipo];
    try { if (typeof h === 'function') h.call(alvo, ev); } catch (e) { console.error(e); }
    (alvo._l[tipo] || []).slice().forEach(function (f) { try { f.call(alvo, ev); } catch (e) { console.error(e); } });
  }
  function Req(src, tx) { Alvo.call(this); this.result = undefined; this.error = null; this.readyState = 'pending'; this.source = src || null; this.transaction = tx || null; this.onsuccess = null; this.onerror = null; }
  Req.prototype = Object.create(Alvo.prototype);

  function Tx(db, nomes, modo) { Alvo.call(this); this.db = db; this.mode = modo || 'readonly'; this._p = 0; this._fim = false; this.error = null; this.oncomplete = null; this.onerror = null; this.onabort = null; var t = this; this.objectStoreNames = lista([].concat(nomes || [])); setTimeout(function () { t._checar(); }, 0); }
  Tx.prototype = Object.create(Alvo.prototype);
  Tx.prototype.objectStore = function (n) { return new Store(this.db, n, this); };
  Tx.prototype.abort = function () { this._fim = true; disparar(this, 'abort'); };
  Tx.prototype.commit = function () { };
  Tx.prototype._checar = function () { var t = this; if (t._p === 0 && !t._fim) { t._fim = true; setTimeout(function () { disparar(t, 'complete'); }, 0); } };
  Tx.prototype._req = function (src, fn) {
    var t = this, r = new Req(src, t); t._p++;
    Promise.resolve().then(fn).then(function (res) {
      r.result = res; r.readyState = 'done'; disparar(r, 'success');
    }, function (err) {
      r.error = err || new Error('erro'); r.readyState = 'done'; disparar(r, 'error'); t.error = r.error; disparar(t, 'error');
    }).then(function () { t._p--; t._checar(); });
    return r;
  };

  function Store(db, nome, tx) { this.name = nome; this._db = db; this.transaction = tx; this.keyPath = null; this.autoIncrement = false; this.indexNames = lista([]); }
  function chaveStr(k) { return typeof k === 'string' ? k : JSON.stringify(k); }
  Store.prototype._tx = function () { return this.transaction || new Tx(this._db, [this.name], 'readwrite'); };
  Store.prototype.get = function (k) { var s = this; return s._tx()._req(s, function () { return obter(s._db.name, s.name, chaveStr(k)); }); };
  Store.prototype.put = function (v, k) { var s = this; var key = chaveStr(k); gravarLocal(s._db.name, s.name, key, v); return s._tx()._req(s, function () { return k; }); };
  Store.prototype.add = Store.prototype.put;
  Store.prototype['delete'] = function (k) { var s = this; return s._tx()._req(s, function () { return apagar(s._db.name, s.name, chaveStr(k)); }); };
  Store.prototype.clear = function () { var s = this; return s._tx()._req(s, function () { return undefined; }); };
  Store.prototype.count = function () { return this._tx()._req(this, function () { return 0; }); };
  Store.prototype.getAll = function () { return this._tx()._req(this, function () { return []; }); };
  Store.prototype.getAllKeys = Store.prototype.getAll;
  Store.prototype.openCursor = function () { return this._tx()._req(this, function () { return null; }); };
  Store.prototype.openKeyCursor = Store.prototype.openCursor;
  Store.prototype.createIndex = function () { return {}; };
  Store.prototype.index = function () { return this; };

  function lista(arr) { return { length: arr.length, contains: function () { return true; }, item: function (i) { return arr[i] || null; } }; }
  function DB(nome, versao) { Alvo.call(this); this.name = nome; this.version = versao || 1; this.objectStoreNames = lista([]); this.onversionchange = null; this.onclose = null; }
  DB.prototype = Object.create(Alvo.prototype);
  DB.prototype.createObjectStore = function (n) { return new Store(this, n, null); };
  DB.prototype.deleteObjectStore = function () { };
  DB.prototype.transaction = function (n, m) { return new Tx(this, n, m); };
  DB.prototype.close = function () { };

  var abertos = {};
  var fake = {
    open: function (nome, versao) {
      var r = new Req(null, null); r.onupgradeneeded = null; r.onblocked = null;
      setTimeout(function () {
        var db = new DB(nome, versao); r.result = db;
        if (!abertos[nome]) {
          abertos[nome] = 1; r.transaction = new Tx(db, [], 'versionchange');
          disparar(r, 'upgradeneeded', { oldVersion: 0, newVersion: versao || 1 });
          r.transaction = null;
        }
        r.readyState = 'done'; disparar(r, 'success');
      }, 0);
      return r;
    },
    deleteDatabase: function () { var r = new Req(null, null); setTimeout(function () { r.readyState = 'done'; disparar(r, 'success'); }, 0); return r; },
    databases: function () { return Promise.resolve([]); },
    cmp: function (a, b) { return a < b ? -1 : a > b ? 1 : 0; }
  };
  try { Object.defineProperty(window, 'indexedDB', { configurable: true, enumerable: true, get: function () { return fake; } }); }
  catch (e) { window.indexedDB = fake; }

  /* ---------------- login "Admin" dos painéis -> nível da pessoa no painel ---------------- */
  var vistos = new WeakMap();
  function visivel(el) { return !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length); }
  function tratarLogins() {
    var ins = document.querySelectorAll('input[type=password]');
    for (var i = 0; i < ins.length; i++) {
      var pw = ins[i], vis = visivel(pw), antes = vistos.get(pw);
      vistos.set(pw, vis);
      if (!vis || antes === true) continue;
      var form = pw.closest('form') || pw.parentElement;
      if (PE.admin()) {
        var us = form.querySelector('input[type=text],input:not([type])');
        if (us) us.value = PE.usuario;
        pw.value = 'ad';
        if (form.tagName === 'FORM') { if (form.requestSubmit) form.requestSubmit(); else form.dispatchEvent(new Event('submit', { cancelable: true })); }
        else { var bt = form.querySelector('button'); if (bt) bt.click(); }
      } else if (!form.getAttribute('data-pe')) {
        form.setAttribute('data-pe', '1');
        var aviso = document.createElement('div');
        aviso.style.cssText = 'padding:12px 14px;border-radius:8px;background:#FFF3DC;color:#8A5A00;font:600 13px "Segoe UI",Roboto,Arial,sans-serif;line-height:1.5';
        aviso.textContent = 'Esta área é só para quem é Administrador deste painel. Se precisar de acesso, fale com a TI.';
        form.style.display = 'none'; form.parentNode.insertBefore(aviso, form);
      }
    }
  }
  var agendado = false;
  function observar() {
    tratarLogins();
    new MutationObserver(function () { if (agendado) return; agendado = true; requestAnimationFrame(function () { agendado = false; tratarLogins(); }); })
      .observe(document.documentElement, { subtree: true, childList: true, attributes: true, attributeFilter: ['class', 'style', 'hidden'] });
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', observar); else observar();

  /* ---------------- atividade (para o logout por inatividade) ---------------- */
  var ultAtv = 0;
  function atividade() {
    var agora = Date.now(); if (agora - ultAtv < 5000) return; ultAtv = agora;
    try { if (window.parent && window.parent !== window && window.parent.__peAtividade) { window.parent.__peAtividade(); return; } } catch (e) { }
    if (window.__peAtividade) window.__peAtividade();
  }
  ['pointerdown', 'keydown', 'touchstart', 'wheel'].forEach(function (t) { window.addEventListener(t, atividade, { passive: true, capture: true }); });

  window.__peShim = { estado: E, conferir: conferir, pendente: pendente };
})();
