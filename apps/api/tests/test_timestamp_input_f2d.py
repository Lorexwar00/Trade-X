"""Focused CSV/JSON timestamp boundary tests for F2D."""
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.strategy_lab.timestamp_input import parse_timestamp  # noqa: E402


class TimestampInputTests(unittest.TestCase):
    def test_explicit_z_and_offset_normalize_to_utc(self):
        self.assertEqual(parse_timestamp("2026-03-10T12:30:00Z"),
                         datetime(2026, 3, 10, 12, 30, tzinfo=timezone.utc))
        self.assertEqual(parse_timestamp("2026-03-10T14:30:00+02:00"),
                         datetime(2026, 3, 10, 12, 30, tzinfo=timezone.utc))

    def test_rejects_bad_offset_and_utc_overflow(self):
        for value in ("2026-03-10T12:30:00+00:60", "2026-03-10T12:30:00+01:99",
                      "2026-03-10T12:30:00-00:00", "2026-03-10T12:30:00+24:00",
                      "0001-01-01T00:00:00+00:01", "9999-12-31T23:59:59-00:01"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_timestamp(value)

    def test_rejects_dates_and_ambiguous_or_noncanonical_forms(self):
        for value in (
            "2026-03-10", "2026-03-10 12:30:00Z", "2026-03-10T12:30:00",
            "10/03/2026 12:30", "2026-W11-2T12:30:00Z",
            "2026-03-10T12:30:00.1234567Z", " 2026-03-10T12:30:00Z",
            "2026-02-30T12:30:00Z", "2026-03-10T12:30:00+99:00", None, 123,
        ):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_timestamp(value)


if __name__ == "__main__":
    unittest.main()
