'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { createHash } = require('node:crypto');
const data = require('../apps/web/public/lab/data.js');
const engine = require('../apps/web/public/lab/engine.js');
const rules = require('../apps/web/public/lab/rules.js');
const lab = require('../apps/web/public/lab/research.js');

const example = data.demo('trend');
const simple = { ...lab.base, kind: 'sma', fast: 2, slow: 3, feeBps: 0, slipBps: 0 };
const equalPrice = (b, price) => ({ ...b, open: price, high: price, low: price, close: price });

test('Contratto pubblico condiviso tra browser e Node, normalizzazione dei parametri', () => {
  assert.equal(globalThis.TXResearch, lab);
  assert.ok(Object.isFrozen(lab));
  assert.ok(Object.isFrozen(lab.base));
  assert.deepEqual(lab.config({}), lab.base);
  const c = lab.config({ ...simple, start: 17, end: 70, ignored: true });
  assert.deepEqual(c, simple);
  assert.notEqual(c, simple);
  for (const patch of [{ kind: 'long' }, { kind: 'toString' }, { calendar: 'no' }, { feeBps: NaN },
    { period: Infinity }, { capital: '1000' }, { slipBps: false }]) assert.throws(() => lab.config(patch));
});

test('Le finestre 60/70/80 arrotondano in basso senza sovrapposizioni né sedute perse', () => {
  for (const [ratio, split] of [[60, 61], [70, 72], [80, 82]]) {
    assert.deepEqual(lab.bounds(103, ratio, 'train'), { start: 0, end: split });
    assert.deepEqual(lab.bounds(103, ratio, 'check'), { start: split, end: 103 });
    const all = example.slice(0, 103);
    const train = lab.evaluate(all, simple, ratio);
    const check = lab.evaluate(all, simple, ratio, 'check');
    assert.deepEqual([...train.curve, ...check.curve].map(p => p.date), all.map(b => b.date));
    assert.deepEqual(check, engine.run(all, { ...simple, start: split, end: all.length }));
    assert.equal(check.window.warmupBars, 0);
  }
  assert.equal(lab.bounds(60, 60, 'train').end, 36);
  assert.equal(lab.bounds(10000, 80, 'check').start, 8000);
  for (const length of [59, 10001, 102.5, '100', NaN]) assert.throws(() => lab.bounds(length, 70, 'train'));
  for (const ratio of ['70', 65, 0, 1, 100]) assert.throws(() => lab.bounds(100, ratio, 'check'));
});

test('Il motore non riceve barre di verifica durante lo sviluppo, anche con indici nei parametri', () => {
  const calls = [];
  const injected = { run(bars, cfg) {
    calls.push({ count: bars.length, last: bars.at(-1).date, cfg });
    return 'ok';
  } };
  const full = example.slice(0, 100);
  const cfg = { ...simple, start: 12, end: 98 };
  assert.equal(lab.evaluate(full, cfg, 70, 'train', injected), 'ok');
  assert.equal(lab.evaluate(full, cfg, 70, 'check', injected), 'ok');
  assert.deepEqual(calls, [
    { count: 70, last: full[69].date, cfg: { ...simple, start: 0, end: 70 } },
    { count: 100, last: full[99].date, cfg: { ...simple, start: 70, end: 100 } }
  ]);
});

test('Una variazione dopo il taglio cambia il confronto di verifica, mai il training o le 24 simulazioni', async () => {
  const all = example.slice(0, 180);
  const split = lab.bounds(all.length, 70, 'train').end;
  const changed = all.map((b, i) => i < split ? b : equalPrice(b, 10 + i - split));
  const original = lab.evaluate(all, lab.base, 70);
  const revised = lab.evaluate(changed, lab.base, 70);
  assert.deepEqual(revised, original);
  assert.equal(revised.metrics.benchmarkPct, original.metrics.benchmarkPct);
  assert.notEqual(lab.evaluate(changed, lab.base, 70, 'check').metrics.benchmarkPct,
    lab.evaluate(all, lab.base, 70, 'check').metrics.benchmarkPct);
  const simulate = bars => lab.generate(bars.slice(0, lab.bounds(bars.length, 70, 'train').end), lab.base, 'all');
  const first = await simulate(all);
  assert.equal(first.length, 24);
  assert.ok(first.every(row => row.metrics && !row.error));
  assert.deepEqual(await simulate(changed), first);
  assert.equal(await lab.digest(data.csv(changed.slice(0, split))), await lab.digest(data.csv(all.slice(0, split))));
  assert.notEqual(await lab.digest(data.csv(changed)), await lab.digest(data.csv(all)));
});

test('Il segnale all’ultimo close di training non si trasferisce all’open di verifica', () => {
  const all = example.slice(0, 60).map((b, i) => equalPrice(b, i < 35 ? 100 : 110));
  const train = lab.evaluate(all, simple, 60);
  assert.equal(train.curve.at(-1).decision, 'buy');
  assert.deepEqual(train.skipped, [{ date: all[35].date, reason: 'end_of_window', side: 'buy' }]);
  assert.equal(train.fills.length, 0);
  const check = lab.evaluate(all, simple, 60, 'check');
  assert.equal(check.curve[0].date, all[36].date);
  assert.equal(check.curve[0].equity, simple.capital);
  assert.equal(check.fills.length, 0);
  assert.equal(check.open, false);
});

