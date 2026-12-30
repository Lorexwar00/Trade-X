'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { format, parse } = require('../apps/web/public/lab/rules.js');
const { run } = require('../apps/web/public/lab/engine.js');

const sma = { kind:'sma', fast:12, slow:26 };
const rsi = { kind:'rsi', period:14, lower:30, upper:70 };

test('I quattro modelli conservano solo i parametri pertinenti alla regola', () => {
  for (const config of [sma, { ...sma, kind:'ema' }, { ...sma, kind:'breakout' }, rsi]) {
    const text = format({ capital:1000, ...sma, ...rsi, ...config });
    assert.deepEqual(parse(text), config);
    assert.deepEqual(parse('\r\n' + text.replaceAll('\n', '\r\n\t')), config);
    assert.deepEqual(parse(text.replaceAll(' = ', '=')), config);
    assert.equal(format(parse(text)), text);
  }
  assert.deepEqual(parse(format(sma).replace('= 12','= 7')), { ...sma,fast:7 });
  assert.deepEqual(parse(format(rsi).replace('= 30','= 0').replace('= 70','= 100')),
    { ...rsi, lower:0, upper:100 });
  assert.deepEqual(parse(format({ ...sma,fast:2,slow:250 })), { ...sma,fast:2,slow:250 });
});

test('Controlli sui limiti, sulle coppie di parametri e sul numero di riga', () => {
  for (const invalid of [undefined, {}, {kind:'unknown'}, {...sma,fast:1}, {...sma,fast:15.5},
    {...sma,fast:'12'}, {...sma,slow:251}, {...sma,fast:26}, {...sma,fast:27},
    {...rsi,period:Infinity}, {...rsi,period:1}, {...rsi,period:251}, {...rsi,lower:30.5},
    {...rsi,lower:-1}, {...rsi,lower:70}, {...rsi,upper:29}, {...rsi,upper:101}]) {
    assert.throws(() => format(invalid));
  }
  const input = format(sma);
  for (const value of ['1','26','9999','2.1','+1','-3','1e1','0x10','1_0','x','']) {
    assert.throws(() => parse(input.replace('= 12','= ' + value)));
  }
  assert.throws(() => parse(input.replace('= 26','= 12')), {line:3, message:/fast.*slow/});
  assert.throws(() => parse(format(rsi).replace('= 30','= 101')), {line:3, message:/0.*100/});
});

test('Le variazioni alla logica non appartengono al sottoinsieme del laboratorio', () => {
  const template = format(sma);
  for (const input of [
    '', null, ' '.repeat(4096) + template, template.slice(0,-1), template + ' extra',
    template.replace('fast:', 'slow:'), template.replace('SMA(close','EMA(close'),
    template.replace('series quick', 'series slow'), template.replace('long','flat'),
    template.replace('crosses_above','crosses_below'), template.replace('range 2..250','range 1..250'),
    template.replace('12 range','12range'), template.replace('12 range','12 + 1 range'),
    template.replace('12 range','12 /* modifica */ range'),
    format(rsi).replace('>= upper','> upper'), format(rsi).replace('rsi, lower','rsi, upper'),
    format({...sma,kind:'breakout'}).replace('previous(peak)','current(peak)')
  ]) assert.throws(() => parse(input));
});

test('Il testo dei modelli produce le decisioni dichiarate nel motore locale', () => {
  const settings = {calendar:'daily',capital:10000,allocation:100,feeBps:0,slipBps:0};
  function signals(kind, prices) {
    const text = format({kind,fast:2,slow:3,period:2,lower:30,upper:70});
    const bars = prices.map((price,i) => ({
      date:'2024-01-0' + (i+1), open:price, close:price, volume:0,
      high: kind === 'breakout' && i === 0 ? 15 : price,
      low: kind === 'breakout' && i === 3 ? 7 : price
    }));
    return run(bars, {...settings,...parse(text)}).curve.map(bar => bar.decision);
  }
  assert.deepEqual(signals('sma',[10,10,10,12,8,7]), [null,null,null,'buy','hold','sell']);
  assert.deepEqual(signals('ema',[10,10,10,12,8,7]), [null,null,null,'buy','sell','hold']);
  // Alla quarta chiusura RSI passa da 0 a 80. L'ingresso ha la precedenza.
  assert.deepEqual(signals('rsi',[10,9,8,12,13,14]), [null,null,null,'buy','sell','sell']);
  // Il massimo 15 e il minimo 7 ritardano i segnali rispetto ai soli close.
  assert.deepEqual(signals('breakout',[10,10,10,12,14,9,8]), [null,null,null,'hold','buy','hold','sell']);
});
