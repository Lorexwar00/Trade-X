# Trade-X — specifica prodotto V1/V2

Stato: specifica di lavoro. Le decisioni etichettate “ratificata” provengono dall’utente; le altre sono proposte da convalidare prima del mandato di sviluppo. Aggiornata: 15 novembre 2026.

## Visione e confini
Trade-X aiuta un trader individuale a capire il contesto, organizzare il proprio lavoro e valutare il proprio metodo su crypto, forex, azioni e materie prime.

**Ratificato per V1:** web app browser-based fruita via sito web; non app mobile nativa. Con UX-2 i flussi principali sono utilizzabili da desktop e da browser mobile (desktop-first); app nativa e sincronizzazione offline sono differite. Analisi e controllo senza invio ordini; account individuale; supporto acquisizione manuale, CSV e API in sola lettura quando disponibili; collegamento tra contesto, grafici, journal, rischio e valutazione strategica con backtest, forward test e KPI. Segmento guida della beta: trader discrezionale individuale multi-asset. Per la beta, dati di trading manuali/CSV, senza feed mercato a pagamento né ricerca strumenti su master catalog esterni.

**Escluso V1:** chat/AI/agenti/RAG e trasmissione ordini. **V2 candidata:** capacità AI e possibile integrazione di execution solo dopo specifiche e approvazioni dedicate. Nessuna funzione V2 appare come attiva in V1.

**Primo pilot ratificato (G0-12, 14 novembre 2026):** accesso/onboarding; conto e operazioni manuali/CSV; Journal; import OHLCV solo entro diritti/retention approvati; watchlist, Panoramica, Performance, Risk, Strategy Lab, export controllato; ciclo GeoCase manuale completo con what-if, outcome e post-mortem. La ratifica del perimetro non supera i gate tecnici, privacy o diritti né abilita feed automatici o API broker. G0-13 consente termini rolling/CFD inseriti dall'utente nei profili Strategy Lab con indicazione persistente “assunzioni non verificate rispetto al broker”; i profili incompleti non eseguono run.

## Utente e necessità
Utente primario ratificato per interviste e design della beta: trader discrezionale individuale multi-asset che usa broker/exchange differenti e vuole consolidare operazioni, ragionamento, rischio e performance. Bisogno e priorità restano da validare con interviste; sistematici, principianti e altri profili sono segmenti secondari da esplorare.

Bisogni: vedere cosa succede con fonti e orari; collocare eventi nel contesto senza causalità inventata; confrontare piano e risultato; capire se una strategia mantiene qualità fuori dal periodo di calibrazione; controllare rischio e disciplina.

## Matrice capacità per classe di strumento — proposta di chiarezza UX
La parola “multi-asset” descrive il perimetro di registrazione/ricerca, non implica che ogni classe abbia calcolo Trade-X disponibile. Qualunque funzione che usa dati di mercato resta subordinata a diritti, qualità, copertura e freschezza verificati.

| Classe | Registrazione manuale/journal | Grafico V1 | P&L calcolato su conto V1 | Strategy Lab V1 |
|---|---|---|---|---|
| Azioni | Sì | Solo OHLCV utente autorizzato | Sì, per strumenti e valute supportati | Sì, stessi prerequisiti dati/costi |
| Crypto spot | Sì | Solo OHLCV utente autorizzato | Sì, spot supportato | Sì, stessi prerequisiti dati/costi |
| FX deliverable/spot finanziato | Sì | Solo OHLCV utente autorizzato | Sì, cash leg e FIFO analytics quando i dati bastano | Sì, motore funded dedicato |
| FX rolling spot a margine | Sì, record sorgente | Solo OHLCV utente autorizzato | No: importo sorgente/broker-reported, senza ricalcolo Trade-X | Sì, motore separato, solo dopo termini, costi, margin/closeout, fixture e runner approvati |
| FX CFD | Sì, record sorgente | Solo OHLCV utente autorizzato | No: importo sorgente/broker-reported, senza ricalcolo Trade-X | Sì, motore separato e gated come sopra |
| Materie prime/futures e altri derivati | Sì, come record sorgente/manuale | Solo OHLCV utente autorizzato, senza supporto contratto/roll implicito | No nel perimetro calcolato V1 | No; futures e altri derivati differiti |

Una riga/journal importata non certifica la correttezza del modello economico. UI, API e report devono esporre `source_reported`, `calculated`, `unsupported` o `partial`; non aggregare le classi senza unità, contratto, FX, fees e denominatori compatibili. “Contesto multi-asset” non significa feed o prezzi automatici.

