/* Trade-X · Configurazione Tokyo sweep (EURUSD, entrata M1) sul motore causale.
 * Regole: /mnt/project-files/pine/strategia-2-tokyo-sweep-regole.md (versione 2).
 * Parametri provvisori marcati in DEFAULTS. Nessun accesso a rete o storage. */
(function () {
  'use strict';
  const I = (typeof require !== 'undefined') ? require('./intraday.js') : window.TradeXIntraday;
  const C = (typeof require !== 'undefined') ? require('./cascade.js') : window.TradeXCascade;

  const PIP = 0.0001;
  const DEFAULTS = {
    sweepType: 'both',        // 'A' rottura e recupero, 'B' tocco senza rottura, 'both'
    thirdMin: 2 / 3,           // confermato da Lorenzo (30 dic 2026): long chiude nel terzo alto, short nel terzo basso
    touchPips: 3,              // confermato: tocco entro 3 pip dal bordo della box
    zoneHigh: 0.75, zoneLow: 0.786,
    emaPeriods: [8, 18, 50, 200], // EMA di XAUKILLER (Lorenzo, 30 dic 2026): chiusura sopra (sotto) tutte e quattro
    maxPerDay: 1,
    structureMinutes: 5,       // timeframe della struttura (sweep, choc, pivot): M5 di default
    biasMinutes: 240,          // timeframe del bias (pivot 2+2): H4 di default
    rlRole: 'TP',              // ruolo di RL: 'TP' (obiettivo) oppure 'Pivot' (segnale prima dell'entrata)
    rlSignal: 'Rottura',       // segnale del pivot: 'Rottura', 'Rimbalzo' o 'Sweep' (bozza provvisoria, regole del file)
    tolPips: 2,                // tolleranza dei segnali pivot in pip (default del file delle regole)
    minR: 3,                   // R minimo per aprire, confermato da Lorenzo (30 dic 2026): R >= 3 apre (0 = nessun filtro); R = distanza entrata-RL / distanza entrata-stop
    costPips: 0,               // spread e costi per operazione: parametro da definire (0 = lordo)
    requireBias: true,         // long solo con bias H4 rialzista, short solo con ribassista
    boxSession: { name: 'Tokyo', start: '23:00', end: '05:00', zone: 0 },              // fissa in UTC, nessuna ora legale
    refSessionName: 'Tokyo',    // sessione da cui viene l'RL: Tokyo (default, sessione precedente alla box), New York o Londra
    refMode: 'beforeBox',       // 'beforeBox' (default, decisione Lorenzo 30 dic 2026) oppure 'lastCompleted' (come nel Pine)
    refSession: null,           // opzionale: definizione personalizzata {name,start,end,zone}; se null si usa refSessionName
    searchWindow: { zone: 'Europe/Rome', start: '09:00', end: '16:00' },             // ricerca dei setup, ora di Roma
    forcedClose: { zone: 'Europe/Rome', at: '22:00' }                                 // chiusura forzata, ora di Roma
  };

  // Sessioni selezionabili come riferimento RL. Orari e fusi come nell'indicatore Pine (sessioni-rl-indicatore.pine).
  const REF_SESSIONS = {
    'New York': { name: 'New York', start: '09:30', end: '16:00', zone: 'America/New_York' },
    'Londra':   { name: 'Londra',   start: '08:00', end: '16:30', zone: 'Europe/London' },
    'Tokyo':    { name: 'Tokyo',    start: '08:00', end: '14:00', zone: 9 }   // Giappone: fuso fisso +9, senza ora legale
  };

  // Livelli di sessione per giorno, ordinati per fine sessione.
  function levelsOf(m1, def) {
    return I.sessionLevels(m1, I.sessionDef(def.name, def.start, def.end, def.zone))
      .sort((a, b) => a.availableFrom - b.availableFrom);
  }

  // Ultimo elemento con availableFrom <= at (lista ordinata): ricerca binaria.
  function lastBefore(list, at) {
    let lo = 0, hi = list.length - 1, best = null;
    while (lo <= hi) {
      const mid = (lo + hi) >> 1;
      if (list[mid].availableFrom <= at) { best = list[mid]; lo = mid + 1; } else hi = mid - 1;
    }
    return best;
  }

  // Scansione causale. m1: barre M1 chiuse (t, o, h, l, c, closeAt). Restituisce i segnali per direzione.
  function scan(m1, opts) {
    const p = Object.assign({}, DEFAULTS, opts || {});
    const m5 = I.aggregate(m1, p.structureMinutes); // nome storico: è il timeframe di struttura scelto
    const h4 = I.aggregate(m1, p.biasMinutes);      // nome storico: è il timeframe di bias scelto
    const closes = m1.map(b => b.c);
    const emas = p.emaPeriods.map(n => C.ema(closes, n));
    const boxLevels = levelsOf(m1, p.boxSession);
    const refDef = p.refSession || REF_SESSIONS[p.refSessionName] || REF_SESSIONS['New York'];
    const refLevels = levelsOf(m1, refDef);
    const signals = [];
    const stats = { setups: 0, choc1: 0, choc2: 0, zone: 0, touched: 0, invalidated: 0, emaOk: 0, rejectedRL: 0 };

    let h4Count = 0, bias = null, m5Idx = 0;
    // Pivot H4 calcolati una volta sola. La conferma di ogni pivot dipende solo dalle barre già chiuse,
    // quindi si leggono in ordine di conferma con un puntatore: nessun ricalcolo a ogni chiusura.
    const h4Pivots = C.confirmedPivots(h4, 2, 2).sort((a, b) => a.confirmAt - b.confirmAt);
    let ph = 0, lastH4High = null, lastH4Low = null;
    let setup = null;            // { dir, box, sweep, sweepIdx, choc1, choc2, zone, touched, day }
    let day = null, dayTrades = 0;

    for (let i = 0; i < m1.length; i++) {
      const bar = m1[i];
      const at = bar.closeAt;

      // H4: bias da chiusura oltre l'ultimo massimo/minimo confermato (pivot 2+2).
      while (h4Count < h4.length && h4[h4Count].closeAt <= at) {
        const hb = h4[h4Count];
        while (ph < h4Pivots.length && h4Pivots[ph].confirmAt <= at) {
          if (h4Pivots[ph].kind === 'high') lastH4High = h4Pivots[ph];
          else lastH4Low = h4Pivots[ph];
          ph++;
        }
        if (lastH4High && hb.c > lastH4High.price) bias = 'long';
        else if (lastH4Low && hb.c < lastH4Low.price) bias = 'short';
        h4Count++;
      }

      // Giorno di trading: cambia con la box.
      const box = lastBefore(boxLevels, at);
      if (box && box.startAt !== day) { day = box.startAt; dayTrades = 0; setup = null; }
      if (!box || dayTrades >= p.maxPerDay) continue;

      // Trova lo sweep dopo la box, su M5 chiusi (ricerca incrementale).
      while (m5Idx < m5.length && m5[m5Idx].closeAt <= at) m5Idx++;
      const lastM5 = m5Idx > 0 ? m5[m5Idx - 1] : null;
      const inWindow = localMinutes(p.searchWindow.zone, at) >= hhmmToMin(p.searchWindow.start) &&
        localMinutes(p.searchWindow.zone, at) < hhmmToMin(p.searchWindow.end);
      if (!setup && inWindow && lastM5 && lastM5.closeAt > box.availableFrom && lastM5.closeAt === at) {
        const found = findSweep(lastM5, box, bias, p);
        if (found) { stats.setups++; setup = { dir: found.dir, box: box, sweep: found, sweepIdx: m5Idx - 1, choc1: null, choc2: null, zone: null, touched: false, forcedAt: nextForcedClose(p.forcedClose, at) }; }
      }
      if (!setup) continue;

      // Invalidazione: rottura del minimo (massimo) di manipolazione prima dell'entrata.
      if (setup.dir === 'long' && bar.l < setup.sweep.low) { stats.invalidated++; setup = null; continue; }
      if (setup.dir === 'short' && bar.h > setup.sweep.high) { stats.invalidated++; setup = null; continue; }

      // Choc 1 e 2 su M5, dopo lo sweep.
      if (lastM5 && lastM5.closeAt === at && !setup.zone) {
        advanceChoc(setup, m5, m5Idx - 1, p, stats);
      }

      // Zona di ingresso e trigger su M1.
      if (setup.zone && !setup.touched) {
        if (setup.dir === 'long' ? bar.l <= setup.zone.top : bar.h >= setup.zone.top) { setup.touched = true; stats.touched++; }
      }
      // Chiusura forzata: un setup non entra dopo l'ora di chiusura del giorno in cui è nato.
      if (setup.forcedAt !== null && at >= setup.forcedAt) { stats.expired = (stats.expired || 0) + 1; setup = null; continue; }
      const isPivot = p.rlRole === 'Pivot';
      // RL: 'beforeBox' = ultima sessione di riferimento finita prima dell'inizio della box (es. Tokyo del giorno prima);
      // 'lastCompleted' = ultima occorrenza completata prima dell'entrata, come nel Pine.
      const refNow = p.refMode === 'lastCompleted' ? referenceFor(refLevels, at) : lastBefore(refLevels, setup.box.startAt);
      // Con ruolo Pivot, il segnale di RL deve avvenire mentre il setup è in zona, prima dell'entrata (stadio 3).
      if (setup.touched && isPivot && !setup.pivotOk && i > 0 && rlPivotSignal(p.rlSignal, setup.dir, refNow, bar, m1[i - 1], p.tolPips * PIP)) {
        setup.pivotOk = true; stats.pivotOk = (stats.pivotOk || 0) + 1;
      }
      if (setup.touched && (!isPivot || setup.pivotOk)) {
        const emaOk = emas.every(e => (setup.dir === 'long' ? closes[i] > e[i] : closes[i] < e[i]));
        if (emaOk) {
          stats.emaOk++;
          const ref = refNow;
          // Con ruolo Pivot non c'è un TP: l'uscita è lo stop oppure la chiusura forzata.
          const target = isPivot ? null : (ref ? (setup.dir === 'long' ? ref.high : ref.low) : null);
          const entry = closes[i];
          const rightSide = isPivot || target === null || (setup.dir === 'long' ? target > entry : target < entry);
          if (!rightSide) stats.rejectedRL++;
          // R minimo per aprire: distanza entrata-target divisa per distanza entrata-stop. Senza target non si può misurare.
          const stopPrice = setup.sweep.dir === 'long' ? setup.sweep.low : setup.sweep.high;
          const riskDist = Math.abs(entry - stopPrice);
          const rr = target !== null && riskDist > 0 ? Math.abs(target - entry) / riskDist : null;
          const meetsMinR = isPivot || !(p.minR > 0) || (rr !== null && rr >= p.minR);
          if (rightSide && !meetsMinR) stats.rejectedMinR = (stats.rejectedMinR || 0) + 1;
          if (rightSide && meetsMinR) {
            signals.push({ t: at, dir: setup.dir, entry: entry, stop: stopPrice, rr: rr,
              target: target, zone: setup.zone, sweepType: setup.sweep.type, box: { high: setup.box.high, low: setup.box.low },
              forcedCloseAt: nextForcedClose(p.forcedClose, at) });
            dayTrades++;
          }
          setup = null;
        }
      }
    }
    signals.stats = stats;
    return signals;
  }

  // Segnali di RL come pivot (bozza da strategia-2-tokyo-sweep-regole.md, da confermare con Lorenzo).
  // ref: { high, low } della sessione di riferimento. bar e prev: ultima barra M1 chiusa e la precedente. tol: tolleranza in prezzo.
  function rlPivotSignal(kind, dir, ref, bar, prev, tol) {
    if (!ref || !bar || !prev) return false;
    const hi = ref.high, lo = ref.low;
    if (dir === 'long') {
      if (kind === 'Rottura') return bar.c > hi && prev.c < hi;
      if (kind === 'Rimbalzo') return bar.l <= lo + tol && bar.c > lo;
      if (kind === 'Sweep') return bar.l < lo - tol && bar.c > lo;
    } else {
      if (kind === 'Rottura') return bar.c < lo && prev.c > lo;
      if (kind === 'Rimbalzo') return bar.h >= hi - tol && bar.c < hi;
      if (kind === 'Sweep') return bar.h > hi + tol && bar.c < hi;
    }
    return false;
  }

  // Minuti del giorno in un fuso, per un istante. Usata per la finestra di ricerca e la chiusura forzata.
  function localMinutes(zone, utcMs) {
    const off = zone === 0 ? 0 : I.zonedOffsetHours(zone, utcMs);
    const local = utcMs + off * 60 * 60000;
    return Math.floor(((local % 86400000) + 86400000) % 86400000 / 60000);
  }

  function hhmmToMin(text) {
    const m = /^(\d{2}):(\d{2})$/.exec(text);
    return (+m[1]) * 60 + (+m[2]);
  }

  // Prossima chiusura forzata (istante UTC) dopo utcMs, data l'ora locale del fuso.
  function nextForcedClose(fc, utcMs) {
    const target = hhmmToMin(fc.at);
    for (let k = 0; k < 3; k++) {
      const dayStart = Math.floor((utcMs + k * 86400000) / 86400000) * 86400000;
      const off = I.zonedOffsetHours(fc.zone, dayStart + 12 * 3600000);
      const candidate = dayStart + target * 60000 - off * 3600000;
      if (candidate > utcMs) return candidate;
    }
    return null;
  }

  function referenceFor(levels, at) {
    return lastBefore(levels, at);
  }

  // Sweep su una barra M5 chiusa dopo la box. Restituisce { dir, type, low, high } o null.
  function findSweep(b, box, bias, p) {
    const range = b.h - b.l;
    if (range <= 0) return null;
    const eps = 1e-9; // tolleranza sui float: 2/3 esatto deve passare
    const upperThird = (b.c - b.l) / range >= p.thirdMin - eps;
    const lowerThird = (b.h - b.c) / range >= p.thirdMin - eps;
    const out = [];
    // Long: sweep del minimo di box. Short: sweep del massimo di box.
    const longOk = !p.requireBias || bias === 'long';
    const shortOk = !p.requireBias || bias === 'short';
    if (longOk && (p.sweepType === 'A' || p.sweepType === 'both')) {
      if (b.l < box.low && b.c > box.low && upperThird) out.push({ dir: 'long', type: 'A', low: b.l, high: b.h });
    }
    if (longOk && (p.sweepType === 'B' || p.sweepType === 'both')) {
      const band = box.low + p.touchPips * PIP;
      if (b.l >= box.low && b.l <= band && b.c > band) out.push({ dir: 'long', type: 'B', low: b.l, high: b.h });
    }
    if (shortOk && (p.sweepType === 'A' || p.sweepType === 'both')) {
      if (b.h > box.high && b.c < box.high && lowerThird) out.push({ dir: 'short', type: 'A', low: b.l, high: b.h });
    }
    if (shortOk && (p.sweepType === 'B' || p.sweepType === 'both')) {
      const band = box.high - p.touchPips * PIP;
      if (b.h <= box.high && b.h >= band && b.c < band) out.push({ dir: 'short', type: 'B', low: b.l, high: b.h });
    }
    return out[0] || null;
  }

  // Choc 1 e 2 su M5 dopo lo sweep. idx = indice dell'ultima barra M5 chiusa.
  function advanceChoc(setup, m5, idx, p, stats) {
    const from = setup.sweepIdx;
    const win = m5.slice(from, idx + 1);
    const at = m5[idx].closeAt;
    const piv = C.confirmedPivots(win, 2, 2).filter(x => x.confirmAt <= at);
    const b = m5[idx];
    const long = setup.dir === 'long';
    if (!setup.choc1) {
      const ref = piv.filter(x => x.kind === (long ? 'high' : 'low')).pop();
      if (ref && (long ? b.c > ref.price : b.c < ref.price)) {
        setup.choc1 = { t: b.closeAt, level: ref.price, idx: idx };
        stats.choc1++;
      }
      return;
    }
    const choc1Open = m5[setup.choc1.idx].t;
    const after = piv.filter(x => x.kind === (long ? 'high' : 'low') && x.t > choc1Open);
    const ref2 = after.pop();
    if (ref2 && (long ? b.c > ref2.price : b.c < ref2.price)) {
      setup.choc2 = { t: b.closeAt, level: ref2.price, idx: idx };
      stats.choc2++; stats.zone++;
      const seg = m5.slice(from, idx + 1);
      const extreme = long ? Math.max(...seg.map(x => x.h)) : Math.min(...seg.map(x => x.l));
      const base = long ? setup.sweep.low : setup.sweep.high;
      const range = Math.abs(extreme - base);
      const zoneA = long ? extreme - p.zoneHigh * range : extreme + p.zoneHigh * range;
      const zoneB = long ? extreme - p.zoneLow * range : extreme + p.zoneLow * range;
      setup.zone = { top: long ? Math.max(zoneA, zoneB) : Math.min(zoneA, zoneB), bottom: long ? Math.min(zoneA, zoneB) : Math.max(zoneA, zoneB), extreme: extreme, base: base };
    }
  }

  // Esito di ogni segnale. Entrata alla chiusura del segnale; uscita sul primo evento tra stop, target
  // e chiusura forzata. Se stop e target cadono nella stessa barra, vince lo stop (caso prudente).
  // Gap: l'uscita è al prezzo di apertura se oltre il livello. costPips è sottratto a ogni operazione.
  function simulate(signals, m1, opts) {
    const p = Object.assign({ costPips: 0 }, opts || {});
    const cost = p.costPips * PIP;
    return signals.map(function (sg) {
      const risk = Math.abs(sg.entry - sg.stop);
      const dir = sg.dir === 'long' ? 1 : -1;
      // primo indice con closeAt > sg.t (barra successiva all'entrata)
      let lo = 0, hi = m1.length;
      while (lo < hi) { const mid = (lo + hi) >> 1; if (m1[mid].closeAt <= sg.t) lo = mid + 1; else hi = mid; }
      let exit = null, reason = null, exitAt = null, lastInside = null;
      for (let i = lo; i < m1.length; i++) {
        const b = m1[i];
        if (sg.forcedCloseAt !== null && b.closeAt > sg.forcedCloseAt) {
          // Chiusura forzata senza barra esatta (buco nei dati): si esce all'ultima barra prima dell'ora.
          if (lastInside) { exit = lastInside.c; reason = 'chiusura'; exitAt = sg.forcedCloseAt; }
          break;
        }
        lastInside = b;
        const hitStop = dir > 0 ? b.l <= sg.stop : b.h >= sg.stop;
        const hitTgt = sg.target !== null && (dir > 0 ? b.h >= sg.target : b.l <= sg.target);
        if (hitStop) {
          exit = dir > 0 ? Math.min(b.o, sg.stop) : Math.max(b.o, sg.stop);
          reason = 'stop'; exitAt = b.closeAt; break;
        }
        if (hitTgt) {
          exit = dir > 0 ? Math.max(b.o, sg.target) : Math.min(b.o, sg.target);
          reason = 'target'; exitAt = b.closeAt; break;
        }
        if (sg.forcedCloseAt !== null && b.closeAt === sg.forcedCloseAt) {
          exit = b.c; reason = 'chiusura'; exitAt = b.closeAt; break;
        }
      }
      if (exit === null && lastInside === null) { exit = sg.entry; reason = 'nessun dato'; exitAt = sg.t; }
      if (exit === null) {
        // dati finiti prima dell'uscita: chiusura all'ultima barra disponibile
        const last = m1[m1.length - 1];
        exit = last.c; reason = 'fine dati'; exitAt = last.closeAt;
      }
      const grossR = risk > 0 ? (dir * (exit - sg.entry)) / risk : 0;
      const netR = risk > 0 ? (dir * (exit - sg.entry) - cost) / risk : 0;
      return { t: sg.t, dir: sg.dir, entry: sg.entry, stop: sg.stop, target: sg.target, exit: exit, exitAt: exitAt,
        reason: reason, riskPips: risk / PIP, grossR: grossR, netR: netR };
    });
  }

  // Riepilogo: vittorie, sconfitte, R totale e medio, drawdown massimo in R (in ordine di tempo).
  function summarize(trades) {
    const ordered = trades.slice().sort((a, b) => a.t - b.t);
    let total = 0, wins = 0, losses = 0, be = 0, win = 0, loss = 0, eq = 0, peak = 0, maxDD = 0;
    const byReason = {};
    ordered.forEach(function (tr) {
      total += tr.netR; eq += tr.netR;
      if (eq > peak) peak = eq;
      maxDD = Math.max(maxDD, peak - eq);
      if (tr.netR > 0) { wins++; win += tr.netR; }
      else if (tr.netR < 0) { losses++; loss += -tr.netR; }
      else be++;
      byReason[tr.reason] = (byReason[tr.reason] || 0) + 1;
    });
    const n = ordered.length;
    return { trades: n, wins: wins, losses: losses, breakeven: be,
      winRate: n ? wins / n : 0, totalR: total, avgR: n ? total / n : 0,
      profitFactor: loss > 0 ? win / loss : null, maxDrawdownR: maxDD, byReason: byReason };
  }

  // Helper condivisi con il costruttore a blocchi (composer.js).
  const api = { DEFAULTS, REF_SESSIONS, rlPivotSignal, scan, findSweep, advanceChoc, lastBefore, levelsOf, nextForcedClose, localMinutes, hhmmToMin, simulate, summarize };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (typeof window !== 'undefined') window.TradeXTokyoSweep = api;
})();
