# Trade-X V2 — archivio storico eventi per GeoCase e Strategy Lab

**Stato:** direzione V2 approvata dall’utente il 17 novembre 2026. Il contratto concettuale (entità, revisioni, tempi point-in-time, manifest, confine GeoCase/Strategy Lab e acceptance anti-lookahead) è progettato ora come baseline proposta. Non è ancora una specifica implementativa congelata: fonti, licenze, copertura, ingestion, schema fisico, DSL concreta e soglie restano gate di progettazione/approvazione V2. Non amplia la V1 né autorizza fonti/provider o raccolta/uso di dati.

## Decisione sul livello di progettazione — 17 novembre 2026

Su delega dell’utente, la funzionalità viene progettata ora quanto basta per fissare i confini di prodotto e impedire retrofit: archivio eventi compatto e revisionato, legame tipizzato con GeoCase, snapshot immutabile selezionabile nei run, disponibilità dimostrabile al decision time, outcome separati dagli input e acceptance per correzioni/gap/leakage. La presente specifica costituisce questa baseline concettuale.

Non si dettagliano oggi pipeline operativa, schema DB definitivo, provider, catalogo di notizie, profondità temporale, copertura strumenti/paesi, licenze, retention numerica, costi o superficie UX/DSL: occorrono ricerca e prove sulle fonti disponibili, approvazioni sui diritti e misure di qualità/costo. Questi elementi diventano gate V2 prima di acquisire o abilitare dataset. Lo storico eventi è una capability deterministica distinta dall’AI; l’eventuale classificazione AI è opzionale, V2-only, produce bozze revisionabili e non è presupposta dal modello.

## Obiettivo

Conservare una rappresentazione compatta e versionata degli eventi storici, collegarla al ciclo GeoCase e poterla selezionare come input deterministico per futuri backtest. Il sistema conserva fatti, classificazioni, provenienza e tempi; non ha bisogno di duplicare il testo integrale delle notizie. Le reazioni di mercato sono calcolate separatamente su serie autorizzate e non diventano retroattivamente informazioni disponibili alla strategia.

## Tre oggetti distinti

1. **GeoCase:** dossier per analizzare un evento specifico, formulare e congelare un’aspettativa, registrare ciò che è avvenuto e scrivere il post-mortem. Le sue interpretazioni, aspettative e revisioni successive non sono automaticamente input di una strategia storica.
2. **Historical Event Set:** dataset append-only di revisioni puntuali nel tempo. Ogni revisione contiene soltanto gli attributi che si dichiarano conoscibili da un partecipante al mercato in quel momento; un run seleziona una revisione immutabile.
3. **Market Outcome:** misure descrittive calcolate da OHLCV o altre serie con diritti adeguati, per finestra e formula esplicite. Non sono il “risultato della notizia”, non provano causalità e non sono disponibili come input prima che la finestra sia conclusa e i dati siano divenuti disponibili.

I tre oggetti possono riferirsi allo stesso `event_id`, ma mantengono ID, versioni, tempi, diritti e lifecycle distinti. L’esito fattuale dell’evento (per esempio una proposta approvata, respinta o ritirata) è distinto dalla variazione di prezzo osservata.

## Record compatto proposto

### Dati utili a una strategia, senza archiviare l’articolo

Per rendere il record utile al backtest, la baseline V2 distingue quattro gruppi compatti. Non tutti i campi saranno disponibili per ogni evento; mancanti e copertura incompleta vanno rappresentati esplicitamente, mai convertiti in “nessuna notizia”.