## Navigazione proposta
1. Panoramica
2. Workspace
3. Mercati e watchlist
4. Contesto
5. Conti e operazioni
6. Journal
7. Performance
8. Rischio
9. Strategy Lab
10. Notifiche e report
11. Profilo e impostazioni

La navigazione può essere raggruppata in “Mercati”, “Il mio trading”, “Strategie” e “Workspace”; disposizione UI da validare su prototipo. Lingua UI del primo pilot ratificata: italiano `it-IT`.

Gerarchia schermate, layout, responsive e acceptance UX/accessibilità sono proposti in [`UX_UI_SPEC.md`](UX_UI_SPEC.md); palette e stile non sono approvati.

## Mappa pagine e requisiti
| Pagina | Contenuto/funzioni V1 | Criterio di accettazione essenziale |
|---|---|---|
| Onboarding/profilo | Nome, mercati preferiti, esperienza/stile facoltativi, locale e fuso, valuta preferita di visualizzazione, preferenze privacy. | Setup saltabile/riprendibile; nessuna informazione facoltativa bloccante; UI pilot `it-IT`; distinguere lingua UI, locale di formattazione, timezone, currency conto e run base; spiegare formati e conversioni. |
| Panoramica | Periodo scelto; P&L e attività dai dati utente; rischio; promemoria e ContextEntry inseriti dall'utente; note e stato di import/connessioni read-only approvate, se presenti; scorciatoie. | Ogni card definisce periodo, unità, fonte, freschezza e azione; nascondere o marcare card non calcolabili; niente numeri fittizi. Beta senza card di calendario/news/feed automatici né prompt a collegare provider; nessun evento futuro se non creato dall'utente. |
| Workspace | Routine, checklist, agenda e obiettivi proposti; personalizzazione layout/widget. | L’utente può aggiungere/completare/archiviare voci; gli obiettivi non vengono interpretati come raccomandazioni finanziarie. |
| Mercati | Ricerca e disambiguazione strumento (asset class, venue, valuta), watchlist, grafici e indicatori deterministici su OHLCV autorizzato. | Beta senza feed pagati o master search esterno: catalogo privato creato manualmente o da mapping confermati. Preview OHLCV volatile client-side; invio, persistenza e uso solo dopo clearance dei diritti per lo scope richiesto e retention approvata. Ambiguità venue/pair/valuta blocca consolidamento. Fonte/venue/timezone/intervallo/copertura visibili; nessuna quotazione inventata. Vedi `MERCATI_CONTESTO_BETA.md`. |
| Contesto e ciclo d'intelligence | V1: casi manuali con fonte/claim distinti dall'interpretazione, classificazione scelta dall'utente, ipotesi cross-market condizionali e collegamento separato a snapshot/esposizioni portfolio; aspettativa congelata, osservazione outcome e post-mortem richiesto per completare il ciclo. Il post-mortem può chiudersi con `reason_unknown`, `not_observed` o `not_verifiable`, senza causa inventata. What-if numerico manuale sullo snapshot portfolio ratificato. | Mostrare mercato e impatto personale distinti; nessun mapping causale automatico, previsione o raccomandazione. Il what-if usa shock inseriti dall'utente e non muta ledger, RiskPolicy o StrategyRun. Dati versionati e confronto atteso/osservato comparabile. Nessuna AI/feed automatico V1. Dettagli in `GEOPOLITICAL_INTELLIGENCE_LIFECYCLE.md`. |
| Conti | Creazione manuale, base valuta, broker/exchange descrittivo; stato integrazione read-only; saldo iniziale, depositi/prelievi. | Segnalare valuta, origine, data di sincronizzazione e saldi ignoti; il connettore non richiede permessi di trading. |
| Import operazioni | Manuale, CSV con mappatura campi/anteprima e API read-only compatibili. | Import idempotente, deduplica spiegabile, righe valide/scartate con motivo, conferma prima del commit, annullamento o correzione tracciabili. |
| Operazioni | Elenco e dettaglio di posizioni/esecuzioni, aperte/chiuse, side, strumento, quantità, prezzo, timestamp, costi, valuta, conto, strategia. | Validazione semantica, distinzione esecuzioni e trade aggregato; cronologia origine/modifica; dati mancanti non diventano zero. |
| Journal | Nota libera o template (piano, tesi, contesto, emozione, regole seguite, review); collegamento a trade/strategia; tag/allegati opzionali. | Ricerca e filtri; bozza/errore di salvataggio recuperabili; allegati e retention soggetti a limiti visibili. |
| Performance | P&L/metriche per conto, strumento e valuta quando supportati; win rate, expectancy, profit factor, curva equity e drawdown soltanto se prerequisiti completi; filtri per conto/strumento/strategia/periodo. | Definizioni, fonte, metodo lot-matching e campione esposti; distinguere provider-reported/calculated, realizzato/non realizzato e fee; FX as-of visibile. Senza equity/cash-flow/FX completi non mostrare portfolio return consolidato. |
| Rischio | Esposizione, concentrazione, leva se nota, perdita osservata, limiti e avvisi configurabili; dati e stato di copertura sempre collegati a fonte/mark. Il what-if quantitativo manuale è ratificato nel solo flusso GeoCase su uno snapshot portfolio selezionato. | Definire cosa è misurabile con dati disponibili; calcoli mostrano prezzo/FX/time/source e ipotesi; alert non equivale a blocco broker. Le associazioni geopolitiche sono scelte dall'utente e non dimostrano causalità; nessun dato stale è presentato come rischio corrente. Uno stress-test di rischio generale distinto dal GeoCase richiede decisione separata. |
| Strategy Lab | Scripting configurabile semplice e testuale in stile Pine, portafoglio multi-strumento e tre modalità strategiche ratificati, una sola per run. G0-9 ratifica tre model type FX separati: deliverable spot funded, rolling spot a margine e FX CFD; G0-11 ne consente la composizione per strumento nello stesso run, mantenendo motori/contract profile/contabilità separati. G0-10 ratifica long/short e target notional esplicito per i due motori a margine. G0-13 consente termini inseriti dall'utente per profili FX margin/CFD, etichettati `user_declared_unverified` e mai “broker-accurate”; dati OHLCV/FX restano soggetti a diritti autonomi. | Manifest immutabile espone modalità strategica, binding model type/engine/contratto, target currency e provenienza del profilo per ogni strumento; nessun motore o ledger FX confuso. Nessun network/filesystem/credential/orders. Forward manuale e mai contaminato dall'esposizione. KPI incompleti `partial`/`n/a`; valuta target canonica per profile version è proposta tecnica; caps, collateral, closeout, costi, aggregate semantics e fixture mista restano gate prima di eseguire FX margin/CFD. Vedi `STRATEGY_DSL.md` e `STRATEGY_FX_MARGIN_CFD.md`. |
| Notifiche/report | Alert rischio e stato fonti/run; riepiloghi ed export. Canali da scegliere. | Preferenze e soglie esplicite; consegna/stato/errori; export selettivo e leggibile; nessun invio involontario di dati sensibili. |
| Impostazioni | Sicurezza, preferenze, connessioni, export/cancellazione dati, sessioni. | Revoca connessione, esportazione e cancellazione con conferma; audit e tempi di retention definiti. |

