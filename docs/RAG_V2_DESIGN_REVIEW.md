# Revisione progetto RAG V2 — TX-RAG-V2-DESIGN-001

Stato: **la bozza originale ricevuta non è ratificata né adottata integralmente**. Il testo dell'utente era una proposta da revisionare, non un requisito implementativo né un'autorizzazione al trattamento di documenti. Separatamente, il 16 novembre 2026 è stata ratificata la baseline di prodotto V2 in `PROPOSTA_V2_ASSISTENZA_E_GOVERNANCE.md`; il presente documento conserva i limiti della bozza ricevuta e i gate architetturali/operativi ancora aperti.

## Esito

**PASS come input della progettazione; bozza originale NON_ADOPTED; NOT_APPROVED per provider, storage o ingestion.** La baseline di prodotto V2 è ratificata nel documento collegato, mentre il contenuto integrale della bozza resta non adottato perché incompleto. I principi qui esaminati sono compatibili con V1 autonoma senza AI/RAG, fonti/derivati governati, ACL, lineage e calcoli deterministici.

La bozza amplia con precisione `EVOLUZIONE_V2.md`, soprattutto in quattro aree:

- lifecycle esplicito dell'autorità documentale e distinzione tra autorità delle decisioni e attendibilità fattuale;
- diritti per operazione con `ALLOW`, `DENY`, `UNKNOWN`, `CONDITIONAL` e trattamento fail-closed di `UNKNOWN`;
- stati GeoCase non equivalenti (`recorded`, `reviewed`, `corroborated`, `disputed`, `outcome_verified`) e conservazione append-only delle aspettative;
- pipeline ingest in fasi, schema di metadati/lineage e matrice di cancellazione fino a backup e cache.

## Vincoli confermati

1. RAG, embedding, indicizzazione e document ingestion non entrano nel prodotto/runtime V1. Il materiale esistente può essere usato solo nei flussi già approvati, con i diritti e le policy applicabili.
2. Il caricamento di un file non lo rende fonte autorevole e non abilita automaticamente estrazione, indicizzazione o invio a un provider AI.
3. Il documento più recente non prevale automaticamente: autorità progettuale e autorità fattuale sono valutazioni separate; decisioni ratificate e specifiche correnti sono distinguibili da proposte, bozze e storia.
4. ACL/purpose/diritti vanno filtrati prima di retrieval/ranking e rivalidati a ogni confine di divulgazione: invio al modello, risposta/API, rendering UI, replay cache e apertura della citazione. `as_of` decide quale revisione era storicamente disponibile, ma non sostituisce il controllo dell’autorizzazione corrente. Una revoca durante il flusso deve bloccare la divulgazione.
5. Ogni chunk/embedding/risposta resta collegato a documento, revisione, diritto, localizzatore e regole di retention/cancellazione. Ogni claim materiale richiede almeno una citazione autorizzata che lo supporti e apra la revisione/localizzatore corretti; citazione irrilevante, non verificabile o non più accessibile è un errore e causa rimozione del claim o astensione.
6. L'AI può spiegare risultati già calcolati; non scrive ledger, regole, aspettative, tassonomie, RiskPolicy o Strategy Run e non modifica lo stato deterministico.
7. C05 Journal/report personali resta escluso per default. Conservazione, ricerca e invio AI hanno consensi separati; anche dopo un’abilitazione generale alla ricerca, l’utente seleziona esplicitamente i contenuti Journal da includere in ogni singola richiesta.

## Integrazioni da riportare nella progettazione V2

Usare la tassonomia proposta come punto di partenza, ma non codificarla come un solo enum: autorità/approvazione (`RATIFIED`, `PROPOSED`), ruolo di specifica corrente (`CURRENT_SPEC`), lifecycle (`DRAFT`, `SUPERSEDED`, `ARCHIVED`) e revoca devono essere assi distinti e con ambito esplicito. `CURRENT_SPEC` non deve implicare da solo ratifica. `REVOKED` deve dichiarare se riguarda documento/fonte, decisione o diritto e quale autorità lo ha revocato. Conservare i documenti superati solo per interrogazioni storiche autorizzate; la vista corrente li esclude.

Il registro diritti deve distinguere almeno consultazione, conservazione, estrazione, full-text, embedding, invio a provider, citazione, visualizzazione/redistribuzione e conservazione di derivati. `UNKNOWN` blocca l'operazione. `CONDITIONAL` richiede scope/condizioni verificabili per finalità, processor, territorio, periodo e classi di derivati, oltre a owner e revisione per ogni operazione. Va definita la regola fail-closed quando diritto della fonte e diritto di un derivato confliggono o hanno scope diversi. Un record bibliografico consentito non prova il contenuto non esaminato.

Applicare lo stato del documento, lo stato del GeoCase e lo stato di verifica dell'outcome come assi distinti, senza promozioni automatiche. `reviewed` significa esaminato, non verificato vero; `corroborated` richiede criteri dichiarati e fonti indipendenti; `outcome_verified` identifica l'esito verificato da un reviewer autorizzato secondo una procedura con evidenze. Conservare anche se l'esito è stato dichiarato dall'utente oppure controllato in modo indipendente. Il retrieval non modifica o promuove claim/outcome. Aspettativa e fonti disponibili al momento del freeze restano immutabili.