1. **Identità e classificazione:** tipo/sottotipo controllati, area e soggetti coinvolti, strumenti o valute potenzialmente collegati con tipo di relazione (`declared`, `source_supported`, `trader_hypothesis`), fase dell’evento e gravità fattuale solo se definita da una tassonomia verificabile. Nessun punteggio universale di impatto o direzione attesa del prezzo.
2. **Cosa si sapeva prima:** quando esistono dati storici leciti e affidabili, valore/intervallo atteso, unità, riferimento e versione della stima (per esempio consensus), fonte e `available_at`. La stima va salvata come snapshot precedente all’uscita del dato; non va rimpiazzata con il consensus oggi disponibile.
3. **Cosa è stato comunicato:** valore o esito effettivo, unità, fonte e prima disponibilità verificabile. Un eventuale `surprise` è una derivazione deterministica soltanto se atteso ed effettivo hanno la stessa definizione, unità e periodo; conserva formula e riferimenti agli input. Diventa disponibile non prima del valore effettivo.
4. **Cosa ha fatto il mercato:** rendimenti/variazioni, volatilità o altre misure su finestre dichiarate, ottenuti da serie di mercato autorizzate e versionate. Sono outcome descrittivi separati dall’evento e dall’input strategico; si registrano benchmark, strumento, finestra, timezone, formula, copertura e disponibilità dei dati.

Per eventi senza consensus numerico, il sistema conserva la classificazione e il fatto strutturato disponibili, senza inventare una sorpresa quantitativa. Aspettative qualitative del trader appartengono allo snapshot GeoCase e si possono usare in uno studio solo se congelate prima e se il run le seleziona esplicitamente; non sono ground truth né un feed storico generico. Un articolo integrale non è necessario per questa struttura: in genere bastano identificativo della fonte, emittente, URL/riferimento ammesso, timestamp, localizzatore, diritti e breve fatto strutturato. L’eventuale titolo/riassunto dipende comunque da diritti e retention.

La prima release V2 dovrà confrontare dataset disponibili e diritti prima di decidere se consensus e sorprese storiche siano abbastanza coperti e affidabili. Se non lo sono, la funzione resta limitata a categorie/eventi manualmente strutturati, senza promettere backtest macro completi.

### Identità e revisione

- `event_id` stabile e `event_revision_id` immutabile;
- `event_set_id`, `event_set_revision_id` e hash del manifest;
- `taxonomy_id` e `taxonomy_version`;
- stato della revisione: `draft`, `reviewed`, `corrected`, `disputed`, `retracted`;
- riferimenti a revisioni precedenti e motivazione di correzione, senza sovrascrivere il record già incluso in un run.

### Contenuto strutturato

- categoria primaria e tag controllati (macro, banca centrale, geopolitica, elezioni/policy, società, supply chain/energia, cyber/sicurezza, altro/sconosciuto);
- breve fatto neutro scritto o confermato da una persona, stato fattuale (`reported`, `confirmed_by_source`, `disputed`, `corrected`, `withdrawn`) e riferimento alla fonte;
- esito fattuale dell’evento, se disponibile, come claim revisionato e collegato alla fonte;
- area geografica e collegamenti espliciti a entità/strumenti; ogni legame indica se è dichiarato, verificato da fonte o ipotesi del trader;
- facoltativi valori numerici con unità e definizione della fonte, evitando score universali d’impatto o direzione di prezzo.

Testo articolo, estratti estesi, immagini e trascrizioni non sono archiviati per default. Un titolo o riassunto breve può essere conservato soltanto se inserito/lecito, con owner e retention espliciti. In V2 ogni acquisizione o trasformazione dipende dai diritti effettivi; un URL pubblico da solo non concede licenza. Una fonte non acquisibile può restare un riferimento bibliografico ammesso, etichettato come non esaminato.

## Semantica point-in-time: condizione per l’uso nel backtest

Non collassare questi timestamp:

- `event_at`: quando l’evento è accaduto o è iniziato;
- `published_at`: data/ora attribuita alla pubblicazione della fonte;
- `available_at`: primo momento documentabile in cui **la specifica revisione e tutti i campi usati dalla strategia** erano accessibili a un partecipante tramite una fonte consentita;
- `captured_at` / `ingested_at`: quando il trader o Trade-X ha acquisito il record;
- `outcome_available_at`: quando un outcome o una misura di mercato è diventata conoscibile.

