"""Test offline dell'importatore HistData M1. Usa file sintetici, nessun dato reale."""
import gzip
import json
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path

import import_histdata_m1 as m

EST = timedelta(hours=-5)


def write(path: Path, lines):
    path.write_text("\n".join(lines) + "\n", encoding="ascii")


class HistDataImportTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_est_to_utc_adds_five_hours(self):
        utc, o, h, l, c, v = m.parse_line("20160104 170000;1.04500;1.04600;1.04400;1.04550;12", EST)
        self.assertEqual(utc.isoformat(), "2016-01-04T22:00:00+00:00")
        self.assertEqual((o, h, l, c, v), (1.045, 1.046, 1.044, 1.0455, 12.0))

    def test_no_daylight_saving_in_source(self):
        # Luglio: il file resta a UTC-5, quindi UTC = locale + 5 ore, sempre.
        utc, *_ = m.parse_line("20160701 000000;1.1;1.1;1.1;1.1;0", EST)
        self.assertEqual(utc.isoformat(), "2016-07-01T05:00:00+00:00")

    def test_rejects_bad_ohlc_and_bad_fields(self):
        cases = {
            "campi:5": "20160104 170000;1.1;1.2;1.0;1.1",
            "ohlc": "20160104 170000;1.1;1.0;1.0;1.1;0",   # high < open
            "prezzo<=0": "20160104 170000;0;1.2;1.0;1.1;0",
            "data": "2016-01-04 17:00:00;1.1;1.2;1.0;1.1;0",
        }
        for reason, line in cases.items():
            with self.subTest(reason=reason):
                with self.assertRaises(ValueError) as ctx:
                    m.parse_line(line, EST)
                self.assertTrue(str(ctx.exception).startswith(reason.split(":")[0]))

    def test_import_writes_yearly_gzip_and_manifest(self):
        src = self.dir / "EURUSD_M1_synth.csv"
        write(src, [
            "20151231 180000;1.09000;1.09100;1.08900;1.09050;5",
            "20151231 180100;1.09050;1.09200;1.09000;1.09100;6",
            "20160101 000000;1.09100;1.09300;1.09050;1.09200;7",
            "garbage",
            "20160101 000100;1.09200;1.09100;1.09000;1.09050;8",   # high < open: scartata
        ])
        out = self.dir / "out"
        out.mkdir()
        man = m.import_file(src, out, EST)
        self.assertEqual(man["rows_written"], 3)
        self.assertEqual(man["rows_rejected"], {"campi:1": 1, "ohlc": 1})
        names = sorted(p.name for p in out.glob("EURUSD_M1_*_utc.csv.gz"))
        self.assertEqual(names, ["EURUSD_M1_2015_utc.csv.gz", "EURUSD_M1_2016_utc.csv.gz"])
        with gzip.open(out / "EURUSD_M1_2015_utc.csv.gz", "rt", encoding="utf-8") as fh:
            lines = fh.read().splitlines()
        self.assertEqual(lines[0], "time_utc,open,high,low,close,volume")
        self.assertEqual(lines[1], "2015-12-31T23:00:00Z,1.09000,1.09100,1.08900,1.09050,5")
        man_on_disk = json.loads((out / "manifest_EURUSD_M1_synth.json").read_text(encoding="utf-8"))
        self.assertEqual(man_on_disk["input_sha256"], m.sha256_file(src))

    def test_non_increasing_timestamps_are_rejected(self):
        src = self.dir / "dup.csv"
        write(src, [
            "20160104 170000;1.1;1.2;1.0;1.1;0",
            "20160104 170000;1.1;1.2;1.0;1.1;0",
            "20160104 165900;1.1;1.2;1.0;1.1;0",
        ])
        out = self.dir / "out"
        out.mkdir()
        man = m.import_file(src, out, EST)
        self.assertEqual(man["rows_written"], 1)
        self.assertEqual(man["rows_rejected"], {"non crescente o duplicato": 2})

    def test_refuses_to_overwrite(self):
        src = self.dir / "a.csv"
        write(src, ["20160104 170000;1.1;1.2;1.0;1.1;0"])
        out = self.dir / "out"
        out.mkdir()
        m.import_file(src, out, EST)
        with self.assertRaises(SystemExit):
            m.import_file(src, out, EST)


if __name__ == "__main__":
    unittest.main()
