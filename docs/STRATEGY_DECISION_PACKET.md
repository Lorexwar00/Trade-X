# Trade-X — pacchetto decisioni Strategy Lab

Aggiornato: 13 novembre 2026. **Decisioni D1–D6 e S1 ratificate dall’utente:** sono selezionate le raccomandazioni indicate in ciascuna sezione e le alternative non selezionate sono escluse dalla baseline V1; S1 fissa FIFO per il matching lotti nella simulazione. Rimangono da implementare formule complete, golden test e gate di correttezza/runner/dataset. Si applicano inoltre le ratifiche di prodotto in `DECISIONI_PRODOTTO_APERTE.md`: portafoglio multi-strumento, una modalità per run, P&L netto solo realizzato, drawdown mark-to-market core e drawdown realizzato secondario, KPI trade count/expectancy/profit factor, P&L iniziale azioni/crypto spot/FX e futures rinviati.

## Scopo e regola di governance

Questo pacchetto porta al responsabile solo le scelte che cambiano il comportamento finanziario del prodotto. Le proposte tecniche non diventano ratifiche per il solo fatto che siano codificate in una fixture. Fino all'approvazione, il motore resta disabilitato e le acceptance dipendenti sono candidate/gated. Ogni scelta approvata va versionata in `strategy_run_manifest` e verificata con fixture numerica.

Per rendere visibili gli effetti delle opzioni senza fissare una policy implicita, vedere gli scenari sintetici in `STRATEGY_DECISION_FIXTURES.md`. Le fixture sono illustrative, non ratificate e non eseguite; gli output diventano golden acceptance solo dopo decisione esplicita e review.

## D1 — Esposizione e leva

**Ratifica D1 originaria:** long/flat finanziato; deliverable FX spot con ledger multi-valuta senza prestiti o margine; ogni vendita spot è limitata al saldo disponibile. La decisione successiva G0-9, ratificata il 13 novembre 2026, supersede questa esclusione **solo** per i run Strategy Lab `rolling_spot_margin` e `fx_cfd`, che devono usare motori e ledger derivati separati. D1 originaria resta invariata per azioni/crypto spot, FX deliverable e conti reali. Vedi `STRATEGY_FX_MARGIN_CFD.md`.

Per FX, “long-only” non ha una semantica sufficiente: comprare una coppia scambia valuta quote con valuta base. Vanno scelti saldi multi-valuta e regola di vendita: (i) vietare ogni saldo negativo/prestito e vendere soltanto valuta già detenuta; (ii) consentire esposizione corta sintetica tramite prestito; oppure (iii) adottare margine/leva. La proposta più limitata è ledger multi-valuta senza prestiti o margine, con ogni vendita limitata al saldo disponibile e conversioni dichiarate; ciò restringe le strategie FX rappresentabili e non equivale alla normale capacità di shortare una coppia.

| Opzione | Comportamento | Vantaggio | Costo/limite |
|---|---|---|---|
| A. Solo long/flat, interamente finanziato | Target 0–100%, cassa mai negativa, nessun prestito/leva; vale anche per FX (buy/sell del base solo se finanziato secondo ledger definito). | Modello e rischio più semplici, coerente con una prima V1 senza margin engine. | Non rappresenta short azionario/crypto né molta operatività FX; la semantica FX va definita con precisione. |
| B. Long e short senza leva | Aggiunge short con disponibilità/borrow e obblighi di copertura espliciti; FX può vendere la valuta base. | Maggiore copertura di strategie discrete reali. | Short stock/crypto richiede borrow, funding, margin e richiami non coperti dai dati beta; il solo OHLCV non basta. |
| C. Leva e margine | Saldi, collateral, liquidazione, funding/borrow e rischio margin per strumento. | Più vicino a futures/CFD e a molte modalità FX. | Incompatibile con la baseline beta manuale e richiede un modello contrattuale/provider molto più ampio. |

La tabella registra l'alternativa storica D1. Con G0-9, C è ora ratificata **solo** come due modelli FX separati nello Strategy Lab (`rolling_spot_margin`, `fx_cfd`); non è un'autorizzazione generica a leva/margine su altri asset o sui conti reali. Vedi `STRATEGY_FX_MARGIN_CFD.md`.

**Stato aggiornato:** A è ratificata per azioni/crypto spot, deliverable FX e contabilità conto. Per Strategy Lab FX, G0-9 ratifica modelli separati rolling spot a margine e CFD. B/C restano fuori per le altre classi/prodotti finché non ratificati. I dettagli richiesti a G0-9 non sono impliciti nella vecchia scelta D1.

