# Aggiornamento Trade-X — review e regole di revisione eventi V2

**Data:** 17 novembre 2026  
**Ambito:** precisazione della baseline architetturale per notizie/eventi storici in GeoCase e Strategy Lab V2

## Risultato

L’idea resta in V2. La specifica `STORICO_EVENTI_E_BACKTEST_V2.md` progetta ora il contratto concettuale sufficiente a orientare l’architettura V1 senza implementare l’archivio, acquisire dati o scegliere provider.

Il record compatto può rappresentare categoria e fase dell’evento, area e soggetti, collegamenti tipizzati a strumenti/valute, fatto e stato di verifica, aspettativa pre-evento con fonte/versione/tempo, dato osservato, eventuale sorpresa deterministica con unità compatibili e outcome di mercato separato. Non serve duplicare per default il testo integrale della notizia. Ogni campo strategico mantiene provenienza, versione, diritti e disponibilità point-in-time; esiti successivi e post-mortem non diventano input retroattivi.

## Review indipendente e correzioni

La review Sol 6.1 iniziale ha rilevato due problemi P2: mancava la selezione di una sola revisione per `event_id`, con rischio di doppio conteggio; inoltre un gate diritti fallito sulla revisione più recente poteva teoricamente far riapparire la precedente.

La specifica ora stabilisce che:

- il motore seleziona una sola revisione temporalmente applicabile nello snapshot, con ordinamento deterministico per `available_at`, numero di revisione e ID stabile;
- correzioni e ritiri hanno effetto solo dal proprio timestamp; il ritiro è una tombstone e i run antecedenti restano ricostruibili;
- il gate ACL/diritti/finalità viene applicato prima dell’accesso ai campi; se la revisione selezionata non è autorizzabile, il run si blocca o produce `na`/`partial`, senza fallback a una versione superata;
- stato contestato non equivale a “nessun evento”; di default è reso `na`/`partial` oppure richiede policy esplicita, versionata;
- acceptance include correzione, ritiro e revisione più recente non autorizzata.

Review indipendente Sol 6.1 finale: **PASS**, zero rilievi P0–P3 nel delta. È una verifica documentale; runtime **NOT_RUN**.

## Confini

V1 resta senza storico news/eventi come input del runner e senza AI, RAG o provider di notizie. Fonte, diritti effettivi, copertura, ingestione, retention, schema fisico, DSL e costi restano gate della progettazione V2. Nessun dato è stato acquisito e nessuna risorsa/cloud/repository/deployment è stata modificata.
