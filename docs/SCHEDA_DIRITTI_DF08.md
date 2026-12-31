# Scheda diritti dati — DF-08

Stato: **revisore registrato, dataset non ancora autorizzato**.

| Voce | Valore |
|---|---|
| Revisore dei diritti | Lorenzo (responsabile) |
| Supporto legale | CLO di Omnia-X (da consultare per la clearance; nessun parere ricevuto) |
| Fonte dei dati | Broker da scegliere. Scelta proposta: esportazione manuale in CSV dal conto del titolare, senza API e senza licenze di dati; i dati restano del titolare. Da confermare |
| Archiviazione | Postgres su Railway, regione UE (da confermare in fase di attivazione) |
| Identity provider | Su Railway, se possibile; scelta da confermare |
| Clearance legale | **Non ottenuta** |
| Dataset autorizzato | **No** — il flusso OHLCV resta disattivato finché non c'è clearance |

## Cosa serve per chiudere DF-08

1. Parere del CLO di Omnia-X sull'uso del file caricato (archiviazione, grafici privati, export).
2. Conferma del responsabile sull'ambito: uso personale, nessuna redistribuzione.
3. Conferma della scelta proposta (export manuale CSV) e verifica delle condizioni d'uso del broker per l'export (uso personale, archiviazione, grafici, export), con provenienza scritta.
4. Test runtime che il rifiuto di dati senza clearance funzioni (AC-V1-06a).

Fino a quel momento il flusso grafici resta disabilitato e usa solo dati sintetici marcati.

## Verifica fonte: Alpaca (sito ufficiale, 14-12-2026)

Verificato sulla documentazione ufficiale (`docs.alpaca.markets/us/docs/about-market-data-api`):
- Piano **Basic** gratuito per i conti Trading API (paper e live): azioni e ETF USA; tempo reale solo IEX; websocket 30 simboli; storico dal 2016; **storico limitato agli ultimi 15 minuti**; 200 chiamate API storiche al minuto.
- Piano Algo Trader Plus a 99 USD/mese: copertura completa di tutte le borse USA, nessuna limitazione storica, 10.000 chiamate al minuto.
- Opzioni nel Basic: feed indicativo, 200 quote websocket, storico con ritardo di 15 minuti.
- I piani Broker API sono per partner che integrano Alpaca come backend: non si applicano a un uso personale.

Documenti legali presenti sulla pagina ufficiale `alpaca.markets/disclosures`, sezione Securities Agreements: "Alpaca Terms & Conditions", "NASDAQ OMX Global Subscriber Agreement", "NYSE Market Data Display Services Agreement". Non ancora letti: il contenuto dei termini su uso personale, ridistribuzione e visualizzazione. Senza quella lettura non posso dire se l'uso personale di un file esportato sia consentito.

**Da fare prima della clearance del CLO:**
1. Leggere "Alpaca Terms & Conditions" e il capitolo sui dati di mercato, con citazioni testuali.
2. Leggere i due accordi di sottoscrizione delle borse (NASDAQ e NYSE) e verificare le condizioni per uso personale e visualizzazione.
3. Confermare se l'export manuale CSV è coperto dalle stesse condizioni o richiede un piano diverso.
