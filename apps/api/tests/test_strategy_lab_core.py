from dataclasses import FrozenInstanceError
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D, Inexact, localcontext
import unittest

from app.strategy_lab.core import Bar, CostModel, Rule, StrategyRegistry, StrategyVersion, evaluate


UTC = timezone.utc
T0 = datetime(2026, 1, 5, 14, 30, tzinfo=UTC)
INTERVAL = timedelta(minutes=5)


def make_bar(index: int, close: str, *, high: str | None = None, low: str | None = None,
             volume: int | None = 100, available_delay: int = 0,
             duration: timedelta = INTERVAL) -> Bar:
    start = T0 + INTERVAL * index
    end = start + duration
    price = D(close)
    return Bar(
        "TEST", start, end, end + timedelta(seconds=available_delay),
        price, D(high) if high is not None else price + D("0.2"),
        D(low) if low is not None else price - D("0.2"),
        price, volume,
    )


def evaluate_last(rule: Rule, bars: list[Bar], *, params=None, as_of=None,
                  expected_bar_end=None, expected_interval=INTERVAL, scheduled_gap=None):
    if not bars and expected_bar_end is None:
        expected_bar_end = T0
    elif expected_bar_end is None:
        expected_bar_end = bars[-1].bar_end
    return evaluate(
        rule, bars, symbol="TEST",
        as_of=as_of or expected_bar_end,
        expected_bar_end=expected_bar_end,
        expected_interval=expected_interval,
        params=params,
        scheduled_gap=scheduled_gap,
    )


class BarAndAsOfTests(unittest.TestCase):
    def test_bar_normalizes_timezone_and_rejects_invalid_ohlc(self):
        local = datetime(2026, 1, 5, 9, 30, tzinfo=timezone(timedelta(hours=-5)))
        sample = Bar("TEST", local, local + INTERVAL, local + INTERVAL,
                     D("10"), D("11"), D("9"), D("10.5"), 100)
        self.assertEqual(sample.bar_end, datetime(2026, 1, 5, 14, 35, tzinfo=UTC))
        with self.assertRaises(ValueError):
            Bar("TEST", local, local + INTERVAL, local + INTERVAL,
                D("10"), D("9"), D("8"), D("10"), 100)

    def test_volume_rejects_float_nan_and_boolean(self):
        start = T0
        with self.assertRaisesRegex(ValueError, "volume"):
            Bar("TEST", start, start + INTERVAL, start + INTERVAL,
                D("10"), D("11"), D("9"), D("10"), float("nan"))  # type: ignore[arg-type]
        with self.assertRaisesRegex(ValueError, "volume"):
            Bar("TEST", start, start + INTERVAL, start + INTERVAL,
                D("10"), D("11"), D("9"), D("10"), True)  # type: ignore[arg-type]

    def test_as_of_excludes_unavailable_expected_bar(self):
        bars = [make_bar(i, "10") for i in range(20)]
        unavailable = make_bar(20, "11", available_delay=60)
        bars.append(unavailable)
        result = evaluate_last(
            Rule.BREAKOUT_20_CLOSES, bars,
            as_of=unavailable.bar_end,
            expected_bar_end=unavailable.bar_end,
        )
        self.assertIsNone(result)

    def test_breakout_uses_previous_twenty_closes_and_ignores_future_bar(self):
        bars = [make_bar(i, "10") for i in range(20)]
        bars += [make_bar(20, "11"), make_bar(21, "99")]
        result = evaluate_last(Rule.BREAKOUT_20_CLOSES, bars, expected_bar_end=bars[20].bar_end)
        self.assertIsNotNone(result)
        self.assertEqual(result.bar_end, bars[20].bar_end)
        self.assertEqual(dict(result.evidence)["prior_close_high"], "10")

    def test_missing_expected_bar_suppresses_breakout(self):
        bars = [make_bar(i, "10") for i in range(20)]
        current = make_bar(21, "11")  # bar 20 is missing
        bars.append(current)
        result = evaluate_last(Rule.BREAKOUT_20_CLOSES, bars)
        self.assertIsNone(result)

    def test_duplicate_bar_end_is_rejected(self):
        first = make_bar(0, "10")
        duplicate = Bar(first.symbol, first.bar_start, first.bar_end,
                        first.bar_end, D("10"), D("10.2"), D("9.8"), D("10"), 100)
        with self.assertRaisesRegex(ValueError, "duplicate"):
            evaluate_last(Rule.BREAKOUT_20_CLOSES, [first, duplicate])

    def test_unknown_and_non_mapping_parameters_are_rejected_even_when_series_is_empty(self):
        with self.assertRaisesRegex(ValueError, "unknown"):
            evaluate_last(Rule.BREAKOUT_20_CLOSES, [], params={"lookbak": 20})
        with self.assertRaisesRegex(ValueError, "mapping"):
            evaluate_last(Rule.BREAKOUT_20_CLOSES, [], params=[])


