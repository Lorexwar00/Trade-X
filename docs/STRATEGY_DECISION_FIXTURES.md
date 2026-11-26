# Trade-X — fixture per decidere le semantiche dello Strategy Lab

Stato: policy D1–D6 ratificate; le baseline tecniche `tx-evaluation-v1` e `tx-fx-margin-v1` sono selezionate per il design. Scenari sintetici derivano output attesi, ma non sono ancora congelati come golden né eseguiti in un motore. Importi in USD solo per leggibilità. Nessun costo, arrotondamento, leva, FX settlement o calendario ulteriore è implicito oltre quanto dichiarato nel singolo scenario.

## D1 — Posizione FX finanziata o esposizione corta

**Input sintetico:** saldo iniziale `USD 1,000`, `EUR 0`; nessun prestito, commissione o spread nel fixture. Quotazione `EUR/USD = 1.10 USD per EUR`.

| Policy candidata | Azione | Esito atteso |
|---|---|---|
| A. Long/flat finanziato | Compra `EUR 500` pagando `USD 550`, poi vende `EUR 500` a `1.20` | Ammesso; saldi dopo acquisto `EUR 500, USD 450`; dopo vendita `EUR 0, USD 1,050`; risultato lordo `USD +50`. Una vendita iniziale di EUR senza saldo è rifiutata. |
| B. Short senza leva | Vende `EUR 500` quando il saldo EUR è zero | Richiede prestito/borrow e costi/obblighi di copertura definiti; con i soli input sopra il run deve rifiutare l'azione o il dataset come non supportato, non inventare il borrow. |
| C. FX a margine/CFD | Run `rolling_spot_margin` e `fx_cfd` distinti, con collateral e contratti separati | I due model type sono ratificati da G0-9; G0-10 ratifica long/short e sizing con target notional firmato, collateral calcolato separatamente. Non sono definiti profilo provider, unità/valuta notional, exposure caps, funding, margin closeout, NBP e precisione FX. Il run è bloccato come contract profile incompleto. Vedi fixtures FX dedicate in `STRATEGY_FX_MARGIN_CFD.md`. |

La policy D1 ratificata consente esposizione alla valuta posseduta e conversioni finanziate; non equivale a shortare liberamente una coppia FX. Il supporto va dichiarato con questi limiti.

## D2 — Budget per strumenti e pool coordinato (policy ratificata)

**Input sintetico:** capitale `USD 1,000`, due strumenti A/B; modalità 1 con la stessa regola isolata per strumento (o modalità 2 con due regole distinte); in modalità 1–2 ciascun target `80%` si applica alla propria sleeve `USD 500`, non al portafoglio totale. In modalità 3 i target `80%`/`20%` si applicano al pool totale. Nessun costo o variazione prezzo.

| Modalità | Allocazione prevista |
|---|---|
| 1–2: sleeve isolate da `USD 500` ciascuna | Due target `80%` usano `USD 400` per A e `USD 400` per B; USD 200 restano nelle sleeve e non possono essere trasferiti. La modalità 1 applica la medesima regola in ciascuna sleeve; la modalità 2 usa le regole assegnate. |
| 3: pool comune coordinato `USD 1,000` | Target A `80%`, B `20%`: importi target USD 800 e USD 200; totale 100% del pool prima dei prezzi/costi di fill. Se i target superano il pool, il batch simultaneo segue D5; non si crea saldo negativo. |

**D2 è ratificata:** sleeves isolate nei modi 1–2 e pool comune nella modalità 3. Le alternative storiche non sono opzioni aperte. Il setup deve rendere espliciti capitale, sleeve per modo 1–2 e target/pool per modo 3 prima di accodare il run.

## D3 — Fee di ingresso, P&L realizzato e statistiche per ciclo

**Input sintetico:** `C0=USD 1,000`; acquisto di 1 unità a `USD 100` con fee `USD 2`; mark successivo `USD 110`; chiusura a `USD 110` con fee `USD 2`. Nessun altro costo.

