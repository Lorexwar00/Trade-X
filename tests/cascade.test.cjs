'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const c = require('../apps/web/public/lab/cascade.js');
const { aggregate } = require('../apps/web/public/lab/intraday.js');

const MIN = 60000;
const t0 = Date.UTC(2024, 0, 2, 0, 0);
const bar = (t, p) => ({ t, o: p, h: p + 0.0005, l: p - 0.0005, c: p, v: 1 });

test('Pivot confermati solo dopo le barre di conferma (causalità)', () => {
  // Massimo isolato a indice 2 con left=2, right=2: confermato quando sono chiuse le barre 3 e 4.
  const prices = [1.0, 1.1, 1.3, 1.1, 1.0, 1.05, 1.06];
  const bars = aggregate(prices.map((p, i) => bar(t0 + i * MIN, p)), 1);
  const piv = c.confirmedPivots(bars, 2, 2).filter(p => p.kind === 'high');
  assert.equal(piv.length >= 1, true);
  const top = piv.find(p => p.price > 1.29);
  assert.equal(top.confirmAt, bars[4].closeAt);
});

test('Bias da struttura: HH+HL è long, e nessun bias prima della conferma', () => {
  const pivots = [
    { kind: 'high', price: 1.10, confirmAt: 100 },
    { kind: 'low', price: 1.05, confirmAt: 110 },
    { kind: 'high', price: 1.12, confirmAt: 200 },
    { kind: 'low', price: 1.07, confirmAt: 210 },
  ];
  assert.equal(c.structureBias(pivots, 150), null);
  assert.equal(c.structureBias(pivots, 220), 'long');
  const short = pivots.map(p => ({ ...p, price: p.kind === 'high' ? 2 - p.price : 2 - p.price }));
  assert.equal(c.structureBias(short, 220), 'short');
});

test('Cascata: un livello FAIL blocca il segnale, e il segnale scatta una volta sola', () => {
  const m1 = [];
  for (let i = 0; i < 10; i++) m1.push(bar(t0 + i * MIN, 1.1));
  const bars = aggregate(m1, 1);
  const stages = [
    { id: 'H4_bias', key: 'H4', check: () => ({ pass: true }) },
    { id: 'M1_trigger', key: 'M1', check: ctx => ({ pass: ctx.at >= t0 + 5 * MIN }) },
  ];
  const sig = c.run(stages, { M1: bars, H4: [] }, 'M1');
  assert.equal(sig.length, 1);
  assert.equal(sig[0].t, t0 + 5 * MIN); // closeAt della quinta barra M1
  assert.deepEqual(sig[0].trace.map(x => [x.id, x.pass]), [['H4_bias', true], ['M1_trigger', true]]);

  const blocked = c.run([{ id: 'never', key: 'H4', check: () => ({ pass: false }) }], { M1: bars }, 'M1');
  assert.equal(blocked.length, 0);
});

test('Cursore causale: le barre di un timeframe superiore compaiono solo alla chiusura', () => {
  const m1 = [];
  for (let i = 0; i < 240; i++) m1.push(bar(t0 + i * MIN, 1.1));
  const h4 = aggregate(m1, 240);
  const seen = [];
  const stages = [{ id: 'probe', key: 'M1', check: ctx => { seen.push(ctx.count('H4')); return { pass: false }; } }];
  c.run(stages, { M1: aggregate(m1, 1), H4: h4 }, 'M1');
  assert.equal(seen[0], 0);
  assert.equal(seen[238], 0); // prima della chiusura H4 di 04:00
  assert.equal(seen[239], 1); // chiusura della barra H4 delle 00:00
});

test('EMA: valore iniziale e convergenza su un prezzo costante', () => {
  const e = c.ema([1, 1, 1, 1, 1], 3);
  assert.deepEqual(e, [1, 1, 1, 1, 1]);
});
