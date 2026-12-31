/* Trade-X Strategy Lab · tutta la sessione resta nel browser. */
(function () {
  'use strict';
  const $ = (q) => document.querySelector(q);
  const R = TXResearch,
    D = TXData,
    P = TXPlot,
    E = TXEngine,
    IN = window.TradeXIntraday,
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
  let page = 'lab',
    cfg = { ...R.base },
    ratio = 70,
    currency = 'EUR',
    dataset = 'trend',
    source = R.presets.trend,
    bars = D.demo(dataset),
    fingerprint = '',
    section = 'train',
    view = 'equity',
    tab = 'ledger',
    benchmark = true,
    run,
    rows = [],
    family = 'all',
    order = 'returnPct',
    versionName = '',
    offset = 0,
    exposure = null,
    revision = 0,
    busy = false;
  let archive = read('archive', []);
  if (!Array.isArray(archive)) archive = [];
  // Costruttore a blocchi (M1): strategia in lavorazione, strategie salvate, file scelto e ultimo risultato.
  // Il file M1 resta nel browser: non viene inviato né salvato.
  const CMP_INIT = window.TradeXComposer;
  let mode = 'intraday',
    cmp = CMP_INIT.tokyoSweep({ minR: 3 }),
    intraday = null,
    pendingIntraday = null,
    saved = read('strategies', []);
  if (!Array.isArray(saved)) saved = [];
  const money = (v) =>
    Number.isFinite(v) ? num(v) + ' ' + (currency === 'EUR' ? '€' : currency === 'USD' ? '$' : '£') : 'n.d.';
  const split = () => R.bounds(bars.length, ratio, 'train').end;
  const period = () => date(run.curve[0].date) + ' – ' + date(run.curve.at(-1).date);
  const revealed = () => read('seen.' + fingerprint, null);
  const sourceType = () => (dataset === 'csv' ? 'CSV locale' : 'Dati sintetici');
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
  function session() {
    return {
      format: 'trade-x-lab/1',
      engine: E.version,
      config: { ...cfg },
      rules: TXRules.format(cfg),
      ratio,
      currency,
      dataset,
      source,
      fingerprint,
      count: bars.length,
      calendar: cfg.calendar,
      first: bars[0].date,
      last: bars.at(-1).date,
      splitDate: bars[split()].date,
    };
  }
  function commit(candidate, nextRatio = ratio, nextCurrency = currency, prepared = null, name = '') {
    const next = R.config(candidate),
      prices = prepared?.bars ?? bars;
    const result = R.evaluate(prices, next, nextRatio);
    if (!['EUR', 'USD', 'GBP'].includes(nextCurrency)) throw Error('Valuta non disponibile.');
    if (prepared) ({ bars, dataset, source, fingerprint } = prepared);
    cfg = next;
    ratio = nextRatio;
    currency = nextCurrency;
    run = result;
    section = 'train';
    offset = 0;
    tab = 'ledger';
    view = 'equity';
    versionName = name;
    exposure = null;
    rows = [];
    revision++;
    if (modal.open) modal.close();
    if ($('#dirty')) $('#dirty').hidden = true;
    page = 'lab';
    render();
  }
  function render() {
    // Un cambio di grafico o di scheda non deve cancellare modifiche non applicate.
    const unsubmitted = mode === 'daily' && page === 'lab' && $('#dirty') && !$('#dirty').hidden ? $('#setup') : null;
    const tabs = [
      ['lab', 'Laboratorio', 'chart'],
      ['compare', 'Confronto', 'grid'],
      ['archive', 'Archivio', 'folder'],
      ['data', 'Dati', 'data'],
    ];
    $('#top').innerHTML =
      `<div class="bar"><button class="brand" data-act="lab" aria-label="Trade-X, laboratorio"><svg width="35" height="35" viewBox="0 0 38 38" aria-hidden="true"><rect width="38" height="38" rx="11" fill="var(--green)"/><path d="M7 9h11l3 5 5-5h6L14 29H7l10-11-3-4H7zm12 15 4-5 8 10h-8z" fill="#121912"/></svg>Trade<span>-X</span></button>
    <nav aria-label="Principale">${tabs.map(([id, label, icon]) => `<button data-act="${id}" ${id === page ? 'aria-current="page"' : ''}>${ico(icon)}${label}${id === 'archive' && archive.length ? `<small>${archive.length}</small>` : ''}</button>`).join('')}</nav>
    <aside><span class="badge"><i></i>Solo simulazione</span>${mini('help', 'help', 'Guida rapida')}</aside></div>`;
    P.clear();
    $('#main').innerHTML = { lab: labView, compare: compareView, data: dataView, archive: archiveView }[
      page
    ]();
    $('#footer').innerHTML =
      `<span>${sourceType()} · ${bars.length} sedute · ${currency} · Nessun ordine reale</span>${location.protocol === 'file:' ? '' : '<a href="/preview">Anteprima delle altre aree ↗</a>'}${button('help', 'Metodo e limiti', 'help', 'ghost')}`;
    if (unsubmitted) $('#setup').replaceWith(unsubmitted);
    if (page === 'lab' && mode === 'daily') P.mount($('#plot'), run, view, currency, benchmark);
  }
  function move(id) {
    if (modal.open) modal.close();
    page = id;
    render();
    window.scrollTo(0, 0);
    $('#main').focus({ preventScroll: true });
  }
  const fields = (list, c) =>
    list
      .map(
        ([name, label, min, max, step = 1]) =>
          `<label>${h(label)}<input name="${name}" inputmode="decimal" type="number" step="${step}" min="${min}" max="${max}" required value="${c[name]}"></label>`
      )
      .join('');
  function params(c) {
    const isChannel = c.kind === 'breakout';
    return fields(
      c.kind === 'rsi'
        ? [
            ['period', 'Periodo', 2, 250],
            ['lower', 'Ingresso', 0, 99],
            ['upper', 'Uscita', 1, 100],
          ]
        : [
            ['fast', isChannel ? 'Uscita' : 'Veloce', 2, 249],
            ['slow', isChannel ? 'Ingresso' : 'Lenta', 3, 250],
          ],
      c
    );
  }
  function ruleText(c) {
    if (c.kind === 'rsi')
      return `Entra quando l’RSI a ${c.period} sedute risale oltre ${c.lower}. Esce da ${c.upper} in su.`;
    if (c.kind === 'breakout')
      return `Entra sopra il massimo delle ${c.slow} sedute precedenti. Esce sotto il minimo delle ultime ${c.fast}.`;
    return `Entra quando la media a ${c.fast} sedute supera quella a ${c.slow}. Esce all’incrocio opposto.`;
  }
  const CMP = window.TradeXComposer;
  const MODES = { daily: 'Regole giornaliere', intraday: 'Costruttore a blocchi (M1)' };
  const modeField = () => `<label>Tipo di prova<select name="mode" id="mode">${select(MODES, mode)}</select></label>`;
  function controls() {
    return mode === 'intraday' ? controlsComposer() : controlsDaily();
  }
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
      title('Strategy Lab', '<span class="tag">Costruttore</span>EURUSD M1 · file locale<span class="sep">/</span>' + h(cmp.name), button('legacy', 'Regole giornaliere (vecchio Lab)', 'chart', 'ghost')) +
      `<div class="layout">${controls()}<div class="workspace">${intradayResults()}${ibCatalog()}</div></div>`
    );
  }
  function controlsDaily() {
    return `<form id="setup" class="panel setup">
    <div class="line"><h2>${ico('sliders')}Configurazione</h2>${mini('restore', 'reset', 'Ripristina parametri')}</div>
    ${button('builder', 'Torna al costruttore', 'layers', 'link')}
    <label>Serie storica<select id="dataset">${select({ ...R.presets, ...(dataset === 'csv' ? { csv: source } : {}) }, dataset)}<option value="new">Importa CSV…</option></select></label>
    <div class="subline"><span>${sourceType()} · 1 giorno</span>${button('data', 'Dettagli', '', 'link')}</div>
    <div class="division"></div>
    <label>Famiglia di regole<select name="kind">${select(R.models, cfg.kind)}</select></label>
    <div class="inputs" id="params">${params(cfg)}</div>
    <div class="rule"><span id="summary">${ruleText(cfg)}</span>${button('script', 'Modifica regole', 'code', 'link')}</div>
    <div class="inputs">${fields(
      [
        ['capital', 'Capitale (' + currency + ')', 100, 10000000, 0.01],
        ['allocation', 'Investito (%)', 1, 100, 0.01],
      ],
      cfg
    )}</div>
    <details id="costs"><summary>Costi e periodo <span>${num(cfg.feeBps + cfg.slipBps, 2)} pb · ${ratio}%</span></summary>
      <div class="inputs">${fields(
        [
          ['feeBps', 'Fee (pb)', 0, 200, 0.0001],
          ['slipBps', 'Slippage (pb)', 0, 200, 0.0001],
        ],
        cfg
      )}</div>
      <small>1 punto base (pb) = 0,01% per lato.</small>
      <div class="inputs"><label>Sviluppo<select name="ratio">${select({ 60: '60%', 70: '70%', 80: '80%' }, ratio)}</select></label><label>Valuta<select name="currency">${select({ EUR: 'EUR', USD: 'USD', GBP: 'GBP' }, currency)}</select></label></div>
      <small>La valuta è un’etichetta. Nessuna conversione.</small></details>
    <p id="inline-error" class="warning" role="alert" hidden></p>
    <button class="primary" type="submit">${ico('play')}Esegui backtest</button>
    <small id="dirty" hidden>Modifiche da applicare. I risultati si riferiscono alla prova precedente.</small>
  </form>`;
  }
  function stat(label, val, detail, icon, cls = '') {
    return `<div class="stat"><div>${ico(icon, 16)}${label}</div><strong class="${cls}">${val}</strong><small>${detail}</small></div>`;
  }
  function labView() {
    if (mode === 'intraday') return intradayPage();
    const m = run.metrics,
      checking = section === 'check',
      warnings = run.gaps.length || run.skipped.length;
    const previous = checking ? R.evaluate(bars, cfg, ratio).metrics : null;
    return (
      title(
        'Strategy Lab',
        `<span class="tag">${sourceType()}</span>${h(source)}<span class="sep">/</span>1G<span class="sep">/</span>${currency}`,
        mini('configure', 'sliders', 'Vai alla configurazione') +
          mini('export', 'download', 'Esporta risultati') +
          button('save', 'Salva versione', 'save') +
          button('generate', 'Genera strategie', 'bolt', 'primary')
      ) +
      `<div class="layout">${controls()}<div class="workspace">
      ${
        checking
          ? `<section class="panel check-window"><div><b>Verifica storica · ${100 - ratio}%</b><small>${period()} · ${exposure.repeat ? 'già consultata' : 'prima consultazione locale'}</small></div>
        <div><small>Sviluppo</small><b class="${color(previous.returnPct)}">${pct(previous.returnPct)}</b></div>
        <div><small>Verifica</small><b class="${color(m.returnPct)}">${pct(m.returnPct)}</b></div>
        <small>Finestre di durata diversa, rendimenti non annualizzati. Il confronto non è una previsione.</small></section>`
          : ''
      }
      <section class="stats panel" aria-label="Risultati simulati">
        ${stat('Capitale finale', money(m.final), 'Iniziale ' + money(cfg.capital), 'wallet')}
        ${stat('Rendimento', pct(m.returnPct), 'Passivo ' + pct(m.benchmarkPct), 'line', color(m.returnPct))}
        ${stat('Calo massimo', pct(m.maxDrawdownPct), 'Dal picco del capitale', 'down', color(m.maxDrawdownPct))}
        ${stat('Cicli chiusi', m.cycles, m.wins + ' in utile · ' + (run.open ? 'posizione aperta' : 'fuori mercato'), 'swap')}
      </section>
      <section class="panel figure">
        <div class="line plot-row"><div><h2>${h(versionName || R.variant(cfg))}</h2><p>${period()} · ${run.curve.length} sedute</p></div>
        <div class="toggle">${[
          ['equity', 'Capitale'],
          ['drawdown', 'Cali'],
          ['realized', 'Realizzato'],
        ]
          .map(([key, text]) => `<button data-view="${key}" aria-pressed="${key === view}">${text}</button>`)
          .join('')}</div></div>
        <div class="legend"><span><i></i>${view === 'drawdown' ? 'Calo dal picco (%)' : view === 'realized' ? 'Capitale realizzato' : 'Strategia'}</span>
        ${view === 'equity' ? `<button data-act="benchmark" aria-pressed="${benchmark}" class="ghost"><i></i>Acquisto passivo</button>` : ''}
        <small>${checking ? 'Verifica storica' : 'Sviluppo'} · ${checking ? 100 - ratio : ratio}%</small></div>
        <div id="plot" aria-label="Serie per seduta, usa i tasti freccia" aria-valuemin="0" role="slider" tabindex="0"></div>
        <div class="split"><div><b>${checking ? (exposure?.repeat ? 'Verifica già consultata' : 'Verifica storica') : revealed() ? 'Finestra finale già consultata' : 'Verifica storica separata'}</b><small>${checking ? 'Nuova simulazione senza posizioni iniziali' : bars.length - split() + ' sedute dal ' + date(bars[split()].date) + ' escluse dalla generazione'}</small></div>
        ${button(checking ? 'back' : 'verify', checking ? 'Torna allo sviluppo' : 'Verifica', checking ? 'reset' : revealed() ? 'chart' : 'lock', 'compact')}</div>
      </section>
      ${warnings ? `<div class="warning">${run.gaps.length} interruzioni · ${run.skipped.length} segnali senza esecuzione. ${button('issues', 'Vedi dettagli', 'help', 'link')}</div>` : ''}
      ${resultsTable()}
    </div></div>`
    );
  }
  function resultsTable() {
    const m = run.metrics;
    const tabs = [
      ['ledger', 'Operazioni'],
      ['metrics', 'Statistiche'],
      ['stress', 'Stress costi'],
    ];
    let content = '';
    if (tab === 'ledger') {
      const fills = run.fills.slice().reverse(),
        list = fills.slice(offset, offset + 8);
      content = fills.length
        ? `<div class="scroll"><table><thead><tr><th>Esecuzione</th><th>Tipo</th><th>Quantità</th><th>Prezzo</th><th>Fee</th><th>Utile ciclo</th></tr></thead><tbody>
      ${list.map((f) => `<tr><td>${date(f.date)}<small>Segnale ${date(f.signalDate)}</small></td><td><span class="pill ${f.side === 'buy' ? 'pos' : 'neg'}">${f.side === 'buy' ? 'Ingresso' : 'Uscita'}</span></td><td>${num(f.qty, f.qty < 0.0001 ? 8 : 6)}</td><td>${num(f.price, f.price < 0.01 ? 8 : 4)}</td><td>${money(f.fee)}</td><td class="${color(f.pnl)}">${f.pnl == null ? '—' : money(f.pnl)}</td></tr>`).join('')}</tbody></table></div>
      <div class="line pager"><small>${offset + 1}–${offset + list.length} di ${fills.length} · ${currency}</small><div class="buttons">${offset ? button('prev', 'Precedenti', '', 'compact') : ''}${offset + 8 < fills.length ? button('next', 'Altre 8', '', 'compact') : ''}</div></div>`
        : '<p class="empty">Nessun movimento eseguito. Controlla la durata della finestra e le condizioni di ingresso.</p>';
    } else if (tab === 'metrics') {
      content = `<dl class="facts">${box('Utile realizzato netto', money(m.netRealizedPnl))}${box('Variazione su posizione aperta', money(m.final - cfg.capital - m.netRealizedPnl))}${box('Liquidità', money(m.closingCash))}${box('Commissioni pagate', money(m.fees))}${box('Di cui su posizioni aperte', money(m.openFees))}${box('Sedute investite', pct(m.exposurePct, false))}
      ${box('Cicli in utile', m.wins + ' su ' + m.cycles)}${box('Profit factor', m.profitFactorStatus === 'unbounded' ? 'Nessuna perdita' : num(m.profitFactor))}${box('Utile medio per ciclo', money(m.expectancy))}
      ${box('Calo massimo realizzato', pct(m.maxRealizedDrawdownPct))}${box('Sedute con regola attiva', m.tradingBars)}${box('Prima decisione possibile', date(run.window.firstEligible))}</dl>
      <p class="note">Campione limitato. Le commissioni sono già sottratte. La variazione del capitale comprende anche posizioni aperte. I dati dei cicli includono solo coppie complete di ingresso e uscita.</p>`;
    } else {
      content = `<div class="scroll"><table><thead><tr><th>Scenario</th><th>Fee + slippage per lato</th><th>Rendimento</th><th>Calo massimo</th></tr></thead><tbody>${[
        [0, 'Senza costi'],
        [1, 'Configurato'],
        [2, 'Costi doppi'],
      ]
        .map(([k, label]) => {
          const feeBps = +(cfg.feeBps * k).toFixed(4),
            slipBps = +(cfg.slipBps * k).toFixed(4);
          try {
            const metrics = R.evaluate(bars, { ...cfg, feeBps, slipBps }, ratio, section).metrics;
            return `<tr><td>${label}</td><td>${num(feeBps, 4)} + ${num(slipBps, 4)} pb</td><td class="${color(metrics.returnPct)}">${pct(metrics.returnPct)}</td><td>${pct(metrics.maxDrawdownPct)}</td></tr>`;
          } catch (e) {
            return `<tr><td>${label}</td><td colspan="3">${h(e.message)}</td></tr>`;
          }
        })
        .join(
          ''
        )}</tbody></table></div><p class="note">Stesse regole e stesse sedute. Lo slippage peggiora il prezzo di apertura, la commissione riduce la cassa.</p>`;
    }
    return `<section class="panel records"><div class="line"><div class="tabs">${tabs.map(([k, s]) => `<button data-tab="${k}" aria-pressed="${k === tab}">${s}${k === 'ledger' ? ' <small>' + run.fills.length + '</small>' : ''}</button>`).join('')}</div>
    ${tab === 'ledger' && run.fills.length ? mini('ledger', 'download', 'Scarica operazioni CSV') : ''}</div>${content}</section>`;
  }
  function compareView() {
    const n = split(),
      count = R.grid(cfg, family).length;
    const list = R.rank(rows, order);
    return (
      title(
        'Confronto',
        `${h(source)} · ${n} sedute di sviluppo · ${money(cfg.capital)}`,
        button('lab', 'Laboratorio', 'chart') + button('generate', 'Genera strategie', 'bolt', 'primary')
      ) +
      `<section class="panel board"><div class="filters">
      <label>Modelli<select id="family" ${busy ? 'disabled' : ''}>${select({ all: 'Tutte le famiglie', ...R.models }, family)}</select></label>
      <label>Ordina per<select id="order" ${busy ? 'disabled' : ''}>${select({ returnPct: 'Rendimento più alto', maxDrawdownPct: 'Calo più contenuto', cycles: 'Numero di cicli', expectancy: 'Utile medio per ciclo' }, order)}</select></label>
      <div><b>${busy ? 'Calcolo in corso' : rows.length ? rows.filter((v) => v.metrics).length + ' di ' + count + ' valutabili' : count + ' combinazioni'}</b><small id="progress">${date(bars[0].date)} – ${date(bars[n - 1].date)}</small></div>
      ${list.length ? button('grid-csv', 'CSV', 'download', 'compact') : ''}
    </div><p class="note">Il generatore combina periodi e soglie predefiniti. Tutte le varianti usano gli stessi costi e la stessa quota investita (${num(cfg.allocation)}%). L’ordine è descrittivo. Con pochi cicli o regole selezionate sui dati passati il risultato può essere casuale.</p>${revealed() ? '<p class="warning">Una verifica su questa serie è già stata consultata.</p>' : ''}</section>
    ${
      list.length
        ? `<section class="panel tablebox"><div class="scroll"><table id="variants"><thead><tr><th>Regola</th><th>Andamento</th><th>Rendimento</th><th>Calo max</th><th>Cicli</th><th>Media / ciclo</th><th>Commissioni</th><th></th></tr></thead><tbody>${list
            .map((row) => {
              const { metrics: m, c } = row;
              return `<tr><td><b>${R.variant(c)}</b><small>${R.models[c.kind]}</small></td>${m ? `<td class="${color(m.returnPct)}">${P.spark(row.spark)}</td><td class="${color(m.returnPct)}">${pct(m.returnPct)}</td><td>${pct(m.maxDrawdownPct)}</td><td>${m.cycles}</td><td>${money(m.expectancy)}</td><td>${money(m.fees)}</td><td><button class="compact" data-pick="${rows.indexOf(row)}" aria-label="Apri ${R.variant(c)}">Apri ${ico('arrow', 14)}</button></td>` : `<td colspan="7">${h(row.error)}</td>`}</tr>`;
            })
            .join('')}</tbody></table></div></section>`
        : `<section class="panel empty"><h2>${busy ? 'Simulazioni in corso…' : 'Confronta le regole'}</h2><p>${busy ? 'La finestra di verifica è esclusa.' : 'Scegli una famiglia oppure confronta le 24 combinazioni sui dati di sviluppo.'}</p>${busy ? '' : button('generate', 'Genera strategie', 'bolt', 'primary')}</section>`
    }`
    );
  }
  async function generate() {
    if (busy) return;
    if ($('#setup') && !$('#dirty').hidden) {
      if (!$('#setup').reportValidity()) return;
      applyForm();
    }
    const ticket = ++revision;
    busy = true;
    rows = [];
    move('compare');
    try {
      const variants = await R.generate(bars.slice(0, split()), cfg, family, async (i, n) => {
        if (ticket !== revision || page !== 'compare') throw Error('Calcolo interrotto.');
        $('#progress').textContent = 'Valutate ' + i + ' di ' + n + ' combinazioni';
        if (i % 3 === 0) await new Promise((r) => setTimeout(r, 0));
      });
      if (revision === ticket) rows = variants;
    } finally {
      busy = false;
      if (page === 'compare') render();
    }
  }
  function dataView() {
    return (
      title(
        'Dati di mercato',
        'Prezzi giornalieri di un solo strumento. I calcoli avvengono sul dispositivo.',
        button('lab', 'Torna al laboratorio', 'chart')
      ) +
      `<div class="duo"><section class="panel block"><h2>${ico('data')}Serie attiva</h2><dl class="facts">
      ${box('Nome', source)}${box('Origine', sourceType())}${box('Calendario', cfg.calendar === 'weekdays' ? 'Lun–ven' : '7 giorni su 7')}${box('Valuta', currency)}
      ${box('Sedute', bars.length)}${box('Interruzioni', bars.filter((b) => b.gapBefore).length)}${box('Prima seduta', date(bars[0].date))}${box('Ultima seduta', date(bars.at(-1).date))}
    </dl><small>Impronta SHA-256 dei dati normalizzati</small><code class="hash">${fingerprint || 'Disponibile in un contesto sicuro'}</code>
      <p>Le sedute mancanti interrompono gli indicatori. Il calendario feriale esclude sabato e domenica. Le festività di borsa possono risultare come interruzioni.</p>
      ${button('sample', 'Scarica modello CSV', 'download')}<small>Il modello contiene 100 sedute sintetiche.</small>
      <div class="division"></div><h3>Prova uno scenario sintetico</h3><div class="buttons">${Object.entries(
        R.presets
      )
        .map(([v, s]) => button('preset-' + v, s, 'chart', 'compact'))
        .join('')}</div>
    </section>
    <form class="panel block" id="csv-form"><h2>${ico('upload')}Importa una serie CSV</h2>
      <p>Usa prezzi che hai diritto di elaborare. Il file rimane in memoria fino al cambio della serie o alla chiusura della pagina.</p>
      <label>File giornaliero<input required type="file" id="csv-file" accept=".csv,text/csv"></label>
      <label>Nome dello strumento<input name="instrument" placeholder="Es. Titolo A" maxlength="40"></label>
      <div class="inputs"><label>Calendario<select name="calendar"><option value="weekdays">Lun–ven</option><option value="daily">7 su 7</option></select></label><label>Valuta dei prezzi<select name="currency">${select({ EUR: 'EUR', USD: 'USD', GBP: 'GBP' }, currency)}</select></label></div>
      <code class="hash">date,open,high,low,close,volume<br>2024-01-08,100,103,99,102,1500</code>
      <small>Da 60 a 10.000 righe in ordine crescente, massimo 2 MiB. Separatore virgola o punto e virgola. Solo date ISO. Per le azioni usa dati già rettificati.</small>
      <p id="inline-error" class="warning" role="alert" hidden></p>
      <button class="primary" type="submit">${ico('check')}Controlla e usa la serie</button>
    </form></div>`
    );
  }
  async function prepare(prices, id, label) {
    const hash = await R.digest(D.csv(prices)).catch(() => '');
    return { bars: prices, dataset: id, source: label, fingerprint: hash };
  }
  async function changeDemo(id) {
    const next = await prepare(D.demo(id), id, R.presets[id]);
    commit({ ...cfg, calendar: 'weekdays' }, ratio, currency, next);
    move('lab');
  }
  function archiveView() {
    const seen = revealed() || [];
    const seenTable = seen.length
      ? `<details class="audit panel"><summary>Consultazioni della verifica · ${h(source)} (${seen.length})</summary>
    <p class="note">Solo per la serie attiva in questo browser. Modificare la serie o cancellare la memoria locale può azzerare questa traccia.</p>
    <div class="scroll"><table><thead><tr><th>Consultata il</th><th>Regola</th><th>Periodo di verifica</th><th>Valuta</th></tr></thead>
    <tbody>${seen
      .slice()
      .reverse()
      .map(
        (v) =>
          `<tr><td>${h(new Date(v.at).toLocaleString('it-IT'))}</td><td>${h(R.variant(v.config))}</td><td>${date(v.first)} – ${date(v.last)}</td><td>${h(v.currency)}</td></tr>`
      )
      .join('')}</tbody></table></div></details>`
      : '';
    return (
      title(
        'Archivio',
        'Versioni salvate in questo browser. I dati CSV originali restano fuori dall’archivio.',
        button('import', 'Apri JSON', 'upload') + button('lab', 'Laboratorio', 'chart', 'primary')
      ) +
      `<section class="panel board"><p class="note">Aprire una versione ricalcola lo sviluppo. Per una serie importata carica prima il CSV corrispondente. Spostando il file HTML o cancellando i dati del browser puoi perdere l’archivio. Conserva una copia JSON.</p></section>` +
      seenTable +
      (archive.length
        ? `<section class="panel history">${archive
            .map(
              (
                a,
                i
              ) => `<article><div><h3>${h(a.name)} <span class="tag">v${h(a.version)}</span></h3><p>${h(R.variant(a.config))} · ${h(a.source)} · ${h(a.currency)} · ${h(new Date(a.saved).toLocaleString('it-IT'))}</p>
      <small>${h(a.notes)}</small></div><div class="buttons"><button data-load="${i}">Apri ${ico('arrow')}</button>${mini('export-' + i, 'download', 'Scarica versione') + mini('delete-' + i, 'trash', 'Rimuovi versione')}</div></article>`
            )
            .join('')}</section>`
        : `<section class="panel empty"><h2>Conserva la tua prima versione</h2><p>Salva una configurazione con le sue ipotesi e le date dei dati.</p>${button('save', 'Salva versione corrente', 'save', 'primary')}</section>`)
    );
  }
  function savePrompt() {
    show(
      'Salva versione',
      `<form id="save-version"><label>Nome strategia<input name="name" value="${h(versionName || R.variant(cfg))}" maxlength="55" required></label>
    <label>Ipotesi e note<textarea name="notes" rows="3" maxlength="800" placeholder="Quando dovrebbe funzionare? Cosa la smentirebbe?"></textarea></label>
    <p>${h(source)} · ${h(R.variant(cfg))} · ${ratio}% di sviluppo. Usando lo stesso nome aggiungi una versione numerata.</p>
    <button class="primary" type="submit">${ico('save')}Salva nel browser</button></form>`
    );
  }
  async function restore(a) {
    if (
      !a ||
      a.format !== 'trade-x-lab/1' ||
      a.engine !== E.version ||
      !a.fingerprint ||
      !a.config ||
      (!Object.hasOwn(R.presets, a.dataset) && a.dataset !== 'csv')
    )
      throw Error('Formato o versione del motore non compatibile.');
    const c = R.config(a.config),
      parsed = TXRules.parse(a.rules);
    if (Object.keys(parsed).some((k) => parsed[k] !== c[k]))
      throw Error('Le regole non corrispondono ai parametri.');
    if (a.dataset === 'csv' && (dataset !== 'csv' || a.config.calendar !== cfg.calendar))
      throw Error('Importa prima lo stesso CSV con lo stesso calendario.');
    const prepared =
      a.dataset === 'csv'
        ? { dataset, bars, source, fingerprint }
        : await prepare(D.demo(a.dataset), a.dataset, R.presets[a.dataset]);
    if (a.fingerprint !== prepared.fingerprint)
      throw Error('Il contenuto della serie non coincide con la versione salvata.');
    commit(c, a.ratio, a.currency, prepared, String(a.name || '').slice(0, 55));
    window.scrollTo(0, 0);
  }
  function draft() {
    const form = $('#setup');
    if (!form.reportValidity()) throw Error('Controlla i valori evidenziati.');
    const v = Object.fromEntries(new FormData(form));
    const next = { ...cfg, kind: v.kind };
    for (const key of [
      'fast',
      'slow',
      'period',
      'lower',
      'upper',
      'capital',
      'allocation',
      'feeBps',
      'slipBps',
    ])
      if (key in v) next[key] = Number(v[key]);
    return { next, ratio: Number(v.ratio), currency: v.currency };
  }
  function applyForm() {
    const v = draft();
    commit(v.next, v.ratio, v.currency);
  }
  function editScript() {
    const v = draft();
    show(
      'Regole testuali',
      `<form id="rules-form"><p>Modifica i valori interi dopo <code>=</code> nelle righe <code>param</code>. Per cambiare la logica scegli una delle quattro famiglie nella configurazione.</p>
    <textarea name="script" id="script" spellcheck="false" aria-label="Regole della simulazione" rows="14" maxlength="4096">${h(TXRules.format(v.next))}</textarea>
    <small>Solo i quattro modelli del laboratorio. Nessuna esecuzione di codice libero.</small>
    <button class="primary" type="submit">${ico('play')}Convalida ed esegui</button></form>`
    );
  }
  function checkPrompt() {
    const prior = revealed();
    show(
      'Verifica storica',
      `<p>Applica <b>${h(R.variant(cfg))}</b> dal ${date(bars[split()].date)} al ${date(bars.at(-1).date)}. Riparti con ${money(cfg.capital)} senza posizioni. Le sedute precedenti inizializzano gli indicatori.</p>
    <p>La verifica usa una parte dello storico esclusa dalla generazione. Un vero forward test richiederebbe prezzi arrivati dopo il congelamento delle regole.</p>
    <p class="warning">${prior ? 'Hai già consultato una finestra di verifica su questa serie. I risultati restano descrittivi.' : 'Dopo la prima consultazione, le nuove scelte possono essere influenzate dai risultati. Il browser conserverà una traccia locale della consultazione.'}</p>
    ${button('reveal', 'Mostra la verifica', 'chart', 'primary')}`
    );
  }
  function expose() {
    if (!fingerprint)
      throw Error(
        'Impronta dei dati non disponibile. Riapri in un browser aggiornato su localhost, HTTPS o da file.'
      );
    const candidate = R.evaluate(bars, cfg, ratio, 'check');
    const key = 'seen.' + fingerprint;
    const previous = read(key, []);
    const event = {
      at: new Date().toISOString(),
      first: candidate.curve[0].date,
      last: candidate.curve.at(-1).date,
      config: cfg,
      ratio,
      currency,
      repeat: previous.length > 0,
      engine: E.version,
    };
    write(key, [...previous, event]);
    exposure = event;
    run = candidate;
    section = 'check';
    view = 'equity';
    tab = 'ledger';
    offset = 0;
    modal.close();
    render();
    window.scrollTo(0, 0);
  }
  function guide() {
    show(
      'Come leggere la prova',
      `<div class="guide"><h3>1 · Parti da una serie</h3><p>Prova i tre scenari inventati oppure importa un CSV giornaliero. Imposta capitale, percentuale da investire e costi per lato. Premi Esegui backtest.</p>
    <h3>2 · Confronta le varianti</h3><p>Genera strategie prova coppie di medie, rientri RSI e rotture del canale sul primo tratto della serie. Il confronto passivo investe alla prima apertura con gli stessi costi e la stessa allocazione. Passa sul grafico o usa le frecce. I punti verdi indicano ingressi, quelli corallo uscite. Oltre 55 movimenti consulta la tabella.</p>
    <h3>3 · Salva e verifica</h3><p>Scrivi l’ipotesi prima di aprire la verifica. Vedere più volte i risultati riduce il valore di una conferma indipendente. L’archivio e la traccia delle consultazioni sono locali e cancellabili. Esporta i risultati per conservare una copia.</p>
    <h3>Metodo e limiti</h3><p>Un solo strumento spot, frazioni ammesse, posizione lunga o liquidità. Ingresso e uscita all’apertura successiva al segnale. Se manca la seduta attesa il segnale scade. Nessuna leva, nessun rendimento della liquidità, fiscalità, dividendi o impatto dei volumi. Il capitale finale include le posizioni aperte valutate all’ultima chiusura. Il calo massimo misura la perdita dal picco, con valutazioni alle chiusure e alle esecuzioni.</p>
    <p>I risultati sono simulazioni su campioni limitati. Non costituiscono previsioni né indicazioni di investimento.</p></div>`
    );
  }
  function issues() {
    const reasons = {
      end_of_window: 'Fine della finestra',
      expected_bar_missing: 'Seduta attesa assente',
      rejected_cash_constraint: 'Capitale insufficiente',
    };
    show(
      'Qualità della simulazione',
      `<p>Indicatori reinizializzati dopo i vuoti nei dati. I segnali scaduti non vengono ritardati. Se una posizione attraversa una lacuna il calo massimo complessivo è indisponibile.</p>
    <h3>Interruzioni</h3><p>${run.gaps.map(date).join(', ') || 'Nessuna'}</p><h3>Segnali saltati</h3><p>${run.skipped.map((s) => date(s.date) + ' · ' + reasons[s.reason]).join('<br>') || 'Nessuno'}</p>`
    );
  }
  const json = (name, obj) => download(name + '.json', JSON.stringify(obj, null, 2));
  function report() {
    json('risultati-' + section, {
      ...session(),
      name: versionName || R.variant(cfg),
      section,
      exposure,
      previouslyViewed: !!revealed(),
      exported: new Date().toISOString(),
      metrics: run.metrics,
      open: run.open,
      window: run.window,
      skipped: run.skipped,
      gaps: run.gaps,
      fills: run.fills,
      curve: run.curve,
    });
  }
  async function action(key) {
    if (key === 'legacy') { mode = 'daily'; return render(); }
    if (key === 'builder') { mode = 'intraday'; return render(); }
    if (['lab', 'archive', 'compare', 'data'].includes(key)) return move(key);
    if (['verify', 'save', 'export'].includes(key) && $('#dirty') && !$('#dirty').hidden) {
      applyForm();
    }
    if (key.startsWith('preset-')) return changeDemo(key.slice(7));
    if (key.startsWith('export-')) return json('versione', archive[Number(key.slice(7))]);
    if (key.startsWith('delete-')) {
      const i = Number(key.slice(7));
      return show(
        'Rimuovi versione',
        `<p>Vuoi rimuovere ${h(archive[i].name)} v${archive[i].version} da questo browser?</p>${button('remove-' + i, 'Rimuovi versione', 'trash', 'negative')}`
      );
    }
    if (key.startsWith('remove-')) {
      const kept = archive.filter((_, i) => i !== Number(key.slice(7)));
      write('archive', kept);
      archive = kept;
      modal.close();
      render();
      return;
    }
    const ops = {
      configure: () => {
        $('#setup').scrollIntoView({ block: 'start' });
        $('#dataset').focus({ preventScroll: true });
      },
      generate,
      save: savePrompt,
      script: editScript,
      verify: checkPrompt,
      reveal: expose,
      issues,
      help: guide,
      export: report,
      back: () => commit(cfg, ratio, currency, null, versionName),
      benchmark: () => {
        benchmark = !benchmark;
        render();
      },
      restore: () => commit({ ...R.base, calendar: cfg.calendar }, 70),
      sample: () => download('modello.csv', D.csv(D.demo('trend').slice(0, 100)), 'text/csv'),
      'grid-csv': () => {
        const output = R.variantsCsv(R.rank(rows, order), {
          fingerprint,
          ratio,
          currency,
          first: bars[0].date,
          last: bars[split() - 1].date,
        });
        download('confronto.csv', output, 'text/csv');
      },
      ledger: () => download('operazioni.csv', R.ledgerCsv(run), 'text/csv'),
      next: () => {
        offset += 8;
        render();
      },
      prev: () => {
        offset = Math.max(0, offset - 8);
        render();
      },
      close: () => modal.close(),
      import: () =>
        show(
          'Apri una prova',
          `<form id="read-json"><p>Usa un file JSON creato da questa versione del laboratorio. I valori vengono ricalcolati dai dati.</p>
      <label>File Trade-X<input type="file" accept=".json,application/json" required></label><button class="primary">Apri versione</button></form>`
        ),
    };
    if (Object.hasOwn(ops, key)) return ops[key]();
  }
  document.addEventListener('click', async (e) => {
    const target = e.target.closest('button');
    if (!target || target.disabled) return;
    const d = target.dataset;
    try {
      if (d.cmp) return await composerAction(d.cmp, target);
      if (d.act) return await action(d.act);
      if (d.pick !== undefined) {
        const c = rows[Number(d.pick)].c,
          keep = rows;
        commit(c);
        rows = keep;
        window.scrollTo(0, 0);
      }
      if (d.load !== undefined) await restore(archive[Number(d.load)]);
      if (d.view) {
        view = d.view;
        render();
      }
      if (d.tab) {
        tab = d.tab;
        offset = 0;
        render();
      }
    } catch (err) {
      message(err);
    }
  });
  document.addEventListener('input', (e) => {
    if (e.target.closest('#setup') && mode === 'intraday') return;
    if (e.target.closest('#setup') && e.target.id !== 'dataset' && e.target.id !== 'mode') {
      $('#dirty').hidden = false;
      if (e.target.name === 'kind') $('#params').innerHTML = params({ ...cfg, kind: e.target.value });
      const v = Object.fromEntries(new FormData($('#setup')));
      $('#summary').textContent = ruleText(v);
    }
  });
  document.addEventListener('change', async (e) => {
    const { id, value } = e.target;
    try {
      if (e.target.hasAttribute('data-cmp-import')) {
        await importStrategy(e.target.files[0]);
        return;
      }
      if (id === 'mode') {
        mode = value === 'intraday' ? 'intraday' : 'daily';
        render();
        return;
      }
      if (id === 'dataset') {
        e.target.value = dataset;
        if (value === 'new') move('data');
        else await changeDemo(value);
      }
      if (id === 'order') {
        order = value;
        render();
      }
      if (id === 'family') {
        family = value;
        if (busy) {
          revision++;
          rows = [];
          return;
        }
        await generate();
      }
    } catch (err) {
      message(err);
    }
  });
  document.addEventListener('submit', async (e) => {
    e.preventDefault();
    const form = e.target,
      id = form.id;
    const data = Object.fromEntries(new FormData(form));
    try {
      if (id === 'setup' && mode === 'intraday') {
        const v = CMP.normalize(readComposer(form));
        if (CMP.isDaily(v)) CMP.compileDaily(v); else CMP.compile(v);
        cmp = v;
        openIntradayPicker(v);
      }
      if (id === 'setup' && mode === 'daily') {
        applyForm();
        notify('Backtest completato');
        if (innerWidth < 901) window.scrollTo(0, 0);
      }
      if (id === 'intraday-form') {
        const file = form.querySelector('input[type=file]').files[0];
        if (!file) throw Error('Scegli un file M1.');
        notify('Calcolo in corso…');
        intraday = await runIntraday(file, pendingIntraday);
        pendingIntraday = null;
        modal.close();
        render();
        notify('Backtest completato · ' + intraday.summary.trades + ' operazioni');
      }
      if (id === 'rules-form') {
        const v = draft(),
          custom = TXRules.parse(data.script);
        commit({ ...v.next, ...custom }, v.ratio, v.currency);
        notify('Regole convalidate e applicate');
      }
      if (id === 'save-version') {
        const name = data.name.trim();
        if (!name) throw Error('Inserisci il nome della strategia.');
        if (!fingerprint) throw Error('Impronta della serie non disponibile in questo browser.');
        const version = 1 + Math.max(0, ...archive.filter((x) => x.name === name).map((x) => x.version));
        const entry = {
          ...session(),
          name,
          version,
          notes: data.notes,
          saved: new Date().toISOString(),
          consulted: !!revealed(),
        };
        const next = [entry, ...archive];
        write('archive', next);
        archive = next;
        versionName = name;
        modal.close();
        render();
        notify(name + ' · v' + version + ' salvata');
      }
      if (id === 'read-json') {
        const file = form.querySelector('input').files[0];
        if (file.size > 15 * 1024 * 1024) throw Error('File JSON troppo grande.');
        let parsed;
        try {
          parsed = JSON.parse(await file.text());
        } catch {
          throw Error('File JSON non leggibile.');
        }
        await restore(parsed);
      }
      if (id === 'csv-form') {
        const file = $('#csv-file').files[0];
        if (file.size > 2097152) throw Error('Il file supera 2 MiB.');
        const prices = D.parse(await file.text(), data.calendar);
        const prepared = await prepare(prices, 'csv', data.instrument.trim() || 'Serie importata');
        if (!form.isConnected) return;
        const next = { ...cfg, calendar: data.calendar };
        R.bounds(prices.length, ratio, 'train');
        try {
          commit(next, ratio, data.currency, prepared);
        } catch (error) {
          if (!/Dati insufficienti/.test(error.message)) throw error;
          commit({ ...next, kind: 'ema', fast: 5, slow: 15 }, ratio, data.currency, prepared);
          notify('Serie breve. Impostate medie esponenziali 5/15.');
        }
        window.scrollTo(0, 0);
      }
    } catch (err) {
      message(err);
    }
  });
  async function boot() {
    fingerprint = await R.digest(D.csv(bars)).catch(() => '');
    run = R.evaluate(bars, cfg, ratio);
    render();
  }
  boot().catch((err) => {
    $('#main').textContent = 'Impossibile aprire il laboratorio. ' + err.message;
  });
})();