## Flussi end-to-end
### 0. Accesso e recupero
Durante implementazione e pilot il rollout è controllato: invito valido → verifica/login tramite provider approvato → onboarding facoltativo → Home, per il responsabile e al massimo un tester. La registrazione self-service aperta è la modalità prevista per il prodotto; il codice V1 deve supportarla come modalità server-side separata, chiusa per default e attivabile dal responsabile dopo i gate auth/provider, recovery, anti-abuso, supporto, privacy e security. Errori login/invito/registrazione/provider non enumerano account; session expiry/revocation blocca dati e mutazioni. Il draft non salvato viene conservato solo in memoria di pagina quando sicuro, altrimenti lo stato non salvato è dichiarato. Non salvare token, segreti o note finanziarie in storage browser non protetto.

### A. Avvio e primo dato
Invito → verifica/login → onboarding facoltativo → conto manuale → import CSV o inserimento manuale → preview e mapping → deduplica/validazione → conferma → Journal e review. API read-only sono condizionali a provider/permessi verificati e non sono prerequisito del pilot. Errori import non devono lasciare stato parziale ambiguo. Regole di conti, fills, cash movement, deduplica e riconciliazione in [`CONTABILITA_IMPORT.md`](CONTABILITA_IMPORT.md).

### B. Contesto di mercato
Ricerca → disambiguazione strumento → aggiunta watchlist → eventuale selezione di OHLCV dopo clearance diritti/retention con source/coverage → creazione voce contesto manuale con categoria, URL e publisher dichiarati, event time e publish time → associazione facoltativa a strumento/dataset → confronto descrittivo su finestre scelte → nota personale o link a journal/strategia. Se la fonte non è stata verificata dal sistema, l'UI lo dichiara. I dati mantengono timestamp e unità originali; il confronto non dimostra causalità.

