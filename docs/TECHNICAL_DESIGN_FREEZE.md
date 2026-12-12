# Trade-X — checklist di chiusura del design tecnico V1/V2

**Aggiornata:** 17 novembre 2026  
**Stato complessivo:** `NOT_READY`  
**Autorità delle decisioni:** `CONTROLLO_PROGETTO.md` e registro decisioni ratificate  
**Scopo:** prova documentale per distinguere perimetro prodotto approvato, design tecnico sufficientemente specificato, readiness di implementazione e readiness di rilascio. Questa checklist non abilita deployment, spese o apertura del pilot.

## Obiettivo operativo

L'obiettivo complessivo è portare Trade-X dalla progettazione alla V1 verificabile e, solo dopo i gate, a un pilot controllato; mantenere la baseline V2 progettata separatamente. La visione e le decisioni ratificate non si riaprono per risolvere dettagli tecnici.

Il lavoro è suddiviso in traguardi distinti, che non si sommano in un'unica percentuale:

1. **Design V1 congelato:** requisiti ratificati tracciati a navigazione, flussi, stati UX, API, dati e acceptance; DF-01…DF-09 specificati e verificati documentalmente; ogni gap residuo ha owner, prova richiesta e gate. Nessuna disposizione tecnica può rimuovere o rinviare una funzione MUST del pilot già ratificata. Rinviarla richiede una nuova decisione esplicita di prodotto; fino ad allora il pilot resta `NOT_READY`.
2. **Baseline V2 progettata:** DF-10 descrive architettura, governance, sicurezza, evaluation e migrazione dell'assistenza AI/RAG; le parti ancora proposte sono marcate e non diventano dipendenze V1.
3. **Mandato V1 pronto per l'esecuzione:** backlog verticale ordinato; per ogni slice sono indicati base Git verificabile quando disponibile (altrimenti snapshot/hash locali), perimetro, acceptance, verifiche, reviewer, limiti e fallback. Le specifiche incomplete restano gate prima della relativa implementazione, non vengono delegate a supposizioni del coding.
4. **V1 verificata e pilot-ready:** risultato successivo al design, provato con acceptance runtime, sicurezza/privacy, diritti/dataset, accessibilità, restore e costi. Un gate mancante lascia la capability disattivata e blocca il pilot quando è un requisito ratificato.

DF-11 conserva la ricerca di mercato/OSS con fonti e limiti; interviste, WTP, audit di adozione OSS e verifiche vendor sono evidenze empiriche separate. Il freeze documentale non le rappresenta come risultati completati.

La chiusura del design consente di procedere con sviluppo locale entro i mandati e le autorizzazioni già esistenti. Non autorizza da sola spese, scelta/attivazione di provider, commit, push, pubblicazione, deploy o apertura del pilot. V1 resta web analysis-only, senza ordini, AI, chat, agenti, RAG o dipendenze AI.

## Stati

- `RATIFIED`: decisione prodotto approvata dall'utente.
- `DOCUMENTED`: esiste una specifica, proposta o evidenza desk; non implica validazione empirica o implementazione.
- `OPEN`: il requisito è identificato, ma manca una specifica completa, una scelta tecnica o un'evidenza richiesta.
- `NOT_RUN`: la verifica non è stata eseguita o non è disponibile una prova attendibile.
- `PASS`: il criterio associato ha evidenza sufficiente nel perimetro indicato.

Non aggregare questi stati in una singola percentuale senza dichiarare denominatore e peso. “Design prodotto ratificato” non equivale a “design tecnico congelato” e nessuno dei due equivale a “pilot pronto”.

## Stima ponderata di avanzamento del design

Snapshot informativo al 17 novembre 2026, non criterio di accettazione. Denominatore: DF-01…DF-10, cioè la copertura documentale del design V1 e della baseline V2 necessaria per un freeze; non misura implementazione, pilot readiness o ricerca empirica (DF-11/12). Pesi e percentuali per area sono giudizi espliciti sulla copertura dei criteri documentali, non conteggi di effort o task. Una stima non sostituisce la regola binaria di chiusura sotto riportata.

