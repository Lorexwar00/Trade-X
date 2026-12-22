import unittest
from dataclasses import replace
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from app.strategy_lab.core import Bar, Rule, evaluate
from app.strategy_lab.markets import (
    ALPACA_MARKET_DATA,
    FIXTURE_PROVENANCE,
    AssetClass,
    CorporateAction,
    CorporateActionKind,
    DataOrigin,
    GateState,
    HolidayFixture,
    INSTRUMENTS,
    Instrument,
    Market,
    MarketBar,
    MARKETS,
    Provenance,
    SessionSegment,
    Verification,
    is_fresh_as_of,
    is_market_open,
    normalize_alpaca_v2_json,
    normalize_alpaca_v2_payload,
)


UTC = timezone.utc
INTERVAL = timedelta(minutes=5)
INSTRUMENT = INSTRUMENTS["XNAS:SYNUS"]


def market_bar(index: int, close: str, *, delay: timedelta = timedelta(0),
               volume: int | None = 100) -> MarketBar:
    start = datetime(2026, 7, 15, 13, 30, tzinfo=UTC) + INTERVAL * index
    end = start + INTERVAL
    price = Decimal(close)
    return MarketBar(
        symbol=INSTRUMENT.symbol,
        bar_start=start,
        bar_end=end,
        available_at=end + delay,
        open=price,
        high=price + Decimal("0.2"),
        low=price - Decimal("0.2"),
        close=price,
        volume=volume,
        instrument_id=INSTRUMENT.instrument_id,
        mic=INSTRUMENT.mic,
        interval=INTERVAL,
        provenance=FIXTURE_PROVENANCE,
    )


class RegistryTests(unittest.TestCase):
    def test_world_registry_fixture_markets_are_unverified_and_non_live(self):
        self.assertTrue({"XNAS", "XMIL", "XETR", "XHKG", "XSHG", "XSHE"} <= set(MARKETS))
        for market in MARKETS.values():
            self.assertEqual(market.provenance.origin, DataOrigin.SYNTHETIC)
            self.assertEqual(market.provenance.verification, Verification.UNVERIFIED)
            self.assertEqual(market.provenance.rights, GateState.UNKNOWN)
            self.assertFalse(market.provenance.live)
            self.assertTrue(market.sessions)
            self.assertTrue(all(item.provenance.origin is DataOrigin.SYNTHETIC
                                for item in market.holiday_fixtures))

    def test_synthetic_instrument_tick_lot_and_action_are_not_verified(self):
        self.assertEqual(INSTRUMENTS["XNAS:SYNUS"].tick_size, Decimal("0.01"))
        self.assertEqual(INSTRUMENTS["XHKG:SYNHK"].lot_size, Decimal("100"))
        split = INSTRUMENTS["XNAS:SYNUS"].corporate_actions[0]
        self.assertEqual(split.kind, CorporateActionKind.SPLIT)
        self.assertEqual(split.split_ratio, Decimal("2"))
        self.assertEqual(split.provenance.verification, Verification.UNVERIFIED)

    def test_hong_kong_split_session_closes_for_lunch(self):
        self.assertFalse(is_market_open("XHKG", datetime(2026, 6, 1, 4, 30, tzinfo=UTC)))
        self.assertTrue(is_market_open("XHKG", datetime(2026, 6, 1, 5, 0, tzinfo=UTC)))

    def test_dst_conversion_uses_market_iana_timezone(self):
        self.assertTrue(is_market_open("XNAS", datetime(2026, 7, 15, 13, 30, tzinfo=UTC)))

    def test_synthetic_holiday_fixtures_close_each_market(self):
        for mic, market in MARKETS.items():
            day = market.holiday_fixtures[0].day
            instant = datetime.combine(day, time(10, 0), tzinfo=ZoneInfo(market.timezone))
            self.assertFalse(is_market_open(mic, instant))

    def test_invalid_timezone_and_typed_values_fail_closed(self):
        with self.assertRaisesRegex(ValueError, "IANA"):
            Market("XABC", "US", "USD", "Not/AZone", (SessionSegment(time(9), time(16)),), ())
        with self.assertRaisesRegex(ValueError, "without tzinfo"):
            SessionSegment(time(9, tzinfo=UTC), time(16, tzinfo=UTC))
        with self.assertRaisesRegex(ValueError, "date, not datetime"):
            HolidayFixture(datetime(2026, 1, 1, tzinfo=UTC))
        with self.assertRaisesRegex(ValueError, "tick_size"):
            Instrument("XNAS:SYN", "XNAS", "SYN", None, AssetClass.EQUITY,
                       "USD", "America/New_York", Decimal("NaN"), Decimal("1"))
        with self.assertRaisesRegex(ValueError, "finite"):
            CorporateAction(CorporateActionKind.SPLIT, date(2026, 1, 1),
                            "bad-split", split_ratio=Decimal("NaN"))