### C. Review trade
Trade chiuso/importato → dettaglio esecuzioni e costi → annota piano ed emozioni → confronto con regole dichiarate → performance aggiornata → revisione periodica per pattern. Descrivere correlazioni come osservazioni, non come causalità.

### D. Strategia e qualità nel tempo
Definisci strategia → salva versione → specifica strumenti, regole, timeframe e gestione rischio → seleziona dataset/periodo/costi → controllo qualità dati → backtest in-sample → congelamento regole/versione → forward test cronologico → serie storica KPI → annota decisioni/variazioni → nuova versione se cambiano le regole. Le modifiche non riscrivono risultati storici.

### E. Data/API provider
Seleziona provider approvato → autorizzazione limitata read-only → verifica accesso e scope → import con origine/timestamp → riconcilia differenze → stato aggiornato/obsoleto/errore → revoca token. Nessuna API con capacità ordine viene abilitata nel perimetro V1.

## Stati e comportamento globale
- Loading: scheletro/indicatore, mantenere contesto e non suggerire falsamente che i dati sono aggiornati.
- Empty: spiegazione e prossimo passo concreto (crea conto, importa CSV, aggiungi simbolo).
- Error: messaggio comprensibile, codice/correlation ID per supporto, retry sicuro e dati già salvati preservati.
- Partial/stale: badge con fonte e ultimo aggiornamento; l’utente può filtrare o aggiornare; non mescolare silenziosamente valute/tempi.
- Success: timestamp, fonte e azioni successive.
- Online-only pilot: nessuna cache privata mostrata come corrente, nessuna mutazione accodata e nessuna sync offline; alla perdita rete spiegare cosa è stato salvato. I draft restano solo in memoria pagina quando sicuro. Supporto offline/sync richiede un progetto e valutazione diritti/privacy successivi.
- Accessibilità: tastiera, focus, label, contrasto, form error associato ai campi e responsive desktop/tablet/mobile.

## KPI Strategy Lab: KPI core ratificati, formule da specificare
I KPI core ratificati sono P&L netto solo realizzato, max drawdown mark-to-market core, max drawdown su equity realizzata secondario, trade count, expectancy e profit factor. Ogni indicatore va definito su equity curve o trade, con convenzione, valuta, frequenza, costi e versione formula. Metriche non core candidate: rendimento/CAGR, volatilità, Sharpe/Sortino, win rate, payoff ratio, turnover/esposizione e stabilità a finestre/regimi. Per ciascun valore: sample size, missing data, periodo, benchmark, annualizzazione e limiti visibili. Soglie e benchmark non sono ratificati.

Backtest/forward test deve supportare walk-forward solo dopo specifica rigorosa: separazione temporale, parametri congelati, nessun leakage, costi/slippage, survivorship/corporate actions dove disponibili, gestione timezone/market sessions e riproducibilità del motore. Un forward test simulato resta distinto da live tracking di trade reali.

La baseline tecnica `tx-evaluation-v1` di formule, protocollo temporale, stati e acceptance è in [`STRATEGY_EVALUATION.md`](STRATEGY_EVALUATION.md). Le cinque famiglie KPI core sono ratificate; il drawdown ha due viste distinte (MTM core e realizzato secondario), perciò la scorecard presenta sei valori quando entrambe sono calcolabili. Restano metriche secondarie non core, golden fixture eseguibili e soglie/periodicità che non sono state approvate come regole universali.

Performance di conto, conversioni, esposizione e policy alert sono specificate in [`RISK_PERFORMANCE.md`](RISK_PERFORMANCE.md). RISK-PILOT-01 ratifica nel pilot misure descrittive e alert in-app opt-in su soglie personali di perdita netta realizzata giornaliera/settimanale ed esposizione lorda con mark/FX freschi. Formula/time boundary e valori scelti dal singolo trader restano espliciti; nessun default, consiglio o blocco. Non consolidare valute o chiamare “attuale” un dato stale.

Routine personali, eventi di notifica, consegne, report e relativi stati sono dettagliati in [`WORKSPACE_NOTIFICHE_REPORT.md`](WORKSPACE_NOTIFICHE_REPORT.md). Canali e frequenze restano aperti.

