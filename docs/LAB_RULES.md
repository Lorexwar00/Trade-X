# Laboratorio · Modificare le regole in formato testuale

L’editor espone quattro modelli su una serie per volta. Per cambiare la durata di una media, modificare il numero intero dopo il segno `=` nella rispettiva riga `param`. La sezione `on_bar` mostra la regola valutata alla chiusura della barra. I segnali descrivono una posizione simulata e non sono inviati a intermediari.

## Esempio

```text
strategy "SMA" {
  param fast: int = 12 range 2..250
  param slow: int = 26 range 2..250
  series quick: series<decimal> = SMA(close, fast)
  series baseline: series<decimal> = SMA(close, slow)

  on_bar {
    if crosses_above(quick, baseline) { target long }
    else if crosses_below(quick, baseline) { target flat }
    else { hold }
  }
}
```

Sostituendo `12` con `7` nella seconda riga si ottiene una media breve su sette chiusure. Cambiare il valore di `slow` nella terza riga per modificare l’altra finestra. Per provare un altro indicatore occorre caricare il modello corrispondente. Cambiare solo il titolo lascia un corpo incompatibile e produce un errore.

## Modelli

| Regola | Parametri interi | Ingresso simulato | Uscita simulata |
|---|---|---|---|
| SMA | 2 ≤ fast < slow ≤ 250 | La media semplice breve passa da sotto o alla pari a sopra la lunga | Da sopra o alla pari a sotto la lunga |
| EMA | 2 ≤ fast < slow ≤ 250 | Stesso incrocio in salita sulle medie esponenziali | Incrocio in discesa sulle medie esponenziali |
| RSI | 2 ≤ period ≤ 250 e 0 ≤ lower < upper ≤ 100 | L’indice passa da un valore ≤ lower a un valore > lower | Indice ≥ upper quando manca la condizione d’ingresso |
| BREAKOUT | 2 ≤ fast < slow ≤ 250 | Chiusura oltre il massimo dei massimi delle precedenti slow barre | Chiusura sotto il minimo dei minimi delle precedenti fast barre |

Nel breakout, `previous(peak)` e `previous(floor)` indicano le finestre che terminano alla barra precedente. Questa notazione locale evita di includere la barra in esame. Le condizioni vengono valutate solo dopo l’inizializzazione degli indicatori. In assenza di un segnale si mantiene la posizione. Il motore gestisce esecuzione simulata, sedute mancanti e costi.

## Contratto

Il modulo `apps/web/public/lab/rules.js` espone `globalThis.TXRules` nel browser e la stessa API tramite CommonJS. `format(config)` genera il modello dai valori numerici. `parse(text)` restituisce esclusivamente `kind, fast, slow` oppure `kind, period, lower, upper`. Capitale, calendario, costi e altri parametri della simulazione restano esterni. `kind` è uno di `sma`, `ema`, `rsi`, `breakout`.

```js
const script = TXRules.format({kind:'rsi', period:14, lower:30, upper:70});
const params = TXRules.parse(script);
```

La sintassi segue lo stile di [Strategy Lab V1](STRATEGY_DSL.md) con un perimetro ristretto ai modelli elencati. Il lettore riconosce sequenze fisse di simboli e accetta spazi e a capo. L’ordine delle dichiarazioni, i nomi, la distinzione maiuscole/minuscole, gli intervalli e le condizioni sono vincolanti. Il limite è 4.096 caratteri. Errori di sintassi o parametri fuori intervallo sollevano un errore in italiano con la proprietà `line` quando la riga è identificabile. Il testo non viene eseguito.

Per verificare le conversioni e le decisioni sulle serie sintetiche usare `node --test tests/rules.test.cjs` dalla radice.
