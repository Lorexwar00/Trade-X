/* Trade-X · Editor dichiarativo per quattro modelli del laboratorio.
 * Il testo descrive i parametri. Solo TXEngine esegue la simulazione. */
(function () {
  'use strict';

  const kinds = ['sma', 'ema', 'rsi', 'breakout'];
  const parameters = kind => kind === 'rsi' ? ['period', 'lower', 'upper'] : ['fast', 'slow'];
  const bounds = key => key === 'lower' || key === 'upper' ? [0, 100] : [2, 250];

  function fail(message, line) {
    const error = new Error(line ? 'Riga ' + line + ' · ' + message : message);
    if (line) error.line = line;
    throw error;
  }

  function validate(config, lines = {}) {
    if (!kinds.includes(config?.kind)) fail('Scegli un modello tra SMA, EMA, RSI e BREAKOUT.');
    for (const key of parameters(config.kind)) {
      const [min, max] = bounds(key);
      if (!Number.isInteger(config[key]) || config[key] < min || config[key] > max) {
        fail('Per «' + key + '» usa un intero da ' + min + ' a ' + max + '.', lines[key]);
      }
    }
    if (config.kind === 'rsi') {
      if (config.lower >= config.upper) fail('La soglia lower deve essere minore di upper.', lines.upper);
    } else if (config.fast >= config.slow) {
      fail('Il periodo fast deve essere minore di slow.', lines.slow);
    }
  }

  // Un unico modello per lettura e scrittura. La sintassi di breakout
  // rende esplicita l'esclusione della barra corrente dai due estremi.
  function template(kind, values) {
    const name = kind.toUpperCase();
    const lines = ['strategy "' + name + '" {'];
    for (const key of parameters(kind)) {
      const [min, max] = bounds(key);
      const value = values ? values[key] : 'VALUE_' + key;
      lines.push('  param ' + key + ': int = ' + value + ' range ' + min + '..' + max);
    }
    let enter, exit;
    if (kind === 'rsi') {
      lines.push('  series rsi: series<decimal> = RSI(close, period)');
      enter = 'crosses_above(rsi, lower)';
      exit = 'current(rsi) >= upper';
    } else if (kind === 'breakout') {
      lines.push('  series peak: series<decimal> = highest(high, slow)',
                 '  series floor: series<decimal> = lowest(low, fast)');
      enter = 'current(close) > previous(peak)';
      exit = 'current(close) < previous(floor)';
    } else {
      lines.push('  series quick: series<decimal> = ' + name + '(close, fast)',
                 '  series baseline: series<decimal> = ' + name + '(close, slow)');
      enter = 'crosses_above(quick, baseline)';
      exit = 'crosses_below(quick, baseline)';
    }
    lines.push('', '  on_bar {', '    if ' + enter + ' { target long }',
      '    else if ' + exit + ' { target flat }', '    else { hold }', '  }', '}');
    return lines.join('\n');
  }

  function format(config) {
    validate(config);
    return template(config.kind, config);
  }

  // Le sole differenze ammesse rispetto al modello sono gli spazi e gli
  // interi dei parametri. Anche i segni non riconosciuti diventano token
  // e causano un errore, senza interpretare frammenti di programma.
  function tokenize(text) {
    const tokens = [];
    text.split(/\r\n?|\n/).forEach((row, i) => {
      for (const match of row.matchAll(/"[A-Z]+"|[A-Za-z0-9_]+|>=|\.\.|\S/g)) {
        // In series<decimal>=... il segno > chiude il tipo.
        if (match[0] === '>=' && tokens.at(-1)?.value === 'decimal') {
          tokens.push({ value: '>', line: i + 1 }, { value: '=', line: i + 1 });
        } else {
          tokens.push({ value: match[0], line: i + 1 });
        }
      }
    });
    return tokens;
  }

  const models = new Map(kinds.map(kind => [kind, tokenize(template(kind))]));

  function parse(text) {
    if (typeof text !== 'string' || !text.trim()) fail('Scegli un modello e inserisci la regola.');
    if (text.length > 4096) fail('La regola supera il limite di 4.096 caratteri.');
    const tokens = tokenize(text);
    const kind = kinds.find(k => tokens[1]?.value === '"' + k.toUpperCase() + '"');
    if (!kind || tokens[0].value !== 'strategy') {
      fail('Inizia con strategy e il nome tra virgolette. Scegli SMA, EMA, RSI o BREAKOUT.', tokens[0]?.line);
    }
    const model = models.get(kind);
    const config = { kind };
    const lines = {};
    for (let i = 0; i < model.length; i++) {
      const expected = model[i].value;
      const actual = tokens[i];
      if (!actual) fail('Regola incompleta. Ripristina la parte finale del modello.', tokens.at(-1).line);
      if (expected.startsWith('VALUE_')) {
        const key = expected.slice(6);
        lines[key] = actual.line;
        if (!/^\d+$/.test(actual.value)) fail('Per «' + key + '» inserisci un numero intero.', actual.line);
        config[key] = Number(actual.value);
      } else if (actual.value !== expected) {
        fail('Atteso «' + expected + '». Modifica solo gli interi dopo = nelle righe param.', actual.line);
      }
    }
    if (tokens.length > model.length) fail('Testo inatteso dopo la fine del modello.', tokens[model.length].line);
    validate(config, lines);
    return config;
  }

  const api = Object.freeze({ format, parse });
  globalThis.TXRules = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})();
