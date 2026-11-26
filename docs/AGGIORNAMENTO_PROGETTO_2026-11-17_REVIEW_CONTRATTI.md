# Aggiornamento Trade-X — review dei contratti DF-03…DF-07

**Data:** 17 novembre 2026  
**Ambito:** coerenza documentale delle specifiche candidate; nessuna implementazione o deploy

## Decisioni applicate

Non sono state prese nuove decisioni di prodotto. Sono state concretizzate specifiche tecniche necessarie a rendere coerenti contratti già approvati:

- L’import CSV distingue `fill`, `cash_movement` e `source_pnl_observation` per riga; un file omogeneo dichiara il tipo predefinito e un file misto usa la colonna `row_kind`. Ogni riga accettata produce una sola risorsa. P&L fonte non crea movimenti contabili.
- Una correzione di un’osservazione P&L importata conserva la provenienza `csv`; solo la revisione radice possiede la riga CSV e il commit link, le revisioni successive ereditano la lineage via `supersedes_id`.
- I KPI richiedono prove e motivazioni coerenti con lo stato; `unbounded` conserva valore nullo con numeratore positivo, denominatore zero e motivo. `insufficient_data` resta uno stato di run/window; i KPI usano `unavailable` o `partial` motivato.
- Per il funded spot, i tre campi margine iniziale, margine di mantenimento e funding sono obbligatoriamente `not_applicable`. I profili margin/CFD mantengono i propri campi espliciti.
- La policy Risk è revisionata append-only con `If-Match`; l’attivazione di ciascun alert richiede sia l’opt-in master della policy sia quello della regola. Una FK composta impedisce di accoppiare policy e snapshot di conti diversi; valutazioni e alert storici sono append-only.
- Il what-if resta obbligatoriamente collegato a GeoCase e snapshot; “standalone” significa senza aspettativa congelata. Il contratto OpenAPI accetta i metadati ResourceMeta; gli shock sono vincolati allo stesso run e le righe escluse non hanno valori pre/post.

## File aggiornati

`openapi-v1-candidate.yaml`, `schema-v1-candidate.sql`, `API_CONTRACT_V1.md`, `DATA_MODEL_CONTRACT_V1.md`, `CONTABILITA_IMPORT.md`, `STRATEGY_EVALUATION.md`, `STRATEGY_FX_MARGIN_CFD.md`, `RISK_PERFORMANCE.md`, `DB_ACCESS_AND_IMMUTABILITY.md`, `ROUTE_INVENTORY.md`, `TECHNICAL_DESIGN_FREEZE.md`, `CONTROLLO_PROGETTO.md` e `DIARIO_PROGETTO.md`.

## Verifiche ed esito

- Review indipendente Sol 6.1 dopo le correzioni e l’allineamento dei conteggi: **PASS**, zero rilievi P0–P3 nel perimetro revisionato.
- Static scan: 88 path, 115 operationId unici (114 di prodotto più `getHealth`), 114/114 operationId prodotto citati nel crosswalk; 158 chiavi schema uniche, 157 schema referenziati e zero nomi di schema irrisolti.
- Parser YAML/OpenAPI, esecuzione del DDL aggiornato, grants/RLS e test runtime: **NOT_RUN**. La review documentale non equivale a validazione semantica o runtime.
- Freeze tecnico complessivo: **NOT_READY**. DF-03…DF-07 restano aperti per gli altri criteri indicati in `TECHNICAL_DESIGN_FREEZE.md`; non si avvia il mandato di sviluppo.

Nessun nuovo provider, dataset, repository, servizio Railway o costo è stato selezionato o modificato. Nessun commit, push, merge, pubblicazione o deploy.
