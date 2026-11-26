# Trade-X — procedura di verifica dei diritti sui dati

**Stato:** processo tecnico proposto per la V1; non è parere legale, approvazione di un fornitore o autorizzazione a trattare dati reali. Il pilot resta bloccato per una capability finché il relativo reviewer, la prova e l'entitlement operativo non sono approvati.

## Scopo e confini

Questa procedura trasforma la policy fail-closed di `ARCHITETTURA.md` in un flusso verificabile per decidere se Trade-X può ricevere, conservare, visualizzare privatamente, calcolare, usare nel backtest, esportare o redistribuire uno specifico dataset. Una decisione riguarda soltanto la combinazione dichiarata di fonte, data class, versione/periodo, strumento, venue/geografia, account/piano, ambiente, finalità e operazione. Non si estende per analogia ad altri endpoint, piani, mercati, utenti o prodotti.

Il vincolo beta “senza feed di mercato a pagamento” rimane attivo. Manuale/CSV è il percorso di prodotto previsto, ma non equivale a un'autorizzazione: prima della clearance non vengono caricati byte OHLCV nel server né usati da chart, compute o Strategy Lab. Le autorizzazioni di account import sono separate da quelle del feed prezzi. Le fonti GeoCase e i diritti sui relativi articoli sono separati dai diritti sulle serie di mercato usate per misurare gli outcome.

## Ruoli e separazione delle responsabilità

Le funzioni sono ruoli organizzativi, non persone già nominate.

| Ruolo | Responsabilità | Può approvare? |
|---|---|---|
| Product owner | Definisce finalità/capability, nomina reviewer e sostituto, decide se sostenere i costi autorizzati e abilita la capability dopo i gate | Nomina/abilita la funzione; non sostituisce la verifica dei termini né il parere legale |
| Data Rights Reviewer | Esamina le prove e l'ambito, registra una decisione per scope, condizioni, validità e disposizione dei derivati | Sì, solo per gli scope di cui ha competenza e autorità documentata |
| Reviewer sostituto | Copre indisponibilità e riesamina le decisioni secondo la stessa separazione | Sì, quando formalmente assegnato |
| Privacy/legal counsel | Valuta licenza, contratto, privacy, geografia, redistribuzione, processor e condizioni dubbie | Fornisce clearance/condizioni nei casi richiesti; l'applicabilità è registrata, non presunta |
| Data uploader / account owner | Dichiara origine, piano/account, file, finalità e prove disponibili; corregge dati di registrazione | No; non può approvare la propria dichiarazione o fonte |
| Engineering / Data steward | Traduce la decisione in policy versionate, controlli, retention, lineage e test; raccoglie eventi di revoca/scadenza | No; non interpreta o amplia i diritti |

Stato attuale delle assegnazioni: `NOT_ASSIGNED`. Fino alla nomina documentata di reviewer e sostituto, nessun dataset reale riceve `approved_scoped`; rimangono ammesse solo fixture sintetiche e preview client-side volatile secondo il perimetro già definito.

## Ambiti da decidere separatamente

Ogni riga della matrice usa `ALLOW`, `DENY`, `UNKNOWN` o `CONDITIONAL`. `UNKNOWN` equivale a `DENY`; `CONDITIONAL` resta negato finché ogni condizione è tradotta in controllo verificabile e superata.

| Scope | Significato limitato |
|---|---|
| `receive` | Ricevere/trasmettere i dati dal soggetto o dalla fonte specificata |
| `store` | Conservare una copia server-side, cache, backup o staging secondo la retention approvata |
| `private_chart` | Mostrare i dati soltanto al titolare autorizzato nel suo spazio privato; non implica export o condivisione |
| `compute` | Calcolare metriche/trasformazioni dichiarate per la finalità registrata |
| `backtest` | Usare il dataset come input a run storici o forward, con output e periodo coperti dalla decisione |
| `export` | Produrre/scaricare il tipo specifico di file/report per destinatari e finalità definiti |
| `redistribute` | Rendere dati o output accessibili a terzi/altri utenti o incorporarli in un servizio condiviso |

Una capability richiede tutti gli scope necessari: nessuno scope si eredita da un altro. In particolare, `private_chart` non concede `export`, `redistribute` o backtest; `receive` non concede storage; un permesso per dati aggregati non autorizza la redistribuzione delle barre raw. Il set delle capability applicative (per esempio upload OHLCV e import conto read-only) è mappato esplicitamente agli scope sopra e non è intercambiabile.

## Evidenza minima e decision record

Prima della review il registrante prepara un pacchetto riferito a identificativo/versione della fonte e data di acquisizione. Deve contenere, ove applicabile:

- provenienza, emittente, URL/ID, piano e titolare dell'account; strumento, venue, geografia, granularità, periodo, tipo di dato e metodo d'acquisizione;
- documento/contratto/termini specifici nella versione vigente, allegato o conferma scritta del provider/exchange quando i termini pubblici non risolvono lo scenario; locator preciso e hash o attestazione verificabile;
- analisi per ogni scope richiesto, finalità, destinatario, trattamento, cache/backup, uso commerciale, limiti di display/attribuzione, output derivato, retention e cancellazione alla cessazione;
- geografia e ruolo di Trade-X (utente, cliente, provider o processor), subprocessori/regioni coinvolti, trasferimenti e basi privacy da far valutare quando pertinenti;
- condizioni, restrizioni, data di efficacia/scadenza, rinnovo, obbligo di attribuzione/refresh, revoca e disposizione per originali, cache, barre, embedding/feature, run, KPI, report ed export;
- limiti non risolti, parere/clearance richiesto e motivazione della decisione.

