# Trade-X multi-market Strategy Lab — checkpoint tranche 0

**Data:** 2026-12-22  
**Esito tranche:** PARTIAL — baseline acquisita; implementazione bloccata dal computer locale in sola lettura.  
**Branch:** `codex/multimarket-strategy-lab-20261222`, creato da `main` al commit `8f1309da87f9964f7c0c15b74a1f3916603d96db`.  
**PR:** non aperta; non c'è ancora codice implementato da proporre in review.

## Mandato e baseline verificati

Il mandato utente del 22-12-2026 autorizza una slice isolata e analysis-only, un branch dedicato e una PR non unita. Prevale sul testo storico di `docs/MANDATO_SVILUPPO.md` del 17-11-2026 che escludeva branch/push senza nuova autorizzazione. `main` non è stato modificato.

- Repository privato `Lorexwar00/Trade-X`, permessi GitHub dell'account personale verificati; default branch `main`.
- README: Next.js, FastAPI e PostgreSQL; preview pubblica statica; area privata chiusa senza sessione trusted; progetto non pronto alla produzione; V1 analysis-only.
- Freeze tecnico in `docs/TECHNICAL_DESIGN_FREEZE.md`: `NOT_READY`. DF-05 (Strategy Lab) resta aperto per golden test, state isolation, costi, FX, forward e altri gate. DF-08 non approva provider/dataset; diritti specifici restano un gate.
- File tree del commit base: 113 entry; nessun modulo applicativo Strategy Lab né UI/API runnable per strategie. Il DDL candidato e le specifiche non sono implementazione runtime.

## MASEM e fonti

- Copia locale `ASSISTENTE_MASTER.md`: v1.4, 88.823 byte, SHA-256 `20c98eebc11b1ba2e55e30853a1e4e2268641ba4a369541243dd604b571e0c8f`, corrispondente all'atteso.
- SharePoint/OneDrive: l'URL browser ha restituito 403 `Database Is Read Only`. La risoluzione Graph dell'item indicato dal mandato ha restituito metadati: versione provider 11.0, content tag `"c:{87817330-4E31-48BC-B963-80A1D54DB6BE},11"`, aggiornamento 2026-12-02T13:17:46Z. Il connettore non ha restituito i byte, quindi l'hash della copia OneDrive non è stato verificato in questa tranche; il match SHA riguarda la copia locale.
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
| News deterministicamente/manuali con provenienza | Documentazione precedente rinvia feed gratuiti automatici; DDL candidate specifica no scraping V1 | Non implementata. Interpretazione prudente: manuale e deterministica finché fonte/licenza non passa |
| UI responsive/accessibile ed end-to-end | Solo preview statica; nessuna vista Strategy Lab runnable | Non implementata/non verificabile |
| Deploy Railway | Nessun servizio; mandato vieta deploy prima di collaudo/autorizzazione | Nessuna modifica o spesa |

## Upstream e test offline

Copia `day_trader_audit/source` verificata a commit `3d0f4ef6986f4984b7c6bd46f7ff4f87744c3abd`, branch `main`, pulita, 85 file Git-tracked, licenza MIT. Possibili primitive da adattare: scanner e segnali, regole di uscita, replay/simulazione e sizing; conservare LICENSE e attribuzione. Escludere workflow Claude e ogni adapter/percorso broker.

Audit dei test upstream in workspace read-only:
- sottoinsieme deterministico di calendari, entry e forma dei ticket: 21/21 PASS; la prova della forma del ticket non invoca broker;
- suite completa: 315 casi, 249 PASS, 65 errori per directory temporanea non scrivibile e 1 fallimento sensibile alla data/finestra storica del test;
- nessuna rete/provider/broker/ordine reale interrogati o eseguiti;
- prova upstream non valida Trade-X né il nuovo codice.

## Blocco e ripresa

Computer richiesto collegato: `ccarenv_b64_Y2NhcmVudl82YjEwN2M4NjdkZmM4MTkxYWE1NGEwZWUzMzViY2JiOQ`. La policy esplicita di questo ambiente consente solo letture: non posso creare/checkout file locali, modificare sorgenti o documentazione locale, né eseguire i test Trade-X con output temporanei. Non ho chiesto escalation e non ho alterato sorgenti locali. Il checkpoint è stato scritto solo sul branch remoto autorizzato.

**Prossimo passo:** riprendere la stessa branch da un checkout temporaneo scrivibile con rete Git autorizzata; inventariare e testare baseline Trade-X, poi implementare tranche piccole con owner file distinti, golden deterministic fixtures, review indipendente e aggiornamento di questa matrice. Restano vietati main, merge, produzione, credenziali Alpaca, broker, ordini reali, provider non approvati e deploy Railway.
