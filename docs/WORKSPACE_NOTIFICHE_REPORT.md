# Workspace, notifiche e report — specifica V1

Stato: proposta prodotto. Workspace personale e report sono nel perimetro funzionale proposto; canali di consegna, frequenza e contenuti sono da ratificare. Nessuna notifica deve trasformarsi in segnale di trading o raccomandazione.

## Workspace personale
### Scopo
Area privata che aiuta il trader a pianificare la routine, registrare obiettivi personali e rivedere il lavoro. V1 non condivide workspace con altri utenti.

### Oggetti
- `WorkspaceLayout`: lista/versione di widget e loro ordine; preferenze personali.
- `RoutineTemplate`: titolo, passaggi ordinati, mercato/strategia facoltativi, attivo/archiviato.
- `ChecklistRun`: copia della checklist al momento di avvio, data/sessione e stato per ogni voce; completamento non implica approvazione del sistema.
- `Goal`: descrizione, periodo, unità e valore target definito dall’utente; registrare solo stato/progresso e non suggerire obiettivi finanziari. Niente punteggi comportamentali, giudizi di disciplina o nudges prescrittivi; alert/progressi automatici esistono solo se esplicitamente configurati dall’utente.
- `Review`: data, periodo, note e link a trade/strategie, metriche a quel tempo con provenance.
- `ExternalEvent`: evento macro/news da provider approvato con ID fonte, publisher, link, timestamp pubblicazione/aggiornamento, timezone/licenza; non attivo in beta. `ContextEntry`/`GeoCase`: voce macro/geopolitica inserita manualmente con fonte e claim attribuiti, classificazione e ipotesi utente versionate, outcome/post-mortem e collegamento separato a mercato cross-asset e snapshot personale. `PersonalReminder`: promemoria privato con owner e orario. La scadenza review geopolitica genera elemento inbox solo se il trader ha scelto il reminder; è status-only, idempotente e non include valori/headline né costituisce alert automatico. I link manuali non sono verifiche né mappings certificati. Vedi `ARCHITETTURA.md`, `MERCATI_CONTESTO_BETA.md` e `GEOPOLITICAL_INTELLIGENCE_LIFECYCLE.md`.

### Flusso
Imposta routine personale → avvia checklist giornaliera/settimanale → registra passaggi e osservazioni → aggiungi note, link e ContextEntry manuali → associa facoltativamente ContextEntry a strumento/dataset OHLCV e confronta finestre descrittive pre/post → review a fine periodo → confronta obiettivi definiti da sé → archivia o duplica routine per la prossima sessione.

### Requisiti e accettazione
- Creare, riordinare, completare, saltare con nota, archiviare checklist e routine; ogni modifica salva stato e timestamp.
- L’utente può iniziare da workspace vuoto e scegliere template; template non predefiniti come consigli finanziari.
- Una routine aggiornata non cambia le checklist storiche già avviate (snapshot/versioning).
- Nessuna checklist marcata “risk check passed” automaticamente; mostra solo risposte inserite dall’utente e dati verificabili.
- Layout salvato per account; restore di default e empty state con azione utile.
- Calendario separa evento provider, ContextEntry user-provided, reminder creato dall’utente e data di pubblicazione; timezone esplicito.
- Finestre evento/pre-post riportano formula, close/time effettivi, dataset e copertura; sono statistiche descrittive, non causa o score di impatto.
- Obiettivi e checklist mostrano soltanto stato definito/registrato dall'utente; non calcolano un “trader score”, non deducono qualità psicologica e non generano suggerimenti di comportamento senza una regola utente esplicita.
- Errori di salvataggio non cancellano passaggi inseriti; conflitti tra tab rilevati o con last-write behavior documentato.

