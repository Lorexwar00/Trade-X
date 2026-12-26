# Trade-X — G10, riconciliazione del candidato integrato

**Stato:** ramo di collaudo, non pubblicato. G10 checkpoint `e436cf27817033e3e979552555b26e12994a47d5`, CI51870395284 all3 SUCCESS, Sol indipendente. API458/458 incl PostgreSQL18, MT516/scheduler23, PG17 OpenAPI88/115, Web43/43 (genuine NextRequest), typecheck/build, Chromium G03–G09 e G10 **vero HTTPS browser → Next proxy → FastAPI sessione/CSRF → PostgreSQL18**, nessuna intercettazione, logout204/redirect/token401/DB postconditions/teardown PASS. Browser unico proprietario Google sintetico A e due sessioni; B issuer diverso negato, risorsa B non leggibile da A; multiowner API/PG separati. Non è verifica OAuth Google reale o licenza fonte. G10 nuova tranche D1/resampling locale in attesa di Sol/CI; nessun PASS finale operativo.

## Evidenze tecniche per gate (già concluse)
| Gate | Commit | CI |
|---|---|---|
| G00/G01 | 5c2eb21 | 51813992781 |
| G02 | b2dc799 | 51831702074 |
| G03 | f163c906 | 51839519160 |
| G04 | a57dc5ab | 51845133257 |
| G05 | 8bcd2d5 | 51848614068 |
| G06 | d020cf22 | 51851913544 |
| G07 | adb85a8c | 51854938584 |
| G08 | bfa7d0c | 51858876433 (dormiente) |
| G09 | 57d264f | 51861657576 |

Ultima regressione G09 API 450, MT5 16, scheduler 23, Node web 38; tre job verdi, PostgreSQL 17/18, build/TypeScript e Chromium con API intercettata. Ogni gate ha checkpoint, diff e revisione indipendente. La suite G10 aggiunge test reali integrati senza sostituire i test precedenti. Nessuna prova del profitto futuro.

## Matrice dei 54 requisiti
Legenda: **T** = già collaudato nel perimetro documentato; **P** = parziale/non implementato nel perimetro esteso, evidenza tecnica presente; **G10** = nuova prova/correzione da verificare. Non sono stati assegnati PASS finali operativi prima dell'esecuzione CI e dell'accettazione. Test indicati sono file sotto `apps/api/tests/test_strategy_lab_*.py` dove non diversamente specificato.

