"""Regression cases for imported candle timestamps and numeric bounds."""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from unittest import TestCase
from app.strategy_lab.manual_import import _instant, _volume, DryRunError

class ManualImportF3Tests(TestCase):
    def test_explicit_and_local_timestamp(self):
        target=datetime(2026,1,1,11,30,tzinfo=timezone.utc)
        self.assertEqual(_instant('2026-01-01 12:30:00+01:00',None,'start'),target)
        self.assertEqual(_instant('2026-01-01T12:30:00',ZoneInfo('Europe/Rome'),'start'),target)

    def test_invalid_instants(self):
        for value in ('2026-02-30T00:00:00Z','2026-01-01T24:00:00Z','2026-01-01T00:00:00+00:60','2026-01-01T00:00:00-00:00','0001-01-01T00:00:00+00:01','9999-12-31T23:59:59-00:01','2026-10-25T02:30:00','2026-03-29T02:30:00'):
            with self.subTest(value=value),self.assertRaises(DryRunError):
                _instant(value,ZoneInfo('Europe/Rome'),'start')

    def test_equal_volume_bounds_for_csv_and_normalized_input(self):
        self.assertEqual(_volume('1000000000000000000',1),10**18)
        self.assertEqual(_volume(10**18,1),10**18)
        for value in ('1000000000000000001',10**18+1,True,'-1'):
            with self.subTest(value=value),self.assertRaises(DryRunError):
                _volume(value,1)
