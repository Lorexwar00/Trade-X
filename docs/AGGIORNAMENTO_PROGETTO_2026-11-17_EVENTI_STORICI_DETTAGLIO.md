# Aggiornamento Trade-X — dettaglio archivio eventi V2
**Data:** 17 novembre 2026  
**Ambito:** completamento della baseline concettuale V2 su richiesta dell’utente

## Decisione e risultato
La capability di notizie/eventi storici e backtest event-driven resta collocata in V2. Su delega dell’utente, è stato scelto di progettarne ora la struttura sufficiente a guidare l’architettura, rinviando la specifica implementativa delle fonti e l’acquisizione dati.

La specifica `STORICO_EVENTI_E_BACKTEST_V2.md` ora esplicita cosa può sostituire la copia integrale dell’articolo: classificazione controllata; entità/geografie/strumenti collegati con tipo di evidenza; snapshot dell’aspettativa pre-evento e sua fonte/versione; valore o esito osservato; eventuale sorpresa derivata solo con definizioni e unità compatibili; misure della reazione del mercato su finestre dichiarate. Ogni record mantiene fonte, versione e timestamp di disponibilità. Outcome e revisioni successive non diventano input prima di essere conoscibili.

## Regole e limiti
- “Nessun evento” è distinto da dato mancante, copertura incompleta o timestamp non dimostrabile.
- Consensus e sorpresa numerica si usano solo se serie storiche, definizioni, diritti e timestamp risultano adeguati; non sono promessi per ogni categoria di notizia.
- Il contenuto integrale non è conservato per default. Riferimenti, fatti strutturati e derivati restano subordinati ai diritti e alla retention.
- Nessun punteggio universale di impatto/direzione, causalità o suggerimento operativo è introdotto.
- V1 resta invariata: nessuno storico news/eventi nel runner e nessuna dipendenza AI/RAG.

## Verifiche
Review indipendente Sol 6.1: primo esito **FAIL**, due rilievi P2, entrambi corretti nel documento. Oltre alla selezione deterministica di una sola revisione per `event_id`, è ora esplicito che la proiezione temporale precede l’accesso ai campi e i controlli ACL/diritti; una revisione più recente ma non autorizzabile blocca o rende `na`/`partial` l’input e non consente il fallback alla revisione precedente. Aggiunta fixture per originale autorizzato e correzione/tombstone non autorizzato. Review indipendente finale Sol 6.1: **PASS**, zero rilievi P0–P3 nel delta. È una review documentale; test runtime: **NOT_RUN**. Ricerca fonti/licenze e verifica copertura: **NOT_RUN**. Non sono stati acquisiti dati né modificati repo, provider, cloud, deployment o costi.