| Policy candidata | Prima della chiusura | Dopo la chiusura |
|---|---|---|
| A. Nessuna riga riepilogativa separata | P&L netto realizzato `-2`; ciclo aperto escluso dai KPI per ciclo. Curva MTM `USD 1,008` (`1,000 - 2 + 10`): fee pagata ed utile prezzo non realizzato. | P&L netto run e P&L ciclo `+6`; trade count `1`; ogni fee sottratta una volta. |
| B. Fee di cicli aperti visibile separatamente (raccomandata) | Stesso P&L/equity di A; riga informativa “fee pagate su cicli ancora aperti” `USD 2`, **già inclusa nel P&L/equity e non da sottrarre di nuovo**. Ciclo aperto escluso dai KPI per trade. | P&L run e ciclo `+6`; trade count `1`; riga informativa fee aperte torna a zero. |

L'invariante contabile D3 ratificato è `gross price P&L (+10) − entry fee (2) − exit fee (2) = net +6` al termine. Le viste A/B differiscono solo nella visibilità riepilogativa della fee non ancora attribuita al ciclo chiuso; il trattamento economico al pagamento è comune. La fixture deriva dalla policy ma resta da congelare come golden e da eseguire nel motore.

## D4 — Segnale senza barra next-open (policy ratificata)

**Input sintetico:** un segnale al close della barra `t0` richiede fill al successivo open atteso `t1`. `t1` è una barra di sessione attesa ma assente; il primo open successivo presente è `t2=105`. Nessun mercato chiuso/festività dichiarata.

| Evento | Output atteso |
|---|---|
| Segnale close `t0`; open `t1` atteso e mancante; open `t2=105` successivo | Nessun fill a `t1` o `t2`; il segnale è saltato definitivamente con reason `expected_bar_missing`. Non si crea un pending signal. |
| Una successiva decisione strategica valida genera un nuovo target | Può pianificare un nuovo fill al proprio next-open valido; non riattiva il segnale precedente. |
| `t1` è assente perché il calendario marca la sessione chiusa | Non è un missing-open: il successivo open calendarizzato è il next-open atteso e può ricevere il fill. |

**D4 è ratificata:** il missing next-open atteso salta il segnale. La perdita di una singola opportunità non rende di per sé tutto il run `insufficient_data`; il run/window registra il gap e applica gli stati di copertura/KPI definiti dalla policy qualità, senza occultarlo. La tabella sostituisce le alternative storiche A–C.

## D5 — Richieste d'ingresso con open asincroni (policy ratificata)

**Input sintetico per il resource allocator della modalità 3:** pool `USD 1,000`; due target concorrenti allo stesso timestamp, A e B, ciascuno richiede risorse/notional fully-funded USD 700 (equivalenti a requested weight 0,70 su C0=USD1.000). I singoli pesi sono validi; la somma delle richieste eccede il pool e passa al resource allocator D5. L'open di A è `t1`; l'open di B è `t2>t1`. Nessuna uscita, variazione prezzo o costo fra gli eventi.

| Evento | Output atteso |
|---|---|
| A e B hanno fill allo stesso timestamp e chiedono ciascuno USD 700 su pool USD 1.000 | Batch atomica; allocazione pro-rata USD 500 a ciascuno, prima delle regole di lot/rounding. Ogni residuo non allocato resta cassa. |
| I fill sono distinti: A apre a `t1` e B a `t2>t1`; ciascuno richiede USD 700 | Nessuna prenotazione al segnale. A usa fino a USD 700 disponibili a `t1`; a `t2`, B usa solo la cassa allora disponibile, fino a USD 300 prima di lot/costi. Se la quantità risultante è sotto il minimo, applicare il rifiuto `rejected_cash_constraint`; non creare saldo negativo o leva. |

**D5 è ratificata:** solo richieste simultanee allo stesso timestamp condividono un batch pro-rata; timestamp distinti ricalcolano sulla cassa corrente senza riserva. L'ordine degli eventi distinti dipende dai timestamp di mercato, non dall'ID simbolo. La tabella sostituisce le alternative storiche A–C.

