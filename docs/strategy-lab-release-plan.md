# G10 — decisione di rilascio, migrazione e rollback
**Non è un'autorizzazione al rilascio.** Ramo validazione isolato `codex/tradex-g01-validation-20261225`, base G09 57d264f. Solo push di collaudo revisionato autorizzato; nessun merge, deploy, modifica alle variabili o database personale in questo gate.

## Preflight verificato in sola lettura
Railway development: servizio Web ultimo deployment 5dbac9df-ef16-40f5-86b3-54e7dab85e80 (commit 7bc0f7f); API 2d3bdd06-7223-4362-8f06-8eaebf6f97be (metadata commit 2d78cf64); source config mostrava 7bc0f7f per entrambi, branch `codex/multimarket-strategy-lab-20261222`, non il branch validazione. PostgreSQL cd5d005b-448e-4c8d-9d60-52104251a015; tre deployment SUCCESS. Fonte/config e deployment metadata vanno riconciliati prima del rilascio. API: nessun preDeployCommand, nessuna variabile migrator dedicata; readiness /health/ready. Web /api/health. Backup daily/weekly/monthly configurati, ultimo verificato 25/12 05:21 UTC (863MB), restore non collaudato. Nessun backup nuovo o schema modificato.

## Gate necessari, ordine
1. Freeze esatto commit/tree e delta; e436cf2/CI51870395284 è checkpoint tecnico E2E verde, molte modifiche successive ancora da collaudare. Registrare CI3/3 e Sol finali; validare nuovo E2E browser vero/sintetico, API/PG17/18, typecheck/build, test regressivi. Matrice 54/15/37/N con residui espliciti; decidere il perimetro simulativo accettato, senza ordini/capture/worker. Non chiamare PASS operativo una funzione non attiva.
2. Chiedere autorizzazione specifica a Lorenzo per rilascio e operazione DB; verificare baseline schema/ruoli/migration history **con accesso autorizzato e sola lettura** (non eseguito qui). Confrontare checksums normal migrations 0000..0009, stato reale e ruoli. Piano di migrazione non deve riscrivere vecchie versioni/run; no schema reset. Verificare backup fresco/ripristino con costo/tempo noti; nessun nuovo backup/restore senza autorizzazione se relativo costo o effetti sono incerti.
3. Applicare solo normal migrations additive **0011 archive, 0012 watchlist, 0014 rename** se assenti e nell'ordine del migrator canonico. **0010 e 0013 scheduler sono draft esclusi**. Non mettere segreti migrator privilegiati nelle variabili runtime; usare connessione temporanea a ruolo migrator autorizzato, schema-owner least privilege, con audit esiti/hash e DB readiness; verificare ruoli/execute/grants/RLS; no live scheduler o collector.
4. Prima API, poi Web, solo commit esatto collaudato. Verificare health/readiness, app login reale owner con coinvolgimento utente se necessario, accesso storico preesistente, test sintetico autorizzato e nessuna chiamata provider indebita. Non cambiare provider flags; preview già distinta dalle rights storage/capture. Non abilita costi o ordini. La UI nuova resta offline se API/migrazione non pronta; stop e rollback in caso di mismatch.
5. Capacità: configurazione API 0.15 vCPU/250 MB, Web 0.2 vCPU/350 MB, capacità endpoint carico e latenza non dimostrata dalla CI. Misurare risorse/tempi in ambiente approvato; mantenere i caps di lavoro e bloccare su timeout. Non alzare limiti, attivare servizi o comprare dati senza nuova autorizzazione.

## Rollback
Ritornare alle esatte deployment web/API sopra (verificare ref e commit prima), prima web poi API se incompatibilità. Le migrazioni additive restano; non rimuovere colonne, dati, tabelle o versioni e non usare restore automatico. Se emerge incompatibilità del vecchio runtime, bloccare e concordare rollback DB separato a fronte di backup verificato; considerare perdita delle scritture successive, non sovrascrivere. Conservare log/esiti senza credenziali. Il ramo di validazione resta immutato fino a decisione esplicita.

## No-go indipendenti dal rilascio simulativo
Reali capture/feed entitlement, storage/derived data/TTL e calendario verificati, physical retention incl backup, schema autorevole observed + effettivi collector/evaluator, scheduler/worker attivo, ordini real/paper, FX/margin liquidation, lifetime OOS registry e storico contestuale persistente. Omettere o mantenere bloccati, non simulare disponibilità. Il software può restare utilizzabile come laboratorio privato senza queste funzionalità.

### Comando esatto proposto, non eseguito
Nel **checkout dell'esatto commit collaudato e autorizzato**, con dipendenze esistenti già installate, confrontare prima history/checksum/ruoli e backup. Il ruolo e DSN temporaneo devono essere forniti tramite un canale segreto autorizzato, senza stampa del valore, senza copiarlo al servizio web/API, nessuna variabile in shell history. Solo con autorizzazione DB e migration preflight PASS:

```sh
cd apps/api
# TX_MIGRATOR_DATABASE_URL è iniettata solo nel processo da un canale segreto autorizzato
python -m app.migrate
```

Il migrator canonico calcola hash, usa transazione/advisory lock, applica solo file della directory normal `migrations/` e rifiuta incongruenze. Niente DDL manuale né file scheduler. Verificare dalla connessione di controllo autorizzata solo metadata schema_migration_history, funzioni/grants/RLS e /health/ready. Se errore, interrompere: no skip/cambio checksum, no drop.

**Backup/restore come requisito, non prova già riuscita:** la disponibilità dei backup Railway è verificata; non è stato provato il restore. Prima di qualsiasi rilascio concordare snapshot fresco coerente e prova di restore a destinazione isolata (con costo autorizzato, senza toccare la produzione), oppure una prova già documentata e ancora pertinente. Verificare schema, history/checksum, conteggi/campionamento anonimo e accessi; non restaurare sopra il database attivo. Se prova/capacità non disponibili, mantenere il gate bloccato. Per rollback applicativo ripristinare i due deployment ID documentati, senza alterare schema e dati. Eventuale rollback DB richiede decisione separata e piano delle scritture intervenute.

### Tranche successiva al checkpoint D1/9714a40
Normal additive 0015_derived_research_history requires same authorized one-time migration credential, RLS/grants/readiness and exact checksum as 0011/12/14; never runtime admin secret. Test on disposable PG only. Before live rollout separately verify backup/restore and migration dry-run/role readiness; application rollback to previous exact deployment IDs leaves additive derived history migration intact (no destructive downgrade or data deletion). No real provider raw persistence, worker or model activation. Explicit derived retention bounded owner history, separate sealed OOS registration marks prior overlap within explicitly saved studies; no lifetime freshness claim. No automatic records from previews, no new service. CI+review and final release authorization still necessary.
