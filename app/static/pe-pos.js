/* pe-pos.js — ajustes que rodam depois do código de cada painel.
 * Planejamento Semanal (PPS):
 *  - recarrega sozinho quando outro usuário aponta;
 *  - aba "❄ Congelados": backup de todas as semanas congeladas (guardado pelo servidor). */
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

  /* ---------- PPS: aba "❄ Congelados" ----------
   * O servidor guarda uma cópia de cada congelamento (ver app/congelados.py).
   * Aqui só mostramos: lista de todas as semanas congeladas e o plano de cada uma,
   * comparado com o que está na planilha hoje. */
  if (ehPPS()) (function () {
    var CG = { on: false, view: 'lista', id: null, lista: null, chaveLista: null, det: {}, comparar: true, carregando: false, erro: '' };
    var $ = function (id) { return document.getElementById(id); };
    var DIAS = ['Seg', 'Ter', 'Qua', 'Qui', 'Sex'];
    var e = function (x) { return String(x == null ? '' : x).replace(/[&<>"]/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]; }); };
    var dataHora = function (s) { if (!s) return '—'; var d = new Date(s); return isNaN(d) ? '—' : d.toLocaleString('pt-BR', { day: '2-digit', month: '2-digit', year: '2-digit', hour: '2-digit', minute: '2-digit' }); };
    var dmA = function (k) { return dm(k) + ' a ' + dmy(addD(k, 4)); };
    var cor = function (v) { try { return typeof locColor === 'function' ? locColor(v) : null; } catch (x) { return null; } };

    /* estilos (usam as variáveis do próprio PPS) */
    var css = document.createElement('style');
    css.textContent =
      '.pe-cg .tools{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-bottom:12px}' +
      '.pe-cg .card{margin-bottom:14px}' +
      '.pe-cg table td,.pe-cg table th{padding:6px 8px;border-bottom:1px solid var(--line,#E3E6EA);text-align:center;white-space:nowrap}' +
      '.pe-cg table .txt{text-align:left;white-space:normal}' +
      '.pe-cg tbody tr.cg-l{cursor:pointer} .pe-cg tbody tr.cg-l:hover td{background:#F6F7F9}' +
      '.pe-cg tr.n1 td{background:#EEF1F5;font-weight:800}' +
      '.pe-cg tr.n2 td.txt:first-child{padding-left:22px}' +
      '.pe-cg td.loc{font-weight:700;min-width:58px}' +
      '.pe-cg td.loc.alt{outline:2px dashed #E8A33D;outline-offset:-3px}' +
      '.pe-cg td.loc small{display:block;font-weight:600;color:#8A5A00;font-size:10px}' +
      '.pe-cg .kpis{display:flex;gap:10px;flex-wrap:wrap;margin:10px 0 2px}' +
      '.pe-cg .kpi{border:1px solid var(--line,#E3E6EA);border-radius:8px;padding:8px 12px;min-width:120px;background:#fff}' +
      '.pe-cg .kpi b{display:block;font-size:18px} .pe-cg .kpi span{font-size:11px;color:var(--muted,#5F6670)}' +
      '.pe-cg .wrap{overflow-x:auto}' +
      '.pe-cg .vazio{padding:28px;text-align:center;color:var(--muted,#5F6670)}' +
      '.pe-cg-voltar{background:var(--fa-red,#D2003F)!important;color:#fff!important;border-color:var(--fa-red,#D2003F)!important}';
    document.head.appendChild(css);

    /* botão da aba */
    var tabs = $('tabs');
    if (!tabs) return;
    var aba = document.createElement('button');
    aba.className = 'tab'; aba.id = 'peCgTab'; aba.type = 'button';
    aba.textContent = '❄ Congelados';
    aba.title = 'Backup de todas as semanas congeladas';
    tabs.appendChild(aba);
    aba.addEventListener('click', function (ev) { ev.stopPropagation(); abrirLista(); });
    // clicar em qualquer outra aba (ou trocar de obra) sai dos congelados
    tabs.addEventListener('click', function (ev) { var b = ev.target.closest('.tab'); if (b && b !== aba && b.dataset.tab) CG.on = false; }, true);
    var troca = $('btnTroca');
    if (troca) troca.addEventListener('click', function () { CG.on = false; CG.lista = null; aba.classList.remove('on'); }, true);

    /* o PPS redesenha tudo por render(): enquanto a aba estiver aberta, desenhamos a nossa */
    var renderOriginal = render;
    render = function () {
      if (CG.on && S.k && S.b) {
        try { killCharts(); } catch (x) { }
        try { renderTop(); showSaved(); } catch (x) { }
        document.querySelectorAll('#tabs .tab').forEach(function (b) { b.classList.toggle('on', b === aba); });
        desenhar();
        return;
      }
      if (!S.k) CG.on = false;
      var r = renderOriginal.apply(this, arguments);
      aba.classList.remove('on');
      atalhoPlanilha();
      return r;
    };

    /* atalho ao lado do botão Congelar da planilha */
    function atalhoPlanilha() {
      var frz = $('aFrz');
      if (!frz || $('peCgAtalho')) return;
      var b = document.createElement('button');
      b.className = 'btn-ghost'; b.id = 'peCgAtalho'; b.type = 'button';
      b.textContent = '❄ Ver congelados';
      b.title = 'Todas as semanas congeladas (backup no servidor)';
      b.onclick = abrirLista;
      frz.insertAdjacentElement('afterend', b);
    }

    // a planilha redesenha a barra de botões sozinha às vezes: recoloca o atalho
    try { new MutationObserver(function () { if (!CG.on && S.k) atalhoPlanilha(); }).observe($('page'), { childList: true, subtree: true }); } catch (x) { }

    function abrirLista() { CG.on = true; CG.view = 'lista'; CG.id = null; render(); var m = $('main'); if (m) m.scrollTop = 0; carregarLista(); }
    function abrirDet(id) { CG.on = true; CG.view = 'det'; CG.id = id; render(); var m = $('main'); if (m) m.scrollTop = 0; if (!CG.det[id]) carregarDet(id); }
    function voltarAtual() { CG.on = false; S.tab = 'planilha'; render(); var m = $('main'); if (m) m.scrollTop = 0; }

    async function api(url) {
      var r = await fetch(url, { credentials: 'same-origin', headers: { 'Cache-Control': 'no-store' } });
      if (r.status === 401) { (window.top || window).location.href = '/login?motivo=expirou'; throw new Error('sessão expirada'); }
      var d = null; try { d = await r.json(); } catch (x) { }
      if (!r.ok) throw new Error((d && d.detail) || ('erro ' + r.status));
      return d;
    }
    async function carregarLista() {
      var k = S.k; CG.carregando = true; CG.erro = '';
      try { var d = await api('/api/pps/congelados?chave=' + encodeURIComponent(k)); if (S.k === k) { CG.lista = d; CG.chaveLista = k; } }
      catch (x) { CG.erro = x.message; }
      CG.carregando = false;
      if (CG.on && CG.view === 'lista') desenhar();
    }
    async function carregarDet(id) {
      CG.erro = '';
      try { CG.det[id] = await api('/api/pps/congelados/' + id); }
      catch (x) { CG.erro = x.message; }
      if (CG.on && CG.view === 'det' && CG.id === id) desenhar();
    }

    function desenhar() {
      var pg = $('page'); if (!pg) return;
      pg.innerHTML = '<div class="pe-cg">' + (CG.view === 'det' ? htmlDet() : htmlLista()) + '</div>';
      ligar(pg);
    }

    function situacao(r) {
      if (r.situacao === 'congelada') return '<span class="tag ok">Valendo</span>';
      var quem = r.encerrado_por_nome ? ' por ' + e(r.encerrado_por_nome) : '';
      if (r.situacao === 'substituida') return '<span class="tag">Congelada de novo em ' + e(dataHora(r.encerrado_em)) + quem + '</span>';
      return '<span class="tag ab">Descongelada em ' + e(dataHora(r.encerrado_em)) + quem + '</span>';
    }

    function htmlLista() {
      var topo = '<div class="tools"><button class="btn-ghost pe-cg-voltar" data-a="atual">← Voltar para a planilha atual</button>' +
        '<button class="btn-ghost" data-a="recarregar">Atualizar lista</button></div>';
      var L = CG.chaveLista === S.k ? CG.lista : null;
      if (!L) return topo + '<div class="card"><div class="vazio">' + (CG.erro ? 'Não foi possível carregar: ' + e(CG.erro) : 'Carregando…') + '</div></div>';
      var linhas = L.map(function (r) {
        var st = null; try { st = S.b.semanas[r.semana] ? wkStats(r.semana) : null; } catch (x) { }
        return '<tr class="cg-l" data-id="' + r.id + '">' +
          '<td class="txt"><b>' + e(dmA(r.semana)) + '</b></td>' +
          '<td>' + e(dataHora(r.registrado_em)) + (r.origem === 'registro_inicial' ? '<br><small class="note" style="margin:0">congelada antes do backup</small>' : '') + '</td>' +
          '<td class="txt">' + e(r.congelado_por_nome || 'não registrado') + '</td>' +
          '<td>' + (r.qtd_pacotes || 0) + '</td>' +
          '<td class="txt">' + situacao(r) + '</td>' +
          '<td>' + (st ? pc(st.ppc) : '—') + '</td>' +
          '<td><button class="btn-ghost" data-a="abrir" data-id="' + r.id + '">Abrir</button></td></tr>';
      }).join('');
      return topo + '<div class="card"><h3>Semanas congeladas <small>backup no servidor · ' + e(S.b.obra || '') + '</small></h3>' +
        '<div class="note" style="margin:0 0 10px">Cada vez que uma semana é congelada, o sistema guarda uma cópia do plano combinado. ' +
        'A cópia fica aqui mesmo se a semana for descongelada depois, congelada de novo ou se a base for substituída.</div>' +
        (L.length ? '<div class="wrap"><table><thead><tr><th class="txt">Semana</th><th>Congelada em</th><th class="txt">Por</th><th>Pacotes no plano</th><th class="txt">Situação</th><th>PPC atual da semana</th><th></th></tr></thead><tbody>' + linhas + '</tbody></table></div>'
          : '<div class="vazio">Nenhuma semana congelada neste PPS ainda. Use <b>❄ Congelar</b> na Planilha depois da reunião de planejamento.</div>') +
        '</div>';
    }

    /* compara o plano congelado com o que está na planilha hoje */
    function analisar(D) {
      var W = S.b && S.b.semanas ? S.b.semanas[D.semana] : null;
      var plano = D.plano || {}, alt = 0, rem = 0, locais = 0, np = [];
      Object.keys(plano).forEach(function (id) {
        var hoje = W && W.itens[id] ? W.itens[id].d : null;
        (plano[id] || []).forEach(function (v, i) { if (v) locais++; if (W && (v || '') !== ((hoje && hoje[i]) || '')) alt++; });
        if (W && (!hoje || !hoje.some(Boolean))) rem++;
      });
      if (W) Object.keys(W.itens).forEach(function (id) { var it = W.itens[id]; if (it.d && it.d.some(Boolean) && !plano[id]) np.push(+id); });
      return { W: W, alt: alt, rem: rem, locais: locais, np: np };
    }

    function htmlDet() {
      var topo = '<div class="tools"><button class="btn-ghost pe-cg-voltar" data-a="atual">← Voltar para a planilha atual</button>' +
        '<button class="btn-ghost" data-a="lista">Todos os congelados</button>';
      var r = CG.det[CG.id];
      if (!r) return topo + '</div><div class="card"><div class="vazio">' + (CG.erro ? 'Não foi possível abrir: ' + e(CG.erro) : 'Carregando…') + '</div></div>';
      var D = r.dados, A = analisar(D), cmp = CG.comparar && !!A.W;
      topo += '<button class="btn-ghost" data-a="excel">Excel</button>' +
        (A.W ? '<label style="display:flex;gap:6px;align-items:center;font-size:12px;font-weight:600"><input type="checkbox" data-a="comparar"' + (CG.comparar ? ' checked' : '') + '> Comparar com a planilha atual</label>' : '') + '</div>';
      var cab = '<div class="card"><h3>Semana ' + e(dmA(D.semana)) + ' <small>' + situacao(r) + '</small></h3>' +
        '<div class="note" style="margin:0">Congelada em ' + e(dataHora(r.registrado_em)) + ' por <b>' + e(r.congelado_por_nome || 'não registrado') + '</b>' +
        (r.origem === 'registro_inicial' ? ' · congelada antes do backup existir: a cópia foi feita na primeira gravação depois da atualização do sistema' : '') + '.</div>' +
        '<div class="kpis"><div class="kpi"><b>' + Object.keys(D.plano || {}).length + '</b><span>pacotes no plano</span></div>' +
        '<div class="kpi"><b>' + A.locais + '</b><span>locais/dia planejados</span></div>' +
        (A.W ? '<div class="kpi"><b>' + A.alt + '</b><span>locais alterados depois</span></div>' +
          '<div class="kpi"><b>' + A.np.length + '</b><span>incluídos depois (NP)</span></div>' +
          '<div class="kpi"><b>' + A.rem + '</b><span>tirados da semana</span></div>' : '') + '</div>' +
        (A.W ? '' : '<div class="note">Esta semana não existe mais na planilha atual, então não há o que comparar. O plano abaixo é a cópia guardada.</div>') +
        '</div>';
      var hd = '<tr><th class="txt">Pacote de trabalho</th><th class="txt">Equipe / responsável</th>' +
        DIAS.map(function (d, i) { return '<th>' + d + '<br>' + e(dm(addD(D.semana, i))) + '</th>'; }).join('') +
        (cmp ? '<th>Resultado hoje</th>' : '') + '</tr>';
      var corpo = (D.linhas || []).map(function (id) {
        var p = D.pacotes[String(id)] || {}, pl = D.plano[String(id)], n1 = p.n === 1;
        var temPlano = !!pl;
        if (n1 && !temPlano) return '<tr class="n1"><td class="txt" colspan="' + (7 + (cmp ? 1 : 0)) + '">' + e(p.nome || ('#' + id)) + '</td></tr>';
        var hoje = cmp && A.W.itens[id] ? A.W.itens[id] : null;
        var cel = DIAS.map(function (_, i) {
          var v = (pl && pl[i]) || '', h = cmp ? ((hoje && hoje.d[i]) || '') : v, c = cor(v);
          var st = c ? ' style="background:' + c.bg + ';color:' + c.fg + '"' : '';
          if (cmp && h !== v) return '<td class="loc alt"' + st + ' title="Congelado: ' + e(v || '(vazio)') + ' · Hoje: ' + e(h || '(vazio)') + '">' + e(v) + '<small>hoje: ' + e(h || 'vazio') + '</small></td>';
          return '<td class="loc"' + st + '>' + e(v) + '</td>';
        }).join('');
        var res = '';
        if (cmp) { var s = hoje ? (hoje.nc ? '<span class="tag ab">NC</span>' : hoje.ok ? '<span class="tag ok">OK</span>' : '—') : '<span class="tag">fora da semana</span>'; res = '<td>' + s + '</td>'; }
        return '<tr class="' + (n1 ? 'n1' : 'n2') + '"><td class="txt">' + e(p.nome || ('#' + id)) + '</td><td class="txt">' + e(p.resp || '') + '</td>' + cel + res + '</tr>';
      }).join('');
      var tab = '<div class="card"><h3>Plano congelado <small>' + (cmp ? 'células tracejadas mudaram depois do congelamento' : 'como estava na hora de congelar') + '</small></h3>' +
        '<div class="wrap"><table><thead>' + hd + '</thead><tbody>' + (corpo || '<tr><td class="vazio" colspan="8">Plano vazio.</td></tr>') + '</tbody></table></div></div>';
      var npHtml = '';
      if (cmp && A.np.length) {
        npHtml = '<div class="card"><h3>Incluídos depois do congelamento <small>contam como NP (não planejado)</small></h3><div class="wrap"><table><thead><tr><th class="txt">Pacote</th><th class="txt">Equipe</th>' +
          DIAS.map(function (d) { return '<th>' + d + '</th>'; }).join('') + '</tr></thead><tbody>' +
          A.np.map(function (id) { var p = null; try { p = pac(id); } catch (x) { } var it = A.W.itens[id];
            return '<tr><td class="txt">' + e(p ? p.nome : '#' + id) + '</td><td class="txt">' + e(p ? p.resp || '' : '') + '</td>' +
              it.d.map(function (v) { var c = cor(v); return '<td class="loc"' + (c ? ' style="background:' + c.bg + ';color:' + c.fg + '"' : '') + '>' + e(v || '') + '</td>'; }).join('') + '</tr>'; }).join('') +
          '</tbody></table></div></div>';
      }
      return topo + cab + tab + npHtml;
    }

    async function excel() {
      var r = CG.det[CG.id]; if (!r) return;
      if (typeof XLSX === 'undefined') {
        await new Promise(function (ok, erro) { var sc = document.createElement('script'); sc.src = '/static/vendor/xlsx/0.18.5/xlsx.full.min.js'; sc.onload = ok; sc.onerror = erro; document.head.appendChild(sc); })
          .catch(function () { });
        if (typeof XLSX === 'undefined') { toast('Não consegui carregar o gerador de Excel.'); return; }
      }
      var D = r.dados, A = analisar(D);
      var aoa = [['PPS ' + (D.obra || '') + ' — semana congelada ' + dmA(D.semana)],
        ['Congelada em ' + dataHora(r.registrado_em) + ' por ' + (r.congelado_por_nome || 'não registrado')], [],
        ['Nível', 'Pacote de trabalho', 'Equipe / responsável'].concat(DIAS.map(function (d, i) { return d + ' ' + dm(addD(D.semana, i)); }))
          .concat(A.W ? ['Mudou depois?', 'Resultado hoje'] : [])];
      (D.linhas || []).forEach(function (id) {
        var p = D.pacotes[String(id)] || {}, pl = D.plano[String(id)];
        var linha = ['N' + (p.n || ''), p.nome || '', p.resp || ''].concat(DIAS.map(function (_, i) { return (pl && pl[i]) || ''; }));
        if (A.W) {
          var it = A.W.itens[id], mud = [];
          if (pl) pl.forEach(function (v, i) { var h = (it && it.d[i]) || ''; if ((v || '') !== h) mud.push(DIAS[i] + ': ' + (v || 'vazio') + ' → ' + (h || 'vazio')); });
          linha.push(mud.join('; '), it ? (it.nc ? 'NC' : it.ok ? 'OK' : '') : (pl ? 'fora da semana' : ''));
        }
        aoa.push(linha);
      });
      if (A.W && A.np.length) {
        aoa.push([], ['Incluídos depois do congelamento (NP)']);
        A.np.forEach(function (id) { var p = null; try { p = pac(id); } catch (x) { } aoa.push(['', p ? p.nome : '#' + id, p ? p.resp || '' : ''].concat(A.W.itens[id].d)); });
      }
      var ws = XLSX.utils.aoa_to_sheet(aoa);
      ws['!cols'] = [{ wch: 6 }, { wch: 46 }, { wch: 22 }].concat(DIAS.map(function () { return { wch: 10 }; })).concat([{ wch: 40 }, { wch: 14 }]);
      var wb = XLSX.utils.book_new(); XLSX.utils.book_append_sheet(wb, ws, 'Congelado');
      XLSX.writeFile(wb, 'PPS_congelado_' + String(D.obra || '').replace(/\s+/g, '_') + '_' + D.semana + '.xlsx');
    }

    function ligar(pg) {
      pg.querySelectorAll('[data-a]').forEach(function (el) {
        var a = el.dataset.a;
        if (a === 'comparar') { el.onchange = function () { CG.comparar = el.checked; desenhar(); }; return; }
        el.onclick = function (ev) {
          ev.stopPropagation();
          if (a === 'atual') voltarAtual();
          else if (a === 'lista') abrirLista();
          else if (a === 'recarregar') { CG.lista = null; desenhar(); carregarLista(); }
          else if (a === 'abrir') abrirDet(+el.dataset.id);
          else if (a === 'excel') excel();
        };
      });
      pg.querySelectorAll('tr.cg-l').forEach(function (tr) { tr.onclick = function () { abrirDet(+tr.dataset.id); }; });
    }
  })();
})();