| ID | Esito candidato | Implementazione ed evidenza | Limite / residuo |
|---|---|---|---|
| T01 | T | Catalogo server strategy_catalog; test catalog e policy | Elenco chiuso, non ogni indicatore del mercato |
| T02 | T/G10 | Builder nativo, clone e wizard; browser G03/G04, G10 real create | JSON fallback storico/advanced multistream |
| T03 | T | Vista schede/flusso visuale, riordino/tastiera, browser G03 | Non canvas arbitrario con cicli; schema bounded |
| T04 | T | filter_pipeline e advanced_pipeline, schema canonico e hash; bridge | Versioni v1/v2 distinte, nessuna migrazione semantica |
| T05 | T | Operatori Decimal, soglie, range, cross, negazione; engine tests | Operatori solo catalogo |
| T06 | T | AND/OR/K-of-N, stage, unknown/skipped; engine tests | Nessun eval arbitrario |
| T07 | T | Trace completa condition, right stream/cutoff, reset; advanced_bridge | Nessuna causalità statistica implicita |
| T08 | T | Lint server + catalogo, ASGI/Node | Form legacy JSON validato |
| T09 | T/G10 | Versioni immutabili, CAS e promozione, archivio; G10 rename metadata/additive 0014 e replay | Voti/promozioni manuali; no auto active |
| T10 | T | Template+export/import pipeline, ricerca/archivio; browser G03 + PG | Export configurazione pipeline; non export raw provider |
| T11 | T/G10 nuova | Multi-timeframe chiuso, resample causale, session-day variabile/DST; nuova D1 primaria simulazione/studio, next declared open, scadenza, missing/late exit; test golden/ASGI | Nuova CI/G10 browser pendente, non mercato reale o esecuzione |
| T12 | T/G10 nuova | Stream informativi chiusi + opzione aggregazione da stream inferiore same scope, mapping nativo, digest/manifest e missing/late, no quotes | CI nuova pendente; file dati dichiarato, nessuna connessione automatica globale |
| T13 | T | THEN entro N decisioni chiuse, reset, no future; advanced tests | Distinto da filtro AND stessa decisione, bounded |
| T14 | T | Sequenze/pattern tipizzati, crossover prior e invalidazione; advanced tests | Solo pattern catalogo |
| T15 | T | Preview sintetica, trace threshold/value/reset; builder + advanced_bridge/browser | Preview non legata a dati reali |
| T16 | T | Trend/momentum causali RSI/SMA/EMA/MACD e Theil-Sen catalogati; advanced tests | Warmup e campioni insufficienti UNKNOWN |
| T17 | T | ATR/Parkinson/livelli breakout, test indicatori | No inventare OHLC o vol |
| T18 | P | Volume/notional/liquidity gate, unità quantity esplicita, masking unknown scanner | Volume tick/ignoto non trattato come quantità, niente market depth |
| T19 | P | Quant L1 bid/ask/trade, spread, queue imbalance se size legittime, test quant | No L2/full orderflow/capture live |
| T20 | P | Catalogo advanced + famiglia quantitative dedicata robusti/no future | Alcune metriche score/ES non filtri arbitrari, non probabilità calibrata reale |
| T21 | P | Watchlist revisioni owner CAS, scanner universe e blacklist; G06/G08 | Copertura metadata/fixture, non tutti i mercati in real time |
| T22 | P | Scanner multilivello v1/v2 e legacy, trace, cutoff, unità, cap; screening tests | Watchlist e dataset forniti/fixture, no live batch provider |
| T23 | P | Sessioni calendario dichiarato UTC/IANA, griglia, DST, early close; data_contracts | Non calendario ufficiale verificato per ogni borsa |
| T24 | P | Mapping MIC/symbol/asset/currency e corporate-action contract; markets/data tests | No feed corporate actions/FX verificato |
| T25 | P | Source rights typed fail-closed, preview gate; data_contracts/quant_provider_preview | Diritti effettivi per storage/capture derivati non verificati |
| T26 | T/G10 | CSV/TSV/JSON wizard, coverage denominatore incl leading/trailing, prova/gate source hash; E2E G10 | Altri dataset advanced/quant restano JSON dichiarato |
| T27 | P | Alpaca read-only preview bounded, paginazione/timeout/rights, MT5 import CLI 16 mock più parser | Nessun export raw, storage/capture off, connessione MT5 non live nel cloud |
| T28 | P | News macro metadata, timestamp event/available, dedup revision/rights/entity, screening tests | Nessun provider/news scraping o popolazione globale automatica |
| T29 | T | Entry/exit a blocchi v2, portfolio simulation causale | Simulazione, non ordini |
| T30 | T | Stop/target/trailing/time exit, ambiguous bar/stale unknown; portfolio tests | Intra-bar path non inventato |
| T31 | T | Sizing risk/capital/lot, budget e unità | Simulato, no quantità mancante inferita |
| T32 | P | Entry risk veto, max positions/reserve/exposure/correlazione | No margin call continua/liquidazione reale, FX no |
| T33 | T | Costi/commissione/spread/slippage/quote size/partial/no-fill | Modello ipotetico dichiarato, non execution proof |
| T34 | P | BBO path quando presente; OHLC proxy riconosciuto al close, ambiguity unresolved | No ordine di scambi intrabar senza evidence; no depth |
| T35 | T/G10 | Ledger/cassa/fill/journal risultato; single-strategy persisted result DB | Multiasset solo transitorio; raw rights specifici, non libro ordini |
| T36 | P/G10 | Multiasset bounded, una versione per strategia, ordine canonico, UI binding hash; E2E G10 due simboli | Single-currency; multiasset no-save, FX no |
| T37 | T | Anti-lookahead, causal availability, missing gap/late and prefix tests v1/v2/scanner/study | Retrospective as declared, nessuna osservazione attestata |
| T38 | T | Warmup/recursive, no fake zero, missing/UNKNOWN | Copertura sufficiente da verificare per fonte |
| T39 | T/G10 | Native historical/chronological wizard, frozen manifests, rights confirmation; G10 E2E | Studio su uno strumento; built-in fixture può essere inconcludente |
| T40 | T | Bounded grid/sample, seed, selection seal, OOS untouched before selection | Max 8 candidati/una soglia, non ricerca illimitata |
| T41 | P | Chronological rolling/expanding, embargo, one chosen OOS per request | Non registro lifetime holdout freshness; rerun non nuovo holdout |
| T42 | T | Funnel counts incl UNKNOWN/SKIPPED, ablation post-OOS | Diagnostico, non causale |
| T43 | P | Market/month/session/regime as-of validation start, context matrix | Non storico persistente longitudinale; non dimostra stagione futura |
| T44 | T/G10 | Cost stress, perturbation, block bootstrap; G10 opt-in gap avverso proxy OHLC e ritardo di aperture attese separati, hash pre-OOS/test golden e route | Non simula market impact, shock BBO prezzo non inventato; no distribuzione reale presunta |
| T45 | P/BLOCCO | Observed contract, dormant 0010/0013, claims/locks/consent/expiry PG23 | Nessun collector/evaluator registrato, feed/capture/retention rights non confermati; mai live |
| T46 | P | Internal alert policy/ack/CAS, coherente sample/scored/accepted, dormant PG | Nessuna produzione alert live né invio esterno |
| T47 | P | Offline adaptive score-only, frozen evidence/train/validation/OOS/drift abstain G09 | Gross-positive label ipotetico, non P&L/training persistente/auto-promozione |
| T48 | T/G10 | Report metrics, ledger/coherence/null, export consent, digest; G10 opt-in Sharpe/Sortino, CAGR e benchmark comparabili, zero-rate e annualizzazione dichiarati | Null con campione/tempo/serie insufficiente; benchmark prezzo-only, non total-return |
| T49 | T | Confronto versioni/candidati compatibili, seal pre-OOS, ranking validation | Non ranking hindsight né migliore in assoluto |
| T50 | P | Owner monitoring status, registry/source gates, mock dashboard; no worker | Stato non attivo vero; nessuna osservazione/live performance |
| T51 | P | Typed rights-gated in-memory scoped compute/cache, cap, digest | No cache persistente dei feed non licenziati |
| T52 | T | Resource budget, caps, retries, single-request/concurrency tests | Capacità/costo runtime su Railway non misurata, nessun servizio nuovo |
| T53 | P | Dormant replay/recovery/purge/consent expiry, audit PG23 | Purge logico, non cancellazione fisica/backups; nessuna cattura attiva |
| T54 | G10 | CI contratti/API/PG/browser precedenti; nuovo real E2E e matrice | CI finale e Sol pendenti; deployment e login Google reale non collaudati |

