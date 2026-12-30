# Dimensionamento simulato per Strategy Lab

Riferimento F0/F1 Essenziale, base dichiarata a8eba217de03e0bbf17d4625d8fdef737b0d3628.
Incluso nella patch F2. Posizione nella pagina Strategy Lab sotto sessione visibile, in Dati, Backtest e vista completa. Funziona anche senza strategia selezionata. Non applicare di nuovo la patch separata Pip. Nessuna API, persistenza o esecuzione. I campi restano montati durante la navigazione fra pannelli fino allo smontaggio.

## Verifica

Da apps/web con Node 24 eseguire node --test app/strategy-lab/position-sizing/sizing.test.mjs.
In /strategy-lab con sessione autorizzata aprire Backtest e il riquadro di dimensionamento. Usare il caso sintetico EUR/USD del test. Attesi 0,5 lotti e 100 USD. Modificare stop a zero e verificare la scomparsa della stima e l'errore al nuovo invio.

## Convenzioni e limiti

Per FX lineare il valore pip in quotata è unità base per lotto × ampiezza pip. Per tick futures o punti fornire il valore monetario per contratto nella valuta quotata. Convertire moltiplicando per valuta conto per una quotata, con identità solo a valute uguali. Tutti i dati sono manuali allo stesso istante UTC. Non si verifica attendibilità, freschezza, codice ISO effettivo o corrispondenza al broker. Decimali semplici con punto o virgola, massimo 12 cifre frazionarie.

La perdita per lotto o contratto è (stop + spread extra + slippage totale) × valore unitario convertito + commissioni lineari di andata e ritorno. Escludere costi già nello stop. Si prende la massima quantità minimo + n × incremento entro budget e, se fornito, margine libero / margine unitario. Residuo = budget meno perdita simulata. Leva effettiva = nozionale totale / capitale. Il margine libero è assunto entro il capitale. Nessuna modellazione di gap, tariffe fisse, margini a scaglioni, contratti inversi o limiti massimi broker.

Riferimenti primari per le convenzioni di calcolo
- [OANDA, pip e quotazioni JPY](https://fxtrade.oanda.com/shared/documents/third_party/FXTrade_User_Manual.pdf#page=63)
- [IG, valore pip e cambio](https://www.ig.com/en/glossary-trading-terms/pip-value-definition)
- [CME Group, tick e contratti](https://www.cmegroup.com/education/courses/introduction-to-futures/calculating-futures-contract-profit-or-loss)
