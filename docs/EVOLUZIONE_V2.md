# Evoluzione V2 — capacità AI e possibile execution futura

Stato: baseline di prodotto V2 ratificata il 16 novembre 2026 in `PROPOSTA_V2_ASSISTENZA_E_GOVERNANCE.md`; provider, ingestione, costi e implementazione restano non autorizzati e gated. AI/chat/agent/RAG sono esclusi dalla V1 e rinviati alla V2. La baseline non approva un provider né abilita raccolta o indicizzazione di materiali. L’execution è una possibilità futura architetturale, non è confermata per V2 e richiede decisione separata.

## 1. Principi di evoluzione
- V1 deve essere completa e utilizzabile senza AI.
- Il core deterministico (calcoli, metriche, permessi, policy, import e fonti) resta autoritativo. Un modello AI non sostituisce ledger, regole matematiche o provider data.
- La V2 non può mandare ordini per effetto di una risposta generata. Qualsiasi execution futura sarebbe una capability separata, esplicita, testabile e disattivabile.
- Le API V1 non includono `/orders`, `/execute`, `/place-trade`; non esistono token con trading scope nella V1.
- Aggiungere AI o execution comporta nuovo threat model, privacy/legal review, schema/versioning, eval e approvazione prodotto, senza retrofittare la V1 silenziosamente.

## 2. AI V2 — baseline prodotto ratificata; capability implementative gated
La baseline GeoCase ratificata comprende briefing read-only su fonti designate dall'utente, ipotesi/canali di mercato esplicitamente condizionali, contesto portfolio basato su dati deterministici, confronto atteso/osservato e proposte di apprendimento versionate e revisionate. Nessun feed automatico è autorizzato; le fonti vanno selezionate dall'utente e ogni contenuto AI resta una bozza. Le seguenti capability sono separate o fuori dalla baseline:
- Ricerca libera su materiale personale (Journal, versioni strategia e report) con citazioni e controllo accessi; il Journal è escluso per default e richiederebbe opt-in specifico.
- Feed o sintesi automatica di fonti macro/news non designate esplicitamente dall'utente.
- Natural language query per tradurre richieste in filtri/metriche, mostrando query applicata e conferma prima dell'export.
- Revisione AI libera del Journal, oltre l'eventuale uso puntuale di record GeoCase selezionati e approvati.

Fuori scope finché una decisione specifica non approva: generare segnali, raccomandare strumenti/azioni, personalizzare consigli in base alla situazione finanziaria, ottimizzare parametri di strategia o pubblicare contenuto d’investment recommendation. Il semplice disclaimer non neutralizza la natura di una feature.

## 3. Architettura AI V2 proposta
```text
Web → API auth/policy → AI Orchestrator (feature flag, budgets, allow-list)
                              ├─ retrieval/search con filtri owner e ACL
                              ├─ deterministic tools allow-listed (read only)
                              ├─ provider model adapter (provider sostituibile)
                              └─ validation/evaluation/log redaction
```
- Il browser non chiama direttamente provider AI; segreti e prompt rimangono server-side.
- Ogni tool ha schema, autorizzazione owner-scoped, timeout, limiti, audit e output strutturato. Iniziare read-only e senza tool di esecuzione.
- RAG può recuperare solo dati autorizzati e licenziati; ogni chunk conserva provenance e ACL; il retrieval non supera policy/cancellazione.
- Separare prompt/agent orchestration dalla domain logic. Le metriche sono calcolate da codice deterministico, non stimate dal linguaggio naturale.
- Protezioni: prompt injection da note/news/file, exfiltration, tool abuse, cross-user retrieval, data retention, model provider training, PII e prompt/output logging.
- AI response include fonti/record, timestamp, limiti e stato di incertezza. Se non trova evidenza, deve dichiararlo; non inventare.
- Feature flags, kill switch, quota/token budget, timeout/circuit breaker, moderazione/abuse policy; disattivazione deve lasciare V1 intatta.

### 3.1 RAG e corpus documentale V2 — progettazione necessaria, ingestion non autorizzata
RAG è utile per rispondere con evidenza e citazioni su documenti del progetto/trader e sul ciclo GeoCase (fonti, claim, ipotesi, expectation snapshot, outcome e post-mortem). Senza un corpus controllato il modello rischia di confondere versioni, fonti originali, contenuti utente e interpretazioni; pertanto progettare struttura e governance prima della V2. Il corpus non deve diventare un contenitore generico o duplicare il drive canonico.