Una notizia inserita mesi dopo non può ricevere `available_at = event_at` per comodità. `published_at` storico non prova, da solo, che la stessa classificazione fosse allora disponibile. Se la fonte non offre un timestamp/versione affidabile per i campi effettivamente esposti, `available_at` è sconosciuto e la revisione è esclusa dagli input Strategy Lab. Il record può restare consultabile in GeoCase come analisi retrospettiva.

Ogni nuova classificazione, correzione o arricchimento produce una nuova revisione con il suo `available_at`; non modifica la conoscenza disponibile nei run precedenti. Le revisioni del GeoCase create dopo il decision time, inclusi expectation snapshot, OutcomeVerification e post-mortem, non entrano nella vista storica della strategia.

### Proiezione delle revisioni al decision time

Per ogni `event_id`, si determina al massimo una revisione temporalmente applicabile nello snapshot selezionato: l’ultima inclusa con `available_at <= decision_time`, ordinata prima per `available_at` e poi per numero di revisione monotono; `revision_id` stabile rompe eventuali parità residue. Questa proiezione point-in-time è calcolata prima di usare i campi dell’evento e registrata nel manifest del run. Le revisioni future restano nello storico/version graph, ma non possono sostituire quella applicabile prima della propria disponibilità.

Una correzione sostituisce la revisione precedente soltanto dal proprio `available_at`; i run anteriori continuano a vedere la versione precedente. Una revisione `retracted` è una tombstone: dalla sua disponibilità l’evento non alimenta `event_has` o `event_count`, ma i run storici precedenti la conservano. Dopo la proiezione temporale si verificano ACL, diritti, finalità e stato operativo prima di esporre o calcolare i campi selezionati. Se la revisione più recente applicabile non è autorizzabile o utilizzabile, il risultato è bloccato o `na`/`partial`: è vietato ripiegare automaticamente sulla revisione precedente, anche se quest’ultima ha diritti validi, perché ciò ripristinerebbe contenuti superati o ritirati. Il controllo usa soltanto metadati minimi del version graph ammessi dalla policy; valori e contenuti restano inaccessibili finché il gate non passa. Un evento `disputed` resta distinguibile come tale e non viene convertito in “nessun evento”: per default non è un input booleano certo; deve risultare `na`/`partial`, salvo policy di run esplicita e versionata che consenta di includerlo con il suo stato. In questo modo correzioni, ritiri e contestazioni non duplicano eventi né riscrivono il passato.

## Flusso futuro V2

1. Registrare fonte, diritti, provenienza e finalità; rifiutare ingestion/processing se diritti richiesti sono `UNKNOWN`, scaduti o revocati.
2. Creare una proposta di evento strutturata. Un eventuale modello AI può suggerire fatti, classificazioni o collegamenti soltanto come bozza con citazioni/localizzatori; nessuna proposta diventa un input prima della conferma umana e dei controlli sulla fonte.
3. Salvare revisione e timestamp di disponibilità, confermati dal reviewer. Se il tempo storico non è dimostrabile, marcare `retrospective_only`.
4. Aggiungere la revisione a un `Historical Event Set`, con taxonomy, scope, periodo, diritti, hash, elenco revisioni e stati di copertura.
5. Collegare un GeoCase per l’analisi individuale senza fondere i suoi post-mortem con il dataset strategico.
6. Calcolare eventuali outcome su dataset di mercato autorizzati, registrando strumenti, revisioni OHLCV, finestre, formula, valuta e qualità. Conservare riferimenti/hash e risultati derivati consentiti; non duplicare le barre se non richiesto dai diritti.
7. Eseguire il backtest su snapshot immutabile dell’event set e delle serie OHLCV. Lo Strategy manifest include set/revision/hash, taxonomy e versioni parser/formule.

Manuale/CSV è la prima strada da valutare per limitare dipendenze; non è ancora un metodo di ingestione ratificato per V2. Feed, archivi/news API, termini commerciali, copertura, retention e costi sono decisioni/gate separati da verificare prima di scegliere una fonte.

