'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const ts = require('../apps/web/public/lab/tokyo-sweep.js');
const I = require('../apps/web/public/lab/intraday.js');

const MIN = 60000;
const PIP = 0.0001;

test('Sweep A long: il minimo rompe la box e la chiusura recupera nel terzo superiore', () => {
  const box = { low: 1.1000, high: 1.1020 };
  const bar = { h: 1.1010, l: 1.0990, c: 1.1012 }; // chiude sopra la box, vicino al massimo
  const s = ts.findSweep(bar, box, 'long', ts.DEFAULTS);
  assert.equal(s.dir, 'long');
  assert.equal(s.type, 'A');
  assert.equal(s.low, 1.0990);
});

test('Sweep A: senza bias concorde non c è segnale', () => {
  const box = { low: 1.1000, high: 1.1020 };
  const bar = { h: 1.1010, l: 1.0990, c: 1.1012 };
  assert.equal(ts.findSweep(bar, box, null, ts.DEFAULTS), null);
  assert.equal(ts.findSweep(bar, box, 'short', ts.DEFAULTS), null);
});

test('Sweep B long: minimo nella fascia sopra la box, senza rompere, chiusura sopra la fascia', () => {
  const box = { low: 1.1000, high: 1.1020 };
  const bar = { h: 1.1015, l: 1.1002, c: 1.1006 };
  const s = ts.findSweep(bar, box, 'long', Object.assign({}, ts.DEFAULTS, { sweepType: 'B' }));
  assert.equal(s.type, 'B');
  const broke = { h: 1.1015, l: 1.0995, c: 1.1006 };
  assert.equal(ts.findSweep(broke, box, 'long', Object.assign({}, ts.DEFAULTS, { sweepType: 'B' })), null);
});

test('Scansione causale su dati sintetici: segnali coerenti e al massimo uno al giorno', () => {
  // Random walk deterministico su 20 giorni di M1 (solo giorni feriali), per verificare invarianti.
  let seed = 7;
  const rnd = () => ((seed = (seed * 1103515245 + 12345) & 0x7fffffff) / 0x7fffffff);
  const m1raw = [];
  let p = 1.1;
  const start = Date.UTC(2024, 0, 1, 0, 0);
  for (let d = 0; d < 20; d++) {
    for (let k = 0; k < 1440; k++) {
      const t = start + (d * 1440 + k) * MIN;
      const dow = new Date(t).getUTCDay();
      if (dow === 0 || dow === 6) continue;
      p += (rnd() - 0.5) * 0.0006;
      const o = p, c = p + (rnd() - 0.5) * 0.0004;
      m1raw.push({ t, o, h: Math.max(o, c) + rnd() * 0.0002, l: Math.min(o, c) - rnd() * 0.0002, c, v: 1 });
    }
  }
  const m1 = m1raw.map(b => Object.assign({}, b, { closeAt: b.t + MIN }));
  const signals = ts.scan(m1, {});
  const byDay = {};
  for (const s of signals) {
    const day = Math.floor((s.t - start) / (1440 * MIN));
    byDay[day] = (byDay[day] || 0) + 1;
    if (s.dir === 'long') {
      assert.ok(s.stop < s.entry, 'stop long sotto ingresso');
      assert.ok(s.zone.top <= s.entry + 1e-9 || s.entry > s.zone.bottom, 'ingresso dentro o sopra la zona');
    } else {
      assert.ok(s.stop > s.entry, 'stop short sopra ingresso');
    }
  }
  for (const d of Object.keys(byDay)) assert.ok(byDay[d] <= ts.DEFAULTS.maxPerDay, 'massimo una operazione al giorno');
  assert.ok(Array.isArray(signals));
});

test('Finestra di ricerca e chiusura forzata in ora di Roma, con ora legale', () => {
  // 15 gennaio 2024: Roma UTC+1. 09:00 Roma = 08:00 UTC.
  assert.equal(ts.localMinutes('Europe/Rome', Date.UTC(2024, 0, 15, 8, 0)), 9 * 60);
  // 15 luglio 2024: Roma UTC+2. 22:00 Roma = 20:00 UTC.
  const at = Date.UTC(2024, 6, 15, 17, 0);
  assert.equal(ts.nextForcedClose({ zone: 'Europe/Rome', at: '22:00' }, at), Date.UTC(2024, 6, 15, 20, 0));
  // Gennaio: 22:00 Roma = 21:00 UTC
  const jan = Date.UTC(2024, 0, 15, 17, 0);
  assert.equal(ts.nextForcedClose({ zone: 'Europe/Rome', at: '22:00' }, jan), Date.UTC(2024, 0, 15, 21, 0));
});