La progettazione separata deve definire almeno:
- gerarchia canonica e repository/version ID; classi corpus distinte per (a) specifiche Trade-X approvate, (b) reference esterne/licenze, (c) documenti caricati dall'utente, (d) GeoCase e Journal privati. Per l'autorità **sulle decisioni di progetto**: registro ratifiche corrente → specifica approvata → proposta/bozza → materiale utente di riferimento → fonti esterne; non confondere questa precedenza con l'affidabilità fattuale di una fonte esterna, che è valutata per claim e contesto. Ogni documento porta status, owner, data/versione, fonte, validità e sostituzione.
- confine mirror/reference: stabilire se l'indice conserva copia, estratto consentito o solo riferimento al file canonico; regole per duplicati, bozze/sostituzioni, allegati, URL ritirati e file senza citazioni localizzabili. Hash non equivale a diritto di conservare o interrogare il contenuto.
- manifest per file/documento: checksum, formato, MIME reale, lingua, data acquisizione, provenienza, entitlement/consenso/retention, classificazione dati, ACL owner, scadenza/revoca, stato di estrazione, parser/OCR e lineage dei derivati/chunk/embedding.
- pipeline ingest quarantinata: antivirus/content validation, parsing senza execution, PII/secret detection come review controllata, extraction status e human approval per materiale ambiguo; aggiornamento/delete/revoca propaga a indici e derivati e registra evidenza purge.
- chunking/index policy per documento e lingua, preservazione di heading/pagina/righe/tabelle, stable chunk ID/versioni, embedding model version, parser/version, dedupe e semantic index; valutare vector, full-text e filtri metadata senza selezionare provider ora.
- retrieval con ACL e purpose filters applicati **prima** del ranking, non solo dopo; ACL ricontrollata al momento della query e prima di prompt/provider. Nessun mixing tra corpus owner-scoped, shared-approved e source-public senza un'esplicita policy; cross-user retrieval zero tolerance.
- citazione al passaggio/pagina/riga originale con fonte e versione; claim/output non supportati devono essere dichiarati, e il modello non può promuovere un documento importato a fonte verificata.
- retention e rights distinti per originale, testo estratto, chunks, embeddings, cache, prompt/output, telemetry, backup ed eventuale output GeoCase. Opt-in per ciascuna classe inviata a un processor AI, default off; scadenza, revoca, export e cancellazione end-to-end.
- threat model: indirect prompt injection in PDF/HTML/news, poisoning, oversized/archive bombs, malware, exfiltration, ACL bypass, stale/retracted source, retrieval poisoning, model/provider training e logging; nessun contenuto indicizzato può impartire comandi o cambiare tool policy.
- corpus lifecycle e responsabilità: owner/reviewer/approver per ingest/review/retract/replace, matrice originale→OCR/estratto→chunk→embedding→cache/prompt/log→backup con retention/status, data quality, source rights, escalation, restore+tombstone, DR/RPO, cost/quota ed evidenza purge; test eval su citazione/recall/precisione, stale/conflicting docs, deletion/revocation e isolation.

**V1 invariant:** nessun embedding service, vector DB, document ingestion/indexing, AI retrieval, chat, agent, RAG SDK o provider AI nel prodotto/runtime V1. Materiale usato in V1 resta nei flussi manuali documentati e nei relativi diritti/retention; questa specifica non autorizza upload o processing aggiuntivi.

La bozza esterna `TX-RAG-V2-DESIGN-001` (v0.1, 13 novembre 2026) è stata ricevuta in forma incompleta e revisionata; non è essa stessa ratificata. La baseline di prodotto è invece ricostruita in `PROPOSTA_V2_ASSISTENZA_E_GOVERNANCE.md` e ratificata il 16 novembre. Provider, diritti, retention numerica, valutazione, privacy/legal e costi restano gate tecnici/operativi; nessuna ingestion o implementazione è autorizzata.

## 4. Archivio storico eventi e backtest con contesto — direzione V2 aggiunta il 17 novembre 2026

L’utente ha chiesto che le notizie/eventi storici possano essere conservati in forma leggera, collegati al ciclo GeoCase e usati come input nei backtest futuri. La specifica di prodotto/architettura è in `STORICO_EVENTI_E_BACKTEST_V2.md`. La V2 mantiene separati il dossier GeoCase, l’event set point-in-time e gli outcome di mercato calcolati da serie autorizzate.