test('Griglia di 24 regole realmente distinte, 6 per famiglia, con gli stessi parametri economici', () => {
  const settings = { ...lab.base, allocation: 37, capital: 12345, feeBps: 11, slipBps: 19, calendar: 'daily' };
  const grid = lab.grid(Object.freeze(settings));
  assert.equal(grid.length, 24);
  assert.equal(new Set(grid.map(lab.variant)).size, 24);
  assert.equal(new Set(grid.map(rules.format)).size, 24);
  for (const kind of ['sma', 'ema', 'breakout', 'rsi']) {
    const family = lab.grid(settings, kind);
    assert.equal(family.length, 6);
    assert.deepEqual(family, grid.filter(c => c.kind === kind));
    for (const c of family) {
      for (const key of ['allocation', 'capital', 'feeBps', 'slipBps', 'calendar']) assert.equal(c[key], settings[key]);
      assert.equal(rules.parse(rules.format(c)).kind, kind);
    }
  }
});

test('Avanzamento sequenziale e miniature coerenti con il primo e ultimo punto della curva', async () => {
  const calls = [];
  const bars = example.slice(0, 147);
  const list = await lab.generate(bars, lab.base, 'ema', async (step, total) => {
    await Promise.resolve();
    calls.push([step, total]);
  });
  assert.deepEqual(calls, [[1,6], [2,6], [3,6], [4,6], [5,6], [6,6]]);
  for (const { c, spark, metrics } of list) {
    const direct = engine.run(bars, c);
    assert.deepEqual(metrics, direct.metrics);
    assert.equal(spark[0], direct.curve[0].equity);
    assert.equal(spark.at(-1), direct.metrics.final);
    assert.ok(spark.length <= 65);
  }
});

test('Una storia breve distingue regole non inizializzate da zero incroci validi', async () => {
  const bars = example.slice(0, 60).map(b => equalPrice(b, 100));
  const training = bars.slice(0, lab.bounds(bars.length, 60, 'train').end);
  const rows = await lab.generate(training, simple, 'sma');
  const ranked = lab.rank(rows, 'returnPct');
  assert.equal(rows.length, 6);
  assert.ok(ranked.slice(0, 3).every(row => row.metrics.cycles === 0 && row.metrics.returnPct === 0));
  assert.ok(ranked.slice(3).every(row => !row.metrics && /insufficienti/i.test(row.error)));
  assert.throws(() => lab.evaluate(bars, { ...simple, slow: 100 }, 60), /insufficienti/i);
});

test('Ordinamento decrescente stabile, drawdown meno negativo prima, dati mancanti in coda', () => {
  const rows = Object.freeze([
    { c: { ...simple, kind: 'sma' }, metrics: { returnPct: 0, maxDrawdownPct: -2 } },
    { c: { ...simple, kind: 'ema' }, metrics: { returnPct: 0, maxDrawdownPct: -4 } },
    { c: { ...simple, kind: 'rsi' }, metrics: { returnPct: -2, maxDrawdownPct: null } },
    { c: { ...simple, kind: 'breakout' }, error: 'Dati insufficienti' }
  ]);
  assert.deepEqual(lab.rank(rows, 'returnPct').map(r => r.c.kind), ['ema', 'sma', 'rsi', 'breakout']);
  assert.deepEqual(lab.rank(rows, 'maxDrawdownPct').slice(0, 2).map(r => r.c.kind), ['sma', 'ema']);
  assert.deepEqual(rows.map(r => r.c.kind), ['sma', 'ema', 'rsi', 'breakout']);
});

test('CSV del registro con righe distinte, risultato nullo in ingresso e pareggio esplicito in uscita', async () => {
  const header = 'segnale,esecuzione,lato,quantita,prezzo,commissioni,risultato_ciclo\r\n';
  assert.equal(lab.ledgerCsv({ fills: [] }), header);
  const fills = [
    { signalDate: '2026-02-02', date: '2026-02-03', side: 'buy', qty: 1.25, price: 99, fee: 0.5, pnl: null },
    { signalDate: '2026-02-04', date: '2026-02-05', side: 'sell', qty: 1.25, price: 100, fee: 0.75, pnl: 0 }
  ];
  const expected = header + '2026-02-02,2026-02-03,ingresso,1.25,99,0.5,\r\n2026-02-04,2026-02-05,uscita,1.25,100,0.75,0\r\n';
  assert.equal(lab.ledgerCsv({ fills }), expected);
  const ledger = lab.ledgerCsv(lab.evaluate(example, simple, 70));
  for (const value of [expected, ledger, data.csv(example), 'Valuta € · quantità']) {
    assert.equal(await lab.digest(value), createHash('sha256').update(value, 'utf8').digest('hex'));
  }
  assert.notEqual(await lab.digest(ledger), await lab.digest(header));
});
