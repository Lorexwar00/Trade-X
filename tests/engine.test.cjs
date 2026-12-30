'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { run } = require('../apps/web/public/lab/engine.js');

const config = Object.freeze({
  kind: 'sma', fast: 2, slow: 3, period: 2, lower: 30, upper: 70,
  capital: 1000, feeBps: 0, slipBps: 0, allocation: 100, calendar: 'daily'
});

// Calendario sintetico. Valore singolo = OHLC identici, coppia = apertura e chiusura.
function bars(points, first = '2026-01-01') {
  return points.map((point, index) => {
    const [open, close] = Array.isArray(point) ? point : [point, point];
    const date = new Date(Date.parse(first) + index * 86400000).toISOString().slice(0, 10);
    return { date, open, close, high: Math.max(open, close), low: Math.min(open, close), volume: 0, gapBefore: false };
  });
}
const dates = result => result.fills.map(f => [f.side, f.signalDate, f.date]);
const decisions = result => result.curve.map(b => b.decision);

test('SMA: prima uguaglianza, poi incrocio stretto. Apertura e chiusura al successivo open', () => {
  const result = run(bars([100, 100, 100, 110, [120, 80], 90]), config);
  assert.deepEqual(decisions(result), [null, null, null, 'buy', 'sell', 'hold']);
  assert.deepEqual(dates(result), [
    ['buy', '2026-01-04', '2026-01-05'], ['sell', '2026-01-05', '2026-01-06']
  ]);
  assert.equal(result.fills[0].price, 120);
  assert.equal(result.fills[0].qty, 8.33333333);
  assert.equal(result.fills[0].cash, 0.0000004);
  assert.equal(result.fills[0].pnl, null);
  assert.equal(result.fills[1].pnl, -249.9999999);
  assert.equal(result.metrics.expectancy, -249.9999999);
  assert.equal(result.metrics.profitFactor, 0);
});

test('EMA: il seme è la SMA, poi alpha 2/(n+1), senza anticipare alla prima barra', () => {
  // 10, 20 → EMA2=15, 30 → EMA2=25 e EMA3=20.
  // 9 → EMA2=14,333 e EMA3=14,5. 20 → EMA2=18,111 e EMA3=17,25.
  const result = run(bars([10, 20, 30, 9, 20, 19]), { ...config, kind: 'ema' });
  assert.deepEqual(decisions(result), [null, null, null, 'sell', 'buy', 'hold']);
  assert.deepEqual(dates(result), [['buy', '2026-01-05', '2026-01-06']]);
  assert.equal(result.open, true);
});

test('RSI di Wilder usa n variazioni, nessun else nel warm-up e priorità al rientro', () => {
  // RSI2 = 0 dopo 2 ribassi. Al +1: 50. Al +1 successivo: 75.
  const result = run(bars([10, 9, 8, 9, 10, 10]), { ...config, kind: 'rsi' });
  assert.deepEqual(decisions(result), [null, null, null, 'buy', 'sell', 'sell']);
  assert.equal(result.metrics.cycles, 1);
  assert.equal(result.metrics.profitFactorStatus, 'not_applicable');
  assert.equal(result.metrics.expectancy, 0);
  assert.deepEqual(decisions(run(bars([10, 9, 8, 20]), { ...config, kind: 'rsi' })), [null, null, null, 'buy']);
  const steady = run(bars([10, 10, 10, 10]), { ...config, kind: 'rsi', lower: 20, upper: 50 });
  assert.equal(steady.curve.at(-1).decision, 'sell');
});

test('Breakout confronta la chiusura con massimi e minimi precedenti, anche sulle ombre', () => {
  const input = bars([10, 10, 10, 13, 16, 9, 8, 5]);
  input[1].high = 15;
  input[3].low = 7;
  assert.deepEqual(decisions(run(input, { ...config, kind: 'breakout' })),
    [null, null, null, 'hold', 'buy', 'hold', 'sell', 'sell']);
});

test('D3: la fee di apertura riduce subito il realizzato, la variazione di mark resta separata', () => {
  const result = run(bars([100, 100, 100, 110, [100, 80]]), { ...config, allocation: 10.2, feeBps: 200 });
  assert.equal(result.fills[0].qty, 1);
  assert.equal(result.metrics.openFees, 2);
  assert.equal(result.metrics.netRealizedPnl, -2);
  assert.equal(result.curve.at(-1).realized, 998);
  assert.equal(result.metrics.final, 978);
  assert.equal(result.metrics.maxDrawdownPct, -2.2);
  assert.equal(result.metrics.maxDrawdownAmount, 22);
  assert.equal(result.metrics.maxRealizedDrawdownPct, -0.2);
  assert.equal(result.metrics.cycles, 0);
  assert.equal(result.metrics.profitFactor, null);
  assert.equal(result.metrics.expectancy, null);
  assert.equal(result.metrics.exposurePct, 20);
  assert.equal(result.metrics.benchmarkPct, -2.2);
  assert.deepEqual(result.skipped, [{ date: '2026-01-05', side: 'sell', reason: 'end_of_window' }]);
});

test('D3: entrambe le fee proporzionali sono attribuite una volta sola. Nessun PF infinito', () => {
  const result = run(bars([100, 100, 100, 110, [100, 80], 110]), { ...config, allocation: 10.2, feeBps: 200 });
  assert.equal(result.metrics.fees, 4.2);
  assert.equal(result.metrics.openFees, 0);
  assert.equal(result.metrics.final, 1005.8);
  assert.equal(result.metrics.netRealizedPnl, 5.8);
  assert.equal(result.metrics.wins, 1);
  assert.equal(result.metrics.cycles, 1);
  assert.equal(result.metrics.profitFactor, null);
  assert.equal(result.metrics.profitFactorStatus, 'unbounded');
  assert.equal(result.metrics.expectancy, 5.8);
});