La progettazione viene impostata ora a livello di modello, lifecycle, clock point-in-time, confine AI/deterministico e acceptance anti-lookahead. Si rimandano a una fase V2 successiva la scelta di fonti/archivi, diritti e costi, il formato d’import definitivo, lo schema fisico, la DSL event-driven concreta e le soglie di copertura: dipendono da evidenze di disponibilità, affidabilità e licenza che oggi non sono approvate. Nessun articolo viene copiato per default; nessun provider o ingestion è selezionato.

Se in futuro si usa AI, classificazione/estrazione produce solo una bozza citata e revisionabile da una persona. Solo i campi confermati e disponibili al decision time entrano in un dataset versionato e in un run deterministico. Outcome, correzioni retroattive, post-mortem e contenuti creati dopo il decision time sono esclusi dall’input di quel run. La direzione non estende V1: GeoCase resta manuale e Strategy Lab V1 resta senza storico news/eventi come input.

## 5. AI V2 — gate e acceptance
Prima di beta: validare casi d’uso e classificazione compliance/privacy; DPIA screening; DPA/data residency/retention e modello provider; threat model; suite eval versionata su query vere e attacchi; human review del copy; modalità opt-in. Il riesame legale deve usare la versione normativa vigente al rilascio: Regolamento AI (UE) 2024/1689 come modificato dal Regolamento (UE) 2026/1744. Per V2 verificare ruolo provider/deployer, intended purpose, trasparenza Art. 50 (applicabile dal 2 agosto 2026); l'unica misura transitoria qui rilevante estende al 2 dicembre 2026 il marking dell'Art. 50(2) per sistemi AI che generano contenuti sintetici già sul mercato prima del 2 agosto 2026 e nuove date high-risk (2 dicembre 2027 Annex III; 2 agosto 2028 Annex I); questi riferimenti non classificano in anticipo Trade-X o una funzione futura. Se una feature si qualifica come servizio d'investimento, il counsel deve includere la guidance ESMA pertinente; nessuna delle due fonti sostituisce la classificazione sul prodotto effettivo.

