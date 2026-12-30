"""Importa file M1 ASCII di HistData in CSV UTC compressi, uno per anno, in streaming.

Formato di ingresso (HistData, ASCII M1, senza intestazione):
    YYYYMMDD HHMMSS;open;high;low;close;volume
L'orario del file è fisso (EST, UTC-5, senza ora legale): si converte in UTC
con --source-utc-offset (default -5). La regola va verificata su una candela
nota prima dell'uso (vedi README.md).

Uscita: un file .csv.gz per ogni anno con intestazione
    time_utc,open,high,low,close,volume
(stesso formato dell'export MT5 di tools/mt5_export) più un manifest JSON con
hash SHA-256 dell'ingresso e dell'uscita, conteggi e righe scartate.

Lo script non scarica nulla e non conserva i dati: legge il file dato e scrive
solo nella cartella di uscita indicata. Non sovrascrive file esistenti.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

UTC = timezone.utc
SCHEMA = "trade-x-histdata-m1-import-v1"
CSV_COLUMNS = ["time_utc", "open", "high", "low", "close", "volume"]


def parse_line(line: str, source_offset: timedelta):
    """Restituisce (datetime UTC, open, high, low, close, volume) oppure solleva ValueError con il motivo."""
    parts = line.rstrip("\r\n").split(";")
    if len(parts) != 6:
        raise ValueError("campi:" + str(len(parts)))
    stamp = parts[0].strip()
    if len(stamp) != 15 or stamp[8] != " ":
        raise ValueError("data")
    local = datetime.strptime(stamp, "%Y%m%d %H%M%S")
    o, h, l, c, v = (float(x) for x in parts[1:])
    if min(o, h, l, c) <= 0:
        raise ValueError("prezzo<=0")
    if not (h >= max(o, c) and l <= min(o, c) and h >= l):
        raise ValueError("ohlc")
    utc = (local - source_offset).replace(tzinfo=UTC)
    return utc, o, h, l, c, v


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def import_file(src: Path, out_dir: Path, source_offset: timedelta, decimals: int = 5):
    if not src.is_file():
        raise SystemExit("file non trovato: " + str(src))
    sha_in = sha256_file(src)
    writers = {}
    counts = Counter()
    rejected = Counter()
    first = {}
    last = {}
    prev = None
    try:
        with src.open("r", encoding="ascii", errors="strict") as fh:
            for lineno, line in enumerate(fh, 1):
                if not line.strip():
                    rejected["riga vuota"] += 1
                    continue
                try:
                    utc, o, h, l, c, v = parse_line(line, source_offset)
                except (ValueError, UnicodeError) as exc:
                    rejected[str(exc)] += 1
                    continue
                if prev is not None and utc <= prev:
                    rejected["non crescente o duplicato"] += 1
                    continue
                prev = utc
                year = utc.year
                if year not in writers:
                    path = out_dir / f"EURUSD_M1_{year}_utc.csv.gz"
                    if path.exists():
                        raise SystemExit("esiste già, non sovrascrivo: " + str(path))
                    fh_out = gzip.open(path, "wt", newline="", encoding="utf-8")
                    w = csv.writer(fh_out)
                    w.writerow(CSV_COLUMNS)
                    writers[year] = (path, fh_out, w)
                _, _, w = writers[year]
                w.writerow([utc.strftime("%Y-%m-%dT%H:%M:%SZ"), f"{o:.{decimals}f}", f"{h:.{decimals}f}",
                            f"{l:.{decimals}f}", f"{c:.{decimals}f}", f"{v:g}"])
                counts[year] += 1
                first.setdefault(year, utc)
                last[year] = utc
    finally:
        for _, fh_out, _ in writers.values():
            fh_out.close()

    results = []
    for year in sorted(counts):
        path = writers[year][0]
        results.append({"file": path.name, "rows": counts[year],
                        "first_utc": first[year].strftime("%Y-%m-%dT%H:%M:%SZ"),
                        "last_utc": last[year].strftime("%Y-%m-%dT%H:%M:%SZ"),
                        "sha256": sha256_file(path)})
    manifest = {"schema": SCHEMA, "input": src.name, "input_sha256": sha_in,
                "source_utc_offset_hours": source_offset.total_seconds() / 3600,
                "rows_written": sum(counts.values()), "rows_rejected": dict(rejected),
                "outputs": results}
    man_path = out_dir / f"manifest_{src.stem}.json"
    if man_path.exists():
        raise SystemExit("esiste già, non sovrascrivo: " + str(man_path))
    man_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    return manifest


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("input", type=Path, help="file ASCII M1 di HistData")
    ap.add_argument("--out", type=Path, required=True, help="cartella di uscita (esistente)")
    ap.add_argument("--source-utc-offset", type=int, default=-5, help="offset fisso del file in ore (default -5, EST)")
    args = ap.parse_args(argv)
    if not args.out.is_dir():
        print("cartella di uscita non esistente: " + str(args.out), file=sys.stderr)
        return 2
    m = import_file(args.input, args.out, timedelta(hours=args.source_utc_offset))
    print(json.dumps(m, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
