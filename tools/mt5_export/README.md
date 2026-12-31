# Export storico M1 da MetaTrader 5 (sola lettura)

Script: `export_m1_history.py`. Scrive un CSV UTC a blocchi e un manifest con SHA-256. Non invia ordini, non modifica il conto e non seleziona simboli in Market Watch.

## Prima di usarlo
1. Nel terminale MT5 il simbolo deve essere già visibile in Market Watch (es. EURUSD).
2. Sul PC: `py -3 -m pip install MetaTrader5`.
3. Prova su un giorno solo: `--start 2026-06-01 --end 2026-06-01`.

## Verifica dell'orario (obbligatoria)
MT5 restituisce l'orario del server del broker. La regola `eu` assume server GMT+2 in inverno e GMT+3 in estate. Va controllata: scegli una candela M1 nota, leggine l'orario UTC dal CSV e confrontalo con lo stesso istante su TradingView impostato su UTC. Se non coincide, non usare l'export.

## Uso
```
py -3 export_m1_history.py --terminal "C:\Program Files\MetaTrader 5\terminal64.exe" --symbol EURUSD --start 2026-06-01 --end 2026-06-30 --out "C:\Trade-X\dati-mt5"
```
I file esistenti non vengono sovrascritti. Ogni esecuzione produce `<simbolo>_M1_utc_<inizio>_<fine>.csv` e `.manifest.json`.

## Test
`python -m unittest test_export_m1_history.py` (nessuna dipendenza da MT5).
