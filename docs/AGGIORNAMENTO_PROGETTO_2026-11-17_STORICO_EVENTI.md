# Aggiornamento Trade-X — storico eventi per backtest V2

**Data:** 17 novembre 2026  
**Ambito:** decisione sul livello di progettazione; nessuna implementazione o acquisizione dati

## Decisione registrata

L’utente ha confermato che l’archivio di eventi/notizie storici collegato a GeoCase e utilizzabile nei backtest appartiene alla V2, delegando la scelta del livello di progettazione. Si completa ora il contratto concettuale necessario per orientare la V1 senza introdurre dipendenze: record compatti e revisionati, separazione GeoCase / Historical Event Set / Market Outcome, disponibilità point-in-time dimostrabile, snapshot immutabili dei run, input DSL deterministici e acceptance anti-lookahead.

La specifica di riferimento è `STORICO_EVENTI_E_BACKTEST_V2.md`. Un audit Luna 6 e la review indipendente Sol 6.1 hanno valutato adeguato questo livello concettuale; Sol non ha rilevato rilievi P0–P3.

## Cosa resta da progettare prima di un’implementazione V2

- fonti e archivi candidati, copertura temporale/strumenti/paesi e qualità misurabile;
- diritti di consultazione, conservazione, trasformazione, backtest ed esposizione dei risultati;
- metodo di acquisizione/import, schema fisico, retention, cancellazione e costi;
- tassonomia operativa, UX e API DSL definitive, soglie di copertura e gate di attivazione.

Queste scelte richiedono ricerca e verifica sui dati e sui termini reali; nessuna fonte o provider è selezionato né autorizzato da questo aggiornamento. Un archivio deterministico di eventi è separato dalla capability AI: eventuale classificazione AI in V2 resterebbe una bozza revisionabile e non è un prerequisito.

## Confini e verifiche

V1 resta senza AI, chat, agenti, RAG e senza storico news/eventi come input per Strategy Lab. Nessun articolo viene copiato per default; nessun dato è stato acquisito; nessun provider, repository, Railway, deployment o costo è stato modificato.

- Direzione V2: approvata dall’utente.
- Livello di design concettuale: baseline proposta, audit Luna **PASS**, review Sol 6.1 **PASS**.
- Fonti, licenze, copertura, pipeline e implementazione: **NOT_RUN / gate V2 aperti**.