class RuleTests(unittest.TestCase):
    def test_ma20_reclaim_uses_closed_previous_and_current_bars(self):
        bars = [make_bar(i, "10") for i in range(20)] + [make_bar(20, "12")]
        signal = evaluate_last(Rule.MA20_RECLAIM, bars)
        self.assertIsNotNone(signal)
        self.assertEqual(dict(signal.evidence)["ma"], "10.1")

    def test_rsi_bounce_requires_explicit_threshold_and_warmup(self):
        changes = ["-1"] * 13 + ["0.25", "5"]
        closes = [D("100")]
        for change in changes:
            closes.append(closes[-1] + D(change))
        bars = [make_bar(i, str(price)) for i, price in enumerate(closes)]
        signal = evaluate_last(Rule.RSI_BOUNCE, bars,
                               params={"period": 14, "oversold": D("30")})
        self.assertIsNotNone(signal)
        with self.assertRaisesRegex(ValueError, "missing"):
            evaluate_last(Rule.RSI_BOUNCE, bars, params={"period": 14})

    def test_rsi_is_independent_of_callers_decimal_context(self):
        changes = ["-1"] * 13 + ["0.25", "5"]
        closes = [D("100")]
        for change in changes:
            closes.append(closes[-1] + D(change))
        bars = [make_bar(i, str(price)) for i, price in enumerate(closes)]
        with localcontext() as context:
            context.prec = 8
            low_precision = evaluate_last(
                Rule.RSI_BOUNCE, bars, params={"period": 14, "oversold": D("30.237357")}
            )
        with localcontext() as context:
            context.prec = 34
            high_precision = evaluate_last(
                Rule.RSI_BOUNCE, bars, params={"period": 14, "oversold": D("30.237357")}
            )
        with localcontext() as context:
            context.prec = 8
            context.traps[Inexact] = True
            trapped_caller = evaluate_last(
                Rule.RSI_BOUNCE, bars, params={"period": 14, "oversold": D("30.237357")}
            )
        self.assertEqual(low_precision, high_precision)
        self.assertEqual(low_precision, trapped_caller)

    def test_orb_requires_same_session_complete_range_and_closed_volume(self):
        bars = [
            make_bar(0, "10", high="10.5", low="9.8", volume=100),
            make_bar(1, "10", high="10.4", low="9.9", volume=120),
            make_bar(2, "10.6", high="10.7", low="10.2", volume=500),
        ]
        params = {
            "session_open": bars[0].bar_start,
            "session_end": T0 + timedelta(hours=6),
            "range_minutes": 10,
            "bar_minutes": 5,
            "min_volume": 400,
        }
        signal = evaluate_last(Rule.ORB, bars, params=params)
        self.assertIsNotNone(signal)

        next_day = make_bar(288, "11", volume=500)
        self.assertIsNone(evaluate_last(Rule.ORB, bars + [next_day], params=params))

        long_breakout = Bar(
            "TEST", bars[2].bar_start, bars[2].bar_start + timedelta(minutes=20),
            bars[2].bar_start + timedelta(minutes=20), D("10.6"), D("10.7"), D("10.2"), D("10.6"), 500,
        )
        self.assertIsNone(evaluate_last(Rule.ORB, bars[:2] + [long_breakout], params=params))

    def test_orb_allows_later_breakout_after_complete_intermediate_bars(self):
        range_bars = [
            make_bar(0, "10", high="10.5", low="9.8", volume=100),
            make_bar(1, "10", high="10.4", low="9.9", volume=120),
        ]
        intermediate = make_bar(2, "10", high="10.2", low="9.9", volume=200)
        current = make_bar(3, "10.6", high="10.7", low="10.2", volume=500)
        params = {
            "session_open": range_bars[0].bar_start,
            "session_end": T0 + timedelta(hours=6),
            "range_minutes": 10,
            "bar_minutes": 5,
            "min_volume": 400,
        }
        signal = evaluate_last(Rule.ORB, range_bars + [intermediate, current], params=params)
        self.assertIsNotNone(signal)
        self.assertEqual(signal.bar_end, current.bar_end)

    def test_rsi_uses_full_contiguous_wilder_history(self):
        closes = [D(value) for value in ("10", "11", "12", "13", "14", "15", "16", "17", "18", "19", "18", "17", "16", "16.3")]
        bars = [make_bar(index, str(close)) for index, close in enumerate(closes)]
        signal = evaluate_last(
            Rule.RSI_BOUNCE, bars, params={"period": 3, "oversold": D("10")}
        )
        self.assertIsNone(signal)

    def test_rsi_discards_history_before_unknown_gap(self):
        closes = [D(value) for value in ("10", "11", "12", "13", "14", "15", "16", "17", "18",
                                          "19", "18", "17", "16", "16.3")]
        indices = list(range(9)) + list(range(10, 15))  # index 9 is an unknown missing bar
        bars = [make_bar(index, str(close)) for index, close in zip(indices, closes)]
        signal = evaluate_last(
            Rule.RSI_BOUNCE, bars, params={"period": 3, "oversold": D("35")}
        )
        self.assertIsNone(signal)

    def test_orb_missing_volume_and_unknown_parameter_fail_closed(self):
        bars = [
            make_bar(0, "10", high="10.5", low="9.8", volume=100),
            make_bar(1, "10", high="10.4", low="9.9", volume=120),
            make_bar(2, "10.6", high="10.7", low="10.2", volume=None),
        ]
        params = {
            "session_open": bars[0].bar_start,
            "session_end": T0 + timedelta(hours=6),
            "range_minutes": 10,
            "bar_minutes": 5,
            "min_volume": 400,
        }
        self.assertIsNone(evaluate_last(Rule.ORB, bars, params=params))
        with self.assertRaisesRegex(ValueError, "unknown"):
            evaluate_last(Rule.ORB, bars, params={**params, "volum": 100})

    def test_bull_flag_requires_rising_impulse_consolidation_and_breakout_volume(self):
        closes = ["10", "11", "12", "13", "12.8", "12.7", "12.9", "13.4"]
        highs = ["10.2", "11.2", "12.2", "13.2", "13.0", "12.95", "13.0", "13.5"]
        lows = ["9.8", "10.8", "11.8", "12.8", "12.6", "12.55", "12.7", "13.1"]
        volumes = [1000, 1000, 1000, 1000, 500, 500, 500, 1000]
        bars = [make_bar(i, close, high=high, low=low, volume=vol)
                for i, (close, high, low, vol) in enumerate(zip(closes, highs, lows, volumes))]
        params = {"impulse_bars": 4, "flag_bars": 3, "min_impulse_pct": "10",
                  "max_retrace_pct": "10", "max_flag_volume_ratio": "0.8",
                  "breakout_volume_multiple": "1.5"}
        signal = evaluate_last(Rule.BULL_FLAG, bars, params=params)
        self.assertIsNotNone(signal)

        downtrend_closes = ["13", "12", "11", "10", "9.8", "9.7", "9.9", "10.4"]
        downtrend = [make_bar(i, close, volume=vol)
                     for i, (close, vol) in enumerate(zip(downtrend_closes, volumes))]
        self.assertIsNone(evaluate_last(Rule.BULL_FLAG, downtrend, params=params))