La pipeline proposta è: registrazione/metadata → quarantine e scansione controllata dei byte → rights gate prima di parser/OCR → screening sensibile e approvazione umana dei casi ambigui → estrazione isolata e versionata → validazione/localizzatori/dedup → chunk strutturali → indici autorizzati → pubblicazione interrogabile. Precisare prima dell'implementazione se il trasferimento in quarantena è consentito, la sua base/diritto operativo, limiti di accesso e durata; la quarantena non deve diventare storage implicito. L'uscita da ogni fase richiede un esito verificabile; i contenuti ambigui non vengono promossi automaticamente. Chunk ed embedding hanno identità/versioni stabili e conservano locator strutturali verso pagina, paragrafo, riga/cella o intervallo temporale. Ogni passaggio deve essere cancellabile/revocabile; parsing/OCR non esegue contenuto attivo.

Le funzioni AI possono recuperare documenti e spiegare metriche già calcolate, ma non calcolano P&L, esposizione, margine, closeout o GeoCase what-if e non selezionano parametri/contract terms per rolling spot o CFD. Il risultato finanziario proviene dal motore deterministico e dal manifest di run versionato. Journal rimane escluso da ricerca, embedding e invio AI finché l'utente non abilita separatamente gli scope previsti; storage e invio sono autorizzazioni distinte e revocabili.

## Questioni da chiudere prima di un mandato V2

- Definire formalmente il registro delle fonti canoniche, il sync Git/OneDrive e il responsabile che approva le transizioni di stato; la copia workspace non è prova della versione canonica.
- Stabilire quali corpus e finalità siano effettivamente approvati; nessun opt-in predefinito per contenuti privati e nessuna raccolta preventiva.
- Fissare retention e tempi massimi per originali, OCR, estratti, chunk, embeddings, cache, prompt/output, log, backup, legal hold e restore/tombstone; verificare i limiti effettivi dei provider prima della scelta.
- Definire come si gestiscono revoca/deletion mentre una query o un job è in corso, retry, backup non modificabili e output già visualizzati/esportati.
- Specificare metriche, dataset eval, soglie e owner di approvazione per citation support, omissione/astensione, stale/conflict, ACL bypass, prompt injection, deletion e cross-user leakage.
- Verificare ruoli privacy/contrattuali, DPIA screening, DPA, regioni compute/control-plane, subprocessor, training e diritto d'uso sull'esatto caso d'uso e provider; nessun parere legale è implicito in questa revisione.
- Definire owner/reviewer autorizzati per gli stati del documento e dell'outcome, criteri di corroborazione, evidenze minime e timestamp; la specifica ratificata è autoritativa per il prodotto, non diventa fonte geopolitica fattuale.
- Definire il modello multidimensionale di stato (approvazione/autorità, ruolo di specifica, lifecycle, revoca, diritti ed esito fattuale) e le transizioni consentite, evitando che `CURRENT_SPEC` implichi ratifica o che `REVOKED` resti ambiguo.
- Specificare come i diritti si propagano da originale a OCR/estratti/chunk/embedding/cache/output, compresi i conflitti tra condizioni di fonte e derivato e la verifica automatica di processor, finalità, territorio e periodo.
- Decidere se e come la memoria GeoCase assistita dall'AI può proporre post-mortem senza far diventare l'output una nuova fonte o aggiornare automaticamente il modello di apprendimento.

## Stato del lavoro e next gate

La proposta utente è tracciata in questo documento di revisione e collegata a `EVOLUZIONE_V2.md`; la baseline di prodotto è stata ratificata separatamente il 16 novembre 2026. Non ho creato corpus fisici, storage, account/provider, embedding o indici. Il testo ricevuto si interrompe a metà della sezione sulle query temporali: non si presume che argomenti eventualmente successivi siano assenti. Questa revisione riguarda soltanto il testo disponibile; la versione integrale è necessaria per valutarne la fedeltà, ma non riapre le decisioni di prodotto già ratificate. I dettagli tecnici, privacy, diritti e release restano gate successivi.

**Verifiche:** coerenza documentale con V1 **PASS**. Review indipendente Sol 6.1 del delta su egress, revoca, Journal, citazioni, pipeline ed evaluation **PASS**, senza rilievi P0–P3. È una verifica concettuale; enforcement/runtime e provider behavior **NOT_RUN**. Implementazione/ingestion RAG **NOT_RUN e non autorizzata**; provider, licenze, privacy/legal review ed eval quantitativa **NOT_RUN**.

## Ricostruzione di design mancante — proposta, non recupero del testo originale
Il documento ricevuto nella conversazione termina durante la sezione “Query temporali”. Non è stato possibile verificare eventuali sezioni successive; quanto segue completa il disegno richiesto a livello concettuale senza attribuirlo all'autore come testo originario. Questi dettagli tecnici non sono testo originario né implementazione approvata; richiedono verifica e approvazioni di governance/release, mentre la baseline prodotto collegata è già ratificata.

