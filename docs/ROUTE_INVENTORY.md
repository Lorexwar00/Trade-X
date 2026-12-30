# Trade-X — inventario di route e schermate

Stato: **gerarchia di navigazione ratificata dall'utente il 16 novembre 2026**. G0-12, G0-14 e UX-2 fissano perimetro pilot, rollout iniziale controllato, registrazione aperta prevista nel prodotto e web app responsive desktop-first. La gerarchia seguente definisce pagine, flussi, gate e acceptance; affinamento delle label/usabilità dopo prototipo è consentito senza ampliare capability.

## Gerarchia di navigazione ratificata

Menu principale desktop e mobile, **ratificato**:

1. **Panoramica** — sintesi personale, stato dati e attività recenti.
2. **Workspace** — attività e appunti di lavoro.
3. **Mercati** — watchlist, strumenti, grafici e dataset autorizzati.
4. **Contesto** — GeoCase, fonti, ipotesi, snapshot, outcome e post-mortem.
5. **Il mio trading** — Conti, Operazioni, Importazioni, Journal.
6. **Analisi** — Performance, Rischio, Strategy Lab, Report.

Area secondaria **Impostazioni**: Profilo, Connessioni, Notifiche e Privacy. Su mobile il menu diventa una navigazione compatta accessibile, mantenendo le stesse route e i gate server-side. Gli elementi condizionati restano visibili con stato/azione spiegati, non fingono dati o provider attivi. La gerarchia di primo livello è ratificata; il prototipo può affinare label e usabilità senza cambiare capability, route ID o confini di accesso.

## Regole globali

- Il laboratorio statico `/lab/index.html` (sorgenti in `apps/web/public/lab/`) non è una route canonica V1: lavora solo in locale sul browser, non chiama API e non contiene dati personali. La radice `/` lo apre; l'anteprima resta su `/preview/*`.
- La preview di sviluppo può esporre le schermate statiche sotto `/preview/*` per revisione navigabile. Queste URL non sono route canoniche V1, non chiamano API, non contengono dati personali/finanziari e non sostituiscono `/app/*`. In assenza di sessione server verificata, `/app` e tutte le sottoroute devono restare non accessibili.
- Le schermate `/access/*` non mostrano dati finanziari/account. Nel rollout iniziale il signup resta chiuso e un invito valido avvia il provider; `/access/registrati` è predisposta ma disponibile soltanto quando la modalità server-side è `open` e i relativi gate sono PASS.
- Tutte le schermate `/app/*` richiedono sessione valida e controllo server-side owner-scoped, anche su deep link, job ID e export.
- Navigazione e route non autorizzano un'operazione: le API verificano permessi, stato e rights gate ad ogni richiesta.
- Le route non sono disponibili offline; durante perdita di rete nessuna cache privata viene mostrata come corrente e nessuna mutazione viene accodata.
- I gruppi della tabella seguono la gerarchia top-level ratificata; label e usabilità delle sotto-voci si verificano con il prototipo. La preview locale può usare label provvisorie senza cambiare le route canoniche.

## Schermate