## D6 — Mark, freshness e campione limitato (policy ratificata)

**Input sintetico:** `C0=USD 1,000`; posizione aperta di 5 unità quotate in EUR, prezzo di acquisto `EUR 100`, mark successivo `EUR 90`; ultimo FX `EUR/USD=1.10` disponibile alle 09:00. Valutazione alle 11:00; freshness limit ipotetico 30 minuti. Due cicli chiusi in valuta base hanno net P&L `+10` e `-5`.

- Se il tasso FX delle 09:00 è oltre freshness limit e non c'è una conversione valida disponibile alle 11:00, non produrre un MTM portfolio in USD con quel tasso. Mostrare esposizione/P&L locale dove calcolabile e portfolio MTM `partial` o `n/a`, a seconda di quanto è definito; indicare FX mancante/stale e timestamp. La soglia di 30 minuti è solo un parametro illustrativo, non un default Trade-X.
- Per i due cicli chiusi, i valori aritmetici candidati sono expectancy `(+10−5)/2 = USD 2.50` e profit factor `10/5 = 2`. **D6 ratifica la visualizzazione dei KPI calcolabili anche con campione limitato**, con `n=2` e badge di campione limitato; non applicare una soglia minima universale e non inferire un giudizio “buona strategia”. Un denominatore nullo o una base di calcolo non valida produce `n/a`/stato esplicito, non un numero inventato.
- La baseline `tx-evaluation-v1` usa la griglia UTC ordinata risultante dall'unione dei `bar_end` disponibili e degli eventi rilevanti (fill, fee/costi, funding, settlement e conversioni). Ogni mark riusa solo un close già disponibile e se il suo `max_age` esplicito è valido; sessione chiusa e barra attesa mancante restano stati diversi. Non interpolare prezzi/FX assenti; ogni KPI dipendente dalla copertura incompleta riceve stato e motivazione. Il valore numerico di `max_age` è per dataset/timeframe e resta da calibrare, mai default universale.

## Baseline tecnica selezionata per le fixture (non ancora golden runtime)

Queste definizioni rendono ripetibili i casi derivati dalle decisioni già ratificate; sono convenzioni tecniche selezionate, da verificare con calcolo indipendente e da implementare come golden runtime. Non cambiano le decisioni di prodotto.

