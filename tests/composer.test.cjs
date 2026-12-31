'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const zlib = require('node:zlib');
const K = require('../apps/web/public/lab/composer.js');
const I = require('../apps/web/public/lab/intraday.js');
const T = require('../apps/web/public/lab/tokyo-sweep.js');

const DATA = '/mnt/project-files/trade-x/histdata-out/EURUSD_M1_2023_utc.csv.gz';
const haveData = fs.existsSync(DATA);

test('Strategia vuota e Tokyo sweep: blocchi in ordine', () => {
  const t = K.tokyoSweep({ minR: 3 });
  assert.deepEqual(t.blocks.map((b) => b.type), ['box', 'rl', 'bias', 'sweep', 'choc', 'zona', 'medie', 'rltp']);
  assert.equal(K.emptyStrategy().blocks.length, 0);
  assert.equal(K.tokyoSweep({ pivot: 'Rottura' }).blocks.some((b) => b.type === 'pivot'), true);
});

test('Validazione: messaggi chiari per ordini non validi', () => {
  const base = K.tokyoSweep({ minR: 3 });
  const without = (type) => ({ ...base, blocks: base.blocks.filter((b) => b.type !== type) });
  assert.throws(() => K.compile(without('box')), /Box di sessione/);
  assert.throws(() => K.compile(without('sweep')), /Sweep/);
  assert.throws(() => K.compile({ ...base, blocks: [K.block('box', { session: 'Tokyo' }), K.block('rl'), K.block('medie'), K.block('bias'), K.block('sweep')] }), /dopo lo sweep/);
  assert.throws(() => K.compile(without('choc')), /Zona.*Choc/);
  assert.throws(() => K.compile({ ...base, blocks: [K.block('box'), K.block('rl'), K.block('sweep'), K.block('bias')] }), /bias va prima dello sweep/);
  assert.throws(() => K.compile({ ...base, blocks: [K.block('box'), K.block('rl'), K.block('bias'), K.block('sweep'), K.block('choc'), K.block('pivot'), K.block('zona'), K.block('medie')] }), /dopo la Zona/);
  assert.throws(() => K.compile({ ...base, blocks: base.blocks.filter((b) => b.type !== 'rl') }), /Livello di riferimento/);
});

test('Lettura e scrittura: la strategia salvata torna identica', () => {
  const t = K.tokyoSweep({ minR: 3 });
  const back = K.normalize(JSON.parse(K.toJSON(t)));
  assert.deepEqual(back.blocks, t.blocks.map((b) => ({ type: b.type, params: { ...K.defaultParams(b.type), ...b.params } })));
  assert.throws(() => K.normalize({ format: 'altro', blocks: [] }), /non riconosciuto/);
  assert.throws(() => K.normalize({ format: 'trade-x-strategy/1', blocks: [{ type: 'inventato' }] }), /sconosciuto/);
});

test('Il costruttore riproduce il Tokyo sweep: stessi segnali', { skip: !haveData && 'file 2023 non presente' }, () => {
  const m1 = I.parseM1(zlib.gunzipSync(fs.readFileSync(DATA)).toString('utf8'));
  const key = (s) => s.map((x) => [x.t, x.dir, +x.entry.toFixed(6), +x.stop.toFixed(6), x.target === null ? null : +x.target.toFixed(6)].join('|'));
  const cases = [
    [{ minR: 0 }, K.tokyoSweep({ minR: 0 })],
    [{ minR: 3 }, K.tokyoSweep({ minR: 3 })],
    [{ rlRole: 'Pivot', rlSignal: 'Rottura', minR: 3 }, K.tokyoSweep({ pivot: 'Rottura' })],
  ];
  cases.forEach(([opts, strat]) => {
    assert.deepEqual(key(K.run(strat, m1)), key(T.scan(m1, opts)));
  });
});

test('Filtri: contatori per stadio disponibili', { skip: !haveData && 'file 2023 non presente' }, () => {
  const m1 = I.parseM1(zlib.gunzipSync(fs.readFileSync(DATA)).toString('utf8'));
  const s = K.run(K.tokyoSweep({ minR: 3 }), m1);
  assert.equal(s.stats.stages.length, 4);
  assert.ok(s.stats.setups >= 0);
});

// Regola giornaliera: il costruttore deve dare gli stessi risultati del motore giornaliero sulle stesse barre.
const E = require('../apps/web/public/lab/engine.js');
const D = require('../apps/web/public/lab/data.js');

test('Regola giornaliera: stessi risultati del motore giornaliero sulle stesse barre', () => {
  const bars = D.demo('trend');
  // Una barra M1 per giorno con OHLC identici: l’aggregazione D1 restituisce le stesse barre.
  const m1 = bars.map((b) => ({ t: Date.parse(b.date + 'T00:00:00Z'), o: b.open, h: b.high, l: b.low, c: b.close }));
  const params = { model: 'ema', fast: 10, slow: 30, capital: 10000, allocation: 100, feeBps: 5, slipBps: 3, calendar: 'weekdays' };
  const strategy = { format: 'trade-x-strategy/1', name: 'EMA', blocks: [K.block('regola', params)], settings: {} };
  assert.equal(K.isDaily(strategy), true);
  const out = K.runDaily(strategy, m1);
  const ref = E.run(bars, { kind: 'ema', fast: 10, slow: 30, capital: 10000, allocation: 100, feeBps: 5, slipBps: 3, calendar: 'weekdays', start: 0, end: bars.length });
  assert.deepEqual(out.result.metrics, ref.metrics);
  assert.deepEqual(out.result.curve, ref.curve);
  assert.equal(out.bars, bars.length);
});

test('Regola giornaliera: RSI e breakout passano dal motore; il fine settimana non crea barre', () => {
  const bars = D.demo('range');
  const m1 = bars.map((b) => ({ t: Date.parse(b.date + 'T00:00:00Z'), o: b.open, h: b.high, l: b.low, c: b.close }));
  // Domenica 2024-01-14 con una sola barra M1 in apertura: non deve diventare una barra giornaliera nel calendario lun–ven.
  m1.push({ t: Date.parse('2024-01-14T22:00:00Z'), o: 1.1, h: 1.1, l: 1.1, c: 1.1 });
  const rsi = { format: 'trade-x-strategy/1', name: 'RSI', blocks: [K.block('regola', { model: 'rsi', period: 14, lower: 30, upper: 70, calendar: 'weekdays' })], settings: {} };
  const brk = { format: 'trade-x-strategy/1', name: 'Breakout', blocks: [K.block('regola', { model: 'breakout', fast: 5, slow: 20, calendar: 'weekdays' })], settings: {} };
  for (const s of [rsi, brk]) {
    const out = K.runDaily(s, m1);
    assert.equal(out.result.status === 'succeeded' || out.result.status === 'succeeded_with_warnings', true);
    assert.equal(out.bars, bars.length);
  }
});

test('Regola giornaliera: non si combina con altri blocchi', () => {
  const strategy = { format: 'trade-x-strategy/1', name: 'Mista', blocks: [K.block('regola', {}), K.block('box', {})], settings: {} };
  assert.throws(() => K.compile(strategy), /non si combina|da sola/);
  assert.throws(() => K.runDaily(strategy, []), /da sola/);
});