| Route ID | Route candidata | Label italiana proposta | Gruppo menu ratificato | Stato pilot | Boundary/prerequisito principale |
|---|---|---|---|---|---|
| `access.login` | `/access/login` | Accedi | Accesso | Incluso | Login OIDC soltanto per principal esistente/attivo; `POST /api/v1/access/login-attempts` non riceve email/username e non rivela se l'account esiste; issuer approvato prima dell'attivazione |
| `access.invitation` | `/access/invito` | Accetta invito | Accesso | Incluso | Invito valido e non revocato; provider verifica identità |
| `access.registration` | `/access/registrati` | Crea account | Accesso | Predisposta, visibile solo con `enrollment_mode=open` | `POST /api/v1/access/registration-attempts`; nessun invito/email/password richiesti da Trade-X; subject OIDC validato; mode chiuso non crea attempt/account |
| `access.callback` | `/access/callback` | Verifica accesso | Accesso | Incluso, non navigazione | Callback `/_auth/callback` same-origin; verifica code/PKCE/state/nonce/issuer/audience; cookie result distingue login app da pre-enrollment invito |
| `app.overview` | `/app` | Panoramica | Panoramica | Incluso | Sessione; niente valori sostitutivi o record demo |
| `app.workspace` | `/app/workspace` | Workspace | Workspace | Incluso, contenuto iniziale vuoto | Sessione; entry manuali dell'utente |
| `market.watchlist` | `/app/mercati` | Watchlist | Mercati | Incluso | Strumenti inseriti/disambiguati manualmente |
| `market.instrument` | `/app/mercati/strumenti/:instrumentId` | Strumento e grafico | Mercati | Condizionato | Identità strumento; dataset/diritti per il grafico |
| `market.datasets` | `/app/mercati/dataset` | Dataset | Mercati | Condizionato | Preview CSV locale; parent metadata-only può essere creato prima dei diritti; dopo clearance `receive/store` carica revisioni CSV con ETag (`pending_rights` non servite); commit con ETag + `revision_id` e polling; lettura soltanto su `cleared` dopo verifica rights scope d'uso/retention |
| `context.inbox` | `/app/contesto` | Contesto | Contesto | Incluso | Record manuali; fonti/claim con stato di verifica esplicito |
| `context.case` | `/app/contesto/casi/:caseId` | GeoCase | Contesto | Incluso, what-if quantitativo condizionato | Claim, snapshot congelato; mark/FX autorizzati e freschi per calcolo |
| `account.list` | `/app/conti` | Conti | Il mio trading | Incluso | Sessione e schema account individuale |
| `account.operations` | `/app/operazioni` | Operazioni | Il mio trading | Incluso | Import manuale/CSV; regole accounting e idempotenza |
| `account.import` | `/app/import/:jobId` | Importazioni | Il mio trading | Incluso | Preview prima di commit; job owner-scoped |
| `journal.list` | `/app/journal` | Journal | Il mio trading | Incluso | Spazio privato owner-scoped |
| `journal.entry` | `/app/journal/:entryId` | Nota Journal | Il mio trading | Incluso | Conflitto revisione gestito; testo personale non esposto nei log |
| `performance.overview` | `/app/performance` | Performance | Analisi | Incluso, KPI condizionati | Ledger/currency/data sufficiente; formulas versionate |
| `risk.overview` | `/app/rischio` | Rischio | Analisi | Incluso, alert condizionati | Soglie user-defined, opt-in; freshness mark/FX e acceptance Risk |
| `strategy.list` | `/app/strategie` | Strategy Lab | Analisi | Incluso | Nessun run senza DSL/engine/dataset/runner gates |
| `strategy.version` | `/app/strategie/:strategyId` | Editor e versione | Analisi | Incluso | Versione immutabile; DSL limitata, senza codice arbitrario |
| `strategy.run` | `/app/run/:runId` | Run e valutazione | Analisi | Incluso, esecuzione condizionata | Dataset autorizzato, golden fixtures, runner isolato, privacy/security PASS |
| `notifications.inbox` | `/app/notifiche` | Notifiche | Impostazioni | Incluso, solo eventi supportati | Opt-in e policy del canale; Risk solo in-app |
| `reports.list` | `/app/report` | Report | Analisi | Incluso, export controllato | Scope, retention, expiry e rights verificati |
| `profile.preferences` | `/app/profilo` | Profilo | Impostazioni | Incluso | Preferenze lingua/locale/timezone/currency separate |
| `connections.list` | `/app/connessioni` | Connessioni | Impostazioni | Schermata predisposta; provider non selezionato | Disabled/empty esplicito, nessun connector reale presunto |
| `privacy.export` | `/app/privacy/esporta` | Esporta dati | Impostazioni | Incluso con gate | Scopo consentito, report di esclusioni e link a scadenza |
| `privacy.delete` | `/app/privacy/cancella` | Cancella dati | Impostazioni | Predisposto, operazione gated | Conferma, retention legale e prova purge prima di dichiarare completato; dopo revoca sessione, stato job consultabile via cookie capability minimizzata e limitata a quel job, senza riaprire l'account |

## Crosswalk route → flusso → stati → API → risorse → acceptance

