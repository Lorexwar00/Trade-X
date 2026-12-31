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
