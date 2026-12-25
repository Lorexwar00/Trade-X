# Trade-X — costruttore visuale strategie: checkpoint A+B (2026-12-25)

## Stato reale e primo delta

Riferimento API `2d78cf64fc5fffe7659577611a0402bd875a3427` e interfaccia runtime `7bc0f7f7876464c9bc8d8e68c4c58b00452a1f63`. Lo Strategy Lab oggi permette di selezionare una sola regola e compilare parametri JSON. Breakout delle chiusure, recupero SMA, RSI Wilder, ORB e Bull Flag hanno condizioni predefinite; il motore quantitativo L1 + residuo ha un proprio contratto e non è un costruttore generico. Il registro conserva versioni immutabili, una sola attiva per strategia. Il nuovo progetto non sostituisce queste famiglie.

Il checkpoint **A+B**, non registrato nel runtime, contiene esclusivamente `apps/api/app/strategy_lab/filter_pipeline.py` e `apps/api/tests/test_strategy_lab_filter_pipeline.py`. È una base pura, senza persistenza, provider, ordini o scheduler. I test usano candele sintetiche. Non è ancora una schermata utilizzabile né un backtest integrato; i dati disponibili non certificano la provenienza o la disponibilità osservata.

Contratto `filter-pipeline-v1`:

- Un simbolo e un intervallo fisso (60, 300, 900 o 3600 secondi). Un solo istante decisionale; candele chiuse e disponibili entro il cutoff.
- Da 1 a 6 stadi, ciascuno con 1–4 condizioni attive. I controlli disabilitati restano nella bozza UI, non nel contratto salvato. Posizione grafica, colori e ID di nodi sono presentazione, non semantica.
- Metriche: distanza percentuale chiusura/SMA(N), distanza percentuale chiusura/massimo chiusure N precedenti, RSI Wilder(N), volume relativo alla media N precedenti. Periodo 2–200, unità e soglie validate dal catalogo. Non include EMA/ATR/MACD, ordini, filtri news o componenti predefiniti non ancora adattati.
- Operatori `>`, `>=`, `<`, `<=`, fra due estremi inclusi, attraversamento sopra/sotto. Confronti incrociati verificano il valore precedente rispetto al suo cutoff, non ricostruito con dati arrivati dopo.
- Ogni filtro/stadio espone PASS/FAIL/UNKNOWN/SKIPPED e motivo. AND: un falso noto esclude; OR: un vero noto basta; altrimenti unknown impedisce di concludere. Un altro stadio è raggiunto solo su PASS. Non si trasformano dati mancanti in zeri o falsi.
- Il parser accetta solo chiavi e operatori previsti, senza espressioni eseguibili. Contratto canonico e immutabile, soglie decimali, limiti su dimensione e lavoro, nessun accesso esterno. Il calendario è un input autorevole da validare fuori dal modulo puro.

### Esempio d'uso visivo (da implementare)

Strumento TEST (sintetico), timeframe 5 min. Stadio 1 «Trend»: distanza dalla SMA 50 > 0%. Se passa, stadio 2 «Momentum»: RSI 14 tra 45 e 60. Se passa, stadio 3 «Conferma», Tutte: chiusura sopra massimo delle 20 chiusure precedenti e volume relativo 20 >= 1,5. Solo se tutti gli stadi passano si genera un candidato; nessun ordine.

Separare **filtro** (requisito di eleggibilità) da **ranking** (comparazione tra i candidati che hanno superato i limiti). Un segnale non è una previsione, né una scelta di strategia valida in ogni periodo.

## Passaggi successivi e confini

### B → C: integrazione autorevole, senza cambiare i record già salvati

1. Revisione indipendente del contratto e dei test. Poi nuova famiglia `filter_pipeline_v1`, separata da `quant_l1_residual_v1`. Conservare il documento canonico internamente in parametri testuali del registro, senza esporre JSON come interfaccia. SQL `0002_strategy_lab.sql` già ammette spec JSONB + hash e versioni append-only; non è proposta una migrazione di fondazione.
2. Controllare compatibilità di `core.py` (validazione di versione) e `evaluation.py` (manifest/parametri e simulatore), `persistence.py` (costruzione e rilettura della versione), nessun comportamento nuovo nascosto nel vecchio rule. Origine dati, strumento, timeframe e politica di esecuzione devono corrispondere alla versione immutabile. Finché non supportati, scanner/forward rifiutano esplicitamente la nuova famiglia. La versione successiva ha hash distinto e non viene attivata automaticamente.
3. Selezione strumenti per account proprietario; percorso di prova con fixture sintetiche esplicite; prova su dati autorizzati separata. Auth/CSRF, revisione concorrente, limiti e provenienza invariati. Niente trasmissione di ordini. Non dichiarare attiva l'integrazione prima di collaudo.