1. Un `closed_cycle` è la transazione FIFO di una posizione/binding dalla prima esposizione non-zero fino al ritorno a flat. I fill parziali restano nello stesso ciclo. Un fill che attraversa flat chiude il ciclo aperto secondo FIFO e apre al medesimo prezzo/timestamp un nuovo ciclo per la quantità residua in direzione opposta, solo per model type che consente quello short; spot/deliverable long-flat rifiuta un target short e non inverte oltre l'inventario disponibile (D1). La fee dell'evento di inversione è contabilizzata una sola volta e ripartita pro-rata dei valori assoluti di quantità chiusa/aperta; l'eventuale residuo di arrotondamento va all'ultimo componente nell'ordine stabile `close` poi `open`. Trade count = numero di cicli chiusi nel periodo; posizioni aperte sono conteggiate separatamente e non entrano nei KPI per ciclo.
2. Il P&L netto del ciclo è la somma delle componenti realizzate e delle fee attribuite all'intero ciclo alla chiusura; ogni componente monetaria viene applicata una sola volta. Fees pagate su cicli aperti riducono già il P&L realizzato complessivo/equity al pagamento, ma non producono un ciclo chiuso né vengono ri-sottratte alla curva quando il ciclo chiude. La fee resta inclusa nel solo riepilogo `net_cycle_pnl` per i KPI per ciclo.
3. Expectancy = `sum(net_pnl_closed_cycle_base_ccy) / closed_cycle_count`. Profit factor = `sum(net_pnl_cycle where >0) / abs(sum(net_pnl_cycle where <0))`. Zero-P&L non è né winner né loser. Se `n=0`, expectancy/PF sono `n/a`; se il denominatore PF è zero e i winner sono positivi, valore numerico non finito non viene serializzato: esporre stato `unbounded` e il totale winners/denominatore zero. Se entrambi sono zero, PF `n/a`.
4. I cash legs/P&L price, settlement e fee sono convertiti separatamente alla valuta base al rispettivo timestamp economico, con FX fresco/source/versione registrati; il `net_cycle_pnl` base è la somma dei componenti già convertiti, non il P&L locale netto moltiplicato per l'FX al close. La chiusura rende il ciclo eleggibile alle metriche ma non ribasa eventi precedenti. Esempio: investimento e ricavo azionario entrambi EUR900, FX 1,10 all'acquisto e 1,20 alla vendita producono +USD90; fee EUR2 a entry/exit valgono −USD2,20/−USD2,40 ai rispettivi timestamp, `net_cycle_pnl=USD85,40`. KPI portfolio con FX evento mancante/stale sono `partial`/`n/a`, con inclusi/esclusi e breakdown locali.
5. Una fixture di campione ridotto mostra i valori calcolati e `limited_sample=true`, senza soglia di pass/fail. Questa flag è descrittiva e non entra nei calcoli.
6. Tutti i valori monetari intermedi usano decimal fixed-point nella precisione dichiarata per valuta/contratto; arrotondamento avviene soltanto al confine esplicitato nel contract profile. Questa fixture non ratifica precisione o scale di uno specifico provider.
7. Ciclo e reversal: un binding FX CFD con `C0=10.000 USD`, lot size 1 unità e fee zero apre long 10 unità a 1,10 USD/BASE e un successivo fill sell 15 unità a 1,12 USD/BASE. L'evento chiude FIFO il ciclo long 10 con realized P&L `+0,20 USD`, poi apre nello stesso timestamp un nuovo short 5 a 1,12 senza sovrapporre i cicli; `trade_count` cresce di 1 per il ciclo long chiuso, il ciclo short resta aperto e fuori dal conteggio. Il `net_cycle_pnl` long è `+0,20 USD`; la somma dei due fill non crea un saldo negativo non dichiarato. Applicare il test equivalente in un binding short-capable; uno spot funded che riceve un target short deve essere rifiutato prima del fill.
8. Equity realized D3: con `C0=1.000 USD`, buy 1 a 100, fee entry 2, mark 110 e sell a 110, fee exit 2; dopo entry `E_real=998`, `E_MTM=1.008` e il ciclo è aperto; dopo close entrambe le curve valgono 1.006, P&L run/ciclo `+6`, fee entry/exit sottratte alla curva una volta ciascuna. Il passaggio da aperto a chiuso non aggiunge la fee entry una seconda volta.
9. Gap drawdown: con posizione aperta e un mark/FX essenziale missing o stale durante un punto di valutazione atteso, full-period MaxDD è `partial` senza valore dichiarato completo (o `n/a` senza alcun segmento continuo valido); il motore non elimina il punto né collega i segmenti come se fossero continui. Quando la posizione è flat e il dato non è necessario, lo stesso gap non invalida la curva.
10. Fee inversione pro-rata: commissione totale USD 3 su fill sell di 15 unità che chiude FIFO 10 unità long e apre short 5; costo evento registrato una volta, allocazione USD 2 al ciclo long chiuso e USD 1 al ciclo short aperto. `E_real` diminuisce di USD 3 una volta; al successivo close dello short la quota USD 1 è inclusa in `net_cycle_pnl` ma non sottratta nuovamente alla curva. Stesso ordine di allocation e residuo devono essere riproducibili dopo quantizzazione.

## Uso come criteri di accettazione

1. Il team traduce le policy ratificate D1–D6 in fixture golden con unità, valuta, timestamp, formula e stato; una modifica della policy richiede nuova decisione prodotto. Le baseline tecniche sopra sono selezionate nel design e vanno congelate nel manifest d'engine dopo fixture review indipendente.
2. Il team aggiunge casi edge e golden file con gli output numerici firmati/versionati; un reviewer indipendente ricalcola almeno una fixture per famiglia.
3. I test vengono eseguiti sullo stesso SHA e versione engine/parser/formula; i test qui descritti sono **NOT_RUN** e non provano un runtime.
4. Modifiche alla policy producono nuova versione di motore/formula e nuovi run immutabili; non riscrivono output storici.

