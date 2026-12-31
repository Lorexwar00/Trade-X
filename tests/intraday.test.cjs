'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const m = require('../apps/web/public/lab/intraday.js');

const MIN = 60000;
const iso = ms => new Date(ms).toISOString().replace('.000Z', 'Z');
const t0 = Date.UTC(2024, 0, 2, 0, 0); // martedì 2 gennaio 2024, 00:00 UTC
function bar(ms, o, h, l, c, v = 1) { return { t: ms, o, h, l, c, v }; }
function csv(bars) {
  return 'time_utc,open,high,low,close,volume\n' +
    bars.map(b => [iso(b.t), b.o, b.h, b.l, b.c, b.v].join(',')).join('\n') + '\n';
}

test('Lettura M1: formato valido, rifiuto di duplicati, OHLC incoerente e orari decrescenti', () => {
  const good = csv([bar(t0, 1.1, 1.2, 1.0, 1.15), bar(t0 + MIN, 1.15, 1.16, 1.14, 1.15)]);
  assert.equal(m.parseM1(good).length, 2);
  assert.throws(() => m.parseM1(csv([bar(t0, 1.1, 1.0, 1.0, 1.1)])), /OHLC incoerente/);
  assert.throws(() => m.parseM1(csv([bar(t0, 1.1, 1.2, 1.0, 1.1), bar(t0, 1.1, 1.2, 1.0, 1.1)])), /non crescente/);
  assert.throws(() => m.parseM1(csv([bar(t0 + MIN, 1, 1, 1, 1), bar(t0, 1, 1, 1, 1)])), /non crescente/);
  assert.throws(() => m.parseM1('time_utc,open,high,low,close,volume\n2024-01-02 00:00:00,1,1,1,1,0\n'), /orario non valido/);
});

test('Aggregazione M5 e H4 allineata a mezzanotte UTC, con closeAt causale', () => {
  const bars = [];
  for (let i = 0; i < 5; i++) bars.push(bar(t0 + i * MIN, 1 + i, 2 + i, 0.5 + i, 1.5 + i, 1));
  const m5 = m.aggregate(bars, 5);
  assert.equal(m5.length, 1);
  assert.deepEqual([m5[0].o, m5[0].h, m5[0].l, m5[0].c, m5[0].v, m5[0].n], [1, 6, 0.5, 5.5, 5, 5]);
  assert.equal(m5[0].closeAt, t0 + 5 * MIN);
  // H4: barre 00:00, 04:00 ... Un M1 alle 03:59 appartiene a 00:00, quello alle 04:00 a 04:00.
  const h4 = m.aggregate([bar(t0 + 239 * MIN, 1, 1, 1, 1), bar(t0 + 240 * MIN, 2, 2, 2, 2)], 240);
  assert.equal(h4.length, 2);
  assert.equal(h4[0].t, t0);
  assert.equal(h4[1].t, t0 + 240 * MIN);
});

test('Una barra H4 non è usabile prima della sua chiusura', () => {
  const h4 = m.aggregate([bar(t0, 1, 1, 1, 1), bar(t0 + 239 * MIN, 1, 1, 1, 1), bar(t0 + 240 * MIN, 2, 2, 2, 2)], 240);
  assert.equal(m.closedAt(h4, t0 + 239 * MIN).length, 0);
  assert.equal(m.closedAt(h4, t0 + 240 * MIN).length, 1);
});

