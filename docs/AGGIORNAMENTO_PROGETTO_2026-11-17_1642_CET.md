# Trade-X — addendum decisioni e stato

**Snapshot:** 17 novembre 2026, 16:42 Europe/Rome. Nota additiva per la cartella canonica `PROGETTI/Trade-X`; non sostituisce i documenti esistenti.

## Decisione registrata: storico eventi in V2

L’utente ha collocato in V2 l’idea di conservare in forma compatta eventi/notizie passati e valutarli come input di GeoCase e Strategy Lab. Su delega dell’utente, il lavoro ha definito ora il contratto architetturale: record/event set versionati, timestamp point-in-time, separazione da outcome e post-mortem, regole anti-lookahead e acceptance preliminari. La fonte, l’ingestione, lo schema fisico e la DSL definitiva sono rinviati alla progettazione V2 concreta, dopo la verifica di copertura e diritti.

**Stato prodotto:** la direzione V2 è approvata. Questa specifica è architetturale e non autorizza raccolta dati, provider, costi o implementazione. V1 non riceve news/event set nel backtest e resta senza AI/RAG.

## Procedura di review dei diritti dati DF-08

È stata predisposta una procedura tecnica per ruoli, prove, autorizzazioni separate, rinnovo, revoca ed effetti sui dati derivati. Review indipendente Sol 6.1: **PASS**, nessun rilievo P0–P3; stima documentale DF-08 **70% / DOCUMENTED**. La procedura non è parere legale né approvazione di provider/dataset.

Reviewer e sostituto reali sono ancora `NOT_ASSIGNED`; nessun dataset/provider OHLCV ha clearance; enforcement runtime e verifica dei diritti effettivi sono `NOT_RUN`. Il gate Strategy Lab e la readiness pilot rimangono `NOT_READY` finché le condizioni operative non sono soddisfatte.

## Stato del progetto e prove

- Avanzamento di design ponderato DF-01…DF-10: **56,05%**, stima qualitativa con incertezza indicativa ±10 punti; non misura implementazione o readiness.
- Manifest locale workspace: **74/74** hash verificati; bundle documentale desiderato: **41** file, hash verificati.
- Audit Luna del processo rights e review Sol 6.1: **PASS** documentale.
- Test runtime del processo rights, clearance legale, diritti del dataset, scelta provider e test di mercato/utente: **NOT_RUN**.
- Nessun codice applicativo, commit/push, deploy, provisioning o costo modificato.

## File aggiunti alla struttura canonica desiderata

- `06_GEOPOLITICA_E_CONTESTO/STORICO_EVENTI_E_BACKTEST_V2.md` — proposta architetturale event-set V2.
- `08_GOVERNANCE_PRIVACY_E_SICUREZZA/DATA_RIGHTS_REVIEW_PROCESS.md` — processo rights review V1/V2.
- Questo addendum in `00_DIREZIONE_E_CONTROLLO` registra autorità, stato e limiti.

La cartella OneDrive canonica contiene già i documenti di controllo, ma il connettore ha restituito metadati senza testo leggibile (`content=null`). Per evitare di sovrascrivere versioni senza poterle confrontare, questo aggiornamento è aggiuntivo; occorre una successiva riconciliazione del controllo/diario canonico e del manifest con il contenuto completo dei file.