test('Soglia del terzo: minimo 1,1000, massimo 1,1009, chiusura da 1,1006 in su per il long', () => {
  const box = { low: 1.1003, high: 1.1020 };
  const above = { h: 1.1009, l: 1.1000, c: 1.1006 };
  const below = { h: 1.1009, l: 1.1000, c: 1.1005 };
  assert.equal(ts.findSweep(above, box, 'long', Object.assign({}, ts.DEFAULTS, { sweepType: 'A' })) !== null, true);
  assert.equal(ts.findSweep(below, box, 'long', Object.assign({}, ts.DEFAULTS, { sweepType: 'A' })), null);
});

const M = 60000;
function mbar(t, o, h, l, c) { return { t, closeAt: t + M, o, h, l, c, v: 1 }; }

test('Esiti: target, stop e chiusura forzata con costi sottratti', () => {
  const t = Date.UTC(2024, 0, 2, 10, 0);
  const entry = 1.1000, stop = 1.0990, target = 1.1020; // rischio 10 pip, obiettivo 20 pip = +2R
  const sig = { t, dir: 'long', entry, stop, target, forcedCloseAt: t + 3 * M };
  // target colpito alla seconda barra
  const win = [mbar(t, 1.1, 1.1005, 1.0998, 1.1002), mbar(t + M, 1.1002, 1.1025, 1.1001, 1.1022)];
  const w = ts.simulate([sig], win, {})[0];
  assert.equal(w.reason, 'target');
  assert.ok(Math.abs(w.grossR - 2) < 1e-9);
  assert.ok(Math.abs(ts.simulate([sig], win, { costPips: 1 })[0].netR - 1.9) < 1e-9);
  // stop colpito
  const lossPath = [mbar(t, 1.1, 1.1005, 1.0985, 1.0988)];
  const l = ts.simulate([sig], lossPath, {})[0];
  assert.equal(l.reason, 'stop');
  assert.ok(Math.abs(l.grossR + 1) < 1e-9);
  // nessun evento: chiusura forzata alla barra delle 3 ore, al prezzo di chiusura
  const flat = [];
  for (let k = 0; k < 3; k++) flat.push(mbar(t + k * M, 1.1, 1.1005, 1.0995, 1.1003));
  const f = ts.simulate([sig], flat, {})[0];
  assert.equal(f.reason, 'chiusura');
  assert.ok(Math.abs(f.exit - 1.1003) < 1e-9);
  const sum = ts.summarize([w, l]);
  assert.equal(sum.wins, 1); assert.equal(sum.losses, 1);
  assert.ok(Math.abs(sum.totalR - 1) < 1e-9);
  assert.ok(Math.abs(sum.maxDrawdownR - 1) < 1e-9);
});

test('R minimo: di default è 3', () => {
  assert.equal(ts.DEFAULTS.minR, 3);
});

test('Sessione RL selezionabile: Tokyo di default, sessione precedente alla box; Londra e New York disponibili', () => {
  assert.equal(ts.DEFAULTS.refSessionName, 'Tokyo');
  assert.equal(ts.DEFAULTS.refMode, 'beforeBox');
  assert.deepEqual(Object.keys(ts.REF_SESSIONS).sort(), ['Londra', 'New York', 'Tokyo']);
  assert.equal(ts.REF_SESSIONS['Londra'].zone, 'Europe/London');
  assert.equal(ts.REF_SESSIONS['Tokyo'].start, '08:00');
  assert.equal(ts.REF_SESSIONS['Tokyo'].zone, 9);
});