## Tassonomia notifiche
### Eventi V1 candidati
1. **Dati e integrazioni:** import completato/con errori; connessione read-only approvata revocata/errore; feed market stale/outage/risolto solo dopo decisione post-prototipo, approvazione provider/diritti e attivazione esplicita della fonte. Nessun alert feed nella beta manuale/CSV senza provider.
2. **Strategy evaluation:** backtest/forward run finito, fallito o insufficient data; scostamento KPI rispetto a soglia personale impostata. Se il payload espone una metrica forward numerica, registrare `window_exposure` quando il contenuto è restituito/mostrato/consegnato; alternativa ammessa: notifica status-only con link owner-scoped, priva di KPI.
3. **Risk policy utente:** nel primo pilot, una metrica disponibile attraversa la soglia definita dall’utente; solo avviso in-app opt-in per regola, con input, currency, periodo e freshness. Email/push, azioni broker e trigger automatici GeoCase non sono inclusi per gli alert Risk (RISK-PILOT-01).
4. **Report:** report generato, export pronto o errore generazione.
5. **Account:** login/security notification e modifiche alle connessioni/API.

Non notificare movimenti di prezzo come “opportunità”, trend, segnale, entry/exit o suggerimento. Alert di soglia è descrittivo e non blocca broker.

### Modello consegna
`NotificationPreference` (categoria/canale, opt-in/out, quiet hours, timezone, redaction preference); `NotificationEvent` immutabile (event_type, owner, source object, occurred_at, dedupe key, payload schema version); `DeliveryAttempt` (channel, queued/sent/failed/suppressed, attempt, error class, timestamps). Inbox in-app è ratificata per gli alert Risk opt-in; email/push e gli altri eventi restano da decidere per categoria. Eventi finanziari via eventuali canali esterni dovrebbero essere minimizzati/redatti, con link autenticato alla dashboard.

### Regole di invio
- Preferenze per categoria e canale; notifiche di sicurezza account possono avere regole separate da alert trading.
- Deduplica: stessa regola/version/input/time window produce un evento solo; ogni reinvio conserva attempt e idempotency key.
- Quiet hours e timezone utente configurabili per eventi non urgenti; niente perdita dell’evento, resta inbox.
- Retry con backoff e limite; errore consegna visibile, senza ripetizione infinita.
- L’evento include data freshness e dati usati; se stale/partial, mostra stato e inibisce la soglia che richiede dati affidabili.
- Nessun segreto, token, CSV completo o nota privata nel payload email/push. Accesso al dettaglio richiede sessione.

### Criteri di accettazione
1. L’utente disabilita un canale di alert KPI senza perdere gli eventi in inbox/storico.
2. Dedupe/retry non produce notifiche duplicate per stesso event key.
3. Quiet hours rispetta fuso con DST e consegna ritardata una volta nella finestra consentita.
4. Se un feed approvato viene attivato dopo il gate post-prototipo, stato stale produce alert qualità dati e non un falso alert “rischio superato” basato su mark vecchio; senza tale feed non esistono eventi stale/outage di provider.
5. Email/push payload non contiene strumento/posizione sensibile se redaction attiva; token/API secrets sono sempre assenti.
6. Click notifica rinvia a una pagina owner-scoped e una sessione scaduta richiede autenticazione, senza leakare i dati in URL.
7. Le notifiche riportano che la soglia è stata definita dall’utente e non danno istruzioni di acquisto/vendita.
8. Una notifica/report/email con KPI forward marca la finestra come exposed prima della disponibilità di report/export o al handoff del contenuto numerico al canale; un evento status-only non espone KPI e non invalida il holdout.
9. Se il provider di consegna accetta email/push ma l'ACK va perso, retry usa l'idempotency key del provider e non duplica quando supportata. Senza idempotency/lookup affidabile, l'esito resta `unknown`/`pending_reconciliation`, non si ritenta alla cieca; un eventuale resend richiede azione esplicita e audit, con tentativo collegato allo stesso evento.

**Contratto exposure per report/notifiche (proposta):** il generatore usa il medesimo `WindowExposureEvent` dell'API Strategy Lab, con `run_id`, `window_id`, metric keys, channel, artifact/delivery ID e idempotency key. Per report V1 on-demand, il database collega ogni evento `channel=report` a `report_run` tramite `report_exposure_link` con FK tipizzata; scope snapshot/hash, exposure link e payload sono scritti atomicamente prima che il report diventi leggibile. Per export, evento/outbox/artifact sono atomici prima che il link diventi scaricabile; per email/push, l'evento precede il handoff a un provider/canale che riceve i valori. Se il commit exposure fallisce, non creare o inviare un payload KPI. Retry dello stesso artifact/delivery non duplica l'effetto ma conserva attempt; nuovo canale/destinatario con valori forward genera evento distinto. Uno status-only non contiene sample, return, drawdown o altre metriche forward.