## 15 correzioni
| ID | Evidenza | Resta |
|---|---|---|
| C01 | Family-specific routes/disable quant generic G01/03 | G10 percorso quant reale CI |
| C02 | Clone hydrate exact spec/hashes, diff e append CAS G03 | G10 roundtrip reale |
| C03 | Builder tipizzato, CSV wizard, study cost/calendar G02/03/07 | Advanced e quant alcuni dataset JSON normalizzato; non eliminato ogni JSON |
| C04 | Disabled reason+readiness+trace, monitoring blocked G01/03/08 | G10 DOM negativo |
| C05 | Engine family canonico new writes, legacy read/replay G01 | G10 compatibilità compact |
| C06 | Source compatibility stock/crypto, bounded scope/paging, rights gates G02/03 | Nessuna pretesa copertura completa provider |
| C07 | Anteprima rinominata «Visualizza anteprima» no file/raw retention G02/03 | Scarico provider non abilitato per diritti |
| C08 | Native sequential/MTF/pattern v2 G03/04 | Bounded operator set, D1 nuova simulazione dichiarata in CI |
| C09 | Portfolio costs/fills/risk/manifest, study wizard G05/07 | Modello, G10 diagnostica opzionale gap/latency non osservata |
| C10 | Native trace, report, charts, reasons G03/07 | Alcuni fallback JSON tecnici |
| C11 | Archive/restore, rename 0014 G10, watchlist G08, source registry status | Rename CI pending; nessun live connector enablement |
| C12 | Scanner/news/calendar native; forward status dormant G02/06/08 | Nessun live collector/evaluator |
| C13 | UI compact summary create/append exact targeted replay, promote DB CAS no full load G10 | Legacy response mode preservato; nuove PG/ASGI tests |
| C14 | Chromium G03–09 + real browser→API→PG G10 | Nuovo harness e review pendenti; no live OAuth |
| C15 | Visible units, costs, hipothetic fills, unknown, no slippage inference G05/07/10 | D1 candidato dichiarato nuovo; FX/real margin unsupported |

## 37 controlli esistenti: verifiche e alternative esplicite
G10 prova reale = browser built Next con sessione DB autentica sintetica e middleware CSRF reale; non Google OAuth vivo. Le altre prove sono precise suite di unit/integration/DOM precedenti, **non** dichiarate tutte già esercitate nel browser reale G10.