## Entità di prodotto iniziali
User, Profile (`ui_language`, `format_locale`, timezone, `profile_display_currency`), `OnboardingProgress`, Account (`account_base_currency`), AccountConnection, ImportJob, ImportRow, MarketDataset, Instrument (`instrument_quote_currency`), Venue, Watchlist, MarketDataSource, MarketBar, ExternalEvent, ContextEntry, PersonalReminder, Trade, Execution/Fill per attività reale, `EvaluationFill`/`EvaluationLedgerEntry` separati per simulazioni, Fee, JournalEntry (revision/ETag), Attachment, Tag, Strategy, StrategyVersion (DSL source, canonical AST/parser version), StrategyCompositionVersion/Binding (modalità e mapping immutabile per run), EvaluationRun (`run_base_currency`), DatasetSnapshot, KPIResult, RiskPolicy, AlertRule, AlertEvent, Report, AuditEvent. Ogni record utente appartiene a user_id; import e calcoli conservano provenance. Denaro e quantità in decimal; timezone IANA per preferenza, timestamp UTC in storage. `ExternalEvent` è un oggetto fonte/entitlement; `ContextEntry`, reminder e annotazioni sono privati dell'utente. Link inseriti manualmente hanno stato `user_provided_unverified`.

## Fuori perimetro V1
Esecuzione ordini, copy trading/social condiviso, consulenza o segnali finanziari, ottimizzazione auto-parametri, AI/RAG/agenti, news causal analysis, copertura “tutti i broker/mercati” garantita senza proof provider, e intraday/live quando licenza o freschezza non sono verificate.

## Validazioni, dettagli residui e gate

### Validazioni di prototipo e ambito dati
1. **Universo eseguibile nel primo pilot:** il perimetro generale multi-asset è ratificato, ma non implica copertura universale. La shortlist di strumenti/venue/timeframe sarà proposta tecnicamente dopo verifica di almeno un dataset OHLCV autorizzato; è un gate di attivazione, non una ratifica prodotto pendente.
2. **Navigazione responsive:** la gerarchia top-level è ratificata in `ROUTE_INVENTORY.md`; il prototipo deve validare usabilità, label, breakpoint e priorità mobile. App nativa e sync offline sono fuori dal pilot.

### Implementazione e verifiche tecniche successive
1. DSL e indicatori: baseline `tx-strategy-dsl-v1`/`tx-indicators-v1` descritta in `STRATEGY_DSL.md`; restano parser, error handling/runtime limits della sandbox e golden fixture eseguibili.
2. KPI Strategy Lab: baseline `tx-evaluation-v1` descritta in `STRATEGY_EVALUATION.md`; restano calcolo indipendente delle fixture, freshness per binding/dataset e verifica nel runner.
3. FX Strategy Lab: baseline `tx-fx-margin-v1` in `STRATEGY_FX_MARGIN_CFD.md`; termini concreti sono input versionati per binding, e golden/runtime/isolation restano gate.
4. Campi base per conto, trade/fill, cash, import, Journal e report sono specificati nei documenti di dominio referenziati; vanno materializzati in schema/API e verificati con golden fixture durante lo sviluppo.

### Gate operativi che bloccano l'abilitazione del pilot, non la progettazione
- Assegnare formalmente un rights reviewer e un sostituto; approvare almeno un dataset OHLCV e i suoi scope (chart/compute/backtest/export) e retention. Nessun ruolo è presunto; la shortlist non può essere congelata come supportata prima di questo passaggio.
- Auth provider, hosting/regione, processor, retention e costi vanno scelti e verificati prima di persistere dati reali o aprire il pilot; proposta Railway non significa verifica di isolamento, prezzo o idoneità.
- Security/privacy/legal review, restore/incident drill e runner isolato richiedono evidenze sul servizio e sullo SHA effettivi.

### Funzioni differite
- **Dopo il prototipo:** valutare fonti macro/news automatiche gratuite o a pagamento, lingue e budget/licenze; beta solo con ContextEntry manuali e link dichiarati dall'utente.
- Email/push non sono attivi nel primo pilot; Risk resta in-app opt-in come ratificato. Pricing/WTP richiede discovery.
- Baseline AI/GeoCase V2 ratificata il 16 novembre in `PROPOSTA_V2_ASSISTENZA_E_GOVERNANCE.md`; implementazione, provider, diritti, privacy, eval, costi e ingestione restano gated e non autorizzati. Le learning proposal versionate sono incluse come assistenza revisionata; auto-apprendimento ed execution restano esclusi salvo decisioni distinte.

## V2
AI solo con fonti citabili, output tracciabile, limiti e controlli separati dal motore deterministico. Execution non è automaticamente inclusa in V2: richiede decisione dedicata, threat model, permessi, conferma umana, kill switch, idempotenza, riconciliazione e revisione legale/compliance.



