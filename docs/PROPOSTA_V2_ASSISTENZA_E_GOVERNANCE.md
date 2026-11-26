# Trade-X V2 — proposta di assistenza contestuale e apprendimento controllato

Stato: **baseline di prodotto ratificata dall'utente il 16 novembre 2026**. Le dieci raccomandazioni D-V2-1…D-V2-10 definiscono il design di riferimento; non autorizzano sviluppo, raccolta documenti, scelta/attivazione provider, costi o trattamento AI. V1 resta indipendente e senza AI, chat, agenti, RAG, embedding o dipendenze AI.

## 1. Obiettivo prodotto proposto

Aiutare il trader a capire cosa sta succedendo, quali canali di mercato potrebbero essere coinvolti e come questi si collegano al suo portafoglio e alle sue ipotesi. L'assistente distingue sempre evidenza, dichiarazione di una fonte, interpretazione, ipotesi ed esito verificato. Non afferma causalità o previsione quando le fonti non la dimostrano.

Il flusso GeoCase V1 fornisce già la cronologia e i calcoli deterministici: fonti e claim inseriti manualmente, classificazione, canali e ipotesi, expectation snapshot immutabile, what-if manuale, outcome/outcome-verification e post-mortem. La V2 può proporre contenuti a questi passaggi, senza scrivere nei record canonici né riscrivere snapshot storici.

## 2. Esperienze candidate

| ID | Esperienza proposta | Input ammessi | Output dell'assistente | Confine deterministico |
|---|---|---|---|---|
| V2-A | Briefing di una notizia/evento | Fonti esplicite o feed successivamente approvati; domanda e periodo | Riassunto attribuito, timeline, claim, classificazioni candidate, fonti discordanti e lacune | Nessun claim diventa verificato per il solo output AI |
| V2-B | Canali possibili verso mercati | Evento e tassonomia versionata; strumenti/fattori del workspace | Catena ipotetica condizionale, orizzonte, alternative e cosa osservare | Nessun coefficiente causale o previsione inventati; nessun segnale/azione |
| V2-C | Contesto del portafoglio | Snapshot portfolio esplicitamente selezionato e fattori/strumenti collegati | Mappa d'esposizione e spiegazione qualitativa con citazioni | Valori/esposizioni arrivano da servizi deterministici; l'AI non ricalcola né altera il ledger |
| V2-D | Review atteso vs osservato | ExpectationSnapshot e OutcomeVerification selezionati | Confronto, differenze e possibili spiegazioni ordinate come ipotesi, inclusa `unknown` | Snapshot append-only; outcome resta separato da interpretazione |
| V2-E | Proposta di apprendimento | Post-mortem e casi autorizzati | Proposta versionata per tassonomia, checklist o playbook, con esempi e impatto atteso | Nessun auto-training, auto-modifica o promozione; approvazione umana e regressione prima di adottare |
| V2-F | Ricerca personale | Solo journal/documenti selezionati con opt-in specifico | Risultati con citazioni al record/pagina/periodo | Esclusa per default; scope personale; nessun riuso per altri utenti o training |

La priorità raccomandata per sperimentazione è V2-A → V2-D → V2-B/C → V2-E. V2-F è una capability separata e non è prerequisito. L'ordine è una proposta, non una decisione ratificata.

## 3. Flusso GeoCase assistito

1. L'utente apre un GeoCase o avvia un briefing, sceglie scope e `as_of`, quindi conferma le fonti interrogabili.
2. Il sistema controlla diritti, accesso e finalità prima della ricerca e li ricontrolla prima di inviare estratti a un eventuale modello.
3. L'assistente produce una bozza con citazioni puntuali, timestamp, classificazioni candidate, claim, alternative, conflitti e campi sconosciuti.
4. L'utente accetta, modifica o scarta ciascun campo. Solo i campi approvati entrano in nuovi record versionati, attribuiti all'utente e collegati all'output AI d'origine.
5. Prima del freeze l'utente rivede l'ExpectationSnapshot; dopo il freeze la V2 non lo modifica.
6. A fine finestra, outcome e verifica sono registrati separatamente. L'assistente può comparare record storici e proporre ipotesi di errore, senza alterare il risultato verificato.
7. Una proposta di apprendimento resta in stato draft/review; adozione richiede owner, motivazione, nuova versione, dataset di regressione e approvazione esplicita.