| ID | Percorso/prova | Stato del perimetro |
|---|---|---|
| U01 | Google auth tests + PG; browser seed session | Real Google exchange non provato |
| U02 | Refresh generation owner, DOM stale focus; real owner switch G10 | Pending G10 |
| U03 | Logout, revoked cookie direct API + DB G10 | Pending G10 |
| U04 | Uncertain write/verify session, G03 DOM | No replay automatico, real network-loss non in G10 |
| U05 | Close attempt/idempotency and archive intent, G03 DOM/PG | No duplicate; restore prior |
| U06 | Anonymous strategy/login route and gate G10; auth-proxy | Google exchange non effettuato |
| U07 | Strategy exact detail, selected owner, API read details, G10 | Pending E2E |
| U08 | Real 51 synthetic metadata list, 25/page, 2 clicks G10 | Pending E2E |
| U09 | Name and independent rename CAS G10; no input write | Pending real PG+browser |
| U10 | Rule catalog/select typed and route family G01/03/04 | Existing PASS |
| U11 | Typed pipeline no JSON; legacy fallback strict | Partial legacy/advanced data |
| U12 | Canonical engine new writes/old hash unaffected | Existing PASS |
| U13 | Append reason/immutable spec; bridge and PG | G10 regression |
| U14 | Inactive v1, idempotency, actual create G10 | Pending |
| U15 | Clone+append v2 CAS/replay, actual create G10 | Pending |
| U16 | Details, clone, diff, version hash exact | G10 actual old spec read |
| U17 | Version page limit1 + before_version_number actual G10 | API actual planned, not clicking >25 versions GUI |
| U18 | Correct pinned promoted version and retained run | G10 actual |
| U19 | Promotion reason audit | G10 actual |
| U20 | Promote one active CAS; old hashes/history | G10 actual+PG |
| U21 | Read-only active params native and exact version read | Existing DOM/PG; G10 |
| U22 | Quant synthetic save/owner DB record G10 | Pending |
| U23 | Provider type gate, no inappropriate IEX default, mocks | Live entitlement not verified |
| U24 | Bound UTC dates/calendar, invalid requests rejected before fetch | Unit/ASGI provider tests |
| U25 | Read-only preview/no run/raw, no provider call G10 | Disabled in G10; provider positive mocks |
| U26 | File JSON quant supplied synthetic authorized fixture G10 | Pending |
| U27 | JSON fallback changes reset rights, G03 DOM | No actual manual-edit browser G10 |
| U28 | Rights checkbox, false blocks, actual wizard/quant G10 | Declaration, not provider license |
| U29 | Caller historical quant result+digest retained G10 | Pending; not observed |
| U30 | Explicit UTC window/mapping and rights gates | Typed calendar provider/dataset limits, no live |
| U31 | Storage false rejected before fetch; positive mocked | Storage disabled pending rights |
| U32 | CSV wizard file/mapping/coverage/validate G10 | Pending |
| U33 | Typed wizard generates manifest; old JSON strict fallback | Partial quantitative/advanced data |
| U34 | Actual persisted pipeline run; wrong family negative | G10 |
| U35 | History detail and retained unchanged after archive restore G10 | Pending |
| U36 | Run page limit1 + signed cursor actual G10 | API actual planned, not >25 runs via GUI |
| U37 | Close details local only and focus G03/G10 | G10 actual |

## Nuovi controlli / inventario
Il registro XLSX mantiene tutte le 50 righe N originali e aggiunge G10 rename, compact replay, portfolio binding, sicurezza sessione e migrazioni. Nel sorgente sono presenti 74 dichiarazioni statiche di elemento button (8 monitoring, 4 wizard storico, 2 research, 28 client, 3 study, 10 advanced builder, 14 builder, 1 adaptive, 4 capital), non un totale di funzioni già collaudate. I componenti web concreti sono `client.tsx`, `builder.tsx`, `advanced-builder.tsx`, `historical-wizard.tsx`, `capital-panel.tsx`, `research-panel.tsx`, `study-panel.tsx`, `monitoring-panel.tsx`, `adaptive-panel.tsx`; i test DOM navigano azioni visibili e negative. I controlli dinamici (numero di filtri/gambe/fold) non hanno un singolo numero di pulsanti fisso: il registro enumera percorsi funzionali, non un conteggio ingannevole delle istanze DOM. G10 non pretende collaudare tutte le combinazioni dei campi, tutti i keyboard/device o ogni stato di rete. Una prova UI con mock e una DB reale non sono una prova E2E: il nuovo job separato usa vero database, vero proxy, cookie opaco e vera API, nessuna intercettazione. 
Criteri di rilascio: CI integrale su commit identico, prova Sol indipendente, verifica dei vincoli della migrazione e rollback, autorizzazione esplicita finale; eventuali blocchi sopra non devono diventare feature attive.

## Conteggi di riconciliazione (prima del gate, categorie esclusive)
- T54: 23 esiti tecnici già provati nel perimetro bounded, 7 tecnici/correzioni con percorso G10 aggiunto (inclusi T44/T48 con test ASGI e UI), 1 parziale con E2E G10, 1 nuova verifica G10; 21 parziali, 1 tecnicamente dormiente ma bloccato nell'operatività reale (T45). Totale 54; nessun PASS finale operativo assegnato.
- C15: 10 correzioni tecnicamente verificate nel perimetro corrente (C01/02/04/05/06/07/08/09/10/15), 3 con nuova chiusura G10 (C11/13/14), 2 parziali (C03/12). Residui specifici nella tabella.
- U37: 24 percorsi E2E/real API compresi nel nuovo harness (U02/03/06/07/08/09/13–22/26/28/29/32/34–37; le pagine versioni/run provate via richiesta reale, non pulsanti con >25 righe); 6 con prove precedenti mirate (U04/05/10/12/24/27); 6 parziali (U01/11/23/25/30/33); 1 feature storage bloccata (U31).
- N60: 25 percorsi G10 real E2E/PG o relative asserzioni di contratto (righe N del registro 3,6,18,19,20,22,23,27,29,30,31,32,34,43,47,49,51,52,53,54,55,56); 24 con prove tecniche precedenti o locali (righe 1,2,7,8,9,10,11,12,13,14,15,16,17,24,25,26,33,35,36,37,40,41,42,57); 10 parziali (righe 4,5,21,28,38,39,44,46,48,50, solo ambito dichiarato/fixture/dormant); 1 bloccato operativamente (N45.01, riga45). Nuove righe N58–60 per diagnostics OOS, metriche e child-env isolation. La classificazione G10 comprende solo il caso concreto del test, non tutte le varianti di ogni controllo. Non equivale a una CI verde.
- Il PASS finale del software dipende da CI/Sol e dalla separata autorizzazione di rilascio simulativo. I requisiti non disponibili (licenze/accesso/feed o sviluppo esplicitamente residuo) restano registrati; non diventano pieni PASS per il solo esito dei test.