## Report

### Flusso V1 candidato
La proposta di beta è generazione **on-demand, in-app** tramite `POST /me/reports`, elenco `GET /me/reports` e dettaglio `GET /me/reports/{id}`. Non esistono schedule, email o push report nel pilot; un download/file passa dalla funzione export separata, con rights/retention e URL scadente. I report non usano AI. Alla creazione, il DB risolve il selector sotto owner/RLS in uno snapshot immutabile: selector originale, `as_of`, elenco esatto di risorse/revisioni/hash e versioni formula/template. `scope_hash` è SHA-256 della canonical JSON con versione esplicita, non l'hash del solo selector; report Strategy includono manifest/run/window e dataset revision, report periodo record finanziari/FX/formule, riconciliazione import job/mapping/esiti. Lo snapshot non viene ricalcolato su dati correnti. List/detail espongono scope e relativo hash, mentre il detail espone i riferimenti ai singoli `WindowExposureEvent` per KPI forward. Sezioni typed mostrano stato `ready/partial/unavailable` e fonti/formule. Output `partial` dichiara ciò che manca e non inventa zero.

Tipo schema candidato per V1 (proposta, da confermare nel checkpoint prodotto): `period_review`, `strategy_evaluation`, `import_reconciliation`, `data_quality`. Strategy report che include KPI forward crea `WindowExposureEvent` prima del rilascio e committa evento+payload del report atomicamente; stato-only non espone KPI. Il retry idempotente conserva il medesimo report scope/result; una nuova richiesta crea un nuovo report id.

### Tipi V1 candidati
- Review su periodo selezionato: trades, journal, performance e risk summary soltanto per dati disponibili.
- Strategy evaluation report: versione, dataset, run, KPI, warnings e comparazione temporale.
- Import/reconciliation report: conteggi e mismatch non sensibili, righe respinte e azioni richieste.
- Data quality report: provider, freshness, gap e copertura delle fonti.

### Regole report
Ogni export è uno snapshot con `generated_at`, timezone, account, filtri, currency, formule versione, fonti e completezza. CSV è formula-safe. PDF/HTML non introduce interpretazioni non calcolate; numeri derivano dalle stesse query/definizioni della UI. Gli export con dati personali sono autorizzati, auditati, scaricabili via URL firmato a scadenza e non pubblici. Pianificazione e invio programmato richiedono opt-in e canale scelto.

### Stati e accettazione
`requested → queued → generating → ready | partial | failed | expired`. Un report parziale elenca sezioni mancanti; un errore non restituisce export vuoto chiamandolo success. Download scade e può essere rigenerato. Il dato esportato corrisponde a filtri/metriche mostrati e una richiesta di un utente non può esportare dati di un altro.

Acceptance sicurezza artifact: URL firmato scaduto, revocato o relativo a file cancellato non restituisce il contenuto; URL di owner A rifiutato a owner B; re-auth/session expiry non riapre un artifact. La rigenerazione autorizzata crea artifact e URL nuovi, con scadenza e owner scope nuovi, solo se retention, entitlement e dati sorgenti lo consentono. Ogni accesso negato non rivela se un artifact di un altro owner esiste.

RPT-01. Fixture API/browser prova download riuscito nel periodo autorizzato; GET dopo expiry/revoke/delete e owner B con URL di A falliscono senza byte/file metadata leak. Re-auth/session expiry non elude il gate. Rigenerazione owner-scoped crea un nuovo artifact/link solo se retention/entitlement consentono, senza riattivare URL vecchio o artifact purged.

## Decisioni di prodotto aperte
- Notifiche solo in-app nella prima release o anche email; push mobile è V2 candidata.
- Quali eventi hanno priorità e quali soglie sono configurabili.
- Digest manuale/settimanale o schedule; quiet hours default.
- Tipi report ed export obbligatori, periodo predefinito e retention dei file.
- Dati sensibili inclusi nelle comunicazioni esterne e regole di redazione.
