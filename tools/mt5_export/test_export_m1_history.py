"""Test offline della conversione orario e dei blocchi. Non richiede MetaTrader 5."""
import unittest
from datetime import date, datetime, timezone
from pathlib import Path

import export_m1_history as m

UTC = timezone.utc


def epoch(*a):
    return int(datetime(*a, tzinfo=UTC).timestamp())


class ExportTests(unittest.TestCase):
    def test_dst_boundaries_2026(self):
        self.assertFalse(m.eu_summer_time(datetime(2026, 1, 15, tzinfo=UTC)))
        self.assertFalse(m.eu_summer_time(datetime(2026, 3, 29, 0, 59, tzinfo=UTC)))
        self.assertTrue(m.eu_summer_time(datetime(2026, 3, 29, 1, 0, tzinfo=UTC)))
        self.assertTrue(m.eu_summer_time(datetime(2026, 10, 25, 0, 59, tzinfo=UTC)))
        self.assertFalse(m.eu_summer_time(datetime(2026, 10, 25, 1, 0, tzinfo=UTC)))

    def test_server_to_utc_summer_and_winter(self):
        self.assertEqual(m.server_to_utc(epoch(2026, 7, 1, 12, 0)), datetime(2026, 7, 1, 9, 0, tzinfo=UTC))
        self.assertEqual(m.server_to_utc(epoch(2026, 1, 15, 12, 0)), datetime(2026, 1, 15, 10, 0, tzinfo=UTC))

    def test_chunks_cover_range_inclusive(self):
        out = list(m.chunks(date(2026, 6, 1), date(2026, 6, 10), 7))
        self.assertEqual(len(out), 2)
        self.assertEqual(out[0], (datetime(2026, 6, 1, tzinfo=UTC), datetime(2026, 6, 8, tzinfo=UTC)))
        self.assertEqual(out[-1][1], datetime(2026, 6, 11, tzinfo=UTC))

    def test_bars_dedup_sorted_and_utc(self):
        t = epoch(2026, 7, 1, 12, 0)
        raw = [
            {"time": t + 60, "open": 1.1, "high": 1.2, "low": 1.0, "close": 1.15, "tick_volume": 5},
            {"time": t, "open": 1.1, "high": 1.2, "low": 1.0, "close": 1.15, "tick_volume": 7},
            {"time": t, "open": 9, "high": 9, "low": 9, "close": 9, "tick_volume": 9},
        ]
        rows, dropped = m.bars_to_rows(raw)
        self.assertEqual([r[0] for r in rows], ["2026-07-01T09:00:00Z", "2026-07-01T09:01:00Z"])
        self.assertEqual(rows[0][5], 7)
        self.assertEqual(dropped, 0)

    def test_bars_outside_requested_window_are_dropped(self):
        t = epoch(2026, 7, 1, 12, 0)
        raw = [{"time": t, "open": 1, "high": 1, "low": 1, "close": 1, "tick_volume": 1}]
        rows, dropped = m.bars_to_rows(raw, "eu", datetime(2026, 6, 1, tzinfo=UTC), datetime(2026, 6, 2, tzinfo=UTC))
        self.assertEqual(rows, [])
        self.assertEqual(dropped, 1)

    def test_no_trading_calls(self):
        src = Path(m.__file__).read_text(encoding="utf-8")
        for bad in ("order_send", "order_check", "positions_get", "orders_get", "order_calc"):
            self.assertNotIn(bad, src)


if __name__ == "__main__":
    unittest.main()