### G10 seconda tranche
Correzione least privilege: il child API non eredita variabili TX_TEST_* o TX_MIGRATOR_DATABASE_URL; Web inoltre non riceve DSN runtime. Solo seed/verifier conservano DSN admin effimero. Guard Node 7/7. T44/48 ora implementati in modalità opzionale: gap avverso sul riferimento di apertura ipotetico OHLC (non altera barre, quote, mark reale del dato, nessuna BBO inventata) prima del veto gap/rischio; ritardo 1–4 aperture attese conserva candidato originale e scadenza, non sostituisce la selezione. Metriche di rendimenti confrontabili sul medesimo grid di chiusure, zero rate, annualizzazione esplicitamente dichiarata, prezzo benchmark primario, campione minimo tre rendimenti regolari completi, CAGR solo ≥365 giorni. Null per evidenza insufficiente. Configurazione sigillata prima dell’OOS, solo diagnostica successiva: il ranking, i fold e il risultato base precedenti restano identici. Motore e goldens 32/32, ASGI research 3/3, nuova UI/CI reale pendente. Nessun persist, no dati/ordini reali.
Altri residui tecnici non esterni: T11/12 D1 primary execution e resampling native; T41/43/47 registro longitudinale derivato con consenso e provenienza owner/replay; T54 ulteriori failure/recovery GUI. Da affrontare in tranche dedicate; non attribuirli a licenza se implementazione autonoma ancora possibile. Diritti provider/capture/physical purge/live collector/evaluator rimangono gate distinti.

### G10 D1 / derivazione, tranche successiva al checkpoint E2E
Motore supporta D1 di seduta dichiarata come primario, aperture dei trading_day espliciti, scadenze in minuti e stale mark senza inventare percorsi intraday; quote mancanti o bar tardive restano no-fill/unresolved. Source mapping target←lower originale, stesso simbolo/MIC/feed/valuta, no catene, overwrite o quote derivate; aggregazioni solo griglia completa e availability max componenti, missing non colmati; derivation dichiarata nel digest normalizzato/manifest, legacy senza mapping mantiene forma. Selezione nativa e azioni nel browser reale esteso, CI pending. Local focused 40 tests run 39 PASS/1 errore harness payload; correzione del singolo payload ASGI verificata 1/1; altri test invariati. Node derivation model 1/1, syntax. T41/43/47 retention derivata e T54 ulteriori negative ancora da affrontare. Nessuna licenza/capture, nuovo costo o deployment.

### G10 — T11/T12 e storico derivato T41/T43/T47
D1/internal resampling, base esatta 9714a40f62e53a59f127439b8130ab5f7d3c9898: CI51872582041 all 3 SUCCESS, Sol indipendente. API 463, MT5 16, scheduler 23 real PG18, Node44, typecheck/build, browser HTTPS reale Next→FastAPI session/CSRF/PG con aggregazione scelta D1 e capitale no-save, PG17 OpenAPI88/115. Nessuna modifica Railway.

Candidato successivo: la normale migrazione additiva 0015 conserva **solo aggregati derivati** e spec/impronte del modello offline, non righe mercato, raw import, quote, trade, ledger, segnali o provider. Explicit consent distinto da uso dati: server ricalcola da fixture o file personale già autorizzato; stesso idempotency key e request digest preservano replay immutabile. Owner/RLS/least privilege, CAS revisione/archivio e versione attiva quant al commit. Prima di aprire un OOS selezionato, registro separato append-only serializzato per owner con seal, range ns e overlap conservativo su simboli anche fra versioni/strategie/fonti; un tentativo fallito può lasciare solo registrazione. Non dimostra freschezza lifetime: anteprime non registrate, training precedente ed esami esterni restano ignoti. Non seleziona né modifica strategia/modello; nessuna inference. Report includes immutable model, aggregate phase metrics, study candidate hash/context validation window/score and scope digest; retained compact digest verificabile, original result/selection digests references, not complete replay dataset. Retention bounded 64 report +128 registrazioni owner, max64 KiB canonical projection, nessuna cancellazione fisica o revoca storage dichiarata. New user-facing save/list/detail and optional two-record same-scope descriptive context filtering; no ranking across overlapping runs. Separate rights checkbox off by default. Local 13 tests pure/previous ASGI +1 actual save ASGI +1 proxy PASS, no local real PG/TS build; exact CI and Sol required. 
Tests real PG: no-save/rights/owner/CSRF, request replay and archive/no-write/order, cross strategy overlap, immutable model/hash and no activation. Real HTTPS browser adds native save/list/detail and DB postconditions; legacy mock DOM retained. T54 residual GUI more-than-25 versions/runs and additional real network/device recovery still separately to verify. No provider, order, capture, deployment or new service.