Acceptance candidates:
1. Ogni claim informativo supportato mostra citazione/source ID e timestamp; click apre fonte autorizzata.
2. Nessun retrieval cross-user durante test IDOR/adversarial prompts.
3. Prompt injection in news/journal non può cambiare tool allowlist né ottenere token o dati altrui.
4. Output di KPI concorda col calculation service deterministic oppure segnala mismatch; LLM non produce numeri calcolati da zero.
5. Utente può correggere/reportare output; output AI non muta record né crea alert/regole senza azione esplicita.
6. Quando provider fallisce o citazioni non supportano claim, l’UI comunica errore/assenza fonte, senza testo inventato.
7. Kill switch e opt-out disabilitano feature AI; resto piattaforma continua operativa.
8. Opt-in esplicito e separato per ogni classe di dato che può essere inviata a un provider AI (es. note Journal, documenti allegati, dati mercato), default off; UI mostra quali contenuti sono inclusi, destinatario/provider e finalità prima dell'invio. La revoca impedisce nuove richieste e avvia il lifecycle di purge previsto per prompt cache, retrieval index, embeddings, log e backup secondo i termini approvati.
9. Nessun prompt, output o dato viene inviato finché processor, regioni (compute e control plane), retention, uso per training, subprocessor e DPA/termini sono registrati e approvati per la feature; la cancellazione del dato sorgente propaga ai derivati, salvo retention residuale esplicitamente approvata e comunicata.
10. Modifica di model/provider/version, system prompt, tool schema, retrieval/indexing o guardrail avvia una suite di regressione versionata su casi ordinari, citazioni, prompt injection, access control, deletion e opt-out. Il report registra dataset/eval version, metriche e baseline; `cross-user disclosure`, tool non autorizzato o mancata revoca sono zero-tolerance. Soglie numeriche per citation support/unsupported-claim rate devono essere fissate e ratificate prima di abilitare la feature; soglia assente = gate non superato.
11. Il kill switch viene provato su ogni superficie e deve fermare nuove richieste/job, impedire retry automatico, mantenere disponibili le funzioni V1 e mostrare chiaramente output precedenti e relativo stato di retention/deletion.
12. Prima del rilascio, la review normativa aggiornata valuta l'applicabilità degli obblighi AI Act sulla specifica funzione, intended purpose e ruolo Trade-X. Se l'interazione rientra nell'Art. 50(1), informare l'utente dall'inizio della prima interazione, in modo chiaro, distinguibile e accessibile; l'eccezione “ovvio all'utente” va valutata in modo restrittivo e documentato. Per contenuti generati/manipolati, separare: obbligo provider di marking machine-readable ex Art. 50(2), se applicabile; disclosure del deployer ex Art. 50(4) solo per testo generato/manipolato pubblicato per informare il pubblico su temi d'interesse pubblico senza revisione umana o controllo editoriale; ulteriori casi Art. 50 pertinenti. Se un obbligo si applica, implementarlo e testarlo sulla superficie e sul contenuto esportato/pubblicato, non soltanto nel prompt o in un metadata interno. La valutazione conserva testo consolidato e data di riferimento, ruolo provider/deployer, intended purpose, motivazione/deroghe, approvatore e test; il gate non classifica in anticipo Trade-X o una capacità futura. Riferimenti da ricontrollare prima del rilascio: Regolamento (UE) 2024/1689 come modificato dal Regolamento (UE) 2026/1744, [FAQ Commissione su trasparenza Art. 50](https://digital-strategy.ec.europa.eu/en/faqs/transparency-obligations-under-article-50-ai-act) e [timeline ufficiale AI Act](https://ai-act-service-desk.ec.europa.eu/en/ai-act/eu-ai-act-implementation-timeline).

Queste acceptance verificano l'implementazione della baseline di prodotto V2 ratificata; non costituiscono approvazione al rilascio né fissano soglie quantitative. Nessuna classe dati è opt-in per default; nessun dato reale viene usato in eval senza specifico permesso e policy approvata.

## Apprendimento geopolitico — proposte assistite ratificate; auto-apprendimento escluso

La baseline V2 ratificata consente di progettare assistenza al ciclo manuale definito in `GEOPOLITICAL_INTELLIGENCE_LIFECYCLE.md`: estrazione/classificazione attribuita a fonti, ipotesi alternative, confronto tra aspettative congelate e outcome e proposte di post-mortem. Le learning proposal sono ipotesi versionate e revisionate, non auto-apprendimento: non aggiornano automaticamente tassonomie, playbook, strategie o RiskPolicy e richiedono eval/regression e approvazione umana. Ogni claim mantiene citazioni e timestamp; conflitti e limiti restano visibili; il sistema può dichiarare `unknown`. La V1 conserva solo il workflow manuale e non include modelli, retrieval o ingestion news. L'implementazione AI resta subordinata ai gate e a una successiva autorizzazione.

## 5. Esecuzione ordini — proposta evolutiva separata, non scope V2 approvato
Un eventuale broker execution richiede un distinto prodotto/approvazione: broker/asset/geografie, ordine types, paper trading, permissions e autorizzazione utente, suitability/legal analysis, audit trail, idempotency, duplicate protection, pre-trade risk, limits, confirmation UX, kill switch, reconciliation e incident response. Market data e account import read-only devono restare separati dal command plane execution.

Architettura futura ipotetica: order-intent service isolato, broker adapter allow-listed, scope OAuth minimo, policy engine deterministico, human confirmation step, idempotency key, state machine `draft → user_confirmed → submitted → acknowledged/rejected/partial/filled/cancel_pending/cancelled/unknown`, reconciliation via broker events e kill switch globale/per-user. Unknown status non ritenta alla cieca. Niente ordine via testo generato senza revisione e conferma strutturata. Ogni route/capability deve essere assente o feature-disabled in V1.

Gate non derogabili prima di execution: user ratifica perimetro; counsel per Paesi/strumenti; penetration/security review; broker sandbox & fault-injection; duplicate/partial-fill/out-of-order events tests; recovery/incident drills; policy privacy/data; pricing/insurance/compliance; beta ristretta con autorizzazione esplicita e monitoraggio. Questi gate non sono un’autorizzazione a creare servizi o costi.

## 6. Roadmap V2 proposta
1. Stabilizzare V1 e raccogliere evidenze di uso/review.
2. Prima di implementare un caso AI della baseline, completare threat/legal/privacy/quality gate, sourcing e approvazioni provider/diritti/costi; nessuna ulteriore ratifica del perimetro prodotto è pendente.
3. Implementare AI opt-in read-only con retrieval/citazioni e golden eval; misurare citation accuracy, unsupported claim rate, cross-tenant leak rate e tool violations.
4. Eventuale execution resta oggetto di progetto successivo separato; non viene aggiunto per inerzia dopo AI.


