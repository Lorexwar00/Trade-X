/* Ricerca locale. Il generatore riceve esclusivamente il segmento di sviluppo. */
(function () {
  'use strict';
  const base = Object.freeze({
    kind: 'ema',
    fast: 10,
    slow: 30,
    period: 14,
    lower: 30,
    upper: 70,
    capital: 10000,
    feeBps: 5,
    slipBps: 3,
    allocation: 100,
    calendar: 'weekdays',
  });
  const models = Object.freeze({
    ema: 'Medie esponenziali',
    sma: 'Medie semplici',
    rsi: 'Rientro RSI',
    breakout: 'Rottura del canale',
  });
  const presets = Object.freeze({
    trend: 'Trend crescente',
    range: 'Mercato laterale',
    shock: 'Crollo e ripresa',
  });
  const variant = (c) =>
    c.kind === 'rsi'
      ? 'RSI ' + c.period + ' · ' + c.lower + '/' + c.upper
      : (c.kind === 'breakout' ? 'Canale' : c.kind.toUpperCase()) + ' ' + c.fast + '/' + c.slow;
  const keys = [
    'kind',
    'fast',
    'slow',
    'period',
    'lower',
    'upper',
    'capital',
    'allocation',
    'feeBps',
    'slipBps',
    'calendar',
  ];
  function config(input) {
    const out = {};
    for (const k of keys) {
      const v = input[k] ?? base[k];
      if (
        k === 'kind'
          ? !Object.hasOwn(models, v) || typeof v !== 'string'
          : k === 'calendar'
            ? !['weekdays', 'daily'].includes(v)
            : !Number.isFinite(v)
      )
        throw Error('Configurazione non valida. Controlla i parametri.');
      out[k] = v;
    }
    return out;
  }
  function grid(initial, family = 'all') {
    if (family !== 'all' && !Object.hasOwn(models, family)) throw Error('Famiglia non riconosciuta.');
    const list = [];
    for (const kind of Object.keys(models)) {
      if (family !== 'all' && kind !== family) continue;
      if (kind === 'rsi') {
        for (const period of [7, 14, 21])
          for (const lower of [30, 40]) list.push({ ...initial, kind, period, lower, upper: 100 - lower });
      } else {
        for (const [fast, slow] of [
          [5, 15],
          [8, 21],
          [10, 30],
          [10, 50],
          [20, 50],
          [20, 100],
        ])
          list.push({ ...initial, kind, fast, slow });
      }
    }
    return list;
  }
  function bounds(length, ratio, section) {
    if (!Number.isInteger(length) || length < 60 || length > 10000)
      throw Error('Servono da 60 a 10.000 sedute.');
    if (![60, 70, 80].includes(ratio)) throw Error('Ripartizione non valida.');
    if (!['train', 'check'].includes(section)) throw Error('Sezione temporale sconosciuta.');
    const at = Math.floor((length * ratio) / 100);
    return section === 'check' ? { start: at, end: length } : { start: 0, end: at };
  }
  function evaluate(bars, cfg, ratio, section = 'train', engine = globalThis.TXEngine) {
    const { start, end } = bounds(bars.length, ratio, section);
    return engine.run(bars.slice(0, end), { ...config(cfg), start, end });
  }
  // Nessuna selezione per profitto sui dati di verifica. Un risultato non
  // calcolabile resta visibile con il suo motivo, fuori dalla graduatoria.
  async function generate(training, initial, family, progress = () => {}, engine = globalThis.TXEngine) {
    const gridList = grid(config(initial), family);
    const list = [];
    for (const [i, c] of gridList.entries()) {
      try {
        const { curve, metrics } = engine.run(training, { ...c, start: 0, end: training.length });
        const step = Math.max(1, Math.ceil(curve.length / 64));
        list.push({
          c,
          metrics,
          spark: curve.filter((x, j) => j % step === 0 || j === curve.length - 1).map((x) => x.equity),
        });
      } catch (e) {
        list.push({ c, error: e.message });
      }
      await progress(i + 1, gridList.length);
    }
    return list;
  }
  function rank(list, sort) {
    if (!['cycles', 'maxDrawdownPct', 'returnPct', 'expectancy'].includes(sort))
      throw Error('Ordinamento non valido.');
    const value = (row) => row.metrics?.[sort] ?? -Infinity;
    return list.slice().sort((a, b) => value(b) - value(a) || variant(a.c).localeCompare(variant(b.c), 'it'));
  }
  function variantsCsv(rows, meta) {
    // Solo valori del motore e identificatori della serie, mai testo libero del file.
    const headings = [
      'regola',
      'veloce',
      'lenta',
      'periodo_rsi',
      'soglia_bassa',
      'soglia_alta',
      'capitale',
      'valuta',
      'investito_pct',
      'fee_pb',
      'slippage_pb',
      'sviluppo_pct',
      'dal',
      'al',
      'rendimento_pct',
      'passivo_pct',
      'calo_max_pct',
      'cicli',
      'media_ciclo',
      'commissioni',
      'esito',
      'serie_sha256',
    ];
    const values = rows.map(({ c, metrics: m }) => {
      const rsi = c.kind === 'rsi';
      return [
        c.kind,
        rsi ? '' : c.fast,
        rsi ? '' : c.slow,
        rsi ? c.period : '',
        rsi ? c.lower : '',
        rsi ? c.upper : '',
        c.capital,
        meta.currency,
        c.allocation,
        c.feeBps,
        c.slipBps,
        meta.ratio,
        meta.first,
        meta.last,
        m?.returnPct,
        m?.benchmarkPct,
        m?.maxDrawdownPct,
        m?.cycles,
        m?.expectancy,
        m?.fees,
        !m ? 'non_valutabile' : m.maxDrawdownPct == null ? 'parziale' : 'calcolato',
        meta.fingerprint,
      ];
    });
    return [headings, ...values].map((line) => line.join(',')).join('\r\n') + '\r\n';
  }
  function ledgerCsv(run) {
    const rows = [['segnale', 'esecuzione', 'lato', 'quantita', 'prezzo', 'commissioni', 'risultato_ciclo']];
    for (const f of run.fills)
      rows.push([
        f.signalDate,
        f.date,
        f.side === 'buy' ? 'ingresso' : 'uscita',
        f.qty,
        f.price,
        f.fee,
        f.pnl ?? '',
      ]);
    return rows.map((row) => row.join(',')).join('\r\n') + '\r\n';
  }
  async function digest(text) {
    if (!globalThis.crypto?.subtle)
      throw Error('Per le impronte usa un browser recente in HTTPS, localhost o apri il file locale.');
    const sum = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text));
    return Array.from(new Uint8Array(sum), (x) => x.toString(16).padStart(2, '0')).join('');
  }
  const api = Object.freeze({
    base,
    models,
    presets,
    variant,
    config,
    grid,
    bounds,
    evaluate,
    generate,
    rank,
    variantsCsv,
    ledgerCsv,
    digest,
  });
  globalThis.TXResearch = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})();
