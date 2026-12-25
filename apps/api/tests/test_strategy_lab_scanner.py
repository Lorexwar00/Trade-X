from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import unittest
from zoneinfo import ZoneInfo

from app.strategy_lab.core import Rule, StrategyVersion
from app.strategy_lab.markets import (
    DataOrigin,
    FIXTURE_PROVENANCE,
    GateState,
    INSTRUMENTS,
    MARKETS,
    MarketBar,
    Provenance,
    Verification,
)
from app.strategy_lab.scanner import (
    FIXTURE_UNIVERSES,
    InstrumentSnapshot,
    ScanOutcome,
    ScanReason,
    scan_universe,
)


UTC = timezone.utc
AS_OF = datetime(2026, 1, 6, 22, 0, tzinfo=UTC)
BAR_INTERVAL = timedelta(minutes=5)
MAX_AGE = timedelta(days=1)


def breakout_version(
    version_id: str = "version-us",
    strategy_id: str = "strategy-breakout",
    version_number: int = 1,
) -> StrategyVersion:
    return StrategyVersion(
        version_id,
        strategy_id,
        version_number,
        AS_OF - timedelta(days=1),
        Rule.BREAKOUT_20_CLOSES,
        (("lookback", "20"),),
        "scanner-test/1",
    )


def make_snapshot(
    instrument_id: str,
    *,
    provenance=None,
    bars=None,
    currency=None,
    mic=None,
    symbol=None,
    expected_bar_end=None,
    captured_at=AS_OF,
) -> InstrumentSnapshot:
    instrument = INSTRUMENTS[instrument_id]
    provenance = FIXTURE_PROVENANCE if provenance is None else provenance
    market = MARKETS[instrument.mic]
    zone = ZoneInfo(market.timezone)
    session_open = datetime.combine(
        datetime(2026, 1, 6).date(), market.sessions[0].opens, tzinfo=zone
    ).astimezone(UTC)
    generated = []
    for index in range(21):
        start = session_open + index * BAR_INTERVAL
        end = start + BAR_INTERVAL
        close = Decimal("101") if index == 20 else Decimal("100")
        high = close if index == 20 else Decimal("100")
        generated.append(MarketBar(
            symbol=instrument.symbol,
            bar_start=start,
            bar_end=end,
            available_at=end,
            open=Decimal("100"),
            high=high,
            low=Decimal("100"),
            close=close,
            volume=100,
            instrument_id=instrument.instrument_id,
            mic=instrument.mic,
            interval=BAR_INTERVAL,
            provenance=provenance,
        ))
    selected_bars = tuple(generated) if bars is None else tuple(bars)
    end_time = expected_bar_end or generated[-1].bar_end
    return InstrumentSnapshot(
        snapshot_id=f"fixture-{instrument_id}",
        snapshot_version=1,
        captured_at=captured_at,
        instrument_id=instrument_id,
        mic=mic or instrument.mic,
        symbol=symbol or instrument.symbol,
        currency=currency or instrument.currency,
        interval=BAR_INTERVAL,
        expected_bar_end=end_time,
        bars=selected_bars,
        provenance=provenance,
    )


