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