## Limiti

Queste fixture non definiscono precisione/tick, arrotondamenti di provider, calendario/venue, spread/slippage, settlement FX, fee schedule provider, corporate action, adjustment, depositi/prelievi o retention dei dataset. Il riparto tecnico della fee di inversione è pro-rata come descritto sopra; il cost profile deve ancora fornire importo/valuta e quantizzazione verificabili. G0-9/G0-10 ratificano i model type FX margin/CFD e il target notional long/short, ma non i termini tecnici per ogni provider: non aggiungere assunzioni negli output senza versionarle e verificarle. Le alternative storiche nel packet non riaprono queste decisioni ratificate. Futures restano fuori dal calcolo V1; nessuna fixture trasmette o simula un ordine reale.

## Golden tecniche DSL, warm-up, finestre e leakage — baseline design v1

Queste estensioni concretizzano `tx-indicators-v1` di `STRATEGY_DSL.md`. Sono output attesi di design e calcoli manuali; non sono golden runtime.

1. **SMA/EMA/RSI:** close `[1,2,3,2,4]`, length 3. SMA prime due barre `na`, poi `2`, `7/3`, `3`. EMA prime due `na`, seed SMA barra 3=`2`, poi `2`, `3`. RSI Wilder length 3 resta `na` sui primi tre close; alla barra 4, gain `[1,1]` e loss `[1]` danno medie `2/3` e `1/3`, RSI `66.666…`; alla barra 5 RSI è `83.333…` con aggiornamento Wilder.
2. **ATR/estremi:** barre `(H,L,C)` `[(2,0,1),(3,1,2),(4,2,3),(3,1,2),(5,3,4)]`, length 3. True range `[2,2,2,2,3]`; ATR seed alla barra 3=`2`, barra 4=`2`, barra 5=`7/3`. Highest/lowest close length 3 sono `na` sulle prime due barre, poi `3/1`, `3/2`, `4/2`.
3. **Crossing:** `a=[1,1,2]`, `b=[1,1,1]`: `crosses_above` restituisce `na,false,true`; `a=[1,1,0]` contro `b=[1,1,1]`: `crosses_below` restituisce `na,false,true`. Il primo campione non ha un precedente valido, quindi `na` (condizione non-triggering); parità persistente non ripete crossing e gli input `na` propagano.
4. **Warm-up escluso:** la prima barra valutabile della richiesta è la barra 3 e SMA(3) usa le barre 1–2 precedenti come warm-up. Le barre pre-start possono calcolare indicatori ma non generano segnale, fill, trade count, KPI o equity sample.
5. **Finestra/coprertura:** richiesta 100 barre, con 20 warm-up fuori range, 2 `expected_bar_missing` dentro range. Scorecard mostra requested interval, intervallo effettivo, 20 warm-up esclusi, 2 gap e copertura; i gap non diventano zero né vengono rimossi per migliorare il KPI. Richiesta senza una barra valida restituisce `insufficient_data`, non P&L/equity zero.
6. **Anti-lookahead late data:** un bar con `bar_end` precedente alla decisione ma `available_at` successivo non influenza il run; un ingest/revision tardivo crea snapshot e run nuovo, lasciando immutato l'output congelato.
7. **Forward esposto:** KPI forward restituiti via API o export rendono `exposed` la stable window key prima della consegna. Retry della stessa finestra conserva la lineage e non può rivendicarla come holdout indipendente; solo una finestra successiva realmente non esposta può diventare nuova prova OOS.

Per l'implementazione, tradurre ciascun caso in golden serializzate con formula/DSL version, input hash, output decimali e status atteso; reviewer indipendente ricalcola gli output numerici.