| ID | Peso | Stima copertura | Contributo | Ragione sintetica |
|---|---:|---:|---:|---|
| DF-01 Perimetro/decisioni | 8% | 100% | 8,00 | Ratifiche registrate; resta il controllo finale di coerenza |
| DF-02 UX/flussi | 10% | 80% | 8,00 | Crosswalk route/flow/state/API/resource/AC redatto e revisionato; ContextEntry pre/post ha operation/schema candidato, con validazione semantica/diritti/formule ancora nel gate DF-03 |
| DF-03 API/dati | 12% | 45% | 5,40 | Contratti candidati e stati semantici riallineati; OAS ha superato review statica su correlation header/chiavi duplicate, ma parser, mapping richiesta-risposta↔DB e semantica completa restano aperti |
| DF-04 Accounting/import | 12% | 40% | 4,80 | Decisioni e specifiche presenti; golden completi e mapping non verificati |
| DF-05 Strategy/FX | 14% | 50% | 7,00 | Baseline dettagliata; golden indipendenti, termini per binding e scenari aperti |
| DF-06 Risk/alert | 10% | 50% | 5,00 | Modello e fixture esistono; ricalcolo indipendente e semantica operativa aperti |
| DF-07 GeoCase | 9% | 55% | 4,95 | Lifecycle e what-if specificati; ricalcolo e verifiche immutabilità aperti |
| DF-08 Diritti dati | 7% | 70% | 4,90 | Procedura, ruoli, evidenze, scope, rinnovo/revoca e disposition derivati specificati; nomine reali, clearance legale e dataset approvato restano gate operativi |
| DF-09 Sicurezza/privacy/infra | 10% | 50% | 5,00 | Architettura ampia; identity, lifecycle, runner misurabile e costi incompleti |
| DF-10 V2/RAG e storico eventi | 8% | 45% | 3,60 | Baseline AI/RAG ratificata e direzione event-set point-in-time documentata; retrieval, diritti, evaluation, schema e migrazione incomplete |
| **Totale** | **100%** |  | **56,65%** | Stima qualitativa aggiornata, arrotondata a circa 57%; incertezza indicativa ±10 punti |

La copertura di design è quindi **circa 57%** secondo questa rubrica conservativa. La precedente stima conversazionale di circa 72% usava un denominatore più ampio e non formalizzato; era stata poi sostituita da circa 51% prima del completamento del crosswalk DF-02. L'incremento deriva dalla documentazione e review indipendente del crosswalk, dal primo disegno di una direzione V2 e dalla formalizzazione della procedura rights, non da una riduzione del perimetro. Il prodotto non richiede una revisione della visione; il lavoro residuo è soprattutto specifica tecnica e verifica. La checklist resta `NOT_READY`; il 57% non indica che il pilot sia pronto. Il freeze richiede comunque DF-01…DF-10 chiusi o una disposition esplicita approvata per ogni capability.

## Registro di chiusura