Questo crosswalk rende navigabili le relazioni a livello Route ID. Le API sono **candidate** e i relativi `operationId` si riferiscono a `openapi-v1-candidate.yaml`; non attestano implementazione. Le famiglie UX `UX-S01…UX-S11` sono definite in `UX_UI_SPEC.md` §11. Le acceptance AC sono criteri di implementazione/verifica, non risultati già PASS. Il mapping di campo request/response→colonna SQL, parser OpenAPI, RLS effettiva e route crosswalk runtime restano in DF-03/DF-09.

| Route ID | Flusso primario | Stati UX | API candidate (operationId) | Risorse principali | Acceptance |
|---|---|---|---|---|---|
| `access.login` | Avvia login, completa callback, arriva a sessione app | `UX-S01` | `startLoginAttempt`, `beginConfiguredOidcAuthorization`, `completeConfiguredOidcCallback`, `getSession`, `logout` | `auth_attempt`, `auth_session`, `app_user` | F2–F4; AC-V1-08 |
| `access.invitation` | Verifica tentativo invito e riscatta o annulla pre-sessione | `UX-S01` | `startInvitationAttempt`, `beginConfiguredOidcAuthorization`, `completeConfiguredOidcCallback`, `acceptInvitation`, `logoutPreEnrollment` | `pilot_invitation`, `pilot_invitation_event`, `pre_enrollment_session`, `auth_session`, `app_user` | F2–F4; AC-V1-08 |
| `access.registration` | Avvia signup solo quando enrollment mode è `open` | `UX-S01` | `startRegistrationAttempt`, `beginConfiguredOidcAuthorization`, `completeConfiguredOidcCallback` | `auth_attempt`, `preauth_idempotency_record`, `app_user`, `auth_session` | F2–F4; AC-V1-08 |
| `access.callback` | Verifica callback OIDC e finalizza login/invito/signup | `UX-S01` | `beginConfiguredOidcAuthorization`, `completeConfiguredOidcCallback`, `acceptInvitation`, `getSession` | `auth_attempt`, `pre_enrollment_session`, `auth_session`, `pilot_invitation_event` | F2–F4; AC-V1-08 |
| `app.overview` | Consultare sintesi per periodo e conto | `UX-S02` | `getOverview` | Vista derivata da account/fill/cash/trade/import/job, Risk, Evaluation, Notification; nessun record Overview indipendente | AC-V1-01, AC-V1-20 |
| `app.workspace` | Elencare, creare, modificare o archiviare attività/appunti operativi | `UX-S06` | `listWorkspaceItems`, `createWorkspaceItem`, `updateWorkspaceItem`, `deleteWorkspaceItem` | `workspace_item` | AC-V1-12 |
| `market.watchlist` | Gestire strumenti e watchlist manuali | `UX-S04` | `listInstruments`, `createInstrument`, `getWatchlist`, `addWatchlistItem`, `removeWatchlistItem` | `instrument`, `watchlist_entry` | AC-V1-04 |
| `market.instrument` | Consultare identità strumento, barre disponibili e grafico | `UX-S04` | `getInstrument`, `getMarketBars` | `instrument`, `market_dataset`, `dataset_revision`, `market_bar`, `data_entitlement` | AC-V1-01, AC-V1-04, AC-V1-06, AC-V1-19 |
| `market.datasets` | Creare metadati, revisionare/uploadare CSV dopo clearance e committare dataset | `UX-S04` | `createMarketDataset`, `uploadMarketDatasetRevision`, `listMarketDatasetRevisions`, `getMarketDataset`, `getMarketDatasetRevision`, `commitMarketDataset`, `getMarketDatasetCommit` | `market_dataset`, `dataset_revision`, `market_bar`, `data_entitlement`, `entitlement_revision`, `session_rule_snapshot`, `job_dispatch` | AC-V1-01, AC-V1-06a/b/d, AC-V1-19 |
| `context.inbox` | Elencare/registrare fonti, note ed eventi manuali; aprire casi | `UX-S05` | `listContextEntries`, `createContextEntry`, `listContextEntryInstruments`, `linkContextEntryInstrument`, `unlinkContextEntryInstrument`, `listGeoCases`, `createGeoCase` | `context_entry`, `context_entry_instrument`, `geo_case`, `geo_case_revision` | AC-V1-23 |
| `context.case` | Versionare fonte/claim/classificazione/ipotesi, congelare aspettativa, eseguire what-if e registrare outcome/post-mortem; calcolare vista descrittiva pre/post OHLCV se autorizzata | `UX-S05` | `getGeoCase`, `updateGeoCase`, `appendGeoSource`, `appendGeoClaim`, `appendGeoClassification`, `appendGeoHypothesis`, `freezeGeoExpectation`, `createGeoWhatIf`, `verifyGeoOutcome`, `createGeoPostMortem`, `getContextEntryMarketMetrics`; `getMarketBars` per barre in input | `geo_case_revision` e revisioni tipizzate, `context_entry`, `context_entry_instrument`, `expectation_snapshot`, `portfolio_snapshot`, `what_if_run`, `outcome_verification`, `geo_post_mortem`, `dataset_revision`, `market_bar`, `data_entitlement`, `entitlement_revision`, `retention_policy_revision` | AC-V1-06c, AC-V1-23 |
| `account.list` | Creare, consultare, aggiornare o archiviare conto | `UX-S03` | `listAccounts`, `createAccount`, `getAccount`, `updateAccount`, `archiveAccount` | `account`, `account_capability_evidence` | AC-V1-01a, AC-V1-08 |
| `account.operations` | Registrare/correggere fill e cash movement; raggruppare trade | `UX-S03` | `listFills`, `createFill`, `getFill`, `correctFill`, `listAccountPositionCycles`, `listCashMovements`, `createCashMovement`, `correctCashMovement`, `listTrades`, `createTradeGrouping`, `getTrade`, `updateTradeGrouping` | `fill`, `fill_correction`, `cash_movement`, `cash_movement_correction`, `trade_group`, `trade_membership`, `fee_attribution_event` | AC-V1-01a, AC-V1-02, AC-V1-05, AC-V1-17 |
| `account.import` | Creare job, caricare CSV, mappare/correggere righe, risolvere duplicati e committare/annullare | `UX-S03` | `listImportJobs`, `createImportJob`, `uploadTradeCsvSource`, `getImportJob`, `listImportRows`, `updateImportMapping`, `resolveImportDuplicate`, `correctImportRow`, `commitImport`, `cancelImport`, `retryImport` | `import_job`, `import_mapping_revision`, `import_row`, `import_duplicate_match`, `import_duplicate_decision`, `import_row_override_revision`, `import_commit_link`, `source_pnl_observation`, `job_dispatch` | AC-V1-01, AC-V1-06, AC-V1-13, AC-V1-18, AC-V1-18a |
| `journal.list` | Cercare e creare note Journal | `UX-S06` | `listJournalEntries`, `createJournalEntry` | `journal_entry`, `journal_revision` | AC-V1-12 |
| `journal.entry` | Consultare, revisionare o cancellare nota; collegare riferimenti utente | `UX-S06` | `getJournalEntry`, `updateJournalEntry`, `deleteJournalEntry` | `journal_entry`, `journal_revision` | AC-V1-12 |
| `performance.overview` | Calcolare KPI per un conto richiesto, consultare e correggere il P&L dichiarato dalla fonte e risalire ai record sorgente | `UX-S07` | `getPerformance`, `listAccountPositionCycles`, `listSourcePnlObservations`, `createSourcePnlObservation`, `correctSourcePnlObservation` | Proiezione derivata da `account`, fill/corrections, cash/fee attributions, source P&L observations e FX; cycle projection owner-scoped FIFO; ledger Strategy separato; import source-P&L via righe CSV dedicate | AC-V1-01a, AC-V1-20 |
| `risk.overview` | Configurare policy e consultare esposizione/alert | `UX-S08` | `listRiskPolicies`, `createRiskPolicy`, `createRiskPolicyRevision`, `getRiskSummary`, `listNotifications` (categoria risk) | `risk_policy`, `risk_policy_revision`, `risk_snapshot`, `risk_snapshot_input`, `risk_evaluation`, `risk_alert`, `notification` | AC-V1-25 |
| `strategy.list` | Elencare/creare strategie | `UX-S09` | `listStrategies`, `createStrategy`, `listStrategyVersions` | `strategy`, `strategy_version` | AC-V1-03, AC-V1-24 |
| `strategy.version` | Creare/validare versione DSL immutabile | `UX-S09` | `listStrategyVersions`, `createStrategyVersion`, `validateStrategy` | `strategy`, `strategy_version` | AC-V1-03, AC-V1-24 |
| `strategy.run` | Avviare, monitorare, annullare o riprovare backtest/forward window | `UX-S09` | `createEvaluation`, `getEvaluation`, `getEvaluationScorecard`, `listStrategyEvaluations`, `cancelEvaluation`, `retryEvaluation`, `recordWindowExposure` | `evaluation_run`, `evaluation_window`, `run_binding`, `run_dataset_binding`, `evaluation_fill`, `evaluation_ledger_entry`, `kpi_result`, `window_exposure_event` | AC-V1-01b/c/d, AC-V1-03, AC-V1-07a, AC-V1-24 |
| `notifications.inbox` | Elencare, leggere e archiviare notifiche in-app | `UX-S10` | `listNotifications`, `updateNotification` | `notification`, `risk_alert` | AC-V1-25 |
| `reports.list` | Elencare, creare e consultare report on-demand | `UX-S10` | `listReports`, `createReport`, `getReport` | `report_run`, `report_exposure_link` | AC-V1-07, AC-V1-07a |
| `profile.preferences` | Leggere/modificare preferenze e riprendere onboarding | `UX-S11` | `getProfile`, `updateProfile`, `getOnboarding`, `updateOnboarding` | `user_profile`, `onboarding_progress` | F3–F4 |
| `connections.list` | Mostrare capability connettori disabilitate o approvate | `UX-S11` | `listConnections` (solo se adapter esiste; altrimenti stato capability statico disabilitato) | Capability allowlist; nessuna tabella provider attiva nel pilot | AC-V1-19 |
| `privacy.export` | Richiedere, scaricare e revocare export autorizzato | `UX-S10` | `createExport`, `getExport`, `revokeExport` | `export_job`, `export_artifact`, `lineage_artifact` | AC-V1-07, AC-V1-07a |
| `privacy.delete` | Confermare cancellazione e verificare stato limitato del job | `UX-S11` | `requestDeletion`, `getDeletionStatus` | `deletion_job`, `deletion_status_capability`, `deletion_tombstone`, `auth_session` | AC-V1-07, AC-V1-07a, AC-V1-08 |

