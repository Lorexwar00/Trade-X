/* Trade-X · Motore a cascata multi-timeframe e multi-strumento (primo slice).
 * Ogni livello di filtro è una funzione che riceve il contesto causale a un istante `at`
 * e restituisce PASS o FAIL. Un segnale esiste solo quando tutti i livelli passano nello stesso istante.
 * Nessun accesso a rete o storage. I dati chiusi arrivano già aggregati (vedi intraday.js). */
(function () {
  'use strict';

  // Cursore monotono per serie: avanza solo in avanti, quindi il costo totale è lineare.
  // count(at) restituisce quante barre sono chiuse a `at`; le barre restano nell'array originale.
  function makeCursor(bars) {
    let i = 0;
    return function count(at) {
      while (i < bars.length && bars[i].closeAt <= at) i++;
      return i;
    };
  }

  // Pivot confermati: un massimo (minimo) è confermato quando sono trascorse `right` barre chiuse.
  // Causale: confirmAt è il closeAt dell'ultima barra usata per la conferma.
  function confirmedPivots(bars, left, right) {
    const out = [];
    for (let i = left; i + right < bars.length; i++) {
      let hi = true, lo = true;
      for (let k = i - left; k <= i + right; k++) {
        if (k === i) continue;
        if (bars[k].h >= bars[i].h) hi = false;
        if (bars[k].l <= bars[i].l) lo = false;
      }
      const confirmAt = bars[i + right].closeAt;
      if (hi) out.push({ kind: 'high', price: bars[i].h, t: bars[i].t, confirmAt: confirmAt });
      if (lo) out.push({ kind: 'low', price: bars[i].l, t: bars[i].t, confirmAt: confirmAt });
    }
    return out;
  }

  // Bias da struttura: due massimi e due minimi confermati. HH+HL = long, LH+LL = short, altrimenti null.
  function structureBias(pivots, at) {
    const highs = pivots.filter(p => p.kind === 'high' && p.confirmAt <= at);
    const lows = pivots.filter(p => p.kind === 'low' && p.confirmAt <= at);
    if (highs.length < 2 || lows.length < 2) return null;
    const h1 = highs[highs.length - 2], h2 = highs[highs.length - 1];
    const l1 = lows[lows.length - 2], l2 = lows[lows.length - 1];
    if (h2.price > h1.price && l2.price > l1.price) return 'long';
    if (h2.price < h1.price && l2.price < l1.price) return 'short';
    return null;
  }

  function ema(values, period) {
    const k = 2 / (period + 1);
    const out = [];
    values.forEach(function (v, i) {
      out.push(i === 0 ? v : v * k + out[i - 1] * (1 - k));
    });
    return out;
  }

  // Esegue la cascata sulla serie di ingresso (es. M1). series: { key: barsChiuse[] }.
  // stages: [{ id, key, check(ctx) }] con check che restituisce { pass, detail }.
  // Segnale: primo istante in cui tutta la catena passa, dopo un istante in cui non passava.
  function run(stages, series, entryKey) {
    const cursors = {};
    Object.keys(series).forEach(k => { cursors[k] = makeCursor(series[k]); });
    const entry = series[entryKey] || [];
    const signals = [];
    let wasComplete = false;
    entry.forEach(function (bar) {
      const at = bar.closeAt;
      const ctx = {
        at: at,
        // Barre chiuse fino a `at` (prefisso dell'array): nessuna barra in formazione.
        closed: function (key) {
          const arr = series[key] || [];
          return arr.slice(0, cursors[key] ? cursors[key](at) : 0);
        },
        count: function (key) {
          return cursors[key] ? cursors[key](at) : 0;
        },
        state: {}
      };
      const trace = [];
      let complete = true;
      for (const st of stages) {
        const r = st.check(ctx) || { pass: false };
        trace.push({ id: st.id, pass: !!r.pass, detail: r.detail || null });
        if (!r.pass) { complete = false; break; }
      }
      if (complete && !wasComplete) signals.push({ t: at, trace: trace });
      wasComplete = complete;
    });
    return signals;
  }

  const api = { makeCursor, confirmedPivots, structureBias, ema, run };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (typeof window !== 'undefined') window.TradeXCascade = api;
})();
