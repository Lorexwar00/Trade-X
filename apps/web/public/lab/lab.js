/* Trade-X Strategy Lab · costruttore a blocchi. Tutta la sessione resta nel browser. */
(function () {
  'use strict';
  const $ = (q) => document.querySelector(q);
  const IN = window.TradeXIntraday,
    TS = window.TradeXTokyoSweep,
    CAT = window.TradeXCatalogo;
  const h = (s) =>
    String(s ?? '').replace(
      /[<>&"']/g,
      (k) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[k]
    );
  const paths = {
    chart: 'M3 3v18h18M6 15l4-5 4 3 6-8M16 5h4v4',
    grid: 'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
    folder: 'M3 6a2 2 0 0 1 2-2h5l2 3h7a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2zM3 10h18',
    data: 'M4 5c0-4 16-4 16 0s-16 4-16 0v14c0 4 16 4 16 0V5M4 12c0 4 16 4 16 0',
    help: 'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M9 9a3 3 0 1 1 4.3 2.7Q12 12 12 14M12 17v.2',
    play: 'M6 4l13 8-13 8z',
    save: 'M6 3h12v18l-6-4-6 4z',
    code: 'M7 7l-5 5 5 5m10-10 5 5-5 5M14 4l-4 16',
    bolt: 'M13 2 4 14h7l-1 8 10-13h-8z',
    download: 'M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5',
    sliders:
      'M3 7h3m5 0h10M3 17h10m5 0h3M6 7a2.5 2.5 0 1 0 5 0 2.5 2.5 0 1 0-5 0M13 17a2.5 2.5 0 1 0 5 0 2.5 2.5 0 1 0-5 0',
    close: 'M6 6l12 12M6 18 18 6',
    lock: 'M5 10h14v11H5zM8 10V7a4 4 0 1 1 8 0v3M12 14v3',
    arrow: 'M4 12h16m-6-6 6 6-6 6',
    check: 'M4 12l5 5L20 6',
    clock: 'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M12 6v6l4 2',
    cal: 'M3 5h18v16H3zM3 10h18M7 3v4M17 3v4',
    trash: 'M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7m4-7v7',
    line: 'M2 17l6-6 4 3 10-10M16 4h6v6',
    down: 'M2 7l6 6 4-3 10 10M16 20h6v-6',
    swap: 'M3 7h17l-4-4M21 17H4l4 4',
    wallet: 'M20 9V6H4v14h16v-5M4 6l12-3v3M14 10h7v5h-7z',
    upload: 'M12 16V3m-5 5 5-5 5 5M4 16v5h16v-5',
    reset: 'M3 11a9 9 0 1 1 2 7M3 4v7h7',
    layers: 'm2 7 10-5 10 5-10 5zM2 12l10 5 10-5M2 17l10 5 10-5',
  };
  const ico = (k, n = 17) =>
    `<svg class="icon" aria-hidden="true" width="${n}" height="${n}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="${paths[k]}"/></svg>`;
  const num = (v, d = 2) =>
    Number.isFinite(v)
      ? v.toLocaleString('it-IT', { minimumFractionDigits: d, maximumFractionDigits: d })
      : 'n.d.';
  const sign = (v) => (v > 0 ? '+' : '');
  const pct = (v, plus = true) => (Number.isFinite(v) ? (plus ? sign(v) : '') + num(v) + '%' : 'n.d.');
  const color = (v) => (v > 0 ? 'pos' : v < 0 ? 'neg' : '');
  const date = (s) =>
    new Date(s + 'T12:00Z').toLocaleDateString('it-IT', {
      day: 'numeric',
      month: 'short',
      year: 'numeric',
      timeZone: 'UTC',
    });
  const read = (key, fallback) => {
    try {
      return JSON.parse(localStorage.getItem('txlab.1.' + key)) ?? fallback;
    } catch {
      return fallback;
    }
  };
  function write(key, value) {
    try {
      localStorage.setItem('txlab.1.' + key, JSON.stringify(value));
    } catch {
      throw Error(
        'Archiviazione locale non disponibile. Abilita il salvataggio nel browser oppure esporta la prova.'
      );
    }
  }
  const modal = $('#modal');
  // Costruttore a blocchi (M1): strategia in lavorazione, strategie salvate, file scelto e ultimo risultato.
  // Il file M1 resta nel browser: non viene inviato né salvato.
  let cmp = window.TradeXComposer.tokyoSweep({ minR: 3 }),
    intraday = null,
    pendingIntraday = null,
    saved = read('strategies', []);
  if (!Array.isArray(saved)) saved = [];
  const select = (map, key) =>
    Object.entries(map)
      .map(
        ([v, label]) => `<option value="${h(v)}" ${String(key) === v ? 'selected' : ''}>${h(label)}</option>`
      )
      .join('');
  const button = (act, label, icon = '', cls = '') =>
    `<button type="button" class="${cls}" data-act="${act}">${icon ? ico(icon) : ''}${h(label)}</button>`;
  const mini = (act, icon, label) =>
    `<button type="button" class="mini" title="${h(label)}" aria-label="${h(label)}" data-act="${act}">${ico(icon, 18)}</button>`;
  const title = (name, body, buttons = '') =>
    `<section class="headline"><div><h1>${h(name)}</h1><p>${body}</p></div><div class="buttons">${buttons}</div></section>`;
  const box = (label, val) => `<div><dt>${h(label)}</dt><dd>${h(val)}</dd></div>`;
  let notice;
  function notify(msg) {
    const t = $('#toast');
    t.textContent = msg;
    t.className = 'shown';
    clearTimeout(notice);
    notice = setTimeout(() => (t.className = ''), 4200);
  }
  function message(error) {
    const el = modal.open ? $('#dialog-error') : $('#inline-error');
    if (el) {
      el.textContent = error.message;
      el.hidden = false;
      el.scrollIntoView({ block: 'nearest' });
    } else notify(error.message);
  }
  function show(heading, body) {
    modal.innerHTML = `<div class="dialog-head"><h2 id="modal-heading">${h(heading)}</h2>${mini('close', 'close', 'Chiudi')}</div>${body}<p id="dialog-error" role="alert" class="warning" hidden></p>`;
    modal.showModal();
    modal.scrollTop = 0;
  }
  function download(name, text, type = 'application/json') {
    const url = URL.createObjectURL(new Blob([text], { type })),
      a = document.createElement('a');
    a.href = url;
    a.download = 'Trade-X-' + name;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 2000);
  }
  function render() {
    $('#top').innerHTML =
      `<div class="bar"><button class="brand" aria-label="Trade-X, Strategy Lab"><svg width="35" height="35" viewBox="0 0 38 38" aria-hidden="true"><rect width="38" height="38" rx="11" fill="var(--green)"/><path d="M7 9h11l3 5 5-5h6L14 29H7l10-11-3-4H7zm12 15 4-5 8 10h-8z" fill="#121912"/></svg>Trade<span>-X</span></button>
    <aside><span class="badge"><i></i>Solo simulazione</span></aside></div>`;
    $('#main').innerHTML = intradayPage();
    $('#footer').innerHTML = `<span>EURUSD M1 · file locale · Nessun ordine reale</span>`;
  }
  const CMP = window.TradeXComposer;
  const KIND_LABEL = { contesto: 'contesto', origine: 'origine', filtro: 'filtro al bias', stadio: 'stadio' };
  const TYPE_LIST = CMP.ORDER_TYPES.map((t) => [t, CMP.TYPES[t].label]);
  const SESSION_LIST = Object.fromEntries(Object.keys(CMP.SESSION_OPTIONS).map((k) => [k, k]));
  const STRUCT_TF = { 5: 'M5', 10: 'M10', 15: 'M15', 30: 'M30', 60: 'H1', 240: 'H4', 1440: 'D1' };
  const slug = (s) => String(s || 'strategia').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') || 'strategia';

  // Legge il modulo così com'è (valori grezzi): serve prima di ogni azione, per non perdere modifiche.
  function readComposer(form) {
    const f = new FormData(form);
    const blocks = cmp.blocks.map((b, i) => {
      const params = { ...b.params };
      CMP.TYPES[b.type].fields.forEach((fd) => {
        const v = f.get('b' + i + '_' + fd.k);
        if (v !== null) params[fd.k] = v;
      });
      return { type: b.type, params };
    });
    const sv = (k, fallback) => (f.get('set_' + k) !== null ? f.get('set_' + k) : fallback);
    return {
      format: 'trade-x-strategy/1',
      name: String(f.get('sname') ?? cmp.name),
      blocks,
      settings: {
        structTf: sv('structTf', cmp.settings.structTf),
        searchFrom: sv('searchFrom', cmp.settings.searchFrom),
        searchTo: sv('searchTo', cmp.settings.searchTo),
        forcedAt: sv('forcedAt', cmp.settings.forcedAt),
        maxPerDay: sv('maxPerDay', cmp.settings.maxPerDay),
        costPips: sv('costPips', cmp.settings.costPips),
      },
    };
  }

  function blockCard(b, i) {
    const T = CMP.TYPES[b.type];
    const fields = T.fields
      .map((fd) => {
        const id = 'b' + i + '_' + fd.k;
        const v = b.params[fd.k];
        const label = `<span>${h(fd.label)}</span>`;
        if (fd.type === 'session') return `<label>${label}<select name="${id}">${select(SESSION_LIST, v)}</select></label>`;
        if (fd.type === 'select') return `<label>${label}<select name="${id}">${select(fd.options, v)}</select></label>`;
        if (fd.type === 'number') {
          return `<label>${label}<input name="${id}" type="number" step="${fd.step || 1}"${fd.min !== undefined ? ` min="${fd.min}"` : ''}${fd.max !== undefined ? ` max="${fd.max}"` : ''} value="${h(v)}"></label>`;
        }
        return `<label>${label}<input name="${id}" type="text" value="${h(v)}"></label>`;
      })
      .join('');
    const tool = (cmd, label, icon) =>
      `<button type="button" class="mini" data-cmp="${cmd}" data-i="${i}" title="${label}" aria-label="${label}">${icon}</button>`;
    return `<li class="cmp-block">
      <div class="cmp-head"><b>${i + 1}. ${h(T.label)}</b><small>${h(KIND_LABEL[T.kind])}</small>
        <span class="cmp-tools">${tool('up', 'Sposta su', '↑')}${tool('down', 'Sposta giù', '↓')}${tool('remove', 'Rimuovi blocco', '✕')}</span></div>
      <p class="cmp-help">${h(T.help)}</p>
      ${fields ? `<div class="inputs">${fields}</div>` : ''}
    </li>`;
  }

  function controlsComposer() {
    const savedOpts = Object.fromEntries(saved.map((s, i) => [String(i), s.name]));
    const s = cmp.settings;
    return `<form id="setup" class="panel setup">
    <div class="line"><h2>${ico('layers')}Strategia</h2></div>
    <label>Nome<input name="sname" type="text" value="${h(cmp.name)}"></label>
    <div class="cmp-tools-row">
      <button type="button" data-cmp="new">Nuova vuota</button>
      <button type="button" data-cmp="preset">Tokyo sweep</button>
      <button type="button" data-cmp="presetPivot">Tokyo sweep · pivot</button>
    </div>
    <label>Strategie salvate<select name="saved">${select(savedOpts, '')}</select></label>
    <div class="cmp-tools-row">
      <button type="button" data-cmp="load">Carica</button>
      <button type="button" data-cmp="save">Salva</button>
      <button type="button" data-cmp="delete">Elimina</button>
      <button type="button" data-cmp="export">Esporta</button>
      <label class="cmp-import">Importa<input type="file" accept=".json,application/json" data-cmp-import></label>
    </div>
    <div class="division"></div>
    <h3>Blocchi, in ordine</h3>
    <ol class="cmp-list">${cmp.blocks.map(blockCard).join('') || '<li class="note">Nessun blocco. Aggiungine uno qui sotto.</li>'}</ol>
    <div class="cmp-add"><select name="addType">${select(Object.fromEntries(TYPE_LIST), 'sweep')}</select><button type="button" data-cmp="add">Aggiungi blocco</button></div>
    <div class="division"></div>
    <h3>Impostazioni</h3>
    <label>Timeframe di struttura<select name="set_structTf">${select(STRUCT_TF, s.structTf)}</select></label>
    <label>Ricerca setup dalle (Roma)<input name="set_searchFrom" type="text" value="${h(s.searchFrom)}"></label>
    <label>Ricerca setup fino alle (Roma)<input name="set_searchTo" type="text" value="${h(s.searchTo)}"></label>
    <label>Chiusura forzata (Roma)<input name="set_forcedAt" type="text" value="${h(s.forcedAt)}"></label>
    <label>Setup massimi al giorno<input name="set_maxPerDay" type="number" min="1" step="1" value="${h(s.maxPerDay)}"></label>
    <label>Costi per operazione (pip)<input name="set_costPips" type="number" min="0" step="0.1" value="${h(s.costPips)}"></label>
    <p id="inline-error" class="warning" role="alert" hidden></p>
    <button class="primary" type="submit">${ico('play')}Scegli file e esegui backtest</button>
  </form>`;
  }

  function swapBlocks(i, j) {
    [cmp.blocks[i], cmp.blocks[j]] = [cmp.blocks[j], cmp.blocks[i]];
  }
  function composerAction(cmd, el) {
    const form = $('#setup');
    if (form) cmp = readComposer(form);
    const i = Number(el.dataset.i);
    if (cmd === 'add') cmp.blocks.push(CMP.block($('[name=addType]').value));
    else if (cmd === 'up' && i > 0) swapBlocks(i, i - 1);
    else if (cmd === 'down' && i < cmp.blocks.length - 1) swapBlocks(i, i + 1);
    else if (cmd === 'remove') cmp.blocks.splice(i, 1);
    else if (cmd === 'new') cmp = CMP.emptyStrategy();
    else if (cmd === 'preset') cmp = CMP.tokyoSweep({ minR: 3 });
    else if (cmd === 'presetPivot') cmp = CMP.tokyoSweep({ pivot: 'Rottura' });
    else if (cmd === 'save') {
      const v = CMP.normalize(cmp);
      saved = [v, ...saved.filter((x) => x.name !== v.name)];
      write('strategies', saved);
      cmp = v;
      notify('Strategia salvata: ' + v.name);
    } else if (cmd === 'load') {
      const idx = Number($('[name=saved]').value);
      if (!saved[idx]) throw Error('Scegli una strategia salvata.');
      cmp = CMP.normalize(saved[idx]);
    } else if (cmd === 'delete') {
      const idx = Number($('[name=saved]').value);
      if (!saved[idx]) throw Error('Scegli una strategia salvata da eliminare.');
      saved = saved.filter((_, j) => j !== idx);
      write('strategies', saved);
    } else if (cmd === 'export') {
      const v = CMP.normalize(cmp);
      download('strategia-' + slug(v.name) + '.json', CMP.toJSON(v), 'application/json');
      return;
    }
    render();
  }
  async function importStrategy(file) {
    if (!file) return;
    let obj;
    try {
      obj = JSON.parse(await file.text());
    } catch {
      throw Error('File JSON non leggibile.');
    }
    cmp = CMP.normalize(obj);
    render();
    notify('Strategia importata: ' + cmp.name);
  }

  const isoUtc = (ms) => new Date(ms).toISOString().replace('T', ' ').slice(0, 16);
  async function readText(file) {
    if (file.name.endsWith('.gz')) {
      const ds = new DecompressionStream('gzip');
      return new Response(file.stream().pipeThrough(ds)).text();
    }
    return file.text();
  }
  async function runIntraday(file, strategy) {
    const m1 = IN.parseM1(await readText(file));
    if (CMP.isDaily(strategy)) {
      const daily = CMP.runDaily(strategy, m1);
      return { file: file.name, bars: m1.length, strategy, daily, dailyBars: daily.bars };
    }
    const signals = CMP.run(strategy, m1);
    const trades = TS.simulate(signals, m1, { costPips: strategy.settings.costPips });
    return { file: file.name, bars: m1.length, strategy, summary: TS.summarize(trades), trades, stats: signals.stats, plan: signals.plan };
  }
  function openIntradayPicker(strategy) {
    pendingIntraday = strategy;
    show('Scegli il file M1', `<form id="intraday-form" class="ib-picker">
      <p>Il file resta in questo browser: non viene inviato né salvato. Formato CSV o CSV compresso .gz (time_utc,open,high,low,close,volume).</p>
      <input type="file" name="file" accept=".csv,.gz,.txt" required>
      <button class="primary" type="submit">${ico('play')}Avvia backtest</button>
    </form>`);
  }
  function dailyResults() {
    const d = intraday.daily, m = d.result.metrics;
    const pct = (x) => (x === null || x === undefined ? '—' : num(x, 2) + '%');
    return `<section class="panel">
      <div class="line"><h2>${ico('chart')}Risultati · ${h(intraday.strategy.name)}</h2></div>
      <p class="ib-note">${h(intraday.file)} · ${intraday.bars.toLocaleString('it-IT')} barre M1 → ${intraday.dailyBars.toLocaleString('it-IT')} barre D1 UTC · regola ${h(d.label)} · motore ${h(d.result.version)}</p>
      <div class="ib-stats">
        ${stat('Rendimento', pct(m.returnPct), 'buy & hold ' + pct(m.benchmarkPct), 'chart', color(m.returnPct))}
        ${stat('Calo massimo', pct(m.maxDrawdownPct), 'sul valore a mercato', 'down', 'neg')}
        ${stat('Cicli', m.cycles, m.wins + ' in utile', 'swap')}
        ${stat('Profit factor', m.profitFactor === null ? 'Nessuna perdita' : num(m.profitFactor), 'expectancy ' + (m.expectancy === null ? '—' : num(m.expectancy, 2)), 'bolt')}
        ${stat('Commissioni', num(m.fees, 2), 'capitale ' + num(d.cfg.capital, 2), 'clock')}
        ${stat('Stato', h(d.result.status), 'avvisi ' + d.result.skipped.length, 'chart')}
      </div>
    </section>`;
  }
  function intradayResults() {
    if (!intraday) {
      return `<section class="panel"><h2>${ico('chart')}Nessun risultato</h2><p>1. Componi i blocchi a sinistra. 2. Premi “Scegli file e esegui backtest”. 3. Scegli il file M1.</p></section>`;
    }
    if (intraday.daily) return dailyResults();
    const s = intraday.summary, st = intraday.stats, plan = intraday.plan;
    const reasons = Object.entries(s.byReason).map(([k, n]) => h(k) + ' ' + n).join(' · ') || '—';
    const stageRows = plan.stages
      .map((b, k) => `<tr><td class="l">${k + 1}. ${h(CMP.TYPES[b.type].label)}</td><td>${st.stages[k].passed}</td><td>${st.stages[k].failed}</td></tr>`)
      .join('');
    const rows = intraday.trades
      .slice()
      .sort((a, b) => a.t - b.t)
      .map(
        (tr) => `<tr><td>${isoUtc(tr.t)}</td><td>${tr.dir === 'long' ? 'long' : 'short'}</td><td>${num(tr.entry, 5)}</td><td>${num(tr.stop, 5)}</td><td>${tr.target === null ? '—' : num(tr.target, 5)}</td><td>${num(tr.riskPips, 1)}</td><td>${num(tr.exit, 5)}</td><td>${h(tr.reason)}</td><td class="${color(tr.netR)}">${num(tr.netR, 2)}</td></tr>`
      )
      .join('');
    return `<section class="panel">
      <div class="line"><h2>${ico('chart')}Risultati · ${h(intraday.strategy.name)}</h2></div>
      <p class="ib-note">${h(intraday.file)} · ${intraday.bars.toLocaleString('it-IT')} barre M1 · struttura ${intraday.strategy.settings.structTf} min · setup aperti ${st.setups} · invalidati ${st.invalidated} · scaduti ${st.expired}</p>
      <div class="ib-stats">
        ${stat('Operazioni', s.trades, 'in R, lordo di costi se 0 pip', 'chart')}
        ${stat('Cicli in utile', s.wins + ' su ' + s.trades, s.losses + ' in perdita', 'swap')}
        ${stat('R totale', num(s.totalR) + ' R', 'R medio ' + num(s.avgR, 3), 'chart', color(s.totalR))}
        ${stat('Profit factor', s.profitFactor === null ? 'Nessuna perdita' : num(s.profitFactor), 'win rate ' + num(s.winRate * 100, 1) + '%', 'bolt')}
        ${stat('Calo massimo', num(s.maxDrawdownR) + ' R', 'dal picco delle operazioni', 'down', 'neg')}
        ${stat('Uscite', reasons, 'stop · target · chiusura alle 22:00 Roma', 'clock')}
      </div>
      <h3>Filtri, uno per blocco</h3>
      <table class="ib-table ib-stage"><thead><tr><th class="l">Blocco</th><th>Passati</th><th>Falliti</th></tr></thead><tbody>${stageRows || '<tr><td colspan="3">Nessuno stadio dopo lo sweep.</td></tr>'}</tbody></table>
      <h3>Operazioni</h3>
      <table class="ib-table"><thead><tr><th>Entrata (UTC)</th><th>Lato</th><th>Entrata</th><th>Stop</th><th>Target</th><th>Rischio pip</th><th>Uscita</th><th>Motivo</th><th>R netto</th></tr></thead><tbody>${rows || '<tr><td colspan="9">Nessuna operazione.</td></tr>'}</tbody></table>
    </section>`;
  }
  function ibCatalog() {
    const tfs = CAT.TIMEFRAMES.map((t) => h(t.id)).join(' · ');
    const items = CAT.INDICATORS.map((x) => `<dt>${h(x.name)} <small>${h(x.kind)}</small></dt><dd>${h(x.description)}</dd>`).join('');
    return `<details class="panel ib-catalog"><summary>Aiuto: timeframe e indicatori</summary><p>Timeframe ricavati dal M1: ${tfs}</p><dl>${items}</dl></details>`;
  }
  function intradayPage() {
    return (
      title('Strategy Lab', '<span class="tag">Costruttore</span>EURUSD M1 · file locale<span class="sep">/</span>' + h(cmp.name)) +
      `<div class="layout">${controls()}<div class="workspace">${intradayResults()}${ibCatalog()}</div></div>`
    );
  }
  function controls() {
    return controlsComposer();
  }
  function stat(label, val, detail, icon, cls = '') {
    return `<div class="stat"><div>${ico(icon, 16)}${label}</div><strong class="${cls}">${val}</strong><small>${detail}</small></div>`;
  }
  document.addEventListener('click', async (e) => {
    const target = e.target.closest('button');
    if (!target || target.disabled) return;
    const d = target.dataset;
    try {
      if (d.cmp) await composerAction(d.cmp, target);
    } catch (err) {
      message(err);
    }
  });
  document.addEventListener('change', async (e) => {
    try {
      if (e.target.hasAttribute('data-cmp-import')) await importStrategy(e.target.files[0]);
    } catch (err) {
      message(err);
    }
  });
  document.addEventListener('submit', async (e) => {
    e.preventDefault();
    const form = e.target;
    try {
      if (form.id === 'setup') {
        const v = CMP.normalize(readComposer(form));
        if (CMP.isDaily(v)) CMP.compileDaily(v);
        else CMP.compile(v);
        cmp = v;
        openIntradayPicker(v);
      }
      if (form.id === 'intraday-form') {
        const file = form.querySelector('input[type=file]').files[0];
        if (!file) throw Error('Scegli un file M1.');
        notify('Calcolo in corso…');
        intraday = await runIntraday(file, pendingIntraday);
        pendingIntraday = null;
        modal.close();
        render();
        notify(
          'Backtest completato' + (intraday.daily ? '' : ' · ' + intraday.summary.trades + ' operazioni')
        );
      }
    } catch (err) {
      message(err);
    }
  });
  try {
    render();
  } catch (err) {
    $('#main').textContent = 'Impossibile aprire il laboratorio. ' + err.message;
  }
})();