test('Sessione Tokyo 23:00–05:00 UTC: massimo e minimo della finestra, attivi dalla fine', () => {
  const tokyo = m.sessionDef('Tokyo', '23:00', '05:00', 0);
  assert.equal(tokyo.duration, 360);
  // Finestra del 2 gennaio: dal 1° gennaio 23:00 UTC alle 05:00 UTC del 2 gennaio.
  const start = Date.UTC(2024, 0, 1, 23, 0);
  const bars = [];
  for (let i = 0; i < 360; i++) {
    const p = 1.1 + (i === 100 ? 0.01 : 0) - (i === 200 ? 0.005 : 0);
    bars.push(bar(start + i * MIN, p, p + 0.0002, p - 0.0002, p));
  }
  // Una barra dopo la fine non entra nella finestra.
  bars.push(bar(start + 360 * MIN, 1.2, 1.3, 1.1, 1.2));
  const levels = m.sessionLevels(bars, tokyo);
  assert.equal(levels.length, 1);
  const lv = levels[0];
  assert.equal(lv.session, 'Tokyo');
  assert.equal(lv.availableFrom, start + 360 * MIN);
  assert.ok(Math.abs(lv.high - (1.11 + 0.0002)) < 1e-9);
  assert.equal(lv.highAt, start + 100 * MIN);
});

test('Livello di massimo attivo finché non viene toccato, poi chiuso', () => {
  const lv = { session: 'NY', availableFrom: t0 + 60 * MIN, high: 1.2, highAt: t0, low: 1.0, lowAt: t0 };
  const bars = [
    bar(t0 + 30 * MIN, 1.1, 1.25, 1.1, 1.1), // prima della disponibilità: ignorata
    bar(t0 + 61 * MIN, 1.1, 1.15, 1.05, 1.1),
    bar(t0 + 62 * MIN, 1.1, 1.21, 1.1, 1.2), // tocco
  ];
  assert.equal(m.touchTime(lv, 'high', bars), t0 + 62 * MIN);
  assert.equal(m.isActive(lv, 'high', bars, t0 + 61 * MIN), true);
  assert.equal(m.isActive(lv, 'high', bars, t0 + 62 * MIN), false);
  assert.equal(m.touchTime(lv, 'low', bars), null);
});

test('RL come riferimento: ultimo livello della sessione scelta, non quella studiata', () => {
  const levels = [
    { session: 'NY', availableFrom: t0 - 60 * MIN, high: 1.3, low: 1.2 },
    { session: 'Tokyo', availableFrom: t0 + 6 * 60 * MIN, high: 1.25, low: 1.1 },
    { session: 'NY', availableFrom: t0 + 15 * 60 * MIN, high: 1.31, low: 1.15 },
  ];
  assert.equal(m.referenceLevel(levels, 'NY', t0 + 10 * 60 * MIN).high, 1.3);
  assert.equal(m.referenceLevel(levels, 'NY', t0 + 20 * 60 * MIN).high, 1.31);
  assert.equal(m.referenceLevel(levels, 'Tokyo', t0 + 20 * 60 * MIN).low, 1.1);
  assert.equal(m.referenceLevel(levels, 'Londra', t0 + 20 * 60 * MIN), null);
});

test('Sessione New York: 09:30–16:00 locale segue l ora legale USA', () => {
  const I = require('../apps/web/public/lab/intraday.js');
  const ny = I.sessionDef('NY', '09:30', '16:00', 'America/New_York');
  // 1 luglio 2024 (EDT, UTC-4): 09:30 locale = 13:30 UTC
  const july = Date.UTC(2024, 6, 1, 0, 0);
  const bars = [];
  for (let m = 0; m < 24 * 60; m++) bars.push({ t: july + m * MIN, o: 1, h: 1.1, l: 0.9, c: 1, v: 1, closeAt: july + (m + 1) * MIN });
  const lv = I.sessionLevels(bars, ny);
  assert.equal(lv[0].startAt, Date.UTC(2024, 6, 1, 13, 30));
  // 15 gennaio 2024 (EST, UTC-5): 09:30 locale = 14:30 UTC
  const jan = Date.UTC(2024, 0, 15, 0, 0);
  const bars2 = [];
  for (let m = 0; m < 24 * 60; m++) bars2.push({ t: jan + m * MIN, o: 1, h: 1.1, l: 0.9, c: 1, v: 1, closeAt: jan + (m + 1) * MIN });
  const lv2 = I.sessionLevels(bars2, ny);
  assert.equal(lv2[0].startAt, Date.UTC(2024, 0, 15, 14, 30));
});