## G0-9 — FX rolling spot a margine e FX CFD (ratificato; baseline tecnica selezionata)

Il responsabile ha ratificato entrambi i modelli per Strategy Lab V1 in risposta alla scelta “Entrambi, separati”. La baseline `tx-fx-margin-v1` in `STRATEGY_FX_MARGIN_CFD.md` specifica semantiche, limiti, allocazione, collateral, funding, closeout, NBP, dati mancanti e aggregazione; non seleziona un broker o un contratto universale. Ogni binding richiede contract profile e valori user-declared completi, univoci, versionati e `user_declared_unverified`; i termini non rappresentabili bloccano il run. Le golden fixture sono specificate ma non ancora eseguite come codice. La simulazione non invia ordini, non chiude posizioni reali e non abilita il P&L margin/CFD del conto.

## G0-10 — Direzione e sizing FX margin/CFD

Ratificato il 13 novembre 2026: Strategy Lab permette target long e short per rolling spot FX a margine e FX CFD; la strategia specifica un target notional esplicito e firmato, mentre il motore calcola/verifica collateral e margine in base ai contract terms. Non è un sizing suggerito da Trade-X. La baseline tecnica successiva `tx-fx-margin-v1` ha chiuso currency/target, cap gross per binding/run obbligatori, budget sleeve/pool, no-fill o pro-rata secondo modalità, conversioni, collateral, precisione e insufficienza risorse. I valori concreti di cap, budget e termini sono inseriti dall'utente per il run e non hanno default; devono superare completeness, freshness, rights e fixture gate. Non abilita short o margine per altre classi o conti reali.

## D2 — Capitale condiviso fra strumenti

**Ratificato:** opzione A, sleeves isolate per le modalità 1–2 e pool comune per la modalità coordinata 3; capitale iniziale e valuta base espliciti, nessun deposito/prelievo esterno nel run.

| Opzione | Modalità 1–2 (regole isolate/distinte) | Modalità 3 (coordinata) | Conseguenza |
|---|---|---|---|
| A. Sleeve isolate + pool comune | Ogni strumento ha un capitale massimo fissato all'avvio; non prende capitale da altre sleeve. | Una cassa comune con target di peso della strategia coordinatrice. | Confronti più leggibili per le regole isolate, ma capitale inutilizzato non è trasferibile; modalità 3 è semanticamente diversa. |
| B. Pool comune per ogni modalità | Ogni run usa un portafoglio/cassa condivisa; nelle modalità 1–2 un allocator esterno alle regole assegna i fondi. | Pool comune. | Esperienza uniforme, ma introduce un allocator di prodotto non deciso e cambia l'esito delle regole indipendenti. |
| C. Budget indipendente per strumento in ogni modalità | Ogni strumento riceve un budget immutabile; anche la modalità coordinata non può riallocare capitale. | Nessuna cassa realmente coordinata. | Semplice, ma riduce la modalità coordinata a segnali su strumenti, non a gestione del portfolio. |

**Ratificato: A.** Importi non aggregabili senza conversione FX valida.

## D3 — Fee e riconciliazione P&L/equity/KPI ciclo

**Ratificato:** opzione B, con riga informativa non additiva per fee pagate su cicli ancora aperti.

| Opzione | P&L netto core / equity | Expectancy e profit factor | Conseguenza |
|---|---|---|---|
| A. Nessuna riga riepilogativa separata | Fee monetaria pagata riduce subito cassa, P&L netto realizzato ed equity/drawdown; variazione prezzo della posizione aperta resta non realizzata. | Ciclo escluso dai KPI per trade fino alla chiusura; le fee di entrata/uscita sono attribuite al ciclo chiuso. Nel frattempo la fee è visibile solo nel dettaglio della posizione. | Contabilità coerente con il costo sostenuto, ma il totale P&L run non si riconcilia subito con la somma dei soli cicli chiusi. |
| B. Due viste esplicite (raccomandata) | Stesso trattamento economico di A: fee pagata riduce subito cassa/P&L/equity. La scorecard aggiunge una riga informativa “fee pagate su cicli ancora aperti”; non la sottrae una seconda volta. | Ciclo escluso dai KPI per trade fino alla chiusura; alla chiusura riceve una sola volta tutte le fee del ciclo. | Più trasparente e riconciliabile, con una vista UI in più; rende visibile la differenza temporanea fra P&L run e aggregato dei cicli chiusi. |

**Ratificato: B.** Ogni fee riduce cassa/P&L/equity una sola volta al pagamento; i KPI di trade-cycle usano cicli chiusi; la riga delle fee aperte è informativa e non si somma ai KPI. Congelare fixture di riconciliazione.

## D4 — Next-open assente e copertura dati

