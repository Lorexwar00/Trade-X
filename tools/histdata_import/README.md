# Import HistData M1 (ASCII) in CSV UTC

Strumento offline per trasformare i file annuali M1 di HistData in CSV UTC compressi, uno per anno.
Non scarica nulla, non richiede rete e non conserva i dati nel repository.

## Uso

    python import_histdata_m1.py DAT_ASCII_EURUSD_M1_2016.csv --out "<cartella dati>"

Opzioni: `--source-utc-offset` (default `-5`, EST fisso senza ora legale; verificare prima dell'uso).

Output nella cartella indicata:
- `EURUSD_M1_<anno>_utc.csv.gz` con colonne `time_utc,open,high,low,close,volume` (stesso formato dell'export MT5);
- `manifest_<file>.json` con SHA-256 dell'ingresso e delle uscite, righe scritte e righe scartate per motivo.

## Verifiche

- Lo script rifiuta righe con campi mancanti, data non valida, prezzi non positivi, OHLC incoerente, timestamp non crescenti o duplicati. Le conta nel manifest, non le corregge.
- Non sovrascrive file esistenti.
- Prima di usare un anno intero, confrontare una candela nota (es. una data e un'ora precisa) con TradingView impostato su UTC. Il fuso dei file HistData va confermato, perché il default assume EST fisso.

## Test

    python -m unittest -v test_import_histdata_m1

I test usano file sintetici generati nella cartella temporanea.
