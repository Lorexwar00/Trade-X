# Trade-X · Strategy Lab

Un laboratorio di ricerca per costruire, confrontare e riesaminare strategie su una serie di prezzi giornalieri. Puoi usarlo sul computer senza registrazione e senza rete. Le prove sono simulazioni su uno strumento spot per volta. Nessuna connessione a intermediari, nessun invio di ordini e nessun servizio di intelligenza artificiale.

## Primo giro

Se hai ricevuto lo ZIP, estrai la cartella e apri **Inizia-qui.html**. Per entrare direttamente nel laboratorio apri **Trade-X.html** in un browser aggiornato. Se hai solo i sorgenti, apri **apps/web/public/lab/index.html** oppure ricrea il file unico con Node.js 24 dalla radice del progetto.

```sh
node apps/web/scripts/standalone.cjs
```

Il risultato è **apps/web/build/Trade-X.html**. Il file include grafica, motore e tre scenari inventati. Per evitare problemi con il salvataggio, usa lo stesso percorso e browser e scarica le versioni importanti.

1. Premi **Genera strategie** per confrontare 24 configurazioni. La griglia contiene sei varianti per ognuna delle quattro famiglie. Le regole cambiano, mentre capitale, costi e quota investita restano uguali.
2. Considera insieme rendimento, calo e numero di cicli. Una sola operazione può produrre il risultato più alto. Premi **Apri** e guarda l'andamento rispetto all'acquisto passivo. Nel grafico usa il puntatore, le frecce o i tasti Inizio e Fine.
3. In **Operazioni** controlla le date del segnale e dell'esecuzione simulata. In **Statistiche** distingui l'utile già realizzato dalla variazione di una posizione aperta. In **Stress costi** confronta costi nulli, configurati e doppi.
4. Scrivi l'ipotesi in **Salva versione** prima di premere **Verifica**. Per impostazione iniziale la generazione usa 350 delle 500 sedute sintetiche. La verifica riparte con 150 sedute, lo stesso capitale e nessuna posizione. I periodi hanno durate diverse.
5. In **Archivio** riapri una versione o scaricala in JSON. La pagina ricorda anche le consultazioni della finestra finale per la serie attiva. In **Dati** prova uno scenario diverso oppure importa un CSV.

## Interpretazione

- I dati di esempio sono inventati. Lo sviluppo sulle stesse sedute usate per scegliere i parametri può produrre risultati troppo ottimistici. La verifica storica resta distinta da una prova su dati futuri arrivati dopo aver fissato le regole.
- Ogni calcolo parte dalla liquidità disponibile, ammette frazioni di strumento e valuta le posizioni alla chiusura. I segnali possono essere eseguiti solo all'apertura successiva attesa. Se manca quella seduta, il segnale scade. Nessuna interpolazione dei prezzi.
- La valuta identifica gli importi. Il laboratorio non converte cambi, accredita dividendi o applica imposte. Usa una serie già rettificata e coerente con la valuta del capitale. I calendari disponibili sono lunedì–venerdì e tutti i giorni. Le festività di mercato possono produrre intervalli segnalati come mancanti.
- I confronti sono descrittivi. Il risultato storico di una strategia non è una previsione né un'indicazione di investimento.

## Dati e riservatezza

Importa solo dati di mercato utilizzabili per questa finalità. Il limite è 2 MiB e da 60 a 10.000 barre ordinate per data. Usa un CSV OHLCV con data, apertura, massimo, minimo, chiusura e volume. In **Dati** trovi un modello sintetico scaricabile. Gli estratti del broker con gli eseguiti seguono un percorso contabile diverso.

Le barre importate restano in memoria. Se salvi una versione, il browser conserva configurazione, intestazione della serie, impronta, date, nome e note. Per riprodurre le versioni basate su CSV fornisci di nuovo la stessa serie e lo stesso calendario. La prova esportata include anche curve, valori e movimenti simulati. Controlla i diritti sui dati prima di condividerla.

L'archivio è locale al profilo del browser. Altri utilizzatori dello stesso profilo potrebbero leggerlo. Le impronte verificano la corrispondenza dei prezzi normalizzati e non certificano la fonte. La consultazione è registrata prima di mostrare la verifica. Cancellare lo storage, cambiare dispositivo o variare il contenuto della serie può azzerare la traccia. Conserva una copia JSON. Apri da file in un browser recente oppure su localhost o HTTPS per disporre di Web Crypto.

## Avvio con Next.js

Servono Node.js 24 e pnpm 11.25.0. Dalla radice del progetto esegui

```sh
cd apps/web
pnpm install --frozen-lockfile
pnpm run dev --hostname 127.0.0.1
```

Apri [Trade-X su localhost](http://127.0.0.1:3000). La radice apre il laboratorio. Il percorso `/preview` conserva la navigazione originaria e le venti destinazioni di anteprima. I percorsi personali `/app/*` restano chiusi. Per la versione compilata usa `pnpm run build` e `pnpm run start --hostname 127.0.0.1`.

## Collaudo

Dalla cartella **apps/web** esegui

```sh
pnpm run typecheck
pnpm test
pnpm run demo
pnpm exec playwright install --with-deps chromium --only-shell
pnpm run test:ui
pnpm run build
```

Per ripetere il collaudo UI contro la versione compilata, avvia il server e imposta `TX_LAB_URL` sul suo URL. Per collaudare il documento unico imposta la stessa variabile sull'URL locale del file, ad esempio in una shell POSIX con `TX_LAB_URL="file://$PWD/build/Trade-X.html" pnpm run test:ui`.

Il laboratorio non richiede API o PostgreSQL. Il progetto conserva la base FastAPI per profilo e conti. La configurazione riproducibile con Python 3.12 e PostgreSQL 17 su database separato è in [.github/workflows/ci.yml](.github/workflows/ci.yml). Crea ruoli di prova solo su istanze isolate. Le dipendenze in `apps/api/requirements.lock` e `tools/contract/requirements.lock` richiedono ambienti Python distinti. Lo schema completo candidato è materiale di verifica.

## Documentazione

- [Revisione del progetto e prove eseguite](docs/REVISIONE_LAB.md)
- [Prezzi giornalieri e normalizzazione](docs/LAB_DATA.md)
- [Editor testuale e quattro modelli](docs/LAB_RULES.md)
- [Motore, costi e contabilità](docs/LAB_ENGINE.md)
- [Indice del progetto originario](docs/README.md) e [stato delle specifiche](docs/TECHNICAL_DESIGN_FREEZE.md)

Inter Variable Latin da @fontsource-variable/inter 6.0.1 è incluso con la [licenza SIL Open Font License](apps/web/public/lab/inter.LICENSE).
