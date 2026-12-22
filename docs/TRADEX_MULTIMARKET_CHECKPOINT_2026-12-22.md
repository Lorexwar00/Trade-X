# Trade-X multi-market Strategy Lab — checkpoint tranche 0

**Data:** 2026-12-22  
**Esito tranche:** PARTIAL — baseline acquisita; checkout e test locali limitati dal computer in sola lettura; implementazione prosegue mediante GitHub sul branch isolato, con CI remota.  
**Branch:** `codex/multimarket-strategy-lab-20261222`, creato da `main` al commit `8f1309da87f9964f7c0c15b74a1f3916603d96db`.  
**PR:** non aperta; finora il branch contiene il checkpoint di baseline, non codice funzionale.
**Ruoli/modelli attestabili:** coordinamento GPT-6 (il runtime non espone una variante Luna Max verificabile); supporto baseline GPT-6 Luna max e audit upstream GPT-6 Luna high; revisore indipendente della tranche 0 GPT-6.2 Sol high. La review ha riguardato il checkpoint, non codice.

## Mandato e baseline verificati

Il mandato utente del 22-12-2026 autorizza una slice isolata e analysis-only, un branch dedicato e una PR non unita. Prevale sul testo storico di `docs/MANDATO_SVILUPPO.md` del 17-11-2026 che escludeva branch/push senza nuova autorizzazione. `main` non è stato modificato.

- Repository privato `Lorexwar00/Trade-X`, permessi GitHub dell'account personale verificati; default branch `main`.
- README: Next.js, FastAPI e PostgreSQL; preview pubblica statica; area privata chiusa senza sessione trusted; progetto non pronto alla produzione; V1 analysis-only.
- Freeze tecnico in `docs/TECHNICAL_DESIGN_FREEZE.md`: `NOT_READY`. DF-05 (Strategy Lab) resta aperto per golden test, state isolation, costi, FX, forward e altri gate. DF-08 non approva provider/dataset; diritti specifici restano un gate.
- File tree del commit base: 113 entry; nessun modulo applicativo Strategy Lab né UI/API runnable per strategie. Il DDL candidato e le specifiche non sono implementazione runtime.

## MASEM e fonti

- Copia locale `ASSISTENTE_MASTER.md`: v1.4, 88.823 byte, SHA-256 `20c98eebc11b1ba2e55e30853a1e4e2268641ba4a369541243dd604b571e0c8f`, corrispondente all'atteso.
- Il puntatore Notion richiesto è stato letto: versione 1.4 del 02-12-2026, target OneDrive esatto, dimensione 88.823 byte e SHA-256 `20C98EEBC11B1BA2E55E30853A1E4E2268641BA4A369541243DD604B571E0C8F`; coincide con la copia locale. La nota Notion dice che una verifica byte-per-byte fu eseguita in precedenza, ma non è una verifica remota corrente.
- SharePoint/OneDrive: l'URL browser ha restituito 403 `Database Is Read Only`. La risoluzione Graph dell'item ha restituito metadati: versione provider 11.0, content tag `"c:{87817330-4E31-48BC-B963-80A1D54DB6BE},11"`, aggiornamento 2026-12-02T13:17:46Z, e un riferimento raw senza bytes. Non è stato possibile ricalcolare l'hash del contenuto OneDrive corrente; il puntatore Notion e la copia locale corrispondono all'hash atteso.
- Applicate §4 MASEM (G1-G5, esiti PARTIAL quando una fonte/prova manca) e §9 (baseline verificabile, dati sintetici distinti, prove proporzionate, checkpoint, review indipendente, stati implementato/testato distinti).
- Specifiche lette: `README.md`, `docs/MANDATO_SVILUPPO.md`, `docs/CONTROLLO_PROGETTO.md`, `docs/TECHNICAL_DESIGN_FREEZE.md`, `docs/STRATEGY_DSL.md`, `docs/STRATEGY_EVALUATION.md`, `docs/STRATEGY_DECISION_FIXTURES.md`, `docs/MERCATI_CONTESTO_BETA.md`, `docs/ANALISI_TECNICA_DATI.md`, `docs/API_CONTRACT_V1.md`, `docs/DATA_MODEL_CONTRACT_V1.md`.

## Matrice iniziale dei requisiti

