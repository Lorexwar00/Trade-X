'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { parse, csv, demo } = require('../apps/web/public/lab/data.js');
const header = 'date,open,high,low,close,volume\n';
const line = (date, values = '100,103,99,102,1000') => date + ',' + values;
const data = (...dates) => header + dates.map(d => line(d)).join('\n');

test('Intestazioni italiane, ordine libero, BOM, righe vuote e virgola decimale', () => {
  const local = '\uFEFF Data ; Chiusura; Volumi; Massimo; Apertura; Minimo\r\n\r\n2024-02-29;2,52;0;3;2;1\r\n';
  const expected = [{ date:'2024-02-29', open:2, high:3, low:1, close:2.52, volume:0, gapBefore:false }];
  assert.deepEqual(parse(local), expected);
  assert.deepEqual(parse(header + '2024-02-29,2,3,1,"2,52",0'), expected);
  assert.deepEqual(parse(csv(expected)), expected);
});

test('Il calendario distingue il fine settimana da una seduta mancante', () => {
  const source = data('2024-03-29','2024-04-01','2024-04-03','2024-04-04');
  const gaps = bars => bars.map(b => b.gapBefore);
  assert.deepEqual(gaps(parse(source, 'weekdays')), [false,false,true,false]);
  assert.deepEqual(gaps(parse(source, 'daily')), [false,true,true,false]);
  const weekend = data('2024-03-30','2024-03-31','2024-04-01');
  assert.deepEqual(gaps(parse(weekend, 'daily')), [false,false,false]);
  assert.throws(() => parse(weekend, 'weekdays'), /Sabato/);
  assert.throws(() => parse(source, 'weekly'), /Calendario/);
  assert.deepEqual(parse(csv(parse(source, 'daily')), 'daily'), parse(source, 'daily'));
});

test('Le date devono esistere ed essere univoche, ordinate e senza orari', () => {
  for (const date of ['2025-02-29','2024-02-30','2024-00-01','0000-01-01','31/01/2024','2024-02-29T01:00Z']) {
    assert.throws(() => parse(data(date),'daily'), /Riga 2/);
  }
  assert.throws(() => parse(data('2024-02-28','2024-02-29','2024-02-28')), /Riga 4 .*duplicata/);
  assert.throws(() => parse(data('2024-02-29','2024-02-28')), /Ordina/);
  assert.equal(parse(data('2024-02-28','2024-03-01'))[1].gapBefore,true);
});

test('Errori di struttura e di numeri indicano la riga del file', () => {
  for (const value of ['', undefined, header, 'data,close\n', header.replace('volume','close')]) {
    assert.throws(() => parse(value));
  }
  for (const values of [
    '1,2,1,1', '1,2,1,1,1,1', '1,2,1,1,', '1,2,1,"1,1', '0,2,0,1,10',
    '1,2,1,3,0','1,1,2,1,1','2,1,1,1,0','1,2,1,1,-1','1,2,1,1,Infinity',
    '1,2,1,1,1e999','1,2,1,1,1e-999','1,2,1,1,0x10','1,2,1,1,=2+2',
    '1,2,1,1.000000001,1', '1,1000000001,1,1,1','1,2,1,1,1.000.000'
  ]) {
    assert.throws(() => parse(header + '\n' + line('2024-01-08',values)), /Riga 3/, values);
  }
});

test('Estremi di prezzo e volumi frazionari restano leggibili dopo la conversione', () => {
  const input = parse(header + line('2024-02-29','1,1000000000,0.00000001,1.0500000000,0.023'));
  assert.deepEqual(parse(csv(input)),input);
  assert.throws(() => parse(header + line('2024-02-29','1,999999999.99999999,1,1,1')), /precisione/);
  assert.throws(() => parse(header + line('2024-02-29','1,2,1,1,1.000000000000000001')), /precisione/);
  assert.throws(() => csv([{...input[0],close:NaN}]));
  assert.throws(() => csv([{...input[0],date:'=1'}]));
  assert.throws(() => csv([{...input[0],volume:'1'}]));
  assert.throws(() => csv([]));
});

test('Limiti inclusivi di byte UTF-8 e numero di barre', () => {
  const start = Date.UTC(1990,0,1);
  const rows = Array.from({length:10001}, (_,i) => line(new Date(start + 86400000*i).toISOString().slice(0,10)));
  const text = header + rows.slice(0,10000).join('\n');
  const bars = parse(text,'daily');
  assert.equal(bars.length,10000);
  assert.throws(() => parse(text + '\n' + rows[10000],'daily'), /10\.000/);
  assert.throws(() => csv([...bars,bars[0]]), /10\.000/);
  const limit = data('2024-02-29').padEnd(2*1024*1024, ' ');
  assert.equal(parse(limit).length,1);
  assert.throws(() => parse(limit.slice(0,-1) + 'è'), /2 MB/);
});

test('Tre scenari deterministici indipendenti, sulla stessa griglia di 500 giorni feriali', () => {
  const grid = demo('trend').map(b => b.date);
  for (const id of ['trend','range','shock']) {
    const bars = demo(id);
    assert.deepEqual(bars.map(b => b.date),grid);
    assert.equal(bars.length,500);
    assert.equal(bars[0].date,'2024-01-08');
    assert.equal(bars.at(-1).date,'2025-12-05');
    assert.equal(bars[0].open,100);
    assert.deepEqual(parse(csv(bars),'weekdays'),bars);
    bars[0].close = 5000;
    assert.notEqual(demo(id)[0].close,5000);
  }
  assert(demo('trend').at(-1).close > 140);
  assert(demo('range').every(b => b.low > 90 && b.high < 110));
  const shock = demo('shock');
  assert(shock[250].close < shock[249].close * 0.8);
  assert(shock[250].volume > 3 * shock[249].volume);
  assert.throws(() => demo('live'), /Scenario/);
});