## Integrazione deterministica con Strategy Lab — proposta V2

La strategia riceve un’interfaccia stretta, read-only e versionata, non testo libero o interi GeoCase. Primitive candidate:

- `event_has(category_id, instrument_id, lookback)`;
- `event_count(category_id, instrument_id, lookback)`;
- eventuale accesso a un attributo numerico soltanto se unità, fonte, semantica e disponibilità sono esplicite.

In ogni decision batch il motore risolve lo snapshot e proietta una sola revisione temporalmente applicabile per `event_id`; solo dopo verifica ownership, diritti, finalità e stato operativo, prima di accedere ai campi dell’evento. Un gate fallito non riattiva una revisione precedente: il run si blocca o produce `na`/`partial` secondo la policy dichiarata. Il lookback è definito in tempo UTC; categorie e strumenti sono riferimenti a dizionari/versioni congelati. Stato sconosciuto o copertura incompleta restituisce `na`/`partial`, mai `false`/zero come se fosse un insieme completo senza eventi. Si riusano la griglia eventi, il batch simultaneo e il fill non prima del successivo open già previsti da `tx-evaluation-v1`/D4–D6.

Outcome, rendimenti successivi, revisioni future, commenti di post-mortem, sentiment o score generati dall’AI non sono input ammessi nel decision time storico. Un risultato del run resta una simulazione descrittiva, senza claim di causalità o garanzia predittiva.

## Acceptance e gate per una futura release V2

- Una revisione pubblicata a `t` non può influire su decisioni precedenti a `t`; fixture include event_at anteriore alla pubblicazione.
- Una revisione acquisita tardi partecipa solo da `available_at` provato; timestamp assente/ambiguo la esclude dal run.
- Una correzione a `t+1` cambia l’event set successivo ma non il manifest, la decisione o il risultato del run precedente.
- Fixture originale → correzione → ritiro: prima della correzione è eleggibile solo l’originale; dopo la correzione è eleggibile solo la versione corretta; dopo il ritiro nessuna revisione contribuisce al conteggio. Nessun run conta due revisioni dello stesso `event_id`.
- Fixture con originale autorizzato e correzione/tombstone temporalmente applicabile ma non più autorizzata: input bloccato o `na`/`partial`, senza fallback all’originale; il contenuto della revisione non autorizzata non viene esposto.
- Fixture contestata: lo stato disputed non viene trattato come evento certo o come assenza; il run rende `na`/`partial` per default oppure registra la policy esplicita e versionata che l’ha ammesso.
- Outcome su finestra `t…t+h` è indisponibile fino a `outcome_available_at`; una strategia non può leggere range/return/post-mortem futuri.
- Categorie, membership, entity link e unità hanno taxonomy/version/hash; la modifica della tassonomia richiede un nuovo snapshot/run.
- Rights/retention sono autorizzati per conservazione, estrazione/trasformazione, backtest e output; revoca blocca nuovi run e applica la disposizione ai derivati secondo la policy.
- Import batch CSV è idempotente, preview-first, correggibile e riconciliabile; data/timezone/duplicati ambigui non vengono indovinati.
- Test isolamento owner, eventi duplicati collegati esplicitamente, fonti conflittuali, gap, dati parziali, campi retrospettivi e ricalcolo ripetibile.
- Review privacy, legal, rights, sicurezza, fonti/dataset, qualità e benchmark dimostra copertura sufficiente; in assenza si presenta una limitazione esplicita e si disattiva l’input event-driven.

## Confine V1 e stato

V1 mantiene il ciclo GeoCase manuale, descrittivo e separato dal runner; Strategy Lab V1 resta basato sui dataset e sulle regole già ratificate, senza feed/storico news come input, AI, classificazione automatica o nuove dipendenze. La funzionalità event-driven è una direzione V2 ora registrata dall’utente, ma le fonti, il perimetro dei dati, le funzioni DSL, l’AI ammessa e i diritti devono passare il design e i gate V2 prima dell’attivazione.