### D: configuratore visivo

- Campi accessibili e tastiera/mobile: Aggiungi stadio, modalita Tutte/Almeno una, Aggiungi filtro, metrica, periodo, comparatore, soglia/unità; spiegazioni, requisiti dati, riordino e disabilitazione in bozza. Aggiungere una scheda ingresso/uscita/rischio solo per assunzioni realmente implementate.
- Piegare il canvas a un AST tipizzato del server, non il motore ai nodi grafici. Facoltativa vista desktop [React Flow / xyflow](https://github.com/xyflow/xyflow), solo se licenza, compatibilità, lockfile e costi confermati; non necessaria al primo rilascio. Niente copia integrale di framework, installazioni globali o nuovi servizi.
- Anteprima di percorso e storico tracciabile: per finestra, mercato e regime distinguere opportunità eleggibili, PASS/FAIL/UNKNOWN/SKIPPED di ogni stadio e tasso incrementale di selezione. Denominatori espliciti, ordine dei filtri rilevante; confronti out-of-sample/ablation da versioni congelate, non una garanzia né attribuzione causale del rendimento.

### E: estensioni, non abilitate da A+B

- **Multi-timeframe e strumenti informativi**: fonte/simbolo/mercato/timeframe dichiarati per ogni metrica, candele complete del timeframe superiore note prima della decisione, calendario e disponibilità espliciti, warm-up per strumento, nessun merge con dati futuri o sostituzione di gap con valori inventati. Riutilizzare aggregazioni solo se chiusure e diritti verificati. Dati IEX, crypto, MT5 non sono equivalenti né copertura globale.
- **Sequenza nel tempo, distinto da AND tra filtri**: evento A oggi e B entro N candele chiuse, contiguità stretta o rilassata, ripetizioni definite, scadenza, reset/invalidation e regola di sovrapposizione (una sola istanza o più match autorizzati). Stato versionato e cronologia effettiva non ricostruita a posteriori. Nessun ciclo arbitrario. Non accettare `THEN` all'interno di `filter-pipeline-v1`.
- **Ingresso/uscita/rischio**: se integra il simulatore candle esistente, ingresso ipotetico a prossima apertura, stop/target in unità di prezzo, quantità, costi e assunzioni esplicite. Strato separato per future dimensioni % capitale, stop dinamico, massimo drawdown/serie perdite/cooldown (necessitano stato contabile). L'ordine intra-barra OHLC è ambiguo, non inventarlo nei casi stop+target nella stessa candela. Microstruttura richiede BBO/size/trade e dati più granulari, non candele imitando tick.
- **Catalogo avanzato**: valutare EMA, MACD, ATR, indicatori volatilità, sessioni/pattern, quote e metriche quantitative, gestione di benchmark, news/macro. Ogni nuova primitiva definisce versione, formula, unità, input, finestra, causalità, casi limite e test indipendenti. Nessuna libreria installata per il suo solo catalogo.

## Fonti di progettazione (non integrate nel codice)

- [Freqtrade, strategy customization](https://www.freqtrade.io/en/stable/strategy-customization/) e [lookahead analysis](https://www.freqtrade.io/en/latest/lookahead-analysis/): distinguere coppie informative/timeframe e warm-up; testare invarianti su storia troncata. Non importare il bot, né chiamare ordini. Valutare protezioni/recursive analysis nel futuro strato di rischio.
- [QuantConnect LEAN, Algorithm Framework](https://www.quantconnect.com/docs/v2/writing-algorithms/algorithm-framework/overview): separare universo/candidati, signal, sizing/risk e simulazione esecutiva. Trade-X mantiene struttura propria, non aggiunge un nuovo execution engine.
- [Apache Flink CEP](https://nightlies.apache.org/flink/flink-docs-stable/docs/libs/cep/): riferimento semantico per sequenze temporali con ripetizioni, contiguità e finestre; nessun runtime Flink.
- [NautilusTrader, data and venues](https://nautilustrader.io/docs/latest/concepts/backtesting/data-and-venues/) e [execution flow](https://nautilustrader.io/docs/latest/concepts/backtesting/execution-flow/): limiti delle candele per esecuzioni granulari, ordine temporale e latenza; non importare la simulazione completa.
- [algo-visualizer](https://github.com/astoreyai/algo-visualizer), [axiom](https://github.com/mateoullaa/axiom), [llamatrade](https://github.com/nbaghiro/llamatrade), [ta](https://github.com/bukosabino/ta): spunti da valutare singolarmente con revisione licenza e test; nessuna dipendenza o copia inclusa. L'editor è separato dal contratto di Trade-X, il catalogo resta chiuso.

Restano invariati tutti i gate di diritti, conservazione, acquisizione osservata e privacy. Il progetto non è un sistema di ordini, non produce raccomandazioni o dimostrazioni di redditività.
