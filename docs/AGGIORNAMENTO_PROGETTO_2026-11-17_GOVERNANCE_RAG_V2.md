# Aggiornamento Trade-X — gate operativi concettuali RAG V2
**Data:** 17 novembre 2026  
**Ambito:** chiarimenti emersi dalla review indipendente della documentazione RAG V2

## Modifiche progettuali
`RAG_V2_DESIGN_REVIEW.md` specifica ora che `as_of` determina la revisione storicamente disponibile, ma non sostituisce l’autorizzazione corrente. ACL, finalità e diritti si ricontrollano prima di provider, risposta API/UI, replay cache e apertura delle citazioni.

Sono inoltre esplicitati: annullamento di job e retry dopo revoca/kill switch; test della revoca tra retrieval, invio al modello e UI; selezione Journal esplicita per ogni richiesta; citazione autorizzata e pertinente per ogni claim materiale; screening dei contenuti sensibili, review umana dei casi ambigui, identità/versione e locator stabili per chunk/embedding; hard-fail test per ACL bypass, divulgazione, tool non autorizzati e revoche non applicate, con regressione versionata al variare di parser/modello/policy.

## Stato e limiti
La review indipendente Sol 6.1 del delta è **PASS**, senza rilievi P0–P3, per coerenza concettuale con la baseline V2 ratificata. L’effettiva sincronizzazione dei controlli, il comportamento provider e l’enforcement runtime restano **NOT_RUN**. Soglie quantitative, provider, diritti, privacy/legal, retention e rollout restano gate V2 aperti; non è autorizzata né aggiunta alcuna capability AI a V1.

Nessuna ingestione, provider, repository, deployment o costo è stato modificato.
