export type Inputs = Partial<Record<
  'symbol'|'unit'|'capital'|'mode'|'risk'|'account'|'quote'|'rate'|'at'|
  'contract'|'pip'|'value'|'stop'|'min'|'step'|'spread'|'slippage'|'fees'|
  'notional'|'available'|'margin', string>>

// 12 fractional digits per factor. At most five factors per monetary product.
const scale = 10n ** 12n
const money = scale ** 5n
function format(n: bigint, base = money) {
  const part = (n % base).toString().padStart(base.toString().length - 1,'0').replace(/0+$/, '')
  return String(n / base) + (part ? '.' + part : '')
}

export function simulate(x: Inputs) {
  function num(key: keyof Inputs, zero = false) {
    const raw = x[key]?.trim().replace(',', '.')
    if (!raw || !/^\d{1,16}(\.\d{1,12})?$/.test(raw)) throw Error('Numero mancante o non valido · ' + key)
    const [whole, fraction=''] = raw.split('.')
    const n = BigInt(whole + fraction.padEnd(12,'0'))
    if (!zero && !n) throw Error('Serve un valore positivo · ' + key)
    return n
  }
  const symbol = x.symbol?.trim().toUpperCase()
  const {account, quote, unit, mode} = x
  if (!symbol || !account || !quote || !/^[A-Z]{3}$/.test(account) || !/^[A-Z]{3}$/.test(quote))
    throw Error('Inserisci strumento e codici valuta a tre lettere maiuscole.')
  if (!unit || !['pip','tick','punto'].includes(unit) || (mode !== '%' && mode !== 'cash'))
    throw Error('Seleziona unità e modalità di rischio.')
  if (unit === 'pip' && (!/^[A-Z]{3}[/]?[A-Z]{3}$/.test(symbol) || !symbol.endsWith(quote) || symbol.startsWith(quote)))
    throw Error('Verifica coppia FX e valuta quotata.')
  const at = x.at
  if (!at || !/^\d{4}-\d\d-\d\dT\d\d:\d\dZ$/.test(at) ||
      !Number.isFinite(Date.parse(at)) || new Date(at).toISOString() !== at.slice(0,-1)+':00.000Z')
    throw Error('Indica data e ora UTC valide per dati e cambio.')
  const rate = account === quote ? scale : num('rate')
  const capital = num('capital') * (money / scale)
  const risk = num('risk')
  const budget = mode === '%' ? capital * risk / (100n * scale) : risk * (money / scale)
  if (budget > capital) throw Error('Rischio superiore al capitale.')
  const min = num('min'), step = num('step'), stop = num('stop')
  if (unit === 'tick' && (min % scale || step % scale || stop % scale))
    throw Error('Per i futures usa contratti e tick interi.')
  const perUnit = (unit === 'pip' ? num('contract') * num('pip') : num('value') * scale) * rate
  const costs = (num('spread',true) + num('slippage',true)) * perUnit + num('fees',true) * scale ** 3n
  const loss = stop * perUnit + costs
  let limit = budget / loss
  if (limit < min) throw Error('Il minimo supera il rischio disponibile, costi inclusi.')
  let margin = null
  let capped = false
  if (x.margin || x.available) {
    const available = num('available',true) * (money / scale)
    if (available > capital) throw Error('Margine libero superiore al capitale.')
    margin = num('margin') * scale ** 3n
    const cap = available / margin
    if (cap < min) throw Error('Margine insufficiente per il minimo.')
    if (cap < limit) {
      capped = (cap-min)/step < (limit-min)/step
      limit = cap
    }
  }
  const size = min + (limit-min)/step*step
  const exposure = x.notional ? num('notional') * size * scale ** 3n : null
  return {leverage:exposure ? format(exposure * scale / capital,scale) : null, symbol, unit, account, quote, at, rate:format(rate,scale),
    size:format(size,scale), perUnit:format(perUnit*scale*scale),
    positionValue:format(perUnit*size*scale), budget:format(budget),
    costs:format(costs*size), effective:format(loss*size), residual:format(budget-loss*size),
    margin:margin ? format(margin*size) : null, capped}
}