class BarAndAvailabilityTests(unittest.TestCase):
    def test_market_bar_is_a_core_bar_with_explicit_interval_and_provenance(self):
        bar = market_bar(0, "10.25")
        self.assertIsInstance(bar, Bar)
        self.assertEqual(bar.bar_end - bar.bar_start, bar.interval)
        self.assertEqual(bar.available_at, bar.bar_end)
        self.assertFalse(bar.provenance.live)

    def test_invalid_market_bar_interval_nan_volume_and_early_availability_rejected(self):
        base = market_bar(0, "10")
        with self.assertRaisesRegex(ValueError, "interval"):
            MarketBar(
                symbol=base.symbol, bar_start=base.bar_start, bar_end=base.bar_end,
                available_at=base.available_at, open=base.open, high=base.high,
                low=base.low, close=base.close, volume=base.volume,
                instrument_id=base.instrument_id, mic=base.mic,
                interval=timedelta(minutes=6), provenance=FIXTURE_PROVENANCE,
            )
        with self.assertRaisesRegex(ValueError, "volume"):
            MarketBar(
                symbol=base.symbol, bar_start=base.bar_start, bar_end=base.bar_end,
                available_at=base.available_at, open=base.open, high=base.high,
                low=base.low, close=base.close, volume=float("nan"),
                instrument_id=base.instrument_id, mic=base.mic,
                interval=INTERVAL, provenance=FIXTURE_PROVENANCE,
            )
        with self.assertRaisesRegex(ValueError, "available_at"):
            MarketBar(
                symbol=base.symbol, bar_start=base.bar_start, bar_end=base.bar_end,
                available_at=base.bar_end - timedelta(seconds=1), open=base.open,
                high=base.high, low=base.low, close=base.close, volume=base.volume,
                instrument_id=base.instrument_id, mic=base.mic,
                interval=INTERVAL, provenance=FIXTURE_PROVENANCE,
            )

    def test_stale_and_not_yet_available_bars_are_separate(self):
        bar = market_bar(0, "10")
        self.assertTrue(is_fresh_as_of(
            bar, as_of=bar.available_at + timedelta(minutes=4), max_age=timedelta(minutes=5)
        ))
        self.assertFalse(is_fresh_as_of(
            bar, as_of=bar.available_at + timedelta(minutes=6), max_age=timedelta(minutes=5)
        ))
        self.assertFalse(is_fresh_as_of(
            bar, as_of=bar.available_at - timedelta(seconds=1), max_age=timedelta(minutes=5)
        ))
        old_bar = replace(
            bar,
            bar_start=bar.bar_start - timedelta(days=7),
            bar_end=bar.bar_end - timedelta(days=7),
        )
        self.assertEqual(old_bar.available_at, bar.available_at)
        self.assertFalse(is_fresh_as_of(
            old_bar, as_of=bar.available_at, max_age=timedelta(minutes=5)
        ))

    def test_core_evaluator_excludes_bar_before_available_at(self):
        earlier = [market_bar(index, "10") for index in range(20)]
        trigger = market_bar(20, "11", delay=timedelta(minutes=1))
        result = evaluate(
            Rule.BREAKOUT_20_CLOSES,
            [*earlier, trigger],
            symbol=INSTRUMENT.symbol,
            as_of=trigger.bar_end,
            expected_bar_end=trigger.bar_end,
            expected_interval=INTERVAL,
            params={"lookback": 20},
        )
        self.assertIsNone(result)


