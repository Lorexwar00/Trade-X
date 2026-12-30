# Laboratorio · Dati giornalieri

Il modulo `apps/web/public/lab/data.js` elabora testo CSV e genera serie sintetiche in memoria. Non apre file, non invia richieste e non conserva i dati tra sessioni. Prima di importare una serie reale, verificare i diritti d’uso e la convenzione di prezzo del file.

## Preparare la serie

Inserire una riga di intestazione e una riga per seduta in ordine crescente, con una sola serie per file. Le sei colonne possono cambiare ordine. Sono ammessi spazi esterni e righe vuote. Il limite è 2.097.152 byte UTF-8 e 10.000 barre.

```csv
Data;Apertura;Massimo;Minimo;Chiusura;Volume
2024-02-29;99,8;101;99;100,5;155000
2024-03-01;100,5;102;100;101;180000
2024-03-04;101;101,8;99,5;100;142000
```

Le intestazioni inglesi sono `date,open,high,low,close,volume`. Maiuscole e minuscole sono equivalenti. Si può usare anche `Volumi`. Con il separatore virgola, racchiudere i decimali italiani tra virgolette oppure usare il punto decimale. Omettere i separatori delle migliaia. Il lettore rifiuta formule, date con orario, campi mancanti e colonne extra. Un errore invalida il file intero e segnala la riga quando possibile.

I prezzi devono essere compresi tra 0,00000001 e un miliardo, con al massimo otto decimali significativi dopo la virgola. Minimo e massimo devono contenere apertura e chiusura. Il volume è obbligatorio e può essere frazionario o nullo, fino a 9.007.199.254.740.991 inclusi. Il laboratorio usa i numeri JavaScript in virgola mobile. Il lettore rifiuta i numeri che cambierebbero valore decimale nella conversione a numero e nel successivo ritorno a testo. Il lettore non rettifica prezzi, dividendi, volumi o valute.

## Calendario e buchi

- `weekdays` è il calendario predefinito. Ammette lunedì–venerdì. Il passaggio dal venerdì al lunedì è consecutivo. Le festività locali non sono modellate e possono produrre avvisi.
- `daily` attende una seduta ogni giorno. Nella serie di esempio, la barra del 4 marzo ha un buco prima di sé.

Le date sono interpretate come giorni civili UTC. Il flag booleano `gapBefore` è vero sulla prima barra disponibile dopo una o più sedute mancanti. La prima barra ha sempre il flag falso. Il lettore non riordina né interpola. Un movimento forte tra due sedute consecutive non è un buco di calendario.

## API locale e scenari

Il browser espone `globalThis.TXData`. Node può importare lo stesso modulo con `require`.

```js
const bars = TXData.demo('shock');
const text = TXData.csv(bars);
const restored = TXData.parse(text, 'weekdays');
```

Ogni barra contiene `date` in formato AAAA-MM-GG, i cinque numeri `open`, `high`, `low`, `close`, `volume` e il booleano `gapBefore`. L’esportazione scrive solo le sei colonne canoniche in inglese. Al rientro, selezionare lo stesso calendario per ricostruire gli stessi buchi.

I tre scenari hanno 500 sedute dal giorno 8 gennaio 2024 al 5 dicembre 2025, con apertura iniziale 100 e volumi arbitrari. Le date sono una griglia temporale fittizia. Tutti i prezzi e i volumi sono generati localmente con semi fissi.

| Identificatore | Comportamento |
|---|---|
| `trend` | Crescita con oscillazioni e fasi di correzione |
| `range` | Oscillazioni intorno a 100 con ritorno verso il centro |
| `shock` | Caduta alla 251ª seduta, volatilità elevata e recupero parziale |

Le serie servono a verificare il funzionamento del laboratorio. Non rappresentano titoli reali né previsioni. Per eseguire le prove dalla radice del progetto usare `node --test tests/data.test.cjs`.
