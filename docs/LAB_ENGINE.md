# Laboratorio locale · motore spot

`tx-lab-spot-1.0.0` è il motore dell’anteprima nel browser. Esegue quattro regole prefissate su un unico strumento spot, in una valuta che coincide con quella del capitale. Ogni prova parte senza posizione. Il motore non legge conti, non usa servizi esterni e non invia ordini. I dati rimangono in memoria per tutta la durata del calcolo.

Il perimetro è più ristretto di quello descritto in [Strategy DSL](STRATEGY_DSL.md) e [Strategy Evaluation](STRATEGY_EVALUATION.md). In particolare, il laboratorio non implementa l’interprete generale della DSL, il portafoglio multistrumento, vendite allo scoperto, leva, contratti a margine, cambi, calendari ufficiali delle borse o esecuzione intragiornaliera. La prova su una coda storica è una verifica cronologica ripetibile, senza garanzia di indipendenza statistica o di novità del campione.

## Interfaccia

Il file `apps/web/public/lab/engine.js` espone `TXEngine.run` e `TXEngine.version` nel browser e in CommonJS. Questo esempio funziona dalla radice del progetto con Node.js.

```js
const { run } = require('./apps/web/public/lab/engine.js');
const { demo } = require('./apps/web/public/lab/data.js');
const bars = demo('trend');
const result = run(bars, {
  kind: 'ema', fast: 10, slow: 30,
  capital: 10000, allocation: 100, feeBps: 5, slipBps: 3,
  calendar: 'weekdays', start: 0, end: 350
});
console.log(result.metrics, result.skipped);
```

- Da 1 a 10.000 barre giornaliere ordinate, con data UTC `YYYY-MM-DD` univoca. Le colonne `open`, `high`, `low`, `close` sono numeri positivi fino a 1 miliardo con al massimo otto decimali. Il volume, se presente, deve essere finito e non negativo. I quattro modelli leggono solo i prezzi.
- Il calendario `daily` prevede una barra ogni giorno. In `weekdays` il lunedì segue il venerdì. Nessun altro giorno festivo è riconosciuto automaticamente. Un intervallo mancante, oppure `gapBefore: true`, interrompe le serie e riavvia l’inizializzazione degli indicatori.
- La finestra contiene le barre con indice da `start` incluso a `end` escluso. Omessi gli indici, si usa tutta la serie. Le barre precedenti inizializzano gli indicatori, senza produrre decisioni o movimenti. Il motore ignora quelle successive. Dichiarare sempre il calendario e tutti i parametri economici.
- Capitale da 100 a 10.000.000 con due decimali al massimo. Allocazione dall’1 al 100% della cassa al momento dell’ingresso. Commissioni e slippage da 0 a 200 punti base ciascuno, espliciti anche se nulli. Allocazione e costi ammettono quattro decimali. Un punto base vale lo 0,01%.
- Un errore di configurazione, una barra incoerente o l’assenza di una sola decisione valutabile producono `RangeError`. Una regola pronta che non trova incroci produce invece una curva piatta e zero cicli.

## Regole alla chiusura

I periodi sono interi tra 2 e 250. Per le regole con due finestre serve `fast < slow`.

| Regola | Apertura simulata | Chiusura simulata |
| --- | --- | --- |
| `sma` | La media semplice breve supera la lunga dopo essere stata inferiore o uguale | La breve scende sotto la lunga dopo essere stata superiore o uguale |
| `ema` | Stesso incrocio verso l’alto sulle medie esponenziali | Incrocio opposto |
| `rsi` | L’RSI passa da un valore minore o uguale a `lower` a un valore maggiore | L’RSI raggiunge o supera `upper` |
| `breakout` | La chiusura supera il massimo delle `slow` barre precedenti | La chiusura scende sotto il minimo delle `fast` barre precedenti |

La SMA usa le ultime n chiusure, inclusa quella corrente. L’EMA parte dalla SMA e aggiorna con peso 2/(n+1). L’RSI usa la media dei primi `period` guadagni e perdite tra chiusure successive, poi la media di Wilder. Senza guadagni né perdite vale 50. Le soglie rispettano 0 ≤ `lower` < `upper` ≤ 100. Se in una sola barra l’RSI attraversa entrambe le soglie, prevale la prima condizione, coerentemente con l’ordine dei rami mostrato nell’editor.