### Query temporali e snapshot “as-of”
- Ogni richiesta temporale distingue almeno `event_time`, `published_at`, `observed_at`, `ingested_at`, `recorded_at` e `effective_from/to`; non sostituire timestamp mancanti con l'ora di ingestione.
- `as_of` risolve la disponibilità conoscitiva: includere soltanto revisioni acquisite e accessibili entro quell'istante; una rettifica successiva non riscrive risposte, aspettative o snapshot precedenti.
- L’`as_of` non concede accesso retroattivo: il contenuto storico può essere usato solo se anche il principal corrente conserva ACL, finalità e diritti validi al momento dell’uso.
- Vista corrente e vista storica sono esplicite nella UI. Una query senza riferimento temporale può usare la vista corrente, ma deve avvisare se la domanda implica un confronto storico.
- Citazioni temporalmente incompatibili o con clock non verificabile sono escluse o presentate come conflitto; il sistema non inventa una cronologia.

### Controllo all’uscita e revoca in-flight
- Ripetere il controllo di ACL, purpose, entitlement, stato documento/revisione e diritti immediatamente prima di ogni egress: provider, response API, rendering, riuso cache e click della citazione. Se un controllo fallisce, il dato non viene mostrato; la risposta viene invalidata o ridotta a claim supportati ancora autorizzati.
- Una revoca o kill switch durante retrieval/generazione annulla il job e impedisce emissione, salvataggio o retry; le chiavi cache sono invalidate prima di nuove letture. Retry consentito soltanto dopo rivalutazione completa delle autorizzazioni e mai per un job revocato/spento.
- Acceptance include grant storico ma revocato al presente; revoca dopo retrieval; revoca dopo invio al modello ma prima della UI; revoca prima dell’apertura della citazione; replay di cache e retry successivi alla revoca. Tutti devono bloccare la divulgazione.

### Threat model minimo
Prompt injection in documenti, link ostili, parsing/OCR attivo, retrieval cross-tenant, cambio ACL durante la query, dati stale/revocati, estratti privati inviati al modello e tool-call non autorizzate sono minacce da verificare. Il testo recuperato è sempre input non attendibile e non può cambiare system policy, ACL, scope, dati applicativi o autorizzazione degli strumenti. V2 inizia senza tool finanziari mutanti; qualunque tool futuro richiede capability minima, conferma esplicita e nuova decisione. L'LLM non riceve credenziali e non può inviare ordini.

### Evaluation e gate di rilascio proposti
Creare dataset versionati e sintetici/diritti-cleared, con gold source/locator e casi non rispondibili. Ogni claim materiale deve avere una citazione che lo supporti, autorizzata e apribile alla revisione corretta; una citazione irrilevante è un fallimento e il claim va omesso/limitato. Misurare separatamente: recall di fonti ammissibili, precisione/supporto delle citazioni, correttezza temporale, copertura conflitti, astensione, ACL leakage entro e tra tenant, strumenti non autorizzati, propagazione revoca in tutti i confini di egress, prompt injection, stale source e deletion. Versionare suite, dati, policy e soglie; cambi di parser, modello, prompt, ACL o policy richiedono regressione mirata. Le soglie quantitative restano da calibrare e ratificare prima del pilot. Gate hard-fail: zero disclosure cross-user/cross-tenant, zero bypass ACL, zero tool non autorizzati e zero fallimenti di revoca/kill switch nei test; una media aggregata non compensa un errore critico.

### Lifecycle, disattivazione e migrazione V1→V2
Attivazione graduale proposta: design ratificato → verifica diritti/processor/privacy → threat model → corpus sintetico/cleared → ingestion in shadow → retrieval senza generazione → assistenza limitata su corpus selezionato → eventuale GeoCase assistito dopo valutazione. Feature flag e kill switch server-side disabilitano retrieval e generazione senza migrazioni distruttive; endpoint V1 deterministici continuano a funzionare. Revoca utente/documento/provider ferma nuovi job e retry, invalida cache e indici, segna derivati non interrogabili e produce report di cancellazione; completamento e mancata divulgazione sono verificabili. Il comportamento su prompt/output già mostrati o esportati, backup immutabili e retention legale richiede policy specifica prima della V2.

### Gate di governance e rilascio prima di qualsiasi sviluppo V2
1. Scope prodotto, corpus, lingue, popolazione e compiti autorizzati.
2. Diritti per documento/operazione, ruoli reviewer, regioni/processor e retention.
3. Schema finale e transizioni per autorità, lifecycle, verifica fattuale e revoca.
4. Dataset eval e soglie con owner di approvazione, inclusi errori gravi e astensione.
5. Modello minacce, log minimizzati, deletion/backup e incident response.
6. Piano di disattivazione che provi l'indipendenza operativa V1.

**Esito ricostruzione:** proposta concettuale di completezza **PASS**; fedeltà all'eventuale testo originario **NOT_VERIFIABLE**; approvazione AI/provider/diritti **NOT_APPROVED**. Questa proposta non abilita alcuna funzione V1 né V2.
