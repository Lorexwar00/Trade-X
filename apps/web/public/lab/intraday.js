/* Trade-X · Dati intraday per il laboratorio multi-timeframe. Nessun accesso alla rete o allo storage.
 * Funzioni pure: lettura di M1 in UTC, aggregazione causale (M5, H4, D1), finestre di sessione
 * e livelli di massimo/minimo che restano attivi finché il prezzo non li tocca. */
(function () {
  'use strict';

  const MIN = 60000;
  const DAY_MIN = 1440;

  function utcMs(y, mo, d, h, mi) {
    return Date.UTC(y, mo - 1, d, h, mi, 0);
  }

  function parseIsoUtc(text, lineNo) {
    const m = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})Z$/.exec(text);
    if (!m) throw new Error('Riga ' + lineNo + ': orario non valido "' + text + '"');
    return utcMs(+m[1], +m[2], +m[3], +m[4], +m[5]) + (+m[6]) * 1000;
  }

  // Formato del file: time_utc,open,high,low,close,volume (come l'import HistData e l'export MT5).
  // Ogni riga va verificata: niente duplicati, niente orari decrescenti, OHLC coerente, prezzi positivi.
  function parseM1(text) {
    const bars = [];
    let prev = -Infinity;
    let first = true;
    String(text).split(/\r?\n/).forEach(function (raw, i) {
      const line = raw.trim();
      if (!line) return;
      const lineNo = i + 1;
      if (first && line.indexOf('time_utc') === 0) { first = false; return; }
      first = false;
      const p = line.split(',');
      if (p.length !== 6) throw new Error('Riga ' + lineNo + ': attesi 6 campi, trovati ' + p.length);
      const t = parseIsoUtc(p[0], lineNo);
      const o = Number(p[1]), h = Number(p[2]), l = Number(p[3]), c = Number(p[4]), v = Number(p[5]);
      if (![o, h, l, c, v].every(Number.isFinite)) throw new Error('Riga ' + lineNo + ': valori non numerici');
      if (!(Math.min(o, h, l, c) > 0)) throw new Error('Riga ' + lineNo + ': prezzo non positivo');
      if (!(h >= Math.max(o, c) && l <= Math.min(o, c) && h >= l)) throw new Error('Riga ' + lineNo + ': OHLC incoerente');
      if (t <= prev) throw new Error('Riga ' + lineNo + ': orario non crescente o duplicato');
      prev = t;
      bars.push({ t: t, closeAt: t + MIN, o: o, h: h, l: l, c: c, v: v });
    });
    return bars;
  }

  // Aggrega M1 in barre di `minutes` minuti, allineate a mezzanotte UTC.
  // closeAt è l'istante in cui la barra è chiusa: usarla solo per decisioni dopo quel momento.
  function aggregate(bars, minutes) {
    const size = minutes * MIN;
    const out = [];
    let cur = null;
    bars.forEach(function (b) {
      const start = Math.floor(b.t / size) * size;
      if (!cur || cur.t !== start) {
        if (cur) out.push(cur);
        cur = { t: start, closeAt: start + size, o: b.o, h: b.h, l: b.l, c: b.c, v: b.v, n: 1 };
      } else {
        cur.h = Math.max(cur.h, b.h);
        cur.l = Math.min(cur.l, b.l);
        cur.c = b.c;
        cur.v += b.v;
        cur.n += 1;
      }
    });
    if (cur) out.push(cur);
    return out;
  }

  // Barre aggregate già chiuse a un dato istante (causale): nessuna barra in formazione.
  function closedAt(aggregated, instant) {
    return aggregated.filter(function (b) { return b.closeAt <= instant; });
  }

  function hhmm(text) {
    const m = /^(\d{2}):(\d{2})$/.exec(text);
    if (!m || +m[1] > 23 || +m[2] > 59) throw new Error('Orario non valido: ' + text);
    return (+m[1]) * 60 + (+m[2]);
  }

  // Definizione di una sessione: nome, inizio e fine (HH:MM), fuso fisso in ore rispetto a UTC.
  // Tokyo di Lorenzo: 23:00–05:00 UTC, fisso tutto l'anno (offset 0).
  function sessionDef(name, start, end, offsetHours) {
    const s = hhmm(start), e = hhmm(end);
    if (s === e) throw new Error('Sessione ' + name + ': inizio e fine coincidono');
    const duration = ((e - s) + DAY_MIN) % DAY_MIN;
    return { name: name, start: s, end: e, duration: duration, offsetMs: (offsetHours || 0) * 60 * MIN };
  }

  // Livelli di sessione per ogni giorno UTC in cui la sessione ha almeno una barra M1.
  // high/low sono attivi da `availableFrom` (fine sessione) finché il prezzo non li tocca.
  function sessionLevels(bars, def) {
    const levels = [];
    if (!bars.length) return levels;
    const firstDay = Math.floor((bars[0].t - def.offsetMs) / (DAY_MIN * MIN)) - 1;
    const lastDay = Math.floor((bars[bars.length - 1].t - def.offsetMs) / (DAY_MIN * MIN)) + 1;
    for (let day = firstDay; day <= lastDay; day++) {
      const startMs = day * DAY_MIN * MIN + def.offsetMs + def.start * MIN;
      const endMs = startMs + def.duration * MIN;
      let hi = null, lo = null;
      // Ricerca binaria del primo indice con t >= inizio: evita di scandire tutto l'array ogni giorno.
      let lo_i = 0, hi_i = bars.length;
      while (lo_i < hi_i) { const mid = (lo_i + hi_i) >> 1; if (bars[mid].t < startMs) lo_i = mid + 1; else hi_i = mid; }
      for (let i = lo_i; i < bars.length; i++) {
        const b = bars[i];
        if (b.t >= endMs) break;
        if (!hi || b.h > hi.price) hi = { price: b.h, t: b.t };
        if (!lo || b.l < lo.price) lo = { price: b.l, t: b.t };
      }
      if (!hi) continue;
      levels.push({ session: def.name, startAt: startMs, availableFrom: endMs,
        high: hi.price, highAt: hi.t, low: lo.price, lowAt: lo.t });
    }
    return levels;
  }

  // Primo istante in cui il livello viene toccato, dopo che è diventato disponibile.
  // kind: 'high' (tocco quando h >= prezzo) oppure 'low' (quando l <= prezzo).
  function touchTime(level, kind, bars) {
    const price = kind === 'high' ? level.high : level.low;
    for (let i = 0; i < bars.length; i++) {
      const b = bars[i];
      if (b.t < level.availableFrom) continue;
      if (kind === 'high' ? b.h >= price : b.l <= price) return b.t;
    }
    return null;
  }

  // Il livello è attivo a un istante se è già disponibile e non è stato ancora toccato.
  function isActive(level, kind, bars, instant) {
    if (instant < level.availableFrom) return false;
    const touched = touchTime(level, kind, bars.filter(function (b) { return b.t <= instant; }));
    return touched === null;
  }

  // Ultimo livello di una sessione di riferimento già chiusa a `instant` (es. RL = sessione precedente).
  function referenceLevel(levels, sessionName, instant) {
    let best = null;
    levels.forEach(function (lv) {
      if (lv.session !== sessionName || lv.availableFrom > instant) return;
      if (!best || lv.availableFrom > best.availableFrom) best = lv;
    });
    return best;
  }

  const api = { parseM1, aggregate, closedAt, sessionDef, sessionLevels, touchTime, isActive, referenceLevel, MIN };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (typeof window !== 'undefined') window.TradeXIntraday = api;
})();
