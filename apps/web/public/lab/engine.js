/*
 * Trade-X · anteprima locale per un solo strumento spot finanziato.
 * Le quattro regole sono predefinite. L'input non contiene codice eseguibile.
 * Contratto e limiti in docs/LAB_ENGINE.md.
 */
(function install(root) {
  'use strict';

  const version = 'tx-lab-spot-1.0.0';
  const MAX_BARS = 10000;
  // Prezzo e quantità in unità di 10^-8. Il prodotto è già in unità del
  // libro mastro (10^-16). Indicatori con altre 8 cifre frazionarie.
  const TICK = 100000000n;
  const MONEY = TICK * TICK;
  const BPS = 10000n * 10000n; // 1 punto base = 10000 unità del parametro
  const PERCENT = 100n * 10000n;
  const LIMIT = 1000000000000000n * MONEY;
  const DAY_MS = 86400000;

  function check(condition, message) {
    if (!condition) throw new RangeError(message);
  }

  // Arrotondamento al più vicino, a parità si preferisce l'intero pari.
  function divide(value, denominator) {
    if (value < 0n) return -divide(-value, denominator);
    const q = value / denominator;
    const twice = 2n * (value % denominator);
    return twice > denominator || (twice === denominator && q % 2n === 1n) ? q + 1n : q;
  }

  // Si leggono le cifre decimali dell'input. Non si arrotondano i dati di
  // origine sulla griglia ammissibile, né si eseguono moltiplicazioni float.
  function units(value, digits, name) {
    check(typeof value === 'number' && Number.isFinite(value), name + ' mancante o non valido.');
    const repr = String(value);
    const parts = /^(\d+)(?:\.(\d+))?(?:e([+-]?\d+))?$/.exec(repr);
    check(parts, name + ' deve essere positivo o nullo.');
    const shift = digits + Number(parts[3] || 0) - (parts[2] || '').length;
    check(shift >= 0 && shift <= 24, name + ' fuori scala. Massimo ' + digits + ' decimali.');
    return BigInt(parts[1] + (parts[2] || '')) * 10n ** BigInt(shift);
  }

  function option(value, min, max, digits, name) {
    check(value >= min && value <= max, name + ' deve essere compreso tra ' + min + ' e ' + max + '.');
    return units(value, digits, name);
  }

  function length(n) {
    check(Number.isInteger(n) && n >= 2 && n <= 250, 'I periodi devono essere interi tra 2 e 250 barre.');
    return n;
  }

  function settings(bars, config) {
    check(Array.isArray(bars) && bars.length > 0 && bars.length <= MAX_BARS, 'Servono da 1 a ' + MAX_BARS + ' barre.');
    check(config && typeof config === 'object', 'Manca la configurazione della simulazione.');
    const { kind, calendar, start = 0, end = bars.length } = config;
    check(['sma', 'ema', 'rsi', 'breakout'].includes(kind), 'Regola non supportata.');
    check(calendar === 'daily' || calendar === 'weekdays', 'Indica il calendario giornaliero o lunedì–venerdì.');
    check(Number.isInteger(start) && Number.isInteger(end) && start >= 0 && start < end && end <= bars.length,
      'La finestra deve includere almeno una barra e rientrare nella serie.');
    const opts = {
      kind, start, end, calendar,
      initial: option(config.capital, 100, 10000000, 2, 'Capitale') * (MONEY / 100n),
      fee: option(config.feeBps, 0, 200, 4, 'Commissione in punti base'),
      slip: option(config.slipBps, 0, 200, 4, 'Slippage in punti base'),
      allocation: option(config.allocation, 1, 100, 4, 'Allocazione percentuale')
    };
    if (kind === 'rsi') {
      opts.period = length(config.period);
      opts.lower = option(config.lower, 0, 100, 4, 'Soglia inferiore') * (MONEY / 10000n);
      opts.upper = option(config.upper, 0, 100, 4, 'Soglia superiore') * (MONEY / 10000n);
      check(opts.lower < opts.upper, 'La soglia inferiore RSI deve precedere quella superiore.');
    } else {
      opts.fast = length(config.fast);
      opts.slow = length(config.slow);
      check(opts.fast < opts.slow, 'Il periodo breve deve essere minore del periodo lungo.');
    }
    return opts;
  }

  function dayNumber(text, index) {
    const message = 'Data non valida alla barra ' + (index + 1) + '. Usa AAAA-MM-GG.';
    check(typeof text === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(text), message);
    const ms = Date.parse(text + 'T00:00:00Z');
    check(Number.isFinite(ms) && new Date(ms).toISOString().slice(0, 10) === text, message);
    return ms / DAY_MS;
  }

  // Lunedì = 0, anche prima dell'epoca Unix.
  const weekday = day => ((day + 3) % 7 + 7) % 7;

  function readBar(source, index, calendar, previous) {
    check(source && typeof source === 'object', 'Barra ' + (index + 1) + ' assente.');
    const { date, volume, gapBefore } = source;
    const day = dayNumber(date, index);
    const week = calendar === 'weekdays';
    check(!week || weekday(day) < 5, 'Barra del fine settimana nel calendario lun–ven il ' + date + '.');
    check(!previous || day > previous.day, 'Le date devono essere univoche e ordinate. Controlla ' + date + '.');
    check(gapBefore === undefined || typeof gapBefore === 'boolean', 'Indicazione di lacuna non valida il ' + date + '.');
    check(volume == null || (Number.isFinite(volume) && volume >= 0 && volume <= Number.MAX_SAFE_INTEGER), 'Volume non valido il ' + date + '.');
    const expected = previous && previous.day + (week && weekday(previous.day) === 4 ? 3 : 1);
    const gap = Boolean(previous && (gapBefore || day !== expected));
    const label = 'Prezzo del ' + date;
    const open = units(source.open, 8, label);
    const close = units(source.close, 8, label);
    const high = units(source.high, 8, label);
    const low = units(source.low, 8, label);
    check(low > 0n && low <= open && low <= close && open <= high && close <= high && high <= 1000000000n * TICK,
      'Prezzi OHLC fuori intervallo o incoerenti il ' + date + '.');
    return { day, date, open, close, high, low, gap };
  }

  function movingAverage(period, exponential) {
    const samples = [];
    const size = BigInt(period);
    let sum = 0n, value = null;
    return close => {
      if (exponential && value !== null) {
        value = divide(2n * close + (size - 1n) * value, size + 1n);
      } else {
        sum += close;
        samples.push(close);
        if (samples.length < period) return null;
        if (samples.length > period) sum -= samples.shift();
        value = divide(sum, size);
      }
      return value;
    };
  }

  function rsi(period) {
    let last = null, changes = 0, up = 0n, down = 0n;
    const n = BigInt(period);
    return close => {
      const previous = last;
      last = close;
      if (previous === null) return null;
      const gain = close > previous ? close - previous : 0n;
      const loss = close < previous ? previous - close : 0n;
      if (changes < period) {
        up += gain;
        down += loss;
        if (++changes < period) return null;
        up = divide(up, n);
        down = divide(down, n);
      } else {
        up = divide(up * (n - 1n) + gain, n);
        down = divide(down * (n - 1n) + loss, n);
      }
      return up + down === 0n ? 50n * MONEY : divide(100n * MONEY * up, up + down);
    };
  }

  // Estremi della finestra precedente: la barra corrente ne entra a far
  // parte solo dopo il confronto. Code monotone con memoria O(periodo).
  function previousExtreme(period, maximum) {
    const queue = [];
    let index = 0;
    return value => {
      const result = index < period ? null : queue[0].value;
      if (queue.length && queue[0].index === index - period) queue.shift();
      while (queue.length && (maximum ? queue.at(-1).value <= value : queue.at(-1).value >= value)) queue.pop();
      queue.push({ value, index: index++ });
      return result;
    };
  }

  // null indica warm-up incompleto. La stringa hold indica invece una
  // decisione valida che conserva lo stato: una serie piatta resta valutabile.
  function rule(opts) {
    let prior = null;
    if (opts.kind === 'breakout') {
      const maximum = previousExtreme(opts.slow, true);
      const minimum = previousExtreme(opts.fast, false);
      return bar => {
        const high = maximum(bar.high);
        const low = minimum(bar.low);
        if (high === null || low === null) return null;
        return bar.close > high ? 'buy' : bar.close < low ? 'sell' : 'hold';
      };
    }
    if (opts.kind === 'rsi') {
      const update = rsi(opts.period);
      return bar => {
        const value = update(bar.close * TICK);
        const last = prior;
        prior = value;
        if (value === null || last === null) return null;
        if (last <= opts.lower && value > opts.lower) return 'buy';
        return value >= opts.upper ? 'sell' : 'hold';
      };
    }
    const fast = movingAverage(opts.fast, opts.kind === 'ema');
    const slow = movingAverage(opts.slow, opts.kind === 'ema');
    return bar => {
      const a = fast(bar.close * TICK);
      const b = slow(bar.close * TICK);
      if (a === null || b === null) return null;
      const last = prior;
      prior = a - b;
      if (last === null) return null;
      if (last <= 0n && prior > 0n) return 'buy';
      if (last >= 0n && prior < 0n) return 'sell';
      return 'hold';
    };
  }

  // Conversioni per la sola presentazione. Il registro conserva interi e
  // nessun numero convertito rientra in una decisione o in un saldo.
  const value = n => Number(n.toString() + 'e-16');
  const unit = n => Number(n.toString() + 'e-8');
  const ratio = (a, b) => value(divide(a * MONEY, b));

  function tracker(initial) {
    let peak = initial;
    let worst = 0n, denominator = initial, absolute = 0n, partial = false;
    return {
      interrupt() {
        partial = true;
        peak = null;
      },
      mark(total) {
        if (peak === null || total > peak) peak = total;
        const loss = peak - total;
        if (loss * denominator > worst * peak) {
          worst = loss;
          denominator = peak;
        }
        if (loss > absolute) absolute = loss;
        return ratio(-100n * loss, peak);
      },
      pct: () => partial ? null : ratio(-100n * worst, denominator),
      amount: () => partial ? null : value(absolute),
      incomplete: () => partial
    };
  }

  function account(opts) {
    let cash = opts.initial, realized = opts.initial;
    let qty = 0n, cost = 0n, entryFee = 0n, fees = 0n;
    let cycles = 0, wins = 0, gains = 0n, losses = 0n;
    const equity = price => {
      const current = cash + qty * price;
      check(current <= LIMIT, 'Risultato oltre il limite numerico della simulazione.');
      return current;
    };
    return {
      equity,
      open: () => qty > 0n,
      realized: () => realized,
      fill(side, bar, signalDate) {
        const buy = side === 'buy';
        const price = divide(bar.open * (buy ? BPS + opts.slip : BPS - opts.slip), BPS);
        // Il rapporto usa il prezzo del nuovo open, non il close precedente.
        // Il taglio per difetto lascia nella cassa frazioni non utilizzabili.
        const budget = cash * opts.allocation / PERCENT;
        const units = buy ? (budget * BPS / (price * (BPS + opts.fee))) : qty;
        if (!units) return null;
        const notional = units * price;
        const fee = divide(notional * opts.fee, BPS);
        let pnl = null;
        if (buy) {
          check(notional + fee <= budget, 'Capitale insufficiente per includere i costi.');
          cash -= notional + fee;
          qty = units;
          cost = notional;
          entryFee = fee;
        } else {
          const gross = notional - cost;
          const net = gross - entryFee - fee;
          cash += notional - fee;
          realized += gross;
          pnl = value(net);
          cycles++;
          if (net > 0n) { wins++; gains += net; }
          if (net < 0n) losses -= net;
          qty = cost = entryFee = 0n;
        }
        fees += fee;
        realized -= fee;
        check(cash >= 0n && realized === cash + cost, 'Squadratura nella simulazione dei flussi di cassa.');
        return {
          date: bar.date, signalDate, side, qty: unit(units), price: unit(price), fee: value(fee), pnl,
          referencePrice: unit(bar.open), cash: value(cash)
        };
      },
      summary() {
        return {
          cycles, wins, fees: value(fees), openFees: value(entryFee),
          netRealizedPnl: value(realized - opts.initial),
          profitFactor: losses ? ratio(gains, losses) : null,
          profitFactorStatus: losses ? 'valid' : gains ? 'unbounded' : 'not_applicable',
          expectancy: cycles ? value(divide(gains - losses, BigInt(cycles))) : null,
          closingCash: value(cash), openQty: unit(qty)
        };
      }
    };
  }

  function run(bars, config) {
    const opts = settings(bars, config);
    const { initial, start, end } = opts;
    const portfolio = account(opts);
    const benchmark = account(opts);
    const mtm = tracker(initial);
    const settled = tracker(initial);
    const curve = [], fills = [], skipped = [], gaps = [];
    let decide = rule(opts);
    let previous = null, pending = null;
    let exposed = 0, eligible = 0, firstEligible = null, lastEligible = null;
    let equity = initial, passive = initial;

    for (let i = 0; i < end; i++) {
      const bar = readBar(bars[i], i, opts.calendar, previous);
      previous = bar;
      if (bar.gap) {
        decide = rule(opts);
        if (i > start) gaps.push(bar.date);
        if (portfolio.open()) mtm.interrupt();
        if (pending) {
          skipped.push({ date: pending.date, side: pending.side, reason: 'expected_bar_missing' });
          pending = null;
        }
      }
      if (i < start) {
        decide(bar);
        continue;
      }

      // Il benchmark è una politica prefissata a inizio finestra. Non legge
      // alcun close per scegliere se o quando acquisire la posizione.
      if (i === start) {
        check(benchmark.fill('buy', bar, null), 'Capitale insufficiente per il lotto minimo del confronto.');
      }
      if (pending) {
        const fill = portfolio.fill(pending.side, bar, pending.date);
        if (fill) {
          fills.push(fill);
          mtm.mark(portfolio.equity(bar.open));
          settled.mark(portfolio.realized());
        } else {
          skipped.push({ date: pending.date, side: pending.side, reason: 'rejected_cash_constraint' });
        }
        pending = null;
      }

      if (portfolio.open()) exposed++;
      equity = portfolio.equity(bar.close);
      passive = benchmark.equity(bar.close);
      const drawdown = mtm.mark(equity);
      settled.mark(portfolio.realized());
      const decision = decide(bar);
      if (decision !== null) {
        eligible++;
        if (!firstEligible) firstEligible = bar.date;
        lastEligible = bar.date;
        if ((decision === 'buy' && !portfolio.open()) || (decision === 'sell' && portfolio.open())) {
          pending = { date: bar.date, side: decision };
        }
      }
      curve.push({
        date: bar.date, equity: value(equity), benchmark: value(passive), drawdown,
        realized: value(portfolio.realized()), gapBefore: i > start && bar.gap, decision
      });
    }
    check(eligible > 0, 'Dati insufficienti. Servono più barre consecutive per inizializzare gli indicatori.');
    if (pending) skipped.push({ ...pending, reason: 'end_of_window' });
    const metrics = {
      ...portfolio.summary(), final: value(equity),
      returnPct: ratio(100n * (equity - initial), initial),
      benchmarkPct: ratio(100n * (passive - initial), initial),
      maxDrawdownPct: mtm.pct(), maxDrawdownAmount: mtm.amount(),
      maxDrawdownStatus: mtm.incomplete() ? 'partial' : 'valid',
      maxRealizedDrawdownPct: settled.pct(), maxRealizedDrawdownAmount: settled.amount(),
      exposurePct: ratio(100n * BigInt(exposed), BigInt(end - start)),
      tradingBars: eligible, limitedSample: true
    };
    return {
      curve, fills, metrics, skipped, open: portfolio.open(), gaps,
      version, window: { start, end, firstEligible, lastEligible, warmupBars: end - start - eligible },
      status: gaps.length || skipped.length ? 'succeeded_with_warnings' : 'succeeded'
    };
  }

  const api = Object.freeze({ run, version });
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.TXEngine = api;
})(globalThis);