test('Segnali pivot RL: rottura, rimbalzo e sweep, long e short', () => {
  const ref = { high: 1.1000, low: 1.0900 };
  const tol = 0.0002;
  const bar = (o, h, l, c) => ({ o, h, l, c });
  // long rottura: chiusura sopra il massimo, precedente sotto
  assert.equal(ts.rlPivotSignal('Rottura', 'long', ref, bar(1.099, 1.1005, 1.0985, 1.1002), bar(1, 1, 1, 1.0995), tol), true);
  assert.equal(ts.rlPivotSignal('Rottura', 'long', ref, bar(1.1, 1.1005, 1.0985, 1.1002), bar(1, 1, 1, 1.1002), tol), false);
  // long rimbalzo: minimo entro tol dal minimo di RL e chiusura sopra
  assert.equal(ts.rlPivotSignal('Rimbalzo', 'long', ref, bar(1.0905, 1.091, 1.0901, 1.0915), bar(1, 1, 1, 1), tol), true);
  assert.equal(ts.rlPivotSignal('Rimbalzo', 'long', ref, bar(1.0905, 1.091, 1.0911, 1.0915), bar(1, 1, 1, 1), tol), false);
  // long sweep: minimo sotto RL basso meno tol, chiusura che rientra sopra
  assert.equal(ts.rlPivotSignal('Sweep', 'long', ref, bar(1.0905, 1.0915, 1.0890, 1.0908), bar(1, 1, 1, 1), tol), true);
  assert.equal(ts.rlPivotSignal('Sweep', 'long', ref, bar(1.0905, 1.0915, 1.0899, 1.0908), bar(1, 1, 1, 1), tol), false);
  // short specchio: rottura sotto il minimo
  assert.equal(ts.rlPivotSignal('Rottura', 'short', ref, bar(1.0905, 1.0908, 1.0895, 1.0898), bar(1, 1, 1, 1.0905), tol), true);
  assert.equal(ts.rlPivotSignal('Sweep', 'short', ref, bar(1.0995, 1.1003, 1.0990, 1.0992), bar(1, 1, 1, 1), tol), true);
  assert.equal(ts.rlPivotSignal('Rimbalzo', 'short', ref, bar(1.0995, 1.0999, 1.0990, 1.0992), bar(1, 1, 1, 1), tol), true);
});

test('Ruolo Pivot: nessun target, quindi nessun filtro R minimo; i timeframe sono parametri', { skip: !require('fs').existsSync('/mnt/project-files/trade-x/histdata-out/merged/EURUSD_M1_2023_2025_utc.csv.gz') && 'dati M1 non presenti' }, () => {
  const fs = require('fs'), zlib = require('zlib');
  const I = require('../apps/web/public/lab/intraday.js');
  const txt = zlib.gunzipSync(fs.readFileSync('/mnt/project-files/trade-x/histdata-out/merged/EURUSD_M1_2023_2025_utc.csv.gz')).toString('utf8');
  const m1 = I.parseM1(txt).filter((b) => b.t < Date.UTC(2023, 2, 1));
  const tp = ts.scan(m1, { rlRole: 'TP', minR: 0 });
  const pv = ts.scan(m1, { rlRole: 'Pivot', rlSignal: 'Rimbalzo', minR: 3 });
  assert.ok(pv.every((s) => s.target === null), 'con Pivot il target è nullo');
  assert.equal(pv.stats.rejectedMinR || 0, 0, 'il filtro R minimo non si applica con Pivot');
  assert.ok(tp.length >= 0 && pv.stats.pivotOk >= 0);
  const h1 = ts.scan(m1, { structureMinutes: 15, biasMinutes: 60, minR: 0 });
  assert.ok(Array.isArray(h1));
});

test('Catalogo: timeframe da M5 a D1 e descrizioni per ogni voce', () => {
  const cat = require('../apps/web/public/lab/catalogo.js');
  assert.deepEqual(cat.TIMEFRAMES.map((t) => t.id), ['M1', 'M5', 'M10', 'M15', 'M30', 'H1', 'H4', 'D1']);
  assert.equal(cat.TIMEFRAMES.find((t) => t.id === 'D1').minutes, 1440);
  cat.INDICATORS.forEach((x) => {
    assert.ok(x.name && x.description && x.kind, 'ogni voce ha nome, tipo e descrizione: ' + x.id);
    assert.ok(x.description.length < 320, 'descrizione breve: ' + x.id);
  });
});

test('Chiusura forzata senza barra esatta: si esce all\'ultima barra prima dell\'ora, non alla fine dei dati', () => {
  const t = Date.UTC(2024, 0, 2, 10, 0);
  const sig = { t, dir: 'long', entry: 1.1, stop: 1.099, target: null, forcedCloseAt: t + 5 * M };
  // dati che saltano da t+M a t+10M: nessuna barra chiude esattamente alle t+5M
  const bars = [mbar(t, 1.1, 1.1002, 1.0999, 1.1001), mbar(t + M, 1.1001, 1.1003, 1.1000, 1.1002), mbar(t + 10 * M, 1.1, 1.1, 1.1, 1.1500)];
  const r = ts.simulate([sig], bars, {})[0];
  assert.equal(r.reason, 'chiusura');
  assert.ok(Math.abs(r.exit - 1.1002) < 1e-9, 'uscita sul close dell\'ultima barra prima dell\'ora');
  assert.equal(r.exitAt, t + 5 * M);
});
