# Trade-X · Revisione e passaggio di consegne

Base di confronto `8f1309da87f9964f7c0c15b74a1f3916603d96db`. Questa nota descrive la versione del laboratorio allegata alla consegna. I documenti di progetto e i manifest precedenti conservano la storia delle scelte e il perimetro di allora.

## Cosa ho trovato

| Area | Riscontro sulla base | Scelta per questa versione |
| --- | --- | --- |
| Prodotto | La pagina iniziale rimandava alla navigazione di anteprima. La scheda Strategie descriveva funzionalità future. | Dare accesso immediato alla costruzione di una strategia e conservare l'anteprima in un percorso separato. |
| Regole | Le decisioni D1–D6 sono articolate. La sintassi proposta descrive un linguaggio molto più ampio della prima esperienza richiesta. | Quattro modelli con parametri espliciti, leggibili sia dal modulo sia come testo. Validazione dei limiti e rifiuto della logica non supportata. |
| Dati | Il normalizzatore di apps/api/app/csv_preview.py riguarda il tracciato contabile. | Lettore indipendente di dati di mercato. Gli eseguiti reali non entrano nella simulazione. |
| Calcoli | Una classifica può premiare risultati casuali, periodi già visti e scambi ineseguibili. | Taglio dei dati prima della generazione, confronto passivo, costi per lato, numero di cicli e verifica esplicita separata. |
| Servizio | Quattro operazioni nel contratto API eseguibile. Sessione completa e mutazioni personali ancora da realizzare. | Nessun nuovo endpoint personale. Il laboratorio funziona anche in un file locale. |
| Dipendenze | Le due liste di dipendenze Python fissano versioni diverse di pydantic-core (2.50.4 e 2.50.5). | La procedura di verifica isola il validatore dei contratti dalla base API. |

## Orientarsi nel codice

Tutto il laboratorio si trova in `apps/web/public/lab/`. L'interfaccia e il motore nel file scaricabile derivano dagli stessi sorgenti della versione Next.js.

| File | Responsabilità |
| --- | --- |
| data.js | Accettazione delle barre, controllo delle sedute, esportazione e dati sintetici deterministici |
| rules.js | Traduzione da e verso i quattro modelli di testo |
| engine.js | Indicatori, decisioni, esecuzione alla seduta successiva, cassa, costi, confronto passivo e misure dei risultati |
| research.js | Parametri, varianti, classifica, separazione temporale, impronte e CSV |
| lab.js | Percorsi dell'utente, salvataggi locali e importazioni |
| plot.js | Grafico SVG, interruzioni, lettura da tastiera e puntatore |
| lab.css e index.html | Layout adattivo, elementi di navigazione e interfaccia accessibile |

## Come interpretare una prova

Ogni famiglia parte con la stessa disponibilità. Il confronto passivo compra alla prima apertura. La singola regola attende il tempo necessario per inizializzare gli indicatori, diverso fra modelli. Una media lunga può quindi rimanere in liquidità più a lungo. Il numero di giorni investiti e di cicli è importante quanto la percentuale finale.

La griglia prova sei coppie di periodi ciascuna per medie esponenziali, medie semplici e canali. Per l'RSI combina tre periodi e due coppie di soglie. Il confronto elenca anche le combinazioni senza dati sufficienti. L'esportazione della classifica include le impostazioni e l'impronta della serie. Nessuna strategia viene applicata automaticamente. La scelta resta all'utente.

L'esperimento può essere modificato dopo una verifica. Aumentare dal 60% all'80% la quota di sviluppo può includere nella ricerca dati prima lasciati da parte. Anche una serie aggiornata può contenere molte date già osservate. La memoria delle consultazioni è un promemoria locale per identica serie. Per una verifica indipendente servono un registro durevole, regole bloccate e un periodo successivo mai osservato.

## Riscontri di collaudo

- Superati 33 test JavaScript su dati, regole, motore e ricerca. Una prova cambia la coda della serie e verifica che le metriche e le 24 simulazioni di sviluppo restino identiche. Altri casi coprono posizioni aperte, costo di ingresso, cali massimi, date mancanti e segnali scaduti.
- Chromium a 1440 e 375 pixel con file sorgente, documento unico e servizio web locale. Provati grafico, modifica delle regole, input respinti, simulazioni, stress costi, verifica separata, consultazioni, archivio, file JSON e CSV. Controlli visivi aggiuntivi a 320, 390 e 944 pixel. Nessuna prova fisica su iPhone o Android.
- Compilazione Next.js e verifica TypeScript completate. Provati reindirizzamento iniziale, anteprima e rifiuto delle aree personali non implementate.
- Superati 47 test API con PostgreSQL 17 isolato. Conformità del contratto della base con quattro operazioni e otto schemi. Convalidata la specifica candidata OpenAPI 3.1 con 88 percorsi e 115 operazioni. Applicato il DDL candidato su un secondo database vuoto. Le 115 operazioni restano una specifica.
- Ricalcoli indipendenti Risk 16–21 e GeoCase superati. Il controllo nominale DF-03 trova 328 proprietà su 616 senza colonna omonima nel DDL. È un elenco da mappare, che può includere campi derivati e strutture aggregate. Non dimostra 328 difetti.

## Cosa farei prima di estendere il prodotto

1. **Verificare il metodo su serie autorizzate.** Concordare calendario della sede, rettifiche, valuta, lotti e copertura. Ricalcolare a mano un caso con fee e chiusura parziale prima di aggiungere contabilità a lotti.
2. **Consolidare le prove.** Conservare sul server versione del motore, configurazione, impronta del dataset, diritti di utilizzo e data di consultazione per utente. Implementare accessi e isolamento prima di accettare archivi personali condivisi.
3. **Provare un estratto contabile sintetico.** Importare movimenti, ripetere l'importazione, ricostruire saldi e riconciliare il prospetto. Gestire in modo esplicito correzioni, duplicati e prezzi assenti.
4. **Rinviare i modelli più complessi alle rispettive prove.** Portafogli con capitale condiviso, cambi, short, margini, CFD e forward su dati sopraggiunti richiedono regole e test specifici. Le simulazioni locali non autorizzano l'uso su conti reali.