**Verifiche ancora necessarie:** verifica statica aggiornata: 27/27 Route ID unici, 114/114 operationId di prodotto referenziati presenti nell'OpenAPI (115 totali, incluso `getHealth` infrastrutturale e `createRiskPolicyRevision`), 11 famiglie UX e 27 acceptance distinte nelle righe più AC-V1-22 trasversale. Questi conteggi non sostituiscono parser OpenAPI né verifica semantica; review indipendente sul delta pre/post ancora `NOT_RUN`. `logout` è un'azione globale di sessione. Le risorse SQL restano candidate e vanno confrontate con FK/schema per operation (DF-03). Il pre/post è definito come proposta wire/domain ma resta non attivabile finché parser, schema, diritti/evidence, formule e acceptance non sono verificati. Gli stati UX sono condivisi per famiglia, ma i test di pilot devono produrre evidenza separata per ogni Route ID secondo AC-V1-22. Le schermate statiche o disabilitate (`connections.list`, route access/callback, export/delete gated) devono dimostrare lo stato previsto senza esporre capability non attive.

## Deep link, errori e ritorno

Un deep link protetto senza sessione non rivela contenuto o esistenza dell'oggetto: richiede accesso e torna solo a un percorso interno allow-listed dopo login. Oggetto assente, revocato o non appartenente all'owner produce una risposta che non distingue l'esistenza altrui. Stato/provider error, invito non valido, errore di rete e sessione scaduta non possono completare una mutazione. I draft restano in pagina solo se il browser li conserva in memoria in modo sicuro; non si presume autosave o persistenza offline.

## Criterio di chiusura

La gerarchia top-level è già ratificata: il freeze richiede coerenza route ID, flussi, stati, API/risorse e acceptance come documentato nel crosswalk sopra. Task di usabilità possono affinare label e sotto-voci senza riaprire la gerarchia o aggiungere capability; ogni rimozione/aggiunta del pilot richiede decisione di prodotto. I prerequisiti dati/diritti, auth, accounting, GeoCase, Risk e Strategy Lab sono tracciati nei rispettivi acceptance, non assolti dalla route.