Derived-history candidate v2: actual report keys return_pct and win_rate_pct (golden 1.0800%, 100%), currency, flat cycles, expectancy and reasons retained; optional T48 scalar aggregate diagnostics plus aggregate shock reports (no ledger or trace). Compact scope and selected spec use typed identities and digests, selected parameter metadata, not arbitrary serialized configurations; full original export is separate. App and SQL share exact nested JSON shape, bounded arrays/types/scalars, mandatory false observed/provider/calendar/activation flags, and same canonical SHA256 including compact summary; app rechecks on reads. SQL validates exact immutable-version symbols and registered UTC nanosecond interval/seal, refuses an already registered incomplete attempt (explicit new key with counted overlap); completed exact replay remains. Direct runtime EXECUTE negatives for forged nested raw, digest, symbols/interval, false rights, false freshness and incomplete same ID await real PG. Five focused pure/ASGI tests PASS incl golden metrics, actual save contract, shape mirror and read tamper. No production changes.

Derived-history v3 scope comparison integrity: retained scope digest is computed from the exact compact policy/spec-digest envelope, not nonretained raw config. App read and SQL independently recompute this hash; offline settings digest also binds retained settings. Resealed summary with changed compact policy digest or model settings but unchanged comparison digest fails. Targeted pure/ASGI projection tests included; direct SQL negative in disposable PG pending.

## G10 reconciliation checkpoint after derived history
**Authoritative latest technical evidence:** isolated head e7e46c840c2f434a88104818704cc28fcdd6c2db, CI51876775243 all3 SUCCESS, independently Sol. API 470/470 (actual PostgreSQL18 including normal 0015, exact compact hash/shape/model/owner/CAS/replay, pre-OOS overlap registration, direct runtime EXECUTE negatives for nested raw/digest/rights/symbol/bounds and incomplete TX003); MT5 16/16, scheduler 23/23, PG17 OpenAPI88 paths/115ops, web45/45, TypeScript/build, Chromium G03–G09 and full actual HTTPS browser + real PG including D1 source aggregation/capital no-save, chronological 2 explicit retained reports and context filter/comparison, one offline retained model, default rights denial, no-save and no activation, session/CSRF/owner/logout. Previous candidate notes above marked "pending" are superseded for precisely these tested paths. Normal 0015 tested only disposable PostgreSQL; no deployment or production migration.

**Next isolated T54 proof candidate:** actual pre-existing history of 26 distinct immutable versions and 26 genuine small synthetic backtests (computed by existing engine, seeded with existing DB EXECUTE functions under real disposable owner session/runtime role, exact first replay, no direct strategy_version/run INSERT). Browser displays first 25 then final item, no duplicate page entries, exact old version/run detail and hashes. Actual Web HTTPS pre-response network denial on one synthetic rename, no auto replay, explicit read/confirm recovery, DB name/revision and history unchanged; no mocked API, no real data, no production account. Local synthetic evaluator 26/26 and syntax PASS; actual CI/Sol pending. This tests deterministic transport-failure path, not every mobile-device/network/Google OAuth environment.