**Ratificato:** opzione A, il segnale viene saltato definitivamente se manca il next-open atteso; le normali chiusure di calendario non sono gap di copertura.

| Opzione | Esito | Vantaggio | Costo/limite |
|---|---|---|---|
| A. Skip definitivo | Il target viene registrato senza fill; la strategia può produrre una nuova decisione su una barra successiva. | Nessun riempimento ritardato che cambi l'intenzione originaria. | Il trade non avviene per gap di copertura; va mostrato il motivo. |
| B. Pending al prossimo open valido | Il target resta pendente fino alla prima barra valida successiva. | Recupera più operazioni da dataset con buchi. | Il fill non corrisponde più al next-open e può essere economicamente fuorviante; richiede expiry/cancel/update del target. |
| C. Invalidare la finestra/run | Un next-open mancante in-session rende il run insufficiente; normale chiusura di calendario resta ammessa. | Non attribuisce risultati a dati incompleti. | Riduce la quantità di storico valutabile e può interrompere run su gap circoscritti. |

**Ratificato: A.** Non si inventano fill ritardati; il segnale riceve reason `expected_bar_missing`. Lo stato del run/KPI dipendenti riflette la copertura con reason visibile.

## D5 — Pool coordinato e fill asincroni

**Ratificato:** opzione C per richieste allo stesso timestamp e B per i fill a timestamp distinti, senza riserva anticipata.

| Opzione | Regola | Vantaggio | Costo/limite |
|---|---|---|---|
| A. Prenota al segnale | Al decision time, riserva capitale usando target e FX/mark allora disponibili; libera al fill, cancellazione o scadenza definita. | Evita che segnali simultanei spendano la stessa cassa. | Prenotazioni lunghe possono lasciare capitale inutilizzato; serve definire cosa accade se cambia il target o la stima FX. |
| B. Ricalcola al fill | Nessuna prenotazione; all'open usa cassa/equity correnti e ridimensiona o rifiuta. | Semplice ledger, capitale non bloccato. | Esito dipende dall'ordine degli open e può favorire serie con sessione anticipata; richiede ordine stabile e disclosure. |
| C. Batch per decision timestamp | Ogni batch atomica alloca capitale pro-rata tra richieste eseguibili in quel timestamp; richieste a timestamp successivi usano la cassa allora disponibile. | Limita arbitraggio per ID e mantiene semplicità sul simultaneo. | Non risolve richieste pendenti/cambi target prima del fill; le prenotazioni o gli esiti differiti vanno esplicitati. |

**Ratificato: C per batch simultanee e B per fill a timestamp distinti**, senza riserva anticipata. L'open più precoce usa la cassa corrente; gli ingressi successivi vengono ridimensionati/rifiutati e annotati. La policy e gli effetti di calendario/sessione sono mostrati nel manifest e non dipendono dall'ID/ordine dei simboli.

## D6 — Marks, frequenza, soglie e stati scorecard

**Ratificato:** mark a ogni close disponibile; niente interpolazione o carry oltre freshness; KPI multi-valuta `partial`/`n/a` senza FX fresco; KPI calcolabili con campioni piccoli visibili con `n` e badge “campione limitato”, senza giudizio automatico.

- **Frequenza mark:** mark a ogni chiusura barra disponibile. Non interpolare prezzi assenti. Registrare timeframe/griglia nel manifest.
- **FX:** conversione point-in-time entro freshness limit oppure nessun consolidato; niente carry-forward oltre soglia. Mostrare dettaglio per valuta e KPI portfolio `partial`/`n/a`; registrare freshness e distinguere mercato chiuso da dato atteso mancante.
- **Campione:** mostrare sempre n e periodo; KPI core calcolabili anche su pochi trade con badge “campione limitato”; nessun giudizio/soglia automatica; ratio con denominatore nullo `n/a`.
- **Stale/missing:** soglia per timeframe/sessione e stato calendario; raccomandazione non trasformare mai dato stale/missing in prezzo corrente e rendere `partial`/`n/a` i soli KPI dipendenti.

## Stato e impatto sui gate

Le raccomandazioni selezionate sono ratificate. Le decisioni fissano il comportamento di prodotto ma non attestano che il motore sia implementato o verificato. Il team deve aggiornare `STRATEGY_DSL.md`, `STRATEGY_EVALUATION.md`, `MANDATO_SVILUPPO.md` e `MATRICE_TRACCIABILITA.md`, congelare fixture golden con aritmetica attesa e svolgere review indipendente sullo SHA effettivo prima di consentire run. Nessuna decisione amplia il perimetro: niente execution o AI in V1; futures rinviati.