class ScannerTests(unittest.TestCase):
    def test_explicit_fixture_universes_cover_only_the_named_registry_markets(self):
        self.assertEqual(FIXTURE_UNIVERSES["USA"], ("XNAS:SYNUS",))
        self.assertEqual(
            FIXTURE_UNIVERSES["EUROPE"], ("XMIL:SYNIT", "XETR:SYNDE")
        )
        self.assertEqual(
            FIXTURE_UNIVERSES["CHINA_HK"],
            ("XHKG:SYNHK", "XSHG:600000", "XSHE:000001"),
        )
        self.assertEqual(
            FIXTURE_UNIVERSES["ITALY_GERMANY"],
            ("XMIL:SYNIT", "XETR:SYNDE"),
        )

    def test_multimarket_signals_are_deterministic_and_keep_currency_per_row(self):
        universe = tuple(INSTRUMENTS)
        snapshots = tuple(make_snapshot(item) for item in universe)
        versions = (breakout_version(),)
        results = scan_universe(
            universe, snapshots, versions, as_of=AS_OF,
            max_age=MAX_AGE, allow_synthetic_fixtures=True,
        )
        reversed_results = scan_universe(
            tuple(reversed(universe)), tuple(reversed(snapshots)),
            tuple(reversed(versions)), as_of=AS_OF,
            max_age=MAX_AGE, allow_synthetic_fixtures=True,
        )
        self.assertEqual(results, reversed_results)
        self.assertEqual(len(results), 6)
        self.assertTrue(all(item.outcome is ScanOutcome.SIGNAL for item in results))
        self.assertTrue(all(item.reason is ScanReason.SIGNAL for item in results))
        self.assertTrue(all(item.signal is not None for item in results))
        self.assertTrue(all(item.snapshot_version == 1 for item in results))
        self.assertTrue(all(item.snapshot_id for item in results))
        self.assertTrue(all(item.event_time is not None for item in results))
        self.assertTrue(all(item.as_of == AS_OF for item in results))
        self.assertTrue(all(item.session_id.endswith(":0") for item in results))
        self.assertEqual(
            {item.currency for item in results}, {"USD", "EUR", "HKD", "CNY"}
        )
        self.assertEqual(
            [item.mic for item in results],
            ["XETR", "XHKG", "XMIL", "XNAS", "XSHE", "XSHG"],
        )
        self.assertFalse(hasattr(results[0], "pnl"))

    def test_absent_stale_rights_denied_gap_and_mismatch_are_distinct(self):
        instrument_id = "XNAS:SYNUS"
        version = breakout_version()
        base = make_snapshot(instrument_id)

        missing = scan_universe(
            (instrument_id,), (), (version,), as_of=AS_OF,
            max_age=MAX_AGE, allow_synthetic_fixtures=True,
        )[0]
        empty = replace(base, bars=())
        no_bars = scan_universe(
            (instrument_id,), (empty,), (version,), as_of=AS_OF,
            max_age=MAX_AGE, allow_synthetic_fixtures=True,
        )[0]
        stale = scan_universe(
            (instrument_id,), (base,), (version,), as_of=AS_OF + timedelta(days=2),
            max_age=timedelta(hours=1), allow_synthetic_fixtures=True,
        )[0]
        denied_provenance = Provenance(
            "fixture-denied", DataOrigin.PROVIDER, Verification.VERIFIED,
            GateState.DENIED,
        )
        denied = scan_universe(
            (instrument_id,),
            (make_snapshot(instrument_id, provenance=denied_provenance),),
            (version,), as_of=AS_OF, max_age=MAX_AGE,
            allow_synthetic_fixtures=True,
        )[0]
        gap = replace(base, bars=base.bars[:10] + base.bars[11:])
        gap_result = scan_universe(
            (instrument_id,), (gap,), (version,), as_of=AS_OF,
            max_age=MAX_AGE, allow_synthetic_fixtures=True,
        )[0]
        late_unrelated_revision = replace(
            base.bars[5], close=Decimal("200"), high=Decimal("200"),
            available_at=AS_OF + timedelta(minutes=1),
        )
        gap_with_unrelated_revision = replace(
            gap, bars=gap.bars + (late_unrelated_revision,)
        )
        unrelated_revision_result = scan_universe(
            (instrument_id,), (gap_with_unrelated_revision,), (version,),
            as_of=AS_OF + timedelta(minutes=2), max_age=MAX_AGE,
            allow_synthetic_fixtures=True,
        )[0]
        late_missing_bar = replace(
            base.bars[10], available_at=AS_OF + timedelta(minutes=1)
        )
        gap_filled_only_after_capture = replace(
            gap, bars=gap.bars + (late_missing_bar,)
        )
        capture_gap_result = scan_universe(
            (instrument_id,), (gap_filled_only_after_capture,), (version,),
            as_of=AS_OF + timedelta(minutes=2), max_age=MAX_AGE,
            allow_synthetic_fixtures=True,
        )[0]
        late_bar = replace(
            base.bars[-1], available_at=AS_OF + timedelta(minutes=1)
        )
        not_available = scan_universe(
            (instrument_id,),
            (replace(base, bars=base.bars[:-1] + (late_bar,)),),
            (version,), as_of=AS_OF, max_age=MAX_AGE,
            allow_synthetic_fixtures=True,
        )[0]

        self.assertEqual(missing.reason, ScanReason.MISSING_SNAPSHOT)
        self.assertEqual(no_bars.reason, ScanReason.MISSING_BARS)
        self.assertEqual(stale.reason, ScanReason.STALE)
        self.assertEqual(denied.reason, ScanReason.DATA_RIGHTS_DENIED)
        self.assertEqual(gap_result.reason, ScanReason.GAP)
        self.assertEqual(unrelated_revision_result.reason, ScanReason.GAP)
        self.assertEqual(capture_gap_result.reason, ScanReason.NOT_AVAILABLE_AT_CAPTURE)
        self.assertEqual(not_available.reason, ScanReason.NOT_AVAILABLE_AS_OF)
        self.assertTrue(all(
            item.outcome is ScanOutcome.EXCLUDED
            for item in (
                missing, no_bars, stale, denied, gap_result,
                unrelated_revision_result, capture_gap_result, not_available,
            )
        ))

        for changed in (
            replace(base, symbol="WRONG"),
            replace(base, mic="XETR"),
            replace(base, currency="EUR"),
        ):
            result = scan_universe(
                (instrument_id,), (changed,), (version,), as_of=AS_OF,
                max_age=MAX_AGE, allow_synthetic_fixtures=True,
            )[0]
            self.assertEqual(result.reason, ScanReason.IDENTITY_MISMATCH)

    def test_split_market_lunch_break_is_scheduled_for_hk_and_china(self):
        as_of = datetime(2026, 1, 6, 17, 0, tzinfo=UTC)
        version = StrategyVersion(
            "lunch-version", "lunch-breakout", 1,
            as_of - timedelta(days=1), Rule.BREAKOUT_20_CLOSES,
            (("lookback", "1"),), "scanner-test/1",
        )
        snapshots = []
        for instrument_id in ("XHKG:SYNHK", "XSHG:600000"):
            instrument = INSTRUMENTS[instrument_id]
            market = MARKETS[instrument.mic]
            zone = ZoneInfo(market.timezone)
            local_day = datetime(2026, 1, 6).date()
            first_close = datetime.combine(
                local_day, market.sessions[0].closes, tzinfo=zone
            ).astimezone(UTC)
            second_open = datetime.combine(
                local_day, market.sessions[1].opens, tzinfo=zone
            ).astimezone(UTC)
            first_start = first_close - BAR_INTERVAL
            second_end = second_open + BAR_INTERVAL
            bars = (
                MarketBar(
                    symbol=instrument.symbol,
                    bar_start=first_start, bar_end=first_close,
                    available_at=first_close, open=Decimal("100"),
                    high=Decimal("100"), low=Decimal("100"),
                    close=Decimal("100"), volume=100,
                    instrument_id=instrument_id, mic=instrument.mic,
                    interval=BAR_INTERVAL, provenance=FIXTURE_PROVENANCE,
                ),
                MarketBar(
                    symbol=instrument.symbol,
                    bar_start=second_open, bar_end=second_end,
                    available_at=second_end, open=Decimal("100"),
                    high=Decimal("101"), low=Decimal("100"),
                    close=Decimal("101"), volume=100,
                    instrument_id=instrument_id, mic=instrument.mic,
                    interval=BAR_INTERVAL, provenance=FIXTURE_PROVENANCE,
                ),
            )
            snapshots.append(InstrumentSnapshot(
                snapshot_id=f"split-session-{instrument_id}",
                snapshot_version=1, captured_at=as_of,
                instrument_id=instrument_id, mic=instrument.mic,
                symbol=instrument.symbol, currency=instrument.currency,
                interval=BAR_INTERVAL, expected_bar_end=second_end,
                bars=bars, provenance=FIXTURE_PROVENANCE,
            ))
        results = scan_universe(
            ("XHKG:SYNHK", "XSHG:600000"), tuple(snapshots), (version,),
            as_of=as_of, max_age=MAX_AGE, allow_synthetic_fixtures=True,
        )
        self.assertTrue(all(item.outcome is ScanOutcome.SIGNAL for item in results))
        self.assertEqual([item.session_id.rsplit(":", 1)[1] for item in results], ["1", "1"])

    def test_future_snapshot_version_and_bar_do_not_change_as_of_signal(self):
        instrument_id = "XNAS:SYNUS"
        version = breakout_version()
        base = make_snapshot(instrument_id)
        future_version = StrategyVersion(
            "future-version", version.strategy_id, 2,
            AS_OF + timedelta(hours=1), version.rule, version.parameters,
            "scanner-test/1",
        )
        future_snapshot = make_snapshot(
            instrument_id, currency="EUR",
            expected_bar_end=AS_OF + timedelta(days=1),
            captured_at=AS_OF + timedelta(days=1),
        )
        denied_future_source = Provenance(
            "future-denied", DataOrigin.PROVIDER,
            Verification.VERIFIED, GateState.DENIED,
        )
        future_bar = replace(
            base.bars[-1],
            symbol="FUTURE-WRONG",
            bar_start=base.bars[-1].bar_end,
            bar_end=base.bars[-1].bar_end + BAR_INTERVAL,
            available_at=AS_OF + timedelta(minutes=1),
            provenance=denied_future_source,
        )
        with_future_bar = replace(
            base, bars=base.bars + (future_bar,)
        )

        valid = scan_universe(
            (instrument_id,), (base,), (version,), as_of=AS_OF,
            max_age=MAX_AGE, allow_synthetic_fixtures=True,
        )
        with_future_inputs = scan_universe(
            (instrument_id,), (with_future_bar, future_snapshot),
            (version, future_version), as_of=AS_OF, max_age=MAX_AGE,
            allow_synthetic_fixtures=True,
        )
        self.assertEqual(valid, with_future_inputs)
        self.assertEqual(valid[0].outcome, ScanOutcome.SIGNAL)

    def test_unknown_provider_rights_require_fixture_opt_in_and_active_version_is_unique(self):
        instrument_id = "XNAS:SYNUS"
        version = breakout_version()
        base = make_snapshot(instrument_id)
        default_denied = scan_universe(
            (instrument_id,), (base,), (version,), as_of=AS_OF, max_age=MAX_AGE
        )[0]
        provider_unknown = Provenance(
            "provider-unknown", DataOrigin.PROVIDER,
            Verification.UNVERIFIED, GateState.UNKNOWN,
        )
        rights_unknown = scan_universe(
            (instrument_id,),
            (make_snapshot(instrument_id, provenance=provider_unknown),),
            (version,), as_of=AS_OF, max_age=MAX_AGE,
            allow_synthetic_fixtures=True,
        )[0]
        ambiguous = scan_universe(
            (instrument_id,), (base,),
            (version, breakout_version("version-us-2", "strategy-breakout", 2)),
            as_of=AS_OF, max_age=MAX_AGE, allow_synthetic_fixtures=True,
        )
        self.assertEqual(default_denied.reason, ScanReason.FIXTURE_MODE_REQUIRED)
        approved_provider = Provenance(
            "provider-approved", DataOrigin.PROVIDER,
            Verification.VERIFIED, GateState.APPROVED,
        )
        provider_disabled = scan_universe(
            (instrument_id,),
            (make_snapshot(instrument_id, provenance=approved_provider),),
            (version,), as_of=AS_OF, max_age=MAX_AGE,
            allow_synthetic_fixtures=True,
        )[0]
        self.assertEqual(rights_unknown.reason, ScanReason.DATA_RIGHTS_UNKNOWN)
        self.assertEqual(provider_disabled.reason, ScanReason.PROVIDER_DISABLED)
        self.assertTrue(all(
            item.reason is ScanReason.AMBIGUOUS_ACTIVE_VERSION
            for item in ambiguous
        ))
        self.assertTrue(all(
            item.outcome is ScanOutcome.EXCLUDED for item in ambiguous
        ))


    def test_snapshot_capture_bounds_history_and_distinguishes_late_missing_bar(self):
        instrument_id = "XNAS:SYNUS"
        version = breakout_version()
        base = make_snapshot(instrument_id, captured_at=AS_OF)

        amendment = replace(
            base.bars[-1],
            high=Decimal("200"),
            close=Decimal("200"),
            available_at=AS_OF + timedelta(minutes=1),
        )
        amended_snapshot = replace(base, bars=base.bars + (amendment,))
        before_amendment_available = scan_universe(
            (instrument_id,), (amended_snapshot,), (version,), as_of=AS_OF,
            max_age=MAX_AGE, allow_synthetic_fixtures=True,
        )[0]
        after_amendment_available = scan_universe(
            (instrument_id,), (amended_snapshot,), (version,),
            as_of=AS_OF + timedelta(minutes=2), max_age=MAX_AGE,
            allow_synthetic_fixtures=True,
        )[0]
        self.assertEqual(before_amendment_available.outcome, ScanOutcome.SIGNAL)
        self.assertEqual(after_amendment_available.outcome, ScanOutcome.SIGNAL)
        self.assertEqual(
            before_amendment_available.signal.evidence,
            after_amendment_available.signal.evidence,
        )
        self.assertEqual(
            before_amendment_available.event_time,
            after_amendment_available.event_time,
        )
        self.assertEqual(
            dict(after_amendment_available.signal.evidence)["close"], "101"
        )

        late_expected_bar = replace(
            base.bars[-1], available_at=AS_OF + timedelta(minutes=1)
        )
        incomplete_snapshot = replace(
            base, bars=base.bars[:-1] + (late_expected_bar,)
        )
        before_capture_gap = scan_universe(
            (instrument_id,), (incomplete_snapshot,), (version,), as_of=AS_OF,
            max_age=MAX_AGE, allow_synthetic_fixtures=True,
        )[0]
        after_capture_gap = scan_universe(
            (instrument_id,), (incomplete_snapshot,), (version,),
            as_of=AS_OF + timedelta(minutes=2), max_age=MAX_AGE,
            allow_synthetic_fixtures=True,
        )[0]
        self.assertEqual(before_capture_gap.reason, ScanReason.NOT_AVAILABLE_AS_OF)
        self.assertEqual(
            after_capture_gap.reason, ScanReason.NOT_AVAILABLE_AT_CAPTURE
        )
        self.assertEqual(before_capture_gap.outcome, ScanOutcome.EXCLUDED)
        self.assertEqual(after_capture_gap.outcome, ScanOutcome.EXCLUDED)

    def test_orb_uses_exact_absolute_market_session_and_rejects_another_market(self):
        us_id = "XNAS:SYNUS"
        eu_id = "XMIL:SYNIT"
        us_market = MARKETS[INSTRUMENTS[us_id].mic]
        us_zone = ZoneInfo(us_market.timezone)
        local_day = datetime(2026, 1, 6).date()
        session_open = datetime.combine(
            local_day, us_market.sessions[0].opens, tzinfo=us_zone
        )
        session_end = datetime.combine(
            local_day, us_market.sessions[0].closes, tzinfo=us_zone
        )
        version = StrategyVersion(
            "orb-us-2026-01-06",
            "orb-us",
            1,
            AS_OF - timedelta(days=1),
            Rule.ORB,
            tuple(sorted((
                ("session_open", session_open.isoformat()),
                ("session_end", session_end.isoformat()),
                ("range_minutes", "10"),
                ("bar_minutes", "5"),
                ("min_volume", "1"),
            ))),
            "scanner-test/1",
        )
        results = scan_universe(
            (us_id, eu_id),
            (make_snapshot(us_id), make_snapshot(eu_id)),
            (version,),
            as_of=AS_OF,
            max_age=MAX_AGE,
            allow_synthetic_fixtures=True,
        )
        by_mic = {item.mic: item for item in results}
        self.assertEqual(by_mic["XNAS"].outcome, ScanOutcome.SIGNAL)
        self.assertEqual(by_mic["XNAS"].session_id, "2026-01-06:0")
        self.assertEqual(by_mic["XMIL"].outcome, ScanOutcome.EXCLUDED)
        self.assertEqual(
            by_mic["XMIL"].reason, ScanReason.INVALID_VERSION_PARAMETERS
        )

if __name__ == "__main__":
    unittest.main()