| ID | Area | Stato al 17-11-2026 | Evidenza richiesta per chiusura documentale | Autorità |
|---|---|---|---|---|
| DF-01 | Perimetro V1/V2 e decisioni di prodotto | `RATIFIED` | Verificare che registro G0/UX/D/S/A e scope del pilot siano coerenti nei documenti controllati; ogni proposta residua resta etichettata | `CONTROLLO_PROGETTO.md`, `DECISIONI_PRODOTTO_APERTE.md` |
| DF-02 | Navigazione, route, flussi e stati | `DOCUMENTED`; crosswalk aggiornato e verifica statica **PASS**; review indipendente del delta pre/post `NOT_RUN` | Controllo uno-a-uno dei 27 Route ID (27/27 unici), presenza di 114/114 operationId di prodotto referenziati in OpenAPI (115 totali, incluso getHealth infrastrutturale), 11 famiglie UX e 27 acceptance distinte nelle righe più AC-V1-22 trasversale (28 complessive). Il pre/post AC-V1-06c è ora mappato a un operation/schema candidato DF-03, ma resta gated fino a review contratti, parser/semantic validation e acceptance. Copertura browser/screen reader per ogni route è gate implementativo/pilot AC-V1-22, non prova già eseguita. La preview A3 non sostituisce l'app autenticata; nessuno sketch A5 è accettato o presente nel codice |
| DF-03 | API, modelli dati e OpenAPI | `OPEN`; bootstrap ETag coperto per 15 operazioni, replay cancellazione e unlink allineati nella candidata; parser OpenAPI e smoke DDL su PostgreSQL **PASS** (12-12-2026, vedi sezione verifiche) | Completare mapping richiesta/risposta↔colonne, nullable/Decimal/timestamp, FK/owner, allowlist, route/AC e riduzione delle risposte generiche. Header `X-Request-ID` e limite cursore conti a 2048 risultano allineati alla candidata nel commit `6aba0cc`, con test wire contract **PASS**. Le verifiche runtime del delta restano `NOT_RUN`: la suite foundation esistente passa 47/47 su PostgreSQL 16 UTF-8, ma non è una prova del delta candidato. | `API_CONTRACT_V1.md`, `DATA_MODEL_CONTRACT_V1.md`, `openapi-v1-candidate.yaml`, `schema-v1-candidate.sql` |
| DF-04 | Accounting, import e performance | `OPEN` | Per ogni classe approvata, definire input, formula, fee/FX/as-of, FIFO, incompletezza e output; fixtures indipendenti e golden con casi avversi, duplicate/revision/cash-flow e riconciliazione; mapping API↔DB↔UI. Source-reported P&L candidate allineato a un record CSV per riga, con riga dedicata; le correzioni documentano predecessor corrente, numero revisione consecutivo e scope identity immutabile. Review documentale indipendente post-fix **PASS**; parser OpenAPI, smoke DDL/grants/RLS e fixture runtime restano gate | `ACCOUNTING_DECISION_PACKET.md`, `CONTABILITA_IMPORT.md`, `RISK_PERFORMANCE.md`, AC-V1-01/06/13/17/20 |
| DF-05 | Strategy Lab e FX | `OPEN` | Golden independenti per le 3 modalità, state isolation, multi-asset pool, D1–D6, next-open/freshness, fee, FX conversion, tre motori FX e run eterogeneo, sizing/collateral/closeout, forward manuale, partial/n-a. Fissare per-binding i termini di profilo consentiti da G0-13; utente dichiarato non deve apparire broker-verified | `STRATEGY_DSL.md`, `STRATEGY_EVALUATION.md`, `STRATEGY_FX_MARGIN_CFD.md`, `STRATEGY_DECISION_FIXTURES.md`, AC-V1-24 |
| DF-06 | Risk e alert | `OPEN` | Eseguire e ricalcolare indipendentemente fixture 15–21; chiarire finestre/timezone/DST, currency, freshness, fee non attribuite, crossing/dedupe/cooldown, retroattività e sospensione su input insufficienti | `RISK_PERFORMANCE.md`, `WORKSPACE_NOTIFICHE_REPORT.md`, AC-V1-25 |
| DF-07 | GeoCase e what-if manuale | `OPEN` | Ricalcolo indipendente di shock long/short/inverse, FX, mark invariato per posizioni non colpite, freshness, snapshot, partial/non-calculable e immutabilità. Distinguere fonte/claim/classificazione/ipotesi/aspettativa congelata/outcome/post-mortem; no causality claims | `GEOPOLITICAL_INTELLIGENCE_LIFECYCLE.md`, AC-V1-23 |
| DF-08 | Market data e diritti | `DOCUMENTED` (processo; reviewer reale e clearance dataset `NOT_RUN`) | `DATA_RIGHTS_REVIEW_PROCESS.md` definisce ruoli, separazione uploader/reviewer, evidenza, decisioni per `receive/store/private_chart/compute/backtest/export/redistribute`, condizioni, rinnovo, revoca, escalation e disposizione lineage dei derivati. Da completare prima dell'attivazione: nominare reviewer/sostituto, completare review privacy/legal pertinente, verificare la fonte/dataset specifici e superare test runtime di enforcement; nessun provider è approvato e il pilot Strategy Lab resta `NOT_READY` senza almeno un dataset autorizzato sufficiente | `DATA_RIGHTS_REVIEW_PROCESS.md`, `MERCATI_CONTESTO_BETA.md`, `ANALISI_TECNICA_DATI.md`, AC-V1-06a/19 |
| DF-09 | Identità, sicurezza, privacy e infrastruttura | `OPEN` | Confini session/CSRF/OIDC e signup open gated; minacce/abuse/rate; data-flow/residency/retention/delete/restore, provider e ruoli; isolamento runner misurabile; secrets/logging/cost model. I gate legali e vendor restano separati; nessun provider inventato | `ARCHITETTURA.md`, `COMPLIANCE_E_PRIVACY.md`, `DB_ACCESS_AND_IMMUTABILITY.md`, `MANDATO_SVILUPPO.md` |
| DF-10 | V2 assistenza, geopolitica, RAG e storico eventi | `OPEN` | La baseline concettuale ora specifica anche autorizzazione corrente a ogni egress/cache/citazione, revocation-aware abort/retry, Journal selezionato per richiesta, supporto/localizzatore per claim materiali, screening/quarantena e hard-fail regressivi. Restano aperti schema/pipeline implementabili, fonte/provider e diritti specifici, retention numerica, soglie eval, privacy/legal, copertura del dataset eventi e DSL/schema fisico definitivi. Per l’event set sono richiesti revisioni immutabili, `available_at` dimostrabile, source vintage, outcome separati e feed deterministico Strategy Lab senza look-ahead. Tutto resta V2; V1 senza AI/event input | `EVOLUZIONE_V2.md`, `STORICO_EVENTI_E_BACKTEST_V2.md`, `RAG_V2_DESIGN_REVIEW.md`, `PROPOSTA_V2_ASSISTENZA_E_GOVERNANCE.md` |
| DF-11 | Mercato, comparabili e open source | `DOCUMENTED` desk; validazione empirica `NOT_RUN` | Aggiornare snapshot volatile; tenere distinti feature claims e test hands-on; per ogni repo candidato fissare SHA/tag e licenze di codice/dependency/dati; security/SBOM/benchmark solo prima di adozione. Interviste, task prototype, trial, WTP/TAM restano una fase di ricerca separata | `ANALISI_MERCATO.md`, `RICERCA_UTENTI_E_MERCATO.md`, `RICERCA_REPOSITORY_OPEN_SOURCE.md`, `VALUTAZIONE_MOTORI.md` |
| DF-12 | Mandato e release readiness | `OPEN` | Mandato per dominio solo dopo DF-01…DF-10; ciascuna slice con baseline, acceptance, test, reviewer, limiti e fallback. Pilot readiness richiede inoltre test runtime, licenze/provider/diritti, privacy/legal, accessibilità, incident, backup/restore, CI/SHA e cost evidence; non sono parte implicita del freeze documentale | `MANDATO_SVILUPPO.md`, `BACKLOG_E_ROADMAP.md`, AC-V1-06a/07/07a/08/19/21/22 |

