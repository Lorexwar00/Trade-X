# Scheda diritti dati — DF-08

Stato: **revisore registrato, dataset non ancora autorizzato**.

| Voce | Valore |
|---|---|
| Revisore dei diritti | Lorenzo (responsabile) |
| Supporto legale | CLO di Omnia-X (da consultare per la clearance; nessun parere ricevuto) |
| Fonte dei dati | File OHLCV caricato dal responsabile. Nessun broker, nessun provider esterno |
| Archiviazione | Postgres su Railway, regione UE (da confermare in fase di attivazione) |
| Identity provider | Su Railway, se possibile; scelta da confermare |
| Clearance legale | **Non ottenuta** |
| Dataset autorizzato | **No** — il flusso OHLCV resta disattivato finché non c'è clearance |

## Cosa serve per chiudere DF-08

1. Parere del CLO di Omnia-X sull'uso del file caricato (archiviazione, grafici privati, export).
2. Conferma del responsabile sull'ambito: uso personale, nessuna redistribuzione.
3. Verifica che il file contenga solo dati di cui si hanno i diritti, con provenienza scritta.
4. Test runtime che il rifiuto di dati senza clearance funzioni (AC-V1-06a).

Fino a quel momento il flusso grafici resta disabilitato e usa solo dati sintetici marcati.