| Requisito | Baseline osservata | Stato |
|---|---|---|
| Preservare Trade-X V1, route private chiuse, contabilità e RiskPolicy/StrategyRun compatibili | App e API foundation presenti; nessun runtime Strategy Lab nel tree; freeze NOT_READY | Baseline verificata; nessun file applicativo modificato |
| Registry multi-mercato, sessioni, FX e provider | Contratti/documentazione candidati; nessun provider approvato | Non implementato; live coverage non attestabile |
| Builder deterministico e setup richiesti | `STRATEGY_DSL.md` definisce baseline DSL/design e gate | Non implementato |
| Versioni immutabili, promozione esclusiva | Modello descritto nei contratti candidati | Non implementato né collaudato a runtime |
| Backtest, walk-forward, Monte Carlo, ledger separato, forward continuo | Design già impone causalità e ledger separato; forward documentato come run manuale/immutabile | Non implementato. Mandato 22-12 richiede continuità: divergenza da riconciliare con i gate tecnici senza cambiare contratti esistenti in modo incompatibile |
| Valutazione giornaliera contestuale | Fuori dal runtime presente | Non implementata |
| News deterministicamente/manuali con provenienza | Documentazione precedente rinvia feed gratuiti automatici; `DATA_MODEL_CONTRACT_V1.md` vieta fetch/scraping in V1 | Non implementata. Interpretazione prudente: manuale e deterministica finché fonte/licenza non passa |
| UI responsive/accessibile ed end-to-end | Solo preview statica; nessuna vista Strategy Lab runnable | Non implementata/non verificabile |
| Deploy Railway | Nessun servizio; mandato vieta deploy prima di collaudo/autorizzazione | Nessuna modifica o spesa |

## Upstream e test offline

Copia `day_trader_audit/source` verificata a commit `3d0f4ef6986f4984b7c6bd46f7ff4f87744c3abd`, branch `main`, pulita, 85 file Git-tracked, licenza MIT. Possibili primitive da adattare: scanner e segnali, regole di uscita, replay/simulazione e sizing; conservare LICENSE e attribuzione. Escludere workflow Claude e ogni adapter/percorso broker.

Audit dei test upstream in workspace read-only:
- sottoinsieme deterministico di calendari, entry e forma dei ticket: 21/21 PASS; la prova della forma del ticket non invoca broker;
- suite completa: 315 casi, 249 PASS, 65 errori per directory temporanea non scrivibile e 1 fallimento sensibile alla data/finestra storica del test;
- nessuna rete/provider/broker/ordine reale interrogati o eseguiti;
- prova upstream non valida Trade-X né il nuovo codice.

## CI baseline Trade-X

GitHub Actions è stata verificata sui commit esatti; ogni run ha 3/3 job completati PASS: API tests (Python 3.12), Web typecheck/build (Node 24), API contract gates (OpenAPI e schema candidato su PostgreSQL 17).

- Base `8f1309da87f9964f7c0c15b74a1f3916603d96db`: run [51112282369](https://github.com/Lorexwar00/Trade-X/actions/runs/51112282369).
- Checkpoint `bbee07d5149a79080680d6db58126327261e0a93`: run [51112535878](https://github.com/Lorexwar00/Trade-X/actions/runs/51112535878).

Questi PASS verificano i rispettivi commit base/documentale, non una funzionalità Strategy Lab.

## Blocco locale e ripresa

Computer collegato: `ccarenv_b64_Y2NhcmVudl82YjEwN2M4NjdkZmM4MTkxYWE1NGEwZWUzMzViY2JiOQ`. La policy dell'ambiente consente letture soltanto: non posso creare/checkout file locali, modificare sorgenti locali o lanciare localmente test con output temporanei. Questo limita il checkout e il collaudo locale, ma non impedisce modifiche isolate tramite connettore GitHub: branch remoto e checkpoint sono stati creati e CI è disponibile.

**Prossimo passo:** implementare tranche isolate direttamente nel branch con il connettore GitHub, poi verificare il candidato con GitHub Actions e review indipendente. Dichiarare separatamente i controlli CI e quelli locali non eseguibili. Restano esclusi main, merge, produzione, credenziali Alpaca, broker, ordini reali, provider non approvati e deploy Railway.
