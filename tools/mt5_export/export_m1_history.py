"""Esporta lo storico M1 di un simbolo da MetaTrader 5 in blocchi, in sola lettura.

Usa solo le funzioni di lettura del pacchetto ufficiale MetaTrader5. Non invia
ordini, non modifica il conto e non seleziona simboli in Market Watch.

Il tempo restituito da MT5 è l'orario del server del broker. Lo convertiamo in
UTC con la regola dichiarata con --server-rule (per il broker tipico GMT+2 in
inverno e GMT+3 in estate, seguendo l'ora legale europea). La regola va
verificata su un giorno noto prima di usare l'export: vedi README.md.

Esempio:
  py -3 export_m1_history.py --terminal "C:\\Program Files\\MetaTrader 5\\terminal64.exe" \
     --symbol EURUSD --start 2026-06-01 --end 2026-06-30 --out "C:\\Trade-X\\dati-mt5"
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

UTC = timezone.utc
SCHEMA = "trade-x-mt5-m1-export-v1"
CSV_COLUMNS = ["time_utc", "open", "high", "low", "close", "volume"]


def eu_summer_time(utc_instant: datetime) -> bool:
    """True durante l'ora legale europea (ultima domenica di marzo 01:00 UTC → ultima domenica di ottobre 01:00 UTC)."""
    def last_sunday(year: int, month: int) -> datetime:
        # Usato solo per marzo (3) e ottobre (10): il mese successivo esiste sempre.
        last_day = datetime(year, month + 1, 1, tzinfo=UTC) - timedelta(days=1)
        return last_day - timedelta(days=(last_day.weekday() - 6) % 7)
    start = last_sunday(utc_instant.year, 3).replace(hour=1)
    end = last_sunday(utc_instant.year, 10).replace(hour=1)
    return start <= utc_instant < end


def server_to_utc(server_epoch: int, rule: str = "eu") -> datetime:
    """Converte l'orario del server (epoch letto come orologio del server) in UTC.

    Con la regola "eu" il server è UTC+2 in inverno e UTC+3 in estate. Si cerca
    l'istante UTC coerente con l'offset in vigore in quell'istante. Negli istanti
    ambigui del cambio d'ora si prende l'offset più piccolo e si segnala in fase di export.
    """
    if rule != "eu":
        raise ValueError("regola server non supportata: " + rule)
    candidates = []
    for offset in (2, 3):
        utc_guess = datetime.fromtimestamp(server_epoch - offset * 3600, tz=UTC)
        expected = 3 if eu_summer_time(utc_guess) else 2
        if expected == offset:
            candidates.append(utc_guess)
    if not candidates:
        raise ValueError("orario non coerente con la regola eu: " + str(server_epoch))
    return min(candidates)


def chunks(start: date, end: date, days: int):
    """Intervalli [inizio, fine) in UTC, al massimo `days` giorni ciascuno, fino a fine incluso."""
    current = datetime(start.year, start.month, start.day, tzinfo=UTC)
    stop = datetime(end.year, end.month, end.day, tzinfo=UTC) + timedelta(days=1)
    step = timedelta(days=days)
    while current < stop:
        nxt = min(current + step, stop)
        yield current, nxt
        current = nxt


def bars_to_rows(raw_bars, rule: str = "eu", window_start=None, window_end=None):
    """Trasforma le righe MT5 in righe CSV UTC, ordinate, senza duplicati e dentro la finestra richiesta.

    Ritorna (righe, scartate): le barre fuori dalla finestra [window_start, window_end)
    vengono scartate e contate, perché il terminale può restituire dati di altre date.
    """
    rows, seen, dropped = [], set(), 0
    for bar in raw_bars:
        t = int(bar["time"])
        if t in seen:
            continue
        seen.add(t)
        utc = server_to_utc(t, rule)
        if window_start is not None and not (window_start <= utc < window_end):
            dropped += 1
            continue
        rows.append([utc.strftime("%Y-%m-%dT%H:%M:%SZ"), bar["open"], bar["high"], bar["low"], bar["close"], int(bar["tick_volume"])])
    rows.sort(key=lambda r: r[0])
    return rows, dropped