## Verifiche ripetibili — 12 dicembre 2026

Verifiche eseguite sul commit `6aba0cc` del branch di lavoro, senza modificare ratifiche, scope o stime di copertura sopra riportate (lo snapshot del 17-11-2026 resta invariato). Ambiente: Python 3.13 locale, PostgreSQL 16.15 in cluster temporaneo non root con encoding UTF8.

| Controllo | Comando | Esito |
|---|---|---|
| Parser e validazione OpenAPI candidata | `python tools/contract/check_openapi_candidate.py docs/openapi-v1-candidate.yaml` (dipendenze `tools/contract/requirements.txt` in virtualenv esterno) | **PASS**: OpenAPI 3.1.0, 88 path, 115 operazioni |
| Smoke DDL candidato | `psql -v ON_ERROR_STOP=1 -f docs/schema-v1-candidate.sql` su database nuovo | **PASS**: applicazione senza errori, 111 tabelle create |
| Bootstrap ruoli e migrazione foundation | `migrations/0000_bootstrap_roles.sql`, `tests/fixtures/create_test_roles.sql`, `python -m app.migrate` | **PASS**: `0001_foundation` applicata |
| Suite API foundation | `python -m unittest discover -s tests` in `apps/api` con DSN di test | **PASS**: 47 test, 0 errori |