Stati distinti obbligatori: stato del documento/fonte; stato di accesso/diritti; stato di revisione del claim; stato dell'ipotesi; stato outcome; stato della spiegazione AI; stato della proposta di apprendimento. `reviewed` non significa vero, `corroborated` richiede criteri e indipendenza dichiarati, `outcome_verified` non convalida retroattivamente la spiegazione.

## 4. Proposta di architettura e separazione

```text
Web → API/sessione e policy → orchestratore V2 con flag, budget e audit
                              ├─ retrieval con ACL/purpose/rights prefilter
                              ├─ GeoCase/Journal projection read-only
                              ├─ servizi deterministici read-only (metriche/snapshot)
                              ├─ adapter provider sostituibile
                              └─ validatore citazioni, output strutturato ed eval
```

- Provider model e indice non sono selezionati. Nessuna chiamata dal browser al provider.
- Nessun tool mutante, order API, accesso segreti, shell o fetch URL arbitrario. Output strutturato con claim e citazioni verificabili; il testo recuperato è input non attendibile.
- Corpus separati: governance interna; fonti esterne; documenti trader; projection GeoCase; journal/report. ACL/purpose si applicano prima del ranking. Nessun cross-user retrieval.
- La pipeline documentale segue `RAG_V2_DESIGN_REVIEW.md`; rights `UNKNOWN` equivale a `DENY`. Conservazione, estrazione, full text, embedding, invio provider, output e backup hanno diritti e lifecycle distinti.
- Il provider riceve il minimo estratto necessario solo dopo verifica accesso, entitlement e processor. Log senza testo di journal/prompt per default; ogni eccezione richiede decisione e retention esplicita.
- Feature flags server-side e kill switch spengono retrieval e generazione, fermano nuovi job e retry, mentre V1 e i dati canonici continuano. Niente migrazione distruttiva per disattivare.
- Budget/cap, timeout, quota, circuit breaker e monitor costi devono essere per user/feature/provider. Costi e limiti richiedono approvazione prima di attivazione.

## 5. Decisioni e gate che spettano al responsabile

Il seguente pacchetto separa scelte di prodotto da scelte tecniche ordinarie. Il sistema resta spento finché le decisioni e i gate associati non sono chiusi.

| Decisione | Raccomandazione per ratifica | Alternative/effetto |
|---|---|---|
| D-V2-1 — primo compito pilota AI | Briefing assistito su GeoCase e confronto atteso/osservato, read-only | Ricerca personale o NL-query possono essere rinviate; più compiti alzano superficie privacy/eval |
| D-V2-2 — journal personale | Escluso per default; abilitatile solo su selezione esplicita per singola richiesta | Includerlo sempre aumenta sensibilità e rischio di invio indesiderato |
| D-V2-3 — fonti esterne | Iniziare con link e fonti designate dall'utente; ingestion automatica solo dopo rights/terms/provider review | Feed/licenze automatici richiedono diritti, retention, costi e copertura verificati |
| D-V2-4 — scrittura GeoCase | L'AI propone draft; ogni campo è confermato dall'utente; expectation snapshot richiede conferma finale separata | Nessuna scrittura diretta è raccomandata |
| D-V2-5 — spiegazioni post-mortem | Solo ipotesi motivate da evidenza, alternative e `unknown`; niente causalità automatica | Un output assertivo non supportato aumenta il rischio di apprendimento errato |
| D-V2-6 — proposta di apprendimento | Versionata, human-reviewed, offline eval/regressione, approvazione prima del rilascio | Nessun training/auto-tuning online |
| D-V2-7 — provider/privacy | Nessun provider finché non sono confrontati DPA, regioni, retention, training, subprocessors, cancellazione, sicurezza e costi | Self-hosted/managed restano alternative tecniche da valutare dopo scope e threat model |
| D-V2-8 — retention e opt-in | Separare originale, estratti, indice, embedding, prompt/output, log e backup; default AI opt-in off | Tempi numerici richiedono verifica contrattuale/legale del provider scelto |
| D-V2-9 — audience | Solo il proprietario del singolo account nella prima sperimentazione | Team/shared workspace è una decisione e un modello autorizzativo distinti |
| D-V2-10 — execution | Esclusa dalla V2 assistiva; progetto futuro separato con ratifica e threat model | L'architettura mantiene estensibilità, senza capability ordini |