def export(args) -> int:
    try:
        import MetaTrader5 as mt5  # type: ignore
    except ImportError:
        print("Manca il pacchetto MetaTrader5: esegui 'py -3 -m pip install MetaTrader5' sul PC.", file=sys.stderr)
        return 2
    start = date.fromisoformat(args.start)
    end = date.fromisoformat(args.end)
    if end < start:
        print("La data finale precede quella iniziale.", file=sys.stderr)
        return 2
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    name = f"{args.symbol}_M1_utc_{start.isoformat()}_{end.isoformat()}"
    csv_path, manifest_path = out_dir / (name + ".csv"), out_dir / (name + ".manifest.json")
    if csv_path.exists() or manifest_path.exists():
        print("File già presente, non sovrascritto: " + str(csv_path), file=sys.stderr)
        return 2
    if not mt5.initialize(args.terminal, timeout=10000):
        print("Connessione al terminale non riuscita: " + str(mt5.last_error()), file=sys.stderr)
        return 1
    try:
        info = mt5.symbol_info(args.symbol)
        if info is None or not info.visible:
            print("Simbolo non visibile in Market Watch: abilitalo a mano nel terminale, poi riprova.", file=sys.stderr)
            return 1
        rows, blocks, dropped = [], 0, 0
        for start_utc, end_utc in chunks(start, end, args.chunk_days):
            raw = mt5.copy_rates_range(args.symbol, mt5.TIMEFRAME_M1, start_utc, end_utc)
            blocks += 1
            if raw is None:
                print("Errore di lettura nel blocco " + start_utc.isoformat() + ": " + str(mt5.last_error()), file=sys.stderr)
                return 1
            block_rows, block_dropped = bars_to_rows(raw, args.server_rule, start_utc, end_utc)
            rows.extend(block_rows)
            dropped += block_dropped
        rows = sorted({r[0]: r for r in rows}.values(), key=lambda r: r[0])
        if not rows:
            print("Nessuna barra M1 nel periodo richiesto. Scarica la cronologia di " + args.symbol +
                  " in MT5 (Strumenti → Centro cronologia) e riprova. Nessun file scritto.", file=sys.stderr)
            return 1
        with csv_path.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.writer(fh)
            writer.writerow(CSV_COLUMNS)
            writer.writerows(rows)
        digest = hashlib.sha256(csv_path.read_bytes()).hexdigest()
        manifest = {
            "schema": SCHEMA, "symbol": args.symbol, "timeframe": "M1", "rows": len(rows),
            "first_utc": rows[0][0] if rows else None, "last_utc": rows[-1][0] if rows else None,
            "server_rule": args.server_rule, "chunk_days": args.chunk_days, "blocks": blocks,
            "bars_dropped_outside_window": dropped,
            "sha256": digest, "digits": info.digits, "terminal_read_only": True,
            "exported_at_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        print(f"Esportate {len(rows)} barre M1 in {csv_path}. SHA-256 {digest}.")
        return 0
    finally:
        mt5.shutdown()


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Esporta storico M1 da MT5 in sola lettura, a blocchi.")
    p.add_argument("--terminal", required=True, help="percorso di terminal64.exe")
    p.add_argument("--symbol", required=True)
    p.add_argument("--start", required=True, help="AAAA-MM-GG (incluso, UTC)")
    p.add_argument("--end", required=True, help="AAAA-MM-GG (incluso, UTC)")
    p.add_argument("--out", required=True, help="cartella di output (file nuovi, mai sovrascritti)")
    p.add_argument("--chunk-days", type=int, default=7, help="giorni per blocco (1–31)")
    p.add_argument("--server-rule", default="eu", help="regola di orario server: eu")
    args = p.parse_args(argv)
    if not 1 <= args.chunk_days <= 31:
        p.error("--chunk-days deve essere tra 1 e 31")
    return export(args)


if __name__ == "__main__":
    raise SystemExit(main())