Nota di ambiente: un cluster inizializzato con locale C produce `SQL_ASCII`; con questo encoding psycopg restituisce `bytes` per le colonne `text` e quattro test falliscono per motivi ambientali. Le verifiche vanno eseguite su cluster UTF8, come in CI (dove il servizio è PostgreSQL 17). La CI già esegue parser OpenAPI e DDL su PostgreSQL 17; questa esecuzione locale ne conferma l'esito senza sostituire la prova CI.

Non chiude DF-03: restano aperti il mapping richiesta/risposta↔colonne, nullable/Decimal/timestamp, FK/owner, allowlist, route/AC, la riduzione delle risposte generiche. Header `X-Request-ID` e cursore a 2048 sono già allineati nella foundation (`6aba0cc`). Il freeze complessivo resta `NOT_READY`.

## Decisioni approvate vs proposte vs ipotesi

Il 23 novembre la review indipendente ha chiuso il delta di mapping per strumenti e contabilità: commissioni con valuta, rettifiche con provenienza ereditata, conto delle osservazioni P&L e distinzione tra collisione esatta e match per fingerprint. Restano da verificare la semantica degli altri domini e l’esecuzione PostgreSQL. Il tentativo sul candidato in uso si è interrotto durante l’inizializzazione del cluster temporaneo.

Il controllo successivo ha allineato le associazioni di Strategy Lab, il versionamento delle RiskPolicy e i payload GeoCase/what-if nel contratto candidato. Per DF-06 le fixture 15–21 hanno superato il riscontro aritmetico e temporale, inclusa la finestra di Roma di 23 ore verificata con ICU. Per DF-07 due esempi di scenario hanno superato il ricalcolo a precisione decimale. Restano aperte le verifiche runtime di deduplica, concorrenza, isolamento, lifecycle, diritti e immutabilità. Il DDL corrente richiede un nuovo smoke.

- **Approvato:** perimetro individuale multi-asset, analysis-only, nessuna execution, V1 senza AI/RAG, UI it-IT responsive desktop-first; scope del pilot e le decisioni G0/UX/D/S/A elencate nel registro centrale; Strategy Lab e GeoCase sono parte del pilot ma restano bloccati finché i loro gate non passano.
- **Proposte tecniche:** FastAPI/PostgreSQL/RLS, OIDC dietro adapter, modelli DSL/engine, UX visuale, provider/runner candidati, OpenAPI e DDL candidati; la presenza nel documento non ratifica vendor o deploy.
- **Ipotesi non validate:** necessità/valore percepito rispetto ai comparabili, pricing/WTP, dimensione mercato, accuratezza o qualità fonti automatiche, manutenzione/idoneità dei repository e qualità dei dati.

## Regola di chiusura

Il freeze documentale è `PASS` solo quando DF-01…DF-10 sono chiusi con artefatti e verifiche ripetibili. Una disposition può lasciare una capability gated soltanto se non contraddice lo scope ratificato; rinviare un MUST del pilot richiede una nuova ratifica esplicita e mantiene il pilot `NOT_READY`. Le verifiche empiriche/di mercato possono restare `NOT_RUN` se non sono presentate come risultati e il mandato le mantiene come gate. DF-11 e DF-12 restano registri separati della maturità della ricerca e della readiness di rilascio. Conteggi statici e percentuali non sostituiscono le prove di chiusura.