### Residuals explicitly not represented as final 54/54
- **T18/19/20**: closed OHLC volume/relative/prior denominator, session bar-VWAP approximation, BBO spread/size and dedicated quantitative formulas tested. True POC/footprint/depth/L2/3 and additional cross-feature quantitative builder composition still require implementation and, for real observations, authorized granular price/size/trade/depth/calibration inputs. No artificial book or probability.
- **T21/22/23/24/25/27/28**: point-in-time owner watchlist, scanner parity/filters, declared calendars including DST/overnight, mapping/split/FX availability contracts, source rights gate, bounded read-only provider adapter, user-file/synthetic news metadata tested. Worldwide official market universe/calendars, live batch scanner, provider/corporate actions/dividend/FX normalization integrated into all engines, actual authorized macro/news collector, durable source-specific entitlement/retention authority, and continuous MT5 bridge remain missing. Rights/entitlements and actual sources are external prerequisites; collectors/mapping/integration and fuller input UI are separately code-closable after scoped requirements. Existing three historical Alpaca GETs and local demo SDK verification do not establish full feed/license or capture.
- **T32/34/36**: single-currency, causally bounded simulated pre-fill risk caps/loss cooldown/drawdown/correlation and modeled quote/partial/no-fill/OHLC ambiguous intrabar, chronological multiasset aggregate tested. Continuous margin/liquidation model, explicit cross-currency normalized FX valuation and additional tick/depth path simulation are code/data extensions, not promised by the current bounded simulator. Real programmatic execution explicitly out of scope.
- **T41**: chronological train/validate/embargo/single sealed OOS, actual pre-OOS registration and retained immutable summaries now technical PASS in declared retrospective/synthetic scope. No claim independent lifetime holdout freshness (external use, unregistered preview/training, overlapping past exposure unknown); registry flags only registered overlap.
- **T43**: prior-fold context rank and owner-retained development context windows/scores, two-record same-scope descriptive comparison and filters verified. Cross-study longitudinal ranking from only prior registered comparable non-overlapping evidence, with sample sufficiency and stable source/cost scope, remains **code-closable**; current records must not be presented as automatically selecting best version for today's real regime.
- **T45/46/50/53**: dormant role/lease/CAS/consent/revocation/expiry/coherent alert/job/purge metadata tested, live dashboard reports truly inactive. Trusted observation collector/evaluator, live feed rights/clock/watermark, operational TTL/purge and real physical backups/WAL restore verification remain external/operational AND code gaps; no automatic jobs, raw data capture, actual alert production, physical erasure or external alert send.
- **T47**: offline deterministic score-only candidate model/calibration/validation/one OOS, drift/low-sample gate and owner-authorized immutable compact model/report/digests persisted, technical PASS in bounded offline scope. Actual observed forward, live model inference or auto activation unavailable and not claimed. Promotion must be explicitly manual after sufficient evidence, not driven by OOS/retrospective inferences.
- **T51**: scoped volatile V1 request-local cache TTL/cutoff/version/rights and parity tested; broader safe shared metric caching across advanced/quant/scanner remains code-closable, persistent provider cache prohibited absent rights.
- **T54**: all requirement IDs/current controls and new controls tracked. Actual browser authenticated with seeded opaque owner test session (not Google exchange), previous complete flows and current derived history proven; new pagination/network-failure probe pending CI. True external OAuth on the user account, official feeds/observed data and production migration/backup/restore remain separate actual checks; not every cross-browser/mobile/network scenario. No final operational PASS while partial/blocked rows remain.
- **C03 / U11/U33 / N26.03**: typed v1/v2 builder and native historical wizard generate manifest/hash; advanced/quant normalized inputs and legacy rule/backtest JSON fallback still exist. Broader typed import wizard/legacy forms are code-closable and not represented as complete.
- **C12 / U23/U25/U30/U31**: native scanner/news/calendar and dormant forward status, private read-only entitlement/mapping path; actual live provider rights and storage/capture remain separate, U31 blocked before fetch. **U01** new candidate real Google OAuth exchange not yet proved; actual disposable opaque authenticated session and auth tests verified. **U17/U36** direct real API pagination already proven, new GUI >25 proof awaits CI.

The blocked synthetic rename proof additionally requires one exact loopback POST observed by CDP, an inspector-blocked pre-response loading failure, no response, no second attempt through explicit history read/recovery and final disposable DB verification. It records only counts/status/failure categories, no request body, headers or credentials. Actual CI evidence remains required.

### G10-A — bounded code-closure candidate (not deployed)
T54 exact isolated checkpoint 60412515d81d5aa01ff89c629468acaa34d56cd0 / CI 51878470648 all three jobs SUCCESS, independent Sol. The actual HTTPS/browser/runtime PostgreSQL proof counted 25+1 immutable versions and 25+1 genuine retained canonical backtests (no duplicate, exact oldest detail/hash and replay), and exactly one CDP inspector-blocked pre-response synthetic rename POST, absent response, no second attempt through manual refresh/confirmation and final unchanged DB. That is a bounded technical proof of these controls, not live Google OAuth, restore or production verification.

**A candidate**: extend only caller-retrospective and server synthetic paths. Advanced catalog adds `trade_poc_price` (highest quantity per exact declared tick, ties lower), `trade_vwap_price`, `roll_trade_spread` (transaction sequence, negative covariance, contiguous fixed intervals only), `theil_sen_benchmark_beta` (N prior paired simple close returns), `benchmark_residual_zscore` (fit N prior paired returns before current, no fictitious variance or calibration). All fields typed, exact stream identities, timestamps and bounded work; existing metric definitions and version documents unchanged. Complete trade coverage is **declared**, not established by the app. A stream may include optional `trade_tape` with `tick`, `quantity_unit:"quantity"`, `trades:[{event_at,available_at,sequence,price,quantity}]`, `complete_intervals:[{start,end,complete_at}]`. Only exact grid coverage known by decision permits values; absent/late/mismatched units, empty/zero/unavailable data -> UNKNOWN. No inferred bids, L2/L3/aggressors or fill from tape. Synthetic fixtures opt-in only for these indicators, with explicit synthetic prices and quantities. Resampling does not fabricate tapes or quotes; supplied tape must belong to directly supplied exact stream. Study clipping removes future tape events and completeness; scanner and capital aggregate caps count tape rows. Explicitly verified source rights remain required for real feed. Prior score/probability/EV/Kelly/ES family still separate and requires labeled calibration/outcomes/costs. No false claim of arbitrarily composed calibrated model.

The advanced Reader cache stays entirely request-local, keyed by immutable indicator/ref and cutoff inside one input evidence scope; bounded 8192 entries and existing aggregate work cap, no cross-request/owner reuse, no raw persisted, cache-on/off value/trace parity. Dedicated quant/longitudinal shared compute not silently enabled.

