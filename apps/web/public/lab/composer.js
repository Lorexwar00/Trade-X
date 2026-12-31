/* Trade-X · Costruttore a blocchi. Una strategia è un elenco ordinato di blocchi: si compone in qualsiasi ordine
 * e si salva. Regole di lettura:
 *  - Box di sessione e Livello di riferimento (RL) sono contesto: definiscono la box e il livello, non filtrano.
 *  - I blocchi "Bias" e "Sweep" vengono prima dell'origine: il bias è un filtro al momento dello sweep.
 *  - Dallo sweep in poi, ogni blocco è uno stadio: passa, fallisce (il setup si chiude) oppure resta in attesa.
 *    Gli stadi si valutano in ordine, sulla stessa barra quando passano.
 *  - L'entrata è sulla chiusura M1 della barra in cui l'ultimo stadio passa. Stop allo sweep, target dall'RL se c'è
 *    il blocco RL obiettivo, altrimenti uscita alla chiusura forzata.
 * Causale: usa solo barre chiuse. Nessun accesso a rete o storage. Dipende da intraday.js, cascade.js, tokyo-sweep.js. */
(function () {
  'use strict';
  const I = (typeof require !== 'undefined') ? require('./intraday.js') : window.TradeXIntraday;
  const C = (typeof require !== 'undefined') ? require('./cascade.js') : window.TradeXCascade;
  const TS = (typeof require !== 'undefined') ? require('./tokyo-sweep.js') : window.TradeXTokyoSweep;
  const E = (typeof require !== 'undefined') ? require('./engine.js') : window.TXEngine;

  const PIP = 0.0001;
  const ZONE_CODE = { 'Asia/Tokyo': 9, UTC: 0 };
  const zoneOf = (z) => (z in ZONE_CODE ? ZONE_CODE[z] : z);
  const SESSION_OPTIONS = {
    Tokyo: { name: 'Tokyo', start: '08:00', end: '14:00', zone: 'Asia/Tokyo' },
    Londra: { name: 'Londra', start: '08:00', end: '16:30', zone: 'Europe/London' },
    'New York': { name: 'New York', start: '09:30', end: '16:00', zone: 'America/New_York' },
    'Tokyo box (23–05 UTC)': { name: 'Tokyo box', start: '23:00', end: '05:00', zone: 'UTC' },
  };

  // Tipi di blocco: categoria, descrizione breve e campi modificabili.
  const TYPES = {
    box: {
      label: 'Box di sessione', kind: 'contesto',
      help: 'La sessione che forma la box. Obbligatorio: senza box non si apre nessun setup.',
      fields: [{ k: 'session', label: 'Sessione', type: 'session', default: 'Tokyo' }],
    },
    rl: {
      label: 'Livello di riferimento (RL)', kind: 'contesto',
      help: 'Massimo e minimo di una sessione scelta. Serve al blocco RL obiettivo e al blocco RL pivot.',
      fields: [
        { k: 'session', label: 'Sessione', type: 'session', default: 'Tokyo' },
        { k: 'mode', label: 'Quale occorrenza', type: 'select', default: 'beforeBox',
          options: { beforeBox: 'Ultima finita prima della box', lastCompleted: 'Ultima completata prima dell’entrata (come nel Pine)' } },
      ],
    },
    bias: {
      label: 'Bias (pivot 2+2)', kind: 'filtro',
      help: 'Filtro al momento dello sweep: long solo con bias rialzista, short solo con bias ribassista.',
      fields: [{ k: 'tf', label: 'Timeframe di bias', type: 'select', default: 240, options: { 30: 'M30', 60: 'H1', 240: 'H4', 1440: 'D1' } }],
    },
    sweep: {
      label: 'Sweep della box', kind: 'origine',
      help: 'Apre il setup: la box viene manipolata su una candela di struttura, con chiusura nel terzo estremo (tipo A) o tocco entro i pip (tipo B).',
      fields: [
        { k: 'sweepType', label: 'Tipo', type: 'select', default: 'both', options: { both: 'A e B', A: 'solo A', B: 'solo B' } },
        { k: 'touchPips', label: 'Tocco entro (pip)', type: 'number', default: 3, min: 0, step: 0.5 },
      ],
    },
    choc: {
      label: 'Choc 1 e choc 2', kind: 'stadio',
      help: 'Due rotture di struttura dopo lo sweep. Dopo il choc 2 si calcola la zona. Serve prima del blocco Zona.',
      fields: [],
    },
    zona: {
      label: 'Zona di ingresso', kind: 'stadio',
      help: 'Il prezzo tocca la zona tra la quota alta e quella bassa dell’impulso (default 75% e 78,6%).',
      fields: [
        { k: 'zoneHigh', label: 'Quota alta', type: 'number', default: 0.75, min: 0, max: 1, step: 0.001 },
        { k: 'zoneLow', label: 'Quota bassa', type: 'number', default: 0.786, min: 0, max: 1, step: 0.001 },
      ],
    },
    pivot: {
      label: 'RL come pivot', kind: 'stadio',
      help: 'Un segnale sul livello RL mentre il setup è in zona. Bozza provvisoria: rottura, rimbalzo, sweep.',
      fields: [
        { k: 'signal', label: 'Segnale', type: 'select', default: 'Rottura', options: { Rottura: 'Rottura', Rimbalzo: 'Rimbalzo', Sweep: 'Sweep' } },
        { k: 'tolPips', label: 'Tolleranza (pip)', type: 'number', default: 2, min: 0, step: 0.5 },
      ],
    },
    medie: {
      label: 'Medie EMA (M1)', kind: 'stadio',
      help: 'Entrata: chiusura M1 sopra (sotto) tutte le medie.',
      fields: [{ k: 'periods', label: 'Periodi', type: 'text', default: '8, 18, 50, 200' }],
    },
    rltp: {
      label: 'RL obiettivo (TP) con R minimo', kind: 'stadio',
      help: 'Il target è l’RL, dalla parte giusta del prezzo. Il setup apre solo se la distanza è almeno R minimo volte lo stop.',
      fields: [{ k: 'minR', label: 'R minimo (0 = nessuno)', type: 'number', default: 3, min: 0, step: 0.5 }],
    },
    regola: {
      label: 'Regola giornaliera', kind: 'giornaliera',
      help: 'Regola vecchia del Lab (SMA, EMA, RSI o breakout) su barre D1 ricavate dal M1 in UTC. Da sola nella strategia: esegue il motore giornaliero, con capitale, costi e allocazione.',
      fields: [
        { k: 'model', label: 'Modello', type: 'select', default: 'ema', options: { sma: 'SMA (incrocio)', ema: 'EMA (incrocio)', rsi: 'RSI (soglie)', breakout: 'Breakout (massimo/minimo)' } },
        { k: 'fast', label: 'Periodo breve (SMA, EMA) o di uscita (breakout)', type: 'number', default: 10, min: 2, max: 250, step: 1 },
        { k: 'slow', label: 'Periodo lungo (SMA, EMA) o di ingresso (breakout)', type: 'number', default: 30, min: 2, max: 250, step: 1 },
        { k: 'period', label: 'Periodo RSI', type: 'number', default: 14, min: 2, max: 250, step: 1 },
        { k: 'lower', label: 'Soglia RSI inferiore', type: 'number', default: 30, min: 0, max: 100, step: 1 },
        { k: 'upper', label: 'Soglia RSI superiore', type: 'number', default: 70, min: 0, max: 100, step: 1 },
        { k: 'capital', label: 'Capitale', type: 'number', default: 10000, min: 100, max: 10000000, step: 100 },
        { k: 'allocation', label: 'Allocazione (%)', type: 'number', default: 100, min: 1, max: 100, step: 1 },
        { k: 'feeBps', label: 'Commissione (punti base)', type: 'number', default: 0, min: 0, max: 200, step: 1 },
        { k: 'slipBps', label: 'Slippage (punti base)', type: 'number', default: 0, min: 0, max: 200, step: 1 },
        { k: 'calendar', label: 'Calendario', type: 'select', default: 'weekdays', options: { weekdays: 'Lun–ven', daily: '7 su 7' } },
      ],
    },
  };
  const ORDER_TYPES = Object.keys(TYPES);

  const SETTINGS_DEFAULT = {
    structTf: 5,                         // timeframe di struttura (sweep, choc): minuti
    searchFrom: '09:00', searchTo: '16:00', // finestra di ricerca dei setup, ora di Roma
    forcedAt: '22:00',                   // chiusura forzata, ora di Roma
    maxPerDay: 1,
    costPips: 0,
  };

  function defaultParams(type) {
    const out = {};
    TYPES[type].fields.forEach((f) => { out[f.k] = f.default; });
    return out;
  }

  // Strategia vuota: solo le impostazioni generali.
  function emptyStrategy(name) {
    return { format: 'trade-x-strategy/1', name: name || 'Nuova strategia', blocks: [], settings: { ...SETTINGS_DEFAULT } };
  }
  function block(type, params) {
    return { type, params: { ...defaultParams(type), ...(params || {}) } };
  }
  // Strategia Tokyo sweep come prima strategia salvata.
  function tokyoSweep(options) {
    const o = options || {};
    const blocks = [
      block('box', { session: 'Tokyo' }),
      block('rl', { session: 'Tokyo', mode: 'beforeBox' }),
      block('bias', { tf: 240 }),
      block('sweep', { sweepType: 'both', touchPips: 3 }),
      block('choc', {}),
      block('zona', { zoneHigh: 0.75, zoneLow: 0.786 }),
      o.pivot ? block('pivot', { signal: o.pivot, tolPips: 2 }) : null,
      block('medie', { periods: '8, 18, 50, 200' }),
      o.pivot ? null : block('rltp', { minR: o.minR === undefined ? 3 : o.minR }),
    ].filter(Boolean);
    return { format: 'trade-x-strategy/1', name: 'Tokyo sweep', blocks, settings: { ...SETTINGS_DEFAULT, costPips: o.costPips || 0 }, builtin: true };
  }

  const isStage = (b) => TYPES[b.type].kind === 'stadio';

  // Controlla la strategia e la traduce in un piano eseguibile. Lancia errori in italiano.
  // Regola giornaliera: il blocco è da solo nella strategia. Non passa dal motore intraday.
  const isDaily = (strategy) => (strategy.blocks || []).some((b) => b.type === 'regola');

  function compileDaily(strategy) {
    const blocks = strategy.blocks || [];
    if (blocks.length !== 1) throw Error('La regola giornaliera va usata da sola: crea una strategia separata per gli altri blocchi.');
    const p = { ...defaultParams('regola'), ...blocks[0].params };
    const cfg = {
      kind: p.model, calendar: p.calendar,
      capital: Number(p.capital), allocation: Number(p.allocation), feeBps: Number(p.feeBps), slipBps: Number(p.slipBps),
    };
    if (p.model === 'rsi') {
      Object.assign(cfg, { period: Number(p.period), lower: Number(p.lower), upper: Number(p.upper) });
    } else {
      Object.assign(cfg, { fast: Number(p.fast), slow: Number(p.slow) });
    }
    return { cfg, label: TYPES.regola.fields[0].options[p.model] || p.model };
  }

  // Barre D1 UTC nel formato del motore giornaliero, ricavate dal M1. Con calendario lun–ven i giorni del fine
  // settimana non entrano: l'apertura domenicale del forex resta nel primo giorno utile, non in una barra a sé.
  function dailyBars(m1, calendar) {
    return I.aggregate(m1, 1440)
      .map((b) => ({ date: new Date(b.t).toISOString().slice(0, 10), open: b.o, high: b.h, low: b.l, close: b.c, day: new Date(b.t).getUTCDay() }))
      .filter((b) => calendar !== 'weekdays' || (b.day !== 0 && b.day !== 6))
      .map(({ day, ...bar }) => bar);
  }

  // Esegue la regola giornaliera sul file M1. Restituisce il risultato del motore e le barre usate.
  function runDaily(strategy, m1) {
    const { cfg, label } = compileDaily(strategy);
    const bars = dailyBars(m1, cfg.calendar);
    const result = E.run(bars, cfg);
    return { label, cfg, bars: bars.length, result };
  }

  function compile(strategy) {
    const blocks = strategy.blocks || [];
    if (isDaily(strategy)) throw Error('La regola giornaliera non si combina con gli altri blocchi.');
    blocks.forEach((b) => { if (!TYPES[b.type]) throw Error('Blocco sconosciuto: ' + b.type); });
    const boxes = blocks.filter((b) => b.type === 'box');
    if (boxes.length !== 1) throw Error('Serve esattamente un blocco Box di sessione.');
    const sweeps = blocks.filter((b) => b.type === 'sweep');
    if (sweeps.length !== 1) throw Error('Serve esattamente un blocco Sweep della box.');
    const si = blocks.indexOf(sweeps[0]);
    const before = blocks.slice(0, si);
    const after = blocks.slice(si + 1);
    before.forEach((b) => {
      if (isStage(b)) throw Error('Il blocco “' + TYPES[b.type].label + '” va dopo lo sweep.');
    });
    after.forEach((b) => { if (b.type === 'bias') throw Error('Il bias va prima dello sweep.'); });
    const stages = after.filter(isStage);
    const rl = blocks.find((b) => b.type === 'rl') || null;
    const pivot = stages.find((b) => b.type === 'pivot') || null;
    const rltp = stages.find((b) => b.type === 'rltp') || null;
    if ((pivot || rltp) && !rl) throw Error('I blocchi RL (obiettivo o pivot) richiedono un blocco Livello di riferimento (RL).');
    const zi = stages.findIndex((b) => b.type === 'zona');
    const pi = stages.findIndex((b) => b.type === 'pivot');
    if (pi >= 0 && (zi < 0 || zi > pi)) throw Error('Il blocco RL pivot va dopo la Zona di ingresso.');
    const medieIdx = stages.findIndex((b) => b.type === 'medie');
    if (medieIdx >= 0 && stages.some((b, j) => b.type === 'medie' && j !== medieIdx)) throw Error('Le medie EMA compaiono una sola volta.');
    if (zi >= 0 && !stages.slice(0, zi).some((b) => b.type === 'choc')) throw Error('Il blocco Zona va dopo il blocco Choc 1 e choc 2.');
    if (stages.filter((b) => b.type === 'zona').length > 1 || stages.filter((b) => b.type === 'choc').length > 1) {
      throw Error('Choc e Zona possono comparire una sola volta.');
    }
    const s = { ...SETTINGS_DEFAULT, ...(strategy.settings || {}) };
    return {
      box: boxes[0], sweep: sweeps[0], bias: before.find((b) => b.type === 'bias') || null,
      rl, stages, settings: s,
      zona: stages.find((b) => b.type === 'zona') || null,
    };
  }

  function levelsOfSession(m1, sessionName) {
    const def = SESSION_OPTIONS[sessionName];
    if (!def) throw Error('Sessione sconosciuta: ' + sessionName);
    return TS.levelsOf(m1, { name: def.name, start: def.start, end: def.end, zone: zoneOf(def.zone) });
  }

  // Esegue la strategia sulle barre M1. Restituisce segnali nello stesso formato di tokyo-sweep.js.
  function run(strategy, m1) {
    const plan = compile(strategy);
    const cfg = plan.settings;
    const m5 = I.aggregate(m1, cfg.structTf);
    const biasTf = plan.bias ? plan.bias.params.tf : 240;
    const hb = I.aggregate(m1, biasTf);
    const closes = m1.map((b) => b.c);
    const boxLevels = levelsOfSession(m1, plan.box.params.session);
    const refLevels = plan.rl ? levelsOfSession(m1, plan.rl.params.session) : [];
    const refMode = plan.rl ? plan.rl.params.mode : 'beforeBox';
    const emaSets = plan.stages.filter((b) => b.type === 'medie').map((b) => ({ block: b, periods: parseList(b.params.periods), ema: null }));
    emaSets.forEach((e) => { e.ema = e.periods.map((n) => C.ema(closes, n)); });
    const zonaP = plan.zona ? plan.zona.params : { zoneHigh: 0.75, zoneLow: 0.786 };
    const fc = { zone: 'Europe/Rome', at: cfg.forcedAt };
    const sw = plan.sweep.params;
    const sweepP = { requireBias: !!plan.bias, sweepType: sw.sweepType, thirdMin: 2 / 3, touchPips: sw.touchPips };
    const searchWindow = { zone: 'Europe/Rome', start: cfg.searchFrom, end: cfg.searchTo };

    const h4Pivots = C.confirmedPivots(hb, 2, 2).sort((a, b) => a.confirmAt - b.confirmAt);
    const signals = [];
    const stats = { setups: 0, invalidated: 0, expired: 0, rejectedRL: 0, rejectedMinR: 0, stages: plan.stages.map(() => ({ passed: 0, failed: 0 })) };
    const choc = { choc1: 0, choc2: 0, zone: 0 };
    let hbCount = 0, bias = null, ph = 0, lastHighPivot = null, lastLowPivot = null;
    let mIdx = 0, day = null, dayTrades = 0, setup = null;

    for (let i = 0; i < m1.length; i++) {
      const bar = m1[i];
      const at = bar.closeAt;

      // Bias: aggiornato alla chiusura delle barre di bias.
      while (hbCount < hb.length && hb[hbCount].closeAt <= at) {
        const hbar = hb[hbCount];
        while (ph < h4Pivots.length && h4Pivots[ph].confirmAt <= at) {
          if (h4Pivots[ph].kind === 'high') lastHighPivot = h4Pivots[ph]; else lastLowPivot = h4Pivots[ph];
          ph++;
        }
        if (lastHighPivot && hbar.c > lastHighPivot.price) bias = 'long';
        else if (lastLowPivot && hbar.c < lastLowPivot.price) bias = 'short';
        hbCount++;
      }

      const box = TS.lastBefore(boxLevels, at);
      if (box && box.startAt !== day) { day = box.startAt; dayTrades = 0; setup = null; }
      if (!box || dayTrades >= cfg.maxPerDay) continue;

      while (mIdx < m5.length && m5[mIdx].closeAt <= at) mIdx++;
      const lastM5 = mIdx > 0 ? m5[mIdx - 1] : null;
      const structClose = !!lastM5 && lastM5.closeAt === at;
      const local = TS.localMinutes(searchWindow.zone, at);
      const inWindow = local >= TS.hhmmToMin(searchWindow.start) && local < TS.hhmmToMin(searchWindow.end);

      // Origine: lo sweep sulla struttura chiusa, con i filtri del bias.
      if (!setup && inWindow && structClose && lastM5.closeAt > box.availableFrom) {
        const found = TS.findSweep(lastM5, box, bias, sweepP);
        if (found) {
          stats.setups++;
          setup = { dir: found.dir, box, sweep: found, sweepIdx: mIdx - 1, choc1: null, choc2: null, zone: null, touched: false,
            pivotOk: false, target: null, rr: null, k: 0, forcedAt: TS.nextForcedClose(fc, at) };
        }
      }
      if (!setup) continue;

      // Invalidazione: rottura dello sweep prima dell'entrata.
      if ((setup.dir === 'long' && bar.l < setup.sweep.low) || (setup.dir === 'short' && bar.h > setup.sweep.high)) {
        stats.invalidated++; setup = null; continue;
      }
      // Chiusura forzata: il setup non entra dopo l'ora di chiusura del suo giorno.
      if (setup.forcedAt !== null && at >= setup.forcedAt) { stats.expired++; setup = null; continue; }

      // Stadi in ordine. Uno stadio che passa fa avanzare al successivo sulla stessa barra.
      while (setup && setup.k < plan.stages.length) {
        const k = setup.k;
        const st = plan.stages[k];
        const r = evalStage(st, setup, {
          i, bar, at, closes, m1, m5, mIdx, structClose, lastM5, emaSets, zonaP, refLevels, refMode, box, cfg, stats, choc,
        });
        if (r === true) { stats.stages[k].passed++; setup.k++; continue; }
        if (r === false) { stats.stages[k].failed++; setup = null; break; }
        break; // in attesa
      }
      if (setup && setup.k === plan.stages.length) {
        const entry = closes[i];
        const stop = setup.sweep.dir === 'long' ? setup.sweep.low : setup.sweep.high;
        signals.push({ t: at, dir: setup.dir, entry, stop, rr: setup.rr, target: setup.target, zone: setup.zone,
          sweepType: setup.sweep.type, box: { high: setup.box.high, low: setup.box.low }, forcedCloseAt: TS.nextForcedClose(fc, at) });
        dayTrades++;
        setup = null;
      }
    }
    signals.stats = stats;
    signals.choc = choc;
    signals.plan = plan;
    return signals;
  }

  function parseList(text) {
    return String(text || '').split(',').map((x) => Number(x.trim())).filter((x) => x > 0);
  }

  // Valuta uno stadio. true = passa, false = il setup si chiude, null = in attesa.
  function evalStage(st, setup, c) {
    const p = st.params;
    const long = setup.dir === 'long';
    switch (st.type) {
      case 'choc': {
        if (!c.structClose) return null;
        TS.advanceChoc(setup, c.m5, c.mIdx - 1, { zoneHigh: c.zonaP.zoneHigh, zoneLow: c.zonaP.zoneLow }, c.choc);
        return setup.choc2 ? true : null;
      }
      case 'zona': {
        if (!setup.zone) return null;
        if (long ? c.bar.l <= setup.zone.top : c.bar.h >= setup.zone.top) { c.stats.touched = (c.stats.touched || 0) + 1; return true; }
        return null;
      }
      case 'pivot': {
        if (!setup.zone) return null;
        const ref = TS.lastBefore(c.refLevels, setup.box.startAt);
        const refNow = c.refMode === 'lastCompleted' ? TS.lastBefore(c.refLevels, c.at) : ref;
        const prev = c.i > 0 ? c.m1[c.i - 1] : null;
        if (TS.rlPivotSignal(p.signal, setup.dir, refNow, c.bar, prev, p.tolPips * PIP)) return true;
        return null;
      }
      case 'medie': {
        const set = c.emaSets.find((e) => e.block === st);
        const emaOk = set.ema.every((e) => (long ? c.closes[c.i] > e[c.i] : c.closes[c.i] < e[c.i]));
        return emaOk ? true : null;
      }
      case 'rltp': {
        const refNow = c.refMode === 'lastCompleted' ? TS.lastBefore(c.refLevels, c.at) : TS.lastBefore(c.refLevels, setup.box.startAt);
        const target = refNow ? (long ? refNow.high : refNow.low) : null;
        const entry = c.closes[c.i];
        const rightSide = target === null || (long ? target > entry : target < entry);
        if (!rightSide) { c.stats.rejectedRL++; return false; }
        const stop = long ? setup.sweep.low : setup.sweep.high;
        const risk = Math.abs(entry - stop);
        const rr = target !== null && risk > 0 ? Math.abs(target - entry) / risk : null;
        if (p.minR > 0 && (rr === null || rr < p.minR)) { c.stats.rejectedMinR++; return false; }
        setup.target = target; setup.rr = rr;
        return true;
      }
      default:
        throw Error('Stadio non gestito: ' + st.type);
    }
  }

  // Lettura di una strategia salvata (JSON): controlla formato, tipi di blocco e parametri.
  function normalize(obj) {
    if (!obj || obj.format !== 'trade-x-strategy/1') throw Error('File non riconosciuto: non è una strategia Trade-X.');
    const name = String(obj.name || 'Strategia').slice(0, 80);
    if (!Array.isArray(obj.blocks)) throw Error('Strategia senza blocchi.');
    const blocks = obj.blocks.map((b, i) => {
      if (!b || !TYPES[b.type]) throw Error('Blocco ' + (i + 1) + ' sconosciuto.');
      const params = { ...defaultParams(b.type) };
      TYPES[b.type].fields.forEach((f) => {
        if (b.params && b.params[f.k] !== undefined) {
          const v = b.params[f.k];
          if (f.type === 'number' || typeof f.default === 'number') {
            const n = Number(v);
            if (!Number.isFinite(n)) throw Error('Blocco ' + (i + 1) + ': valore non numerico per ' + f.label + '.');
            params[f.k] = n;
          } else params[f.k] = String(v);
        }
      });
      return { type: b.type, params };
    });
    const settings = { ...SETTINGS_DEFAULT };
    Object.keys(SETTINGS_DEFAULT).forEach((k) => {
      if (obj.settings && obj.settings[k] !== undefined) {
        const d = SETTINGS_DEFAULT[k];
        settings[k] = typeof d === 'number' ? Number(obj.settings[k]) : String(obj.settings[k]);
        if (typeof d === 'number' && !Number.isFinite(settings[k])) throw Error('Impostazione non numerica: ' + k + '.');
      }
    });
    return { format: 'trade-x-strategy/1', name, blocks, settings };
  }
  function toJSON(strategy) {
    return JSON.stringify({ format: 'trade-x-strategy/1', name: strategy.name, blocks: strategy.blocks, settings: strategy.settings }, null, 2);
  }

  const api = { TYPES, ORDER_TYPES, SESSION_OPTIONS, SETTINGS_DEFAULT, emptyStrategy, tokyoSweep, block, defaultParams, compile, run, isDaily, compileDaily, dailyBars, runDaily, parseList, normalize, toJSON };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (typeof window !== 'undefined') window.TradeXComposer = api;
})();