class CostAndVersionTests(unittest.TestCase):
    def test_cost_assumptions_are_explicit_and_commission_applies_per_fill(self):
        model = CostModel("cost-v1", D("100"), D("100"), D("0.5"), D("0"))
        entry = model.apply("buy", D("100"), D("1"))
        exit_ = model.apply("sell", D("110"), D("1"))
        self.assertEqual(entry.fill_price, D("101"))
        self.assertEqual(exit_.fill_price, D("108.90"))
        self.assertEqual(entry.commission + exit_.commission, D("1"))

    def test_missing_cost_is_not_silently_zero(self):
        result = CostModel("cost-v1", None, None, D("0"), D("0")).apply("buy", D("100"), D("1"))
        self.assertEqual(result.status, "unmodeled")
        self.assertIsNone(result.fill_price)

    def test_versions_are_immutable_and_promotion_is_single_active(self):
        registry = StrategyRegistry()
        v1 = StrategyVersion("v1", "s1", 1, T0, Rule.BREAKOUT_20_CLOSES, (), "rule-core/0.1")
        v2 = StrategyVersion("v2", "s1", 2, T0 + timedelta(days=1), Rule.MA20_RECLAIM, (),
                             "rule-core/0.1", decision="validated", reason="fixture review")
        registry.add(v1)
        registry.add(v2)
        with self.assertRaises(FrozenInstanceError):
            v1.rule = Rule.MA20_RECLAIM
        registry.promote("v1", at=T0 + timedelta(hours=1), reason="explicit first promotion")
        registry.promote("v2", at=T0 + timedelta(days=2), reason="explicit second promotion")
        self.assertEqual(registry.active_at("s1", T0 + timedelta(days=1)).version_id, "v1")
        self.assertEqual(registry.active_version("s1").version_id, "v2")
        self.assertEqual(registry.promotion_history[-1].previous_version_id, "v1")
        self.assertEqual(len({registry.active_version("s1").version_id}), 1)
        self.assertEqual(len(registry.promotion_history), 2)

    def test_versions_require_strict_immutable_parameters_and_integer_versions(self):
        with self.assertRaisesRegex(ValueError, "positive integer"):
            StrategyVersion("v", "s", 1.0, T0, Rule.BREAKOUT_20_CLOSES, (), "rule-core/0.1")  # type: ignore[arg-type]
        with self.assertRaisesRegex(ValueError, "string pairs"):
            StrategyVersion("v", "s", 1, T0, Rule.BREAKOUT_20_CLOSES,
                            (("lookback", ["20"]),), "rule-core/0.1")  # type: ignore[arg-type]
        with self.assertRaisesRegex(ValueError, "unknown"):
            StrategyVersion("v", "s", 1, T0, Rule.BREAKOUT_20_CLOSES,
                            (("lookbak", "20"),), "rule-core/0.1")

    def test_versions_require_sequential_numbers_and_unique_ids(self):
        registry = StrategyRegistry()
        v1 = StrategyVersion("v1", "s1", 1, T0, Rule.BREAKOUT_20_CLOSES, (), "rule-core/0.1")
        v3 = StrategyVersion("v3", "s1", 3, T0, Rule.MA20_RECLAIM, (), "rule-core/0.1")
        registry.add(v1)
        with self.assertRaisesRegex(ValueError, "next immutable"):
            registry.add(v3)
        with self.assertRaisesRegex(ValueError, "already exists"):
            registry.add(v1)


if __name__ == "__main__":
    unittest.main()
