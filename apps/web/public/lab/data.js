/* Trade-X · Dati giornalieri del laboratorio. Nessun accesso alla rete o allo storage. */
(function () {
  'use strict';

  const MAX_BYTES = 2 * 1024 * 1024;
  const MAX_BARS = 10000;
  const DAY = 86400000;
  const columns = ['date', 'open', 'high', 'low', 'close', 'volume'];
  const aliases = new Map([
    ['data', 'date'], ['apertura', 'open'], ['massimo', 'high'],
    ['minimo', 'low'], ['chiusura', 'close'], ['volumi', 'volume']
  ]);
  const names = { open: 'Apertura', high: 'Massimo', low: 'Minimo', close: 'Chiusura', volume: 'Volume' };

  function invalid(line, message) {
    throw new Error('Riga ' + line + ' · ' + message);
  }

  function checkSize(text) {
    if (text.length > MAX_BYTES || new TextEncoder().encode(text).length > MAX_BYTES) {
      throw new Error('Il CSV supera 2 MB. Riduci il periodo da esaminare.');
    }
  }

  // Una riga fisica per seduta. Una virgola tra virgolette appartiene al valore.
  function fields(line, separator, number) {
    const cells = [];
    let start = 0;
    let quoted = false;
    for (let i = 0; i <= line.length; i++) {
      if (line[i] === '"') quoted = !quoted;
      if (quoted || (i !== line.length && line[i] !== separator)) continue;
      const raw = line.slice(start, i).trim();
      const value = raw.startsWith('"') && raw.endsWith('"') ? raw.slice(1, -1).trim() : raw;
      if (value.includes('"')) invalid(number, 'Virgolette non valide.');
      cells.push(value);
      if (cells.length > columns.length) break;
      start = i + 1;
    }
    if (quoted) invalid(number, 'Chiudi le virgolette sulla stessa riga.');
    if (cells.length !== columns.length) {
      invalid(number, 'Servono sei colonne. Con la virgola decimale separa i campi con il punto e virgola oppure usa le virgolette.');
    }
    return cells;
  }

  function header(cells, number) {
    const keys = cells.map(cell => cell.toLowerCase()).map(key => aliases.get(key) || key);
    if (!columns.every(key => keys.includes(key))) {
      invalid(number, 'Intestazione non valida. Usa Data, Apertura, Massimo, Minimo, Chiusura e Volume una volta ciascuno.');
    }
    return keys;
  }

  // Forma canonica per confrontare il testo originale e quello che riceverà
  // il motore. Ad esempio 0,00000001 e 1e-8 hanno le stesse cifre e scala.
  function decimal(text) {
    const [digits, power = '0'] = text.split(/[eE]/);
    const fraction = digits.includes('.') ? digits.length - digits.indexOf('.') - 1 : 0;
    const integer = digits.replace('.', '').replace(/^0+/, '');
    if (!integer) return { digits: '0', places: 0 };
    let end = integer.length;
    while (end && integer[end - 1] === '0') end--;
    return { digits: integer.slice(0, end), places: fraction - Number(power) - (integer.length - end) };
  }

  function valueOf(text, key, number) {
    if (!/^\d+(?:[.,]\d+)?(?:[eE][+-]?\d+)?$/.test(text)) {
      invalid(number, names[key] + ' deve contenere un numero senza separatori delle migliaia.');
    }
    const normalized = text.replace(',', '.');
    const value = Number(normalized);
    const original = decimal(normalized);
    if (key !== 'volume' && original.places > 8) {
      invalid(number, names[key] + ' supera le otto cifre decimali consentite.');
    }
    if (Number.isFinite(value)) {
      const converted = decimal(String(value));
      if (original.digits !== converted.digits || original.places !== converted.places) {
        invalid(number, names[key] + ' perderebbe precisione. Riduci le cifre significative.');
      }
    }
    return value;
  }

  function tradingDay(date, calendar, number) {
    if (typeof date !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(date) || date.startsWith('0000')) {
      invalid(number, 'Usa il formato data AAAA-MM-GG.');
    }
    const d = new Date(date + 'T00:00:00Z');
    if (!Number.isFinite(d.getTime()) || d.toISOString().slice(0, 10) !== date) {
      invalid(number, 'La data non esiste nel calendario.');
    }
    if (calendar === 'weekdays' && (d.getUTCDay() === 6 || d.getUTCDay() === 0)) {
      invalid(number, 'Sabato e domenica sono esclusi. Seleziona il calendario a sette giorni.');
    }
    return d;
  }

  function nextDay(previous, calendar) {
    const days = calendar === 'weekdays' && previous.getUTCDay() === 5 ? 3 : 1;
    return new Date(previous.getTime() + days * DAY);
  }

  // L'importazione e l'esportazione applicano gli stessi vincoli ai valori.
  function validator(calendar) {
    const seen = new Set();
    let previous;
    return function validate(bar, number) {
      if (seen.size >= MAX_BARS) invalid(number, 'Superato il limite di 10.000 barre.');
      const current = tradingDay(bar?.date, calendar, number);
      if (seen.has(bar.date)) invalid(number, 'Data duplicata. Mantieni una sola barra per seduta.');
      if (previous && current < previous) invalid(number, 'Ordina le date dalla più vecchia alla più recente.');
      for (const key of columns.slice(1)) {
        const value = bar[key];
        if (!Number.isFinite(value) || value > Number.MAX_SAFE_INTEGER) {
          invalid(number, names[key] + ' non è un numero finito nell’intervallo supportato.');
        }
        if (key === 'volume' && value < 0) invalid(number, 'Il volume non può essere negativo.');
        if (key !== 'volume' && (value < 1e-8 || value > 1e9 || decimal(String(value)).places > 8)) {
          invalid(number, names[key] + ' deve essere compreso tra 0,00000001 e 1.000.000.000 con al massimo otto decimali.');
        }
      }
      if (bar.low > Math.min(bar.open, bar.close) || bar.high < Math.max(bar.open, bar.close)) {
        invalid(number, 'Apertura e chiusura devono essere comprese tra minimo e massimo.');
      }
      const gap = Boolean(previous && current > nextDay(previous, calendar));
      seen.add(bar.date);
      previous = current;
      return gap;
    };
  }

  function parse(text, calendar = 'weekdays') {
    if (calendar !== 'daily' && calendar !== 'weekdays') {
      throw new Error('Calendario non valido. Usa daily o weekdays.');
    }
    if (typeof text !== 'string') throw new Error('Fornisci il testo di un CSV giornaliero.');
    checkSize(text);
    const validate = validator(calendar);
    const bars = [];
    let separator;
    let keys;
    let number = 0;
    for (const match of text.matchAll(/[^\r\n]*(?:\r\n|\r|\n|$)/g)) {
      number++;
      const line = match[0].trim();
      if (!line) continue;
      if (!keys) {
        separator = line.includes(';') ? ';' : ',';
        keys = header(fields(line, separator, number), number);
        continue;
      }
      const cells = fields(line, separator, number);
      const bar = {};
      keys.forEach((key, index) => {
        bar[key] = key === 'date' ? cells[index] : valueOf(cells[index], key, number);
      });
      bar.gapBefore = validate(bar, number);
      bars.push(bar);
    }
    if (!bars.length) throw new Error('Il CSV deve contenere un’intestazione e almeno una barra.');
    return bars;
  }

  function csv(bars) {
    if (!Array.isArray(bars) || !bars.length) throw new Error('Nessuna barra da esportare.');
    const validate = validator('daily');
    const lines = [columns.join(',')];
    for (let i = 0; i < bars.length; i++) {
      const bar = bars[i];
      validate(bar, i + 2);
      lines.push(columns.map(key => bar[key]).join(','));
    }
    const text = lines.join('\r\n') + '\r\n';
    checkSize(text);
    return text;
  }

  function demo(id) {
    if (!['trend', 'range', 'shock'].includes(id)) throw new Error('Scenario dimostrativo non riconosciuto.');
    let seed = { trend: 1543, range: 1709, shock: 2612 }[id];
    function random() {
      seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
      return seed / 4294967296;
    }
    // Rumore centrato e limitato. Tutti i prezzi intermedi sono espressi in centesimi.
    const noise = () => random() + random() + random() + random() - 2;
    const bars = [];
    let day = new Date('2024-01-08T00:00:00Z');
    let previous = 10000;
    let regime = 0;
    for (let i = 0; i < 500; i++) {
      if (i % 25 === 0) regime = noise();
      const crash = id === 'shock' && i === 250;
      const turbulence = id === 'shock' && i >= 250 && i < 295;
      const scale = (turbulence ? 270 : 110) * (1 + Math.abs(regime) / 3);
      let drift;
      if (id === 'trend') drift = 9 + regime * 14;
      if (id === 'range') drift = (10000 - previous) * 0.058 + regime * 11;
      if (id === 'shock') drift = (i < 250 ? 3 : i < 295 ? -6 : 11) + regime * 7;
      const open = i ? Math.round(previous * (crash ? 0.81 : 1) + noise() * scale * 0.39) : previous;
      const close = Math.round(open + drift + noise() * scale - (crash ? 440 : 0));
      const high = Math.max(open, close) + Math.round((random() + 0.1) * scale * 0.65);
      const low = Math.min(open, close) - Math.round((random() + 0.1) * scale * 0.65);
      const volume = Math.round(135000 + random() * 210000 + Math.abs(close - previous) * 650);
      bars.push({ date: day.toISOString().slice(0, 10), open: open / 100, high: high / 100,
        low: low / 100, close: close / 100, volume, gapBefore: false });
      previous = close;
      day = nextDay(day, 'weekdays');
    }
    return bars;
  }

  const api = Object.freeze({ parse, demo, csv });
  globalThis.TXData = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})();