Il reviewer crea un `DataEntitlement` immutabile con identificatori e scope, esiti e condizioni per singolo scope, evidence reference/version/hash, reviewer/ruolo, approvazioni collegate, policy/retention version, `valid_from`, `valid_until`, eventuale `revoked_at`, motivazione non sensibile e audit timestamp. Correzione o rinnovo crea una nuova decisione collegata alla precedente; non si sovrascrive l'evidenza usata da un run.

## Workflow operativo

1. **Registrazione candidata:** creare solo metadati; marcare la fonte `unknown/pending_review`. Nessun download o parsing automatizzato per preparare la review, salvo operazione già autorizzata.
2. **Definizione del caso d'uso:** elencare finalità, utenti destinatari, ambienti, periodi e capability richieste. Chiedere scope minimi; omettere `export`/`redistribute` se non necessari.
3. **Raccolta e triage prove:** registrare fonte e versione dei termini e gap specifici. Se l'evidenza non disciplina il caso commerciale/customer-facing, la geografia, il caching o i derivati, inoltrare a counsel/provider; non dedurre il permesso dal fatto che un endpoint sia accessibile.
4. **Review indipendente:** il reviewer non è uploader; verifica la corrispondenza fra prova e scope, registra `ALLOW/DENY/UNKNOWN/CONDITIONAL`, condizioni misurabili, validità e richiesta di seconda review. Un conflitto non risolto o un'approvazione non dimostrabile resta negato.
5. **Seconda clearance:** redistribuzione, feed commerciale mostrato a terzi, uso di processor esterno e ogni caso marcato dal reviewer come legale/privacy sensibile richiedono parere/clearance addizionale documentata. Nessun silenzio o assenza di risposta conta come approvazione.
6. **Implementazione e test:** engineering associa la decisione alle route, worker, chart, cache, report, export e retention. La capability resta spenta finché il test negativo prova che scope mancanti, scaduti, revocati o condizionali non superati bloccano tutti i percorsi pertinenti.
7. **Abilitazione limitata:** il product owner abilita solo il perimetro approvato, separatamente per ambiente e capability; il record include data, versione policy e verifiche. L'abilitazione non amplia la decisione legale.
8. **Monitoraggio e rinnovo:** ricontrollare a `valid_until` e prima dell'evento più anticipato fra rinnovo/upgrade del piano, cambio termini/endpoint/mercato/dato/finalità, nuovo utente o Paese, nuovo processor, nuova retention/output, segnalazione provider o richiesta di revoca. Se la fonte non comunica aggiornamenti, il reviewer fissa una data di riesame; in assenza di termine o evidenza corrente, non presumere validità illimitata.
9. **Sospensione, revoca o incidente:** su notifica plausibile, scadenza, contestazione o mismatch, sospendere subito nuove acquisizioni, visibilità, compute, run ed export legati allo scope; aprire evento auditato e informare product owner/reviewer/counsel. Non cancellare prima l'evidenza contrattuale che serve all'audit se la sua conservazione è consentita.
10. **Disposizione dei derivati:** reviewer e counsel determinano per ogni classe se `retain`, `disable_access`, `purge` o `recalculate`; engineering propaga la decisione attraverso originali, cache, queue, backup, bars, features, snapshot, run, KPI e report secondo retention autorizzata. Senza una base documentata per la retention, disabilitare l'accesso e avviare purge secondo policy; non dichiarare un vecchio run pienamente riproducibile se la fonte è stata rimossa. Registrare esito e residui consentiti nel deletion/disposition manifest.

## Gate e criteri di accettazione

Una capability dati può passare il gate solo quando sono tutti veri:

1. Reviewer competente e sostituto nominati, con autorità e percorso di escalation documentati; self-approval esclusa.
2. Prova corrente e perimetro specifico collegati a ogni scope necessario; condizioni rispettate e `UNKNOWN`/`DENY`/scadenza/revoca bloccanti.
3. Retention, fine contratto, backup e output derivati hanno disposition approvata; lineage e revoca coprono i domini effettivi.
4. Gli adapter/server controllano l'entitlement prima di ricezione, storage, chart, compute, backtest, report/export e risposta; cache/worker non bypassano il gate.
5. Test negativi coprono scope incompleto, tenant/strumento/periodo/venue mismatch, condizioni mancanti, expiry, cambio di termini, revoca concorrente, cache e export; nessun percorso alternativo resta accessibile.
6. Il costo/piano e i limiti operativi necessari sono approvati prima di ogni acquisto; questo documento non autorizza spesa o provision.

L'accettazione di una procedura non equivale alla clearance di un provider o a un test runtime. Per l'attuale beta, le assegnazioni sono ancora `NOT_ASSIGNED`, nessun provider/dataset OHLCV è `approved_scoped` e i relativi test runtime non sono eseguiti: **Strategy Lab eseguibile e pilot restano `NOT_READY`** finché queste condizioni non passano.