test('Lo slippage è incorporato nei prezzi in direzione avversa, senza ulteriore addebito', () => {
  const result = run(bars([100, 100, 100, 110, [100, 80], 100]), { ...config, allocation: 10.1, slipBps: 100 });
  assert.deepEqual(result.fills.map(f => f.price), [101, 99]);
  assert.equal(result.metrics.final, 998);
  assert.equal(result.metrics.fees, 0);
  assert.equal(result.metrics.maxDrawdownPct, -2.1);
  assert.equal(result.metrics.benchmarkPct, -0.1);
});

test('D4: weekend regolare, weekend non operato su daily e lacuna esplicita', () => {
  const input = bars([100, 100, 100, 110, 125], '2026-01-06');
  input[4].date = '2026-01-12';
  const regular = run(input, { ...config, calendar: 'weekdays' });
  assert.equal(regular.fills.length, 1);
  assert.equal(regular.fills[0].price, 125);
  assert.equal(regular.gaps.length, 0);
  const gap = run(input, config);
  assert.equal(gap.fills.length, 0);
  assert.equal(gap.metrics.maxDrawdownPct, 0);
  assert.equal(gap.skipped[0].reason, 'expected_bar_missing');
  input[4].gapBefore = true;
  const marked = run(input, { ...config, calendar: 'weekdays' });
  assert.deepEqual(marked.skipped, gap.skipped);
});

test('Mark essenziale mancante interrompe la curva MTM, senza alterare quella realizzata', () => {
  const input = bars([100, 100, 100, 110, 125, 80, 110]);
  input[5].gapBefore = true;
  const result = run(input, config);
  assert.equal(result.metrics.maxDrawdownPct, null);
  assert.equal(result.metrics.maxDrawdownStatus, 'partial');
  assert.equal(result.metrics.maxRealizedDrawdownPct, 0);
  assert.equal(result.curve[5].gapBefore, true);
  assert.equal(result.curve[6].decision, null);
  assert.equal(result.metrics.netRealizedPnl, 0);
  assert.equal(result.metrics.final, 880);
});

test('La finestra usa lo storico per il warm-up, non eredita target e non consulta il futuro', () => {
  const input = bars([100, 100, 100, 110, 125, 80, 90, 130, 120]);
  const result = run(input, { ...config, start: 4, end: 7 });
  assert.equal(result.metrics.tradingBars, 3);
  assert.equal(result.window.firstEligible, '2026-01-05');
  assert.equal(result.curve.length, 3);
  assert.equal(result.metrics.final, 1000);
  assert.equal(result.fills.length, 0);
  input[7] = null;
  assert.deepEqual(run(input, { ...config, start: 4, end: 7 }), result);
  const original = run(input.slice(0, 4), config);
  assert.deepEqual(original.curve, run(input.slice(0, 6), config).curve.slice(0, 4));
});

test('Precisione, causali dei limiti e validazione degli input', () => {
  const list = bars([1, 1, 1, 2, 1]);
  assert.throws(() => run([], config), RangeError);
  assert.throws(() => run(list.slice(0, 3), config), /insufficienti/);
  assert.throws(() => run(list, { ...config, end: 9 }), RangeError);
  for (const patch of [
    { capital: 0 }, { capital: 10000001 }, { feeBps: undefined }, { slipBps: -1 }, { slipBps: 201 },
    { kind: 'custom' }, { kind: 'rsi', lower: 71 }, { allocation: 101 }, { fast: 1 }, { slow: 251 },
    { calendar: 'market' }, { start: 0.1 }, { end: 0 }, { fast: 4 }
  ]) assert.throws(() => run(list, { ...config, ...patch }), RangeError);
  for (const patch of [
    { open: NaN }, { high: Infinity }, { low: -1 }, { high: 0.99 }, { close: 1.000000001 },
    { volume: -1 }, { date: '2026-02-30' }, { date: list[1].date }, { gapBefore: 1 }
  ]) assert.throws(() => run([{ ...list[0], ...patch }, ...list.slice(1)], config), RangeError);
  assert.throws(() => run(list, { ...config, calendar: 'weekdays' }), /fine settimana/);
  const cheap = run(bars([1e-8, 1e-8, 1e-8, 2e-8, 1e-8]), config);
  assert.equal(cheap.fills[0].qty, 100000000000);
  const costly = run(bars([1, 1, 1, 2, 1e9]), { ...config, capital: 100, allocation: 1 });
  assert.equal(costly.skipped[0].reason, 'rejected_cash_constraint');
  assert.equal(costly.open, false);
});

test('Nessuna mutazione, cassa non negativa e risultati ripetibili su tutte le regole', () => {
  const series = Object.freeze(bars(Array.from({ length: 240 }, (_, i) =>
    [95 + i % 13, 90 + (i * 13) % 29])).map(Object.freeze));
  for (const kind of ['sma', 'ema', 'breakout', 'rsi']) {
    const opts = Object.freeze({ ...config, kind, feeBps: 7.5, slipBps: 2.25 });
    const output = run(series, opts);
    assert.deepEqual(run(series, opts), output);
    assert.deepEqual(JSON.parse(JSON.stringify(output)), output);
    assert.ok(output.fills.every(f => f.cash >= 0));
    assert.ok(output.curve.every(p => p.equity > 0 && p.drawdown <= 0));
    assert.equal(output.metrics.cycles, output.fills.filter(f => f.side === 'sell').length);
    assert.ok(Math.abs(output.metrics.netRealizedPnl + output.metrics.openFees -
      output.fills.reduce((sum, f) => sum + (f.pnl || 0), 0)) < 1e-9);
  }
});