Per l’incrocio occorrono due valori validi consecutivi. I canali usano invece `high` e `low` fino alla barra precedente, escludendo quella corrente. Le barre che non hanno ancora storia sufficiente producono `decision: null`. Ogni altra barra produce `buy`, `sell` o `hold`. Solo una variazione della posizione può creare un movimento.

## Tempi, costi e saldi

La data identifica la seduta. Si assume che i dati della barra siano disponibili alla chiusura. Un cambio di posizione deciso alla chiusura di oggi si applica al prezzo di apertura della prossima seduta attesa, rettificato per lo slippage avverso. Mancando quella seduta, il cambio è scartato definitivamente. Le causali di `skipped` sono `expected_bar_missing` per una lacuna, `end_of_window` per l’ultima decisione senza seduta successiva nella finestra e `rejected_cash_constraint` per una quantità sotto il lotto minimo.

Il calcolo usa interi BigInt a scala fissa. Prezzi di esecuzione e quantità hanno otto cifre decimali. Importi, indicatori e rapporti ne hanno sedici. L’arrotondamento è al più vicino con parità al pari, tranne budget e quantità che sono troncati per difetto. L’importo massimo simulato è 10¹⁵ unità. La conversione finale in Number serve solo alla visualizzazione e all’esportazione. Questa convenzione locale non riproduce il contesto Decimal128 del progetto generale.

Per entrare, la quantità è il massimo multiplo di 0,00000001 che rientra nel budget al prezzo rettificato, comprensivo della commissione proporzionale. In uscita viene liquidata l’intera posizione. Ogni commissione è addebitata una sola volta. Il motore non stima imposte, dividendi, spread aggiuntivo, liquidità, impatto sul mercato o rettifiche societarie. Il confronto passivo investe al primo open della finestra con la stessa percentuale e gli stessi costi. Entrambe le curve valorizzano eventuali posizioni ancora aperte all’ultimo close, senza vendita artificiale.

- `curve` contiene una riga per barra osservata della finestra. `equity` è la cassa più la quantità per il close. `realized` è il capitale iniziale più gli utili e le perdite di prezzo già realizzati meno tutte le commissioni pagate. `benchmark` è il valore del confronto passivo. Il segno di `drawdown` è negativo o nullo per il grafico.
- `fills` conserva separatamente data della decisione e dell’esecuzione, direzione, prezzo di riferimento, prezzo rettificato, commissione, quantità e saldo di cassa. `pnl` è nullo in apertura. In uscita riporta il risultato netto dell’intero ciclo, comprese entrambe le commissioni.
- La perdita dal massimo si misura separatamente sul valore di mercato e sull’equity realizzata, a partire dal capitale iniziale e includendo anche il campione a ogni esecuzione. Le percentuali sono firmate verso il basso, gli importi sono magnitudini positive. Una lacuna con posizione aperta rende `maxDrawdownPct` e `maxDrawdownAmount` nulli e lo stato `partial`. Alla ripresa, il grafico misura la perdita dal massimo del nuovo segmento. Una lacuna a posizione nulla non invalida la misura.
- `metrics.cycles`, `wins`, `expectancy` e `profitFactor` riguardano solo cicli conclusi. L’aspettativa è il risultato netto medio per ciclo. Il profit factor divide il totale dei guadagni per il valore assoluto delle perdite. Con sole vincite il rapporto è nullo nel JSON e lo stato è `unbounded`. Senza cicli o con soli pareggi lo stato è `not_applicable`. `openFees` è già compreso in `fees` e nel risultato realizzato.
- `exposurePct` è la quota delle barre osservate della finestra con posizione aperta dopo l’eventuale movimento. `window` riporta prima e ultima decisione valutabile e barre non inizializzate. `gaps` contiene le prime date osservate dopo ogni interruzione interna. `limitedSample` resta vero perché questi risultati descrivono soltanto il campione selezionato.

## Verifica

Eseguire `node --test tests/engine.test.cjs`. Le fixture sintetiche coprono le quattro regole, la separazione fra inizializzazione e valutazione, il divieto di usare dati futuri, i costi sulle posizioni aperte e chiuse, l’assenza di indebitamento, i buchi di calendario e la ripetibilità. I test usano commissioni proporzionali esplicite. Un esempio con commissione fissa contenuto nelle specifiche generali non coincide con questa convenzione.