class AlpacaContractTests(unittest.TestCase):
    def test_unknown_provider_rights_credentials_network_and_coverage_deny(self):
        decision = ALPACA_MARKET_DATA.authorize_read("XNAS")
        self.assertFalse(decision.allowed)
        self.assertIn("provider_status_unknown_or_unapproved", decision.reasons)
        self.assertIn("data_rights_unknown_or_unapproved", decision.reasons)
        self.assertIn("network_disabled", decision.reasons)
        self.assertFalse(ALPACA_MARKET_DATA.credentials_configured)
        self.assertFalse(ALPACA_MARKET_DATA.market_coverage_known)

    def test_offline_alpaca_shaped_payload_preserves_synthetic_provenance_and_time(self):
        start = datetime(2026, 7, 15, 13, 30, tzinfo=UTC)
        end = start + INTERVAL
        payload = {
            "symbol": INSTRUMENT.symbol,
            "currency": INSTRUMENT.currency,
            "bars": [{
                "t": "2026-07-15T13:30:00Z",
                "o": "10.00", "h": "10.50", "l": "9.90", "c": "10.25",
                "v": 1200, "n": 42, "vw": "10.20",
            }],
            "next_page_token": "fixture-next-page",
        }
        bars, token = normalize_alpaca_v2_payload(
            payload,
            INSTRUMENT,
            interval=INTERVAL,
            available_at_by_start={start: end},
            feed="synthetic-fixture",
            adjustment="unverified",
            provenance=FIXTURE_PROVENANCE,
        )
        self.assertEqual(len(bars), 1)
        self.assertEqual(bars[0].bar_start, start)
        self.assertEqual(bars[0].bar_end, end)
        self.assertEqual(bars[0].close, Decimal("10.25"))
        self.assertEqual(bars[0].provenance.rights, GateState.UNKNOWN)
        self.assertEqual(token, "fixture-next-page")

    def test_parser_requires_explicit_availability_and_rejects_bad_payload(self):
        payload = {
            "symbol": INSTRUMENT.symbol,
            "currency": INSTRUMENT.currency,
            "bars": [{
                "t": "2026-07-15T13:30:00Z",
                "o": "10", "h": "11", "l": "9", "c": "10",
                "v": 100, "n": 5, "vw": "10.1",
            }],
            "next_page_token": None,
        }
        with self.assertRaisesRegex(ValueError, "availability"):
            normalize_alpaca_v2_payload(
                payload, INSTRUMENT, interval=INTERVAL, available_at_by_start={},
                feed="synthetic-fixture", adjustment="unverified", provenance=FIXTURE_PROVENANCE,
            )
        start = datetime(2026, 7, 15, 13, 30, tzinfo=UTC)
        malformed = {**payload, "bars": [{**payload["bars"][0], "v": float("nan")}]}
        with self.assertRaisesRegex(ValueError, "volume"):
            normalize_alpaca_v2_payload(
                malformed, INSTRUMENT, interval=INTERVAL,
                available_at_by_start={start: start + INTERVAL},
                feed="synthetic-fixture", adjustment="unverified", provenance=FIXTURE_PROVENANCE,
            )

    def test_provider_gates_reject_malformed_flags_and_unknown_market(self):
        approved = replace(
            ALPACA_MARKET_DATA,
            provider_status=GateState.APPROVED,
            rights_status=GateState.APPROVED,
            credentials_configured=True,
            network_enabled=True,
            market_coverage_known=True,
            timestamp_mapping_verified=True,
        )
        malformed = replace(approved, read_only="false")
        self.assertFalse(malformed.authorize_read("XNAS").allowed)
        self.assertIn("read_only_contract_required", malformed.authorize_read("XNAS").reasons)
        self.assertFalse(approved.authorize_read("ZZZZ").allowed)
        self.assertIn("market_unknown", approved.authorize_read("ZZZZ").reasons)
        self.assertTrue(approved.authorize_read("XNAS").allowed)

    def test_parser_binds_payload_symbol_and_currency_to_instrument(self):
        base = {"symbol": INSTRUMENT.symbol, "bars": [], "next_page_token": None}
        with self.assertRaisesRegex(ValueError, "symbol"):
            normalize_alpaca_v2_payload(
                {**base, "symbol": "OTHER"}, INSTRUMENT, interval=INTERVAL,
                available_at_by_start={}, feed="fixture", adjustment="unverified",
                provenance=FIXTURE_PROVENANCE,
            )
        with self.assertRaisesRegex(ValueError, "currency"):
            normalize_alpaca_v2_payload(
                {**base, "currency": "EUR"}, INSTRUMENT, interval=INTERVAL,
                available_at_by_start={}, feed="fixture", adjustment="unverified",
                provenance=FIXTURE_PROVENANCE,
            )

    def test_json_decoder_preserves_numeric_prices_as_decimal(self):
        text = (
            '{"symbol":"SYNUS","currency":"USD","bars":['
            '{"t":"2026-07-15T13:30:00Z","o":10.00,"h":10.50,"l":9.90,'
            '"c":10.25,"v":1200,"n":42,"vw":10.20}],'
            '"next_page_token":null}'
        )
        start = datetime(2026, 7, 15, 13, 30, tzinfo=UTC)
        bars, token = normalize_alpaca_v2_json(
            text, INSTRUMENT, interval=INTERVAL,
            available_at_by_start={start: start + INTERVAL},
            feed="synthetic-json-fixture", adjustment="unverified",
            provenance=FIXTURE_PROVENANCE,
        )
        self.assertEqual(bars[0].close, Decimal("10.25"))
        self.assertIs(type(bars[0].close), Decimal)
        self.assertEqual(bars[0].vwap, Decimal("10.20"))
        self.assertIsNone(token)

    def test_provider_payload_is_denied_without_rights_and_verified_contract(self):
        provider = Provenance(
            "alpaca:unverified-fixture", DataOrigin.PROVIDER,
            Verification.UNVERIFIED, GateState.UNKNOWN, live=False,
        )
        with self.assertRaisesRegex(PermissionError, "provenance is unverified"):
            normalize_alpaca_v2_payload(
                {"symbol": INSTRUMENT.symbol, "bars": [], "next_page_token": None},
                INSTRUMENT, interval=INTERVAL, available_at_by_start={},
                feed="unknown", adjustment="unknown", provenance=provider,
            )
        denied = Provenance(
            "alpaca:denied-fixture", DataOrigin.PROVIDER,
            Verification.VERIFIED, GateState.DENIED, live=False,
        )
        with self.assertRaisesRegex(PermissionError, "rights are not approved"):
            normalize_alpaca_v2_payload(
                {"symbol": INSTRUMENT.symbol, "bars": [], "next_page_token": None},
                INSTRUMENT, interval=INTERVAL, available_at_by_start={},
                feed="unknown", adjustment="unknown", provenance=denied,
            )


if __name__ == "__main__":
    unittest.main()