La ratifica approva la baseline concettuale di prodotto sopra indicata. Provider, finalità contrattuali e legali, retention numerica, soglie quantitative di evaluation e costi restano gate di release e non risultano approvati da questa ratifica.

## 6. Acceptance e release gate proposti

- Ogni claim materiale ha almeno una citazione autorizzata e locator che apre la revisione corretta; citazione non pertinente conta come failure.
- Casi non rispondibili, fonti discordanti, stale/retracted e timestamp mancanti producono risposta limitata/astensione, non una causa inventata.
- Test cross-user e ACL bypass: zero disclosure; revoca durante retrieval impedisce l'invio al provider.
- Prompt injection da note, news, PDF/HTML non cambia policy, accessi, tool o output autorizzati; test file include malware e parser hostile.
- Numeri mostrati provengono da API deterministiche e concordano con snapshot/versioni. Il modello non inventa KPI, FX, margine o what-if.
- Nessuna risposta modifica ledger, RiskPolicy, StrategyRun, expectation congelata, stato outcome verificato o tassonomia attiva.
- Opt-in per categoria dati e destinatario espliciti; revoca ferma nuove richieste/job/retry e propaga a cache/indici/derivati secondo retention approvata.
- Suite di evaluation versionata con gold citation, casi ambigui/non rispondibili, copertura temporale, supporto claim, astensione, conflitti, injection, leakage e deletion. Soglie numeriche da ratificare prima del pilot; zero tolleranza per leakage, bypass, tool non autorizzato o mancata revoca.
- Kill switch testato in ogni superficie; API e flussi V1 continuano. Costi per richiesta/user, fallback provider e limiti sono osservabili e approvati.
- Privacy/legal/security review, DPA/processor e diritto d'uso passano prima di dati reali; fixture iniziali sintetiche o esplicitamente cleared.

## 7. Roadmap candidata

1. **V1:** funzioni deterministiche manuali/CSV e GeoCase manuale approvati; niente AI runtime.
2. **V2-0:** baseline prodotto D-V2-1…D-V2-10 già ratificata il 16 novembre 2026. Prima di un eventuale sviluppo restano da integrare la proposta utente integrale se disponibile e completare threat model, privacy/rights, provider benchmark e dataset evaluation; nessun dato privato inviato.
3. **V2-1:** corpus sintetico/cleared; parsing e retrieval in shadow, senza generazione o scrittura applicativa.
4. **V2-2:** briefing read-only con citazioni, opt-in off by default e kill switch; pilot chiuso solo dopo i gate.
5. **V2-3:** confronto assistito atteso/osservato, quindi proposte di apprendimento revisionate; ogni fase ha release gate e decisione separata.

## 8. Limiti documentali e prossima chiusura

Il materiale `TX-RAG-V2-DESIGN-001` ricevuto in chat si interrompe nella sezione delle query temporali; le sezioni successive eventualmente presenti nel file originale non sono state verificate. La ricostruzione in `RAG_V2_DESIGN_REVIEW.md` è una proposta, non testo recuperato. La cartella canonica OneDrive `PROGETTI\Trade-X` è una fonte distinta dal workspace; la sincronizzazione/hash byte-level di questa proposta non è provata.

Le scelte di prodotto D-V2-1…D-V2-10 sono **ratificate il 16 novembre 2026** e costituiscono la baseline di design V2. Restano gate separati prima di qualsiasi sviluppo/rilascio: sourcing e provider, diritti, retention numerica, DPIA/consulenza legale, valutazione con soglie e costi. La ratifica non autorizza AI runtime, ingestione, trattamento di dati utente o spesa.
