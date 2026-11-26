# Analisi dei materiali forniti dall’utente

Aggiornata: 13 novembre 2026. Scopo: individuare concetti utili alla progettazione Trade-X. Questi file sono esempi e fonti fornite dall’utente, non requisiti ratificati, dataset certificati o istruzioni operative. Gli originali restano nella cartella canonica OneDrive `PROGETTI/Trade-X/99_DA_CLASSIFICARE/`; nessun file è stato modificato e nessun record/valore individuale di trading è stato copiato qui. I sette originali sono stati letti in sola lettura tramite estrazione testuale SharePoint; per gli XLSX l'estrazione non conserva formule, nomi affidabili dei fogli, formattazione, logica delle celle o provenance. Non è stata eseguita ricalcolazione nativa né riconciliazione.

## Sintesi e stato decisionale

| Materiale | Contenuto osservato | Possibile contributo al design | Stato |
|---|---|---|---|
| `FORWARD EUR-USD 2025.xlsx` | Registro di operazioni con strumento, numero, equity, data/giorno, orari, direzione, trigger/target, esito TP/SL, R:R, importo/percentuale e alcuni riepiloghi. Il contenuto include EUR e XAU nonostante il titolo FX; molte righe sono incomplete o riportano valori ripetuti/default. | Casi di mappatura per Journal e Forward Test: identificazione della strategia/versione, periodo, strumento, decisione attesa, osservazione reale successiva e KPI separati. | Esempio esplorativo; import e risultati non validati. |
| `journal sistem trade.xlsx` | Registro direzionale con timestamp di apertura/chiusura, prezzi, lotto, pips e profitto; riepiloghi TP/SL per giorno della settimana e sessione. Include righe incomplete e aree di riepilogo nello stesso foglio dei record. | Conferma l’utilità di note/contesto e viste di segmentazione temporale facoltative. Mappatura CSV deve separare record, riepiloghi e celle vuote. | Esempio esplorativo; nessuna metrica o formula ratificata dal file. |
| `MOEY MANAGEMENT TOP.xlsx` | Registro mensile di coppie FX, direzione, lotto, obiettivo/stop in pips, R, stato e risultato; tabelle di pip-value/lotto e un elenco di cross, oro e petrolio. | Suggerisce i campi che un trader può voler annotare e la necessità di distinguere piano, fill, esito e parametro del contratto. | Esempio esplorativo; formule, currency e unità non certificate. |
| `money management.xlsx` | Tabelle di lotto, margine, prezzo, target/stop e pip value, con conto e rendimento riepilogati. | Evidenzia un caso di pianificazione del rischio/posizione che può essere rivalutato separatamente dal ledger e dalle metriche descrittive V1. | Non abilita sizing raccomandato o suggerimenti di quantità in V1. |
| `TRADING CENTER POINT.xlsx` | Workbook strutturato come quadro di budget per azioni, forex, indici, materie prime e crypto, con totali e ripartizioni su orizzonti lungo/medio/breve. | Fa emergere un possibile bisogno di pianificazione personale per classi di attività e orizzonte; se valutato, va separato da ledger, risk analytics e Strategy Lab, con valute, denominatori, input e assunzioni espliciti. | Idea esplorativa non ratificata; non definisce un portafoglio raccomandato né una funzione V1. Non abbiamo verificato formule o semantica dei valori. |
| `INDICI DI BIL.docx` | Spiega indici aziendali ROE, ROI, ROS, ROA, liquidità e solidità, più soglie interpretative generali e limiti. | Possibile base per un futuro modulo di ricerca fondamentale sulle azioni, distinto da performance del trader e rischio del conto. | Fuori dal perimetro V1 attuale; le soglie non sono validate né universali. |
| `influenza notizie.docx` | Raccoglie esempi macroeconomici e narrazioni di possibili canali per petrolio, aste, credito, consumi, vendite, commercio, mutui e valute. | È utile come inventario iniziale di categorie evento e canali da esaminare nel ciclo Contesto/GeoCase già progettato: fonte → classificazione → ipotesi → aspettativa congelata → outcome → review. | Ipotesi qualitative non verificate; non usare come regole direzionali o causalità predefinita. |

## Implicazioni per le funzioni già in scope