**T24 native adjustment preview**: authenticated owner + CSRF, no save, typed input for source mapping MIC/symbol/ID/currency/tick/lot, raw closed OHLC quantity, known/valid timestamps, explicit action coverage through cutoff, split ratio, prior-reference cash dividend factor, delist, direct declared FX observations event/availability + max age. Mapping/tick/lot invalid -> reject; insufficient coverage/FX missing/late/stale/conflicting -> unknown and no conversion; no future action/FX application. Return raw unchanged and explicitly research-only split adjusted prices/quantity, dividend-adjusted research close and equivalent converted price, evidence digest. Does not adjust executable quotes, positions, portfolio cash flows, confirm legal calendar/source identity or certify total return. Actual data-provider mapping and portfolio FX/continuous risk are separate tranche B. No activation, provider fetch, migrations or costs.

A-v2 review corrections: a provided tape now requires `price_basis:"same_raw_trade_ohlcv"`, with exact reconstructed first/max/min/last prices against each same-stream raw bar, and exact quantity sum when the bar provides quantity; tick grid enforced. Missing/late raw bar is checked before inspecting any OHLC/volume, contradiction or empty complete interval produces UNKNOWN, not a pass. No different price basis is silently reconciled. A single effective-evidence helper masks all bars' volume and tapes when bar units are unknown, and removes quote sizes when their explicit unit is unknown, before capital signal evaluation and its reader, study and scanner (scanner has no independent quote-size override). Capital source and effective hashes both bound when units are masked; source provenance remains intact. Legacy known-quantity paths retain the previous document shape and calculations. A historical unknown-unit run from the old defective candidate remains immutable/readable; an old conflicting idempotency key cannot silently overwrite it; re-analysis uses a new explicit key. This incomplete candidate was never deployed.

### G10-B — optional declared FX and short maintenance simulation candidate
A checkpoint independently attested Sol: exact 55d912642533c36af19e5f3c4fcf5e7a5d8ccbd6, CI 51881687435, API483/483 PG18, MT516, scheduler23, PG17 OpenAPI, TS/build and actual HTTPS PG corporate-action + native POC assertions. No deployment.

B extends the same retrospective portfolio engine with an **optional, transient** `research_extension` in portfolio policy. It requires explicit declared evidence rights, direct pair from exact traded currency to ledger currency, event time and availability <= cutoff, bounded age, no cross-pair chaining, no conversion from missing/stale/ambiguous rates. Cash, fees, gross exposure, position marks, risk-cap and estimated stop sizing use base currency; entry collateral and allocated entry fee locked in base currency. Realized net is the difference of exit and entry converted local notional, with the allocated entry and exit base fees, thus includes currency variation. Local stop/target/tick/lot remain local. FX rate is the caller's single effective-rate assumption, without extra FX spread/fee/interest; it is not verified broker FX. Correlation uses matched completed base-currency returns only, abstains on missing rates. FX receipt events are bounded and evaluated chronologically; an observation available exactly at exclusive end does not enter final valuation. Rate and source/dates are shown for actual hypothetical fills; equity can be unknown. Manifest contains evidence digest, source, age/maintenance policy and count, no raw persisted FX tape; B is **preview only**, no extended retained-run route, no live data or automatic conversions.

Optional maintenance short % of marked gross short exposure is checked at declared close/open/FX receipt events, not continuous live market surveillance. If known portfolio equity < requirement, all open shorts become maintenance pending, new entries gated. The engine triggers a *simulated* exit only on subsequent eligible close/quote, not same event or backdated; insufficient FX/volume/size or missing/late mark remains pending/unresolved. Existing stop can exit sooner under explicit stop policy, no fictional liquidity or recovery. No long leverage, interest/funding or verified margin agreement, no real orders. Maintenance events/log are diagnostic only. This is separate from original entry veto and single-currency mode: old request shape and four exact prior A-v2 canonical simulation hashes tested unchanged when extension absent. New native UI controls permit different-currency legs only when enabled, explicit source/time/rates/age/rights, clear rates on changing reference currency rather than relabel them, and explain no-store; existing study does not consume this extension. Multiasset derived history/ranking/retention separate tranche C. Real source rights and actual observed feed remain blocked. 

B-v2 independent-review correction: if an FX receipt triggers maintenance between candle boundaries, liquidation cannot use any earlier quote or the containing OHLC open/high/low/volume. Quote mode requires event AND availability strictly later than trigger, eligible age/size/non-reuse; OHLC mode waits for a complete bar whose start is >= trigger and uses its declared close and volume only. Missing evidence remains pending/unresolved. Every hypothetical liquidation fill starts the existing configured portfolio cooldown and prevents a new signal/entry at that event. A deterministic intrabar EUR short golden (8 units, event 00:01:30, equity 760 vs requirement 1040) rejects old 00:01:05 quote and waits for 00:02:48/54 receipt at 00:03, or full post-trigger bar; no replay/re-entry, partial/missing stays explicit. Mixed provenance is distinct: even if all candles are synthetic, supplied FX makes overall synthetic=false, candles_all_synthetic=true, FX source caller-declared and mixed_evidence=true. No-extension old outputs remain byte-contract equal.