### Journal, conti e import

I fogli mostrano la differenza tra i dati originari e i riepiloghi/calcoli del foglio. In V1 il flusso di import deve quindi mantenere intatto il file sorgente nell’ambito della preview autorizzata, mostrare mapping esplicito per colonna, separare record e formule/riepiloghi, segnalare date, timezone, lato, quantità/unità, valuta, fee e strumento ambigui, e applicare deduplica con esito visibile. Un valore calcolato nel workbook resta `source_reported` o `user_entered` finché una regola Trade-X non sia definita e verificata.

La segmentazione per giorno/sessione può essere proposta come filtro descrittivo del Journal dopo che timestamp, timezone e session calendar sono noti. I riepiloghi incorporati nei file non diventano automaticamente KPI ufficiali, perché possono includere righe vuote, formule o convenzioni diverse.

### Strategy Lab e forward test

Gli esempi rafforzano il bisogno di separare backtest, forward test, operazioni effettive e appunti manuali. Per confronti riproducibili la run deve riferirsi a una versione immutabile della strategia, modalità di portfolio, dataset/diritti, strumenti, periodo, calendario/timezone e parametri; il forward test manuale su richiesta registra l’istante di avvio e gli eventi successivi senza riscrivere l’aspettativa iniziale. Le righe dei workbook non sono fixture golden: timestamp incompleti, identificazione strumento incoerente e formule non ispezionate ne impediscono l’uso come campione di performance.

I campi `target`, `stop`, `lotto` e `R` sono annotazioni/assunzioni, non ordini né valori validati. La V1 non deve trasformare le tabelle di sizing in una quantità suggerita o in una raccomandazione.

### Mercati, notizie e GeoCase

Il documento sulle notizie offre temi per un vocabolario manuale di eventi e canali (macro, energia/commodity, politica monetaria, domanda, commercio e geopolitica). La specifica GeoCase copre già fonti, claim, classificazione, ipotesi cross-market, aspettativa congelata, outcome e post-mortem. I materiali non giustificano mappe fisse “notizia X → compra/vendi asset Y”: ogni effetto resta ipotesi dipendente da contesto, orizzonte e osservazioni, con fonti e incertezza esplicite. Nessun feed automatico o analisi AI è introdotto in V1.

### Modulo azionario fondamentale, money management e ripartizione di budget

Indici di bilancio aziendale e metriche del conto del trader hanno unità, sorgenti e significati diversi. Un modulo di analisi fondamentale azionaria è una proposta da valutare dopo il pilot, con dati e diritti propri; non va confuso con ROE del portafoglio personale, rendimento, drawdown o risk management.

Le formule di dimensionamento posizione, margine e pip value dipendono da venue, contratto, valuta, leva e condizioni del conto. Una ripartizione budget tra asset class richiederebbe inoltre di chiarire se i pesi sono target, limiti o annotazioni, come si tratta la liquidità e se gli orizzonti si sovrappongono. Eventuali calcolatori richiedono decisione di prodotto e revisione legale distinta; per ora i controlli V1 restano descrittivi e impostati dall’utente, senza output di size o allocazione raccomandata.

## Limiti e prossime verifiche

- L’estrazione tabellare OneDrive ha restituito valori visualizzati, ma non le formule originali, i nomi affidabili dei fogli, la formattazione delle celle, l’autore o la provenienza. Non è stata eseguita ricalcolazione nativa né riconciliazione.
- Le due tabelle di money management non provano che lotto, pip value, margine, R o rendimento siano corretti per un conto/mercato reale.
- Le date e gli orari dei fogli necessitano di convenzione e timezone; il titolo di un workbook non garantisce il suo universo strumenti.
- La prosa macroeconomica è descrittiva e non verificata con osservazioni out-of-sample; non è un benchmark di accuratezza.
- Se i file saranno usati per prototipi o import test, creare copie minimizzate/sanificate e fixture sintetiche; non incorporare record personali nei test pubblici o nei log.

**Decisione:** nessuna modifica al perimetro V1 o alle decisioni ratificate. L’analisi fondamentale azionaria, il calcolatore di position sizing e la pianificazione di budget/allocazione restano idee non ratificate; l’uso dei file come fixture attende una mappatura e una validazione esplicite.
