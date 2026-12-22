from dataclasses import FrozenInstanceError
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D
import unittest

from app.strategy_lab.core import Bar, CostModel, Rule, StrategyRegistry, StrategyVersion, evaluate


UTC = timezone.utc
T0 = datetime(2026, 1, 5, 14, 30, tzinfo=UTC)


def make_bar(index: int, close: str, *, high: str | None = None, low: str | None = None,
             volume: int | None = 100, available_delay: int = 0) -> Bar:
    start = T0 + timedelta(minutes=5 * index)
    end = start + timedelta(minutes=5)
    price = D(close)
    return Bar(
        "TEST", start, end, end + timedelta(seconds=available_delay),
        price, D(high) if high is not None else price + D("0.2"),
        D(low) if low is not None else price - D("0.2"),
        price, volume,
    )


class BarAndAsOfTests(unittest.TestCase):
    def test_bar_normalizes_timezone_and_rejects_invalid_ohlc(self):
        local = datetime(2026, 1, 5, 9, 30, tzinfo=timezone(timedelta(hours=-5)))
        sample = Bar("TEST", local, local + timedelta(minutes=5),
                     local + timedelta(minutes=5), D("10"), D("11"), D("9"), D("10.5"), 100)
        self.assertEqual(sample.bar_end, datetime(2026, 1, 5, 14, 35, tzinfo=UTC))
        with self.assertRaises(ValueError):
            Bar("TEST", local, local + timedelta(minutes=5), local + timedelta(minutes=5),
                D("10"), D("9"), D("8"), D("10"), 100)

    def test_as_of_excludes_unavailable_and_not_closed_bars(self):
        bars = [make_bar(i, "10") for i in range(20)]
        bars.append(make_bar(20, "11", available_delay=60))
        result = evaluate(Rule.BREAKOUT_20_CLOSES, bars, symbol="TEST",
                          as_of=T0 + timedelta(minutes=105))
        self.assertIsNone(result)

    def test_breakout_uses_previous_twenty_closes_and_ignores_future_bar(self):
        bars = [make_bar(i, "10") for i in range(20)]
        bars += [make_bar(20, "11"), make_bar(21, "99")]
        result = evaluate(Rule.BREAKOUT_20_CLOSES, bars, symbol="TEST",
                          as_of=bars[20].bar_end)
        self.assertIsNotNone(result)
        self.assertEqual(result.bar_end, bars[20].bar_end)
        self.assertEqual(dict(result.evidence)["prior_close_high"], "10")

    def test_duplicate_bar_end_is_rejected(self):
        first = make_bar(0, "10")
        duplicate = Bar(first.symbol, first.bar_start - timedelta(minutes=5), first.bar_start,
                        first.bar_start, D("10"), D("10.2"), D("9.8"), D("10"), 100)
        with self.assertRaisesRegex(ValueError, "duplicate"):
            evaluate(Rule.BREAKOUT_20_CLOSES, [first, duplicate], symbol="TEST",
                     as_of=first.bar_end)


class RuleTests(unittest.TestCase):
    def test_ma20_reclaim_uses_closed_previous_and_current_bars(self):
        bars = [make_bar(i, "10") for i in range(20)] + [make_bar(20, "12")]
        signal = evaluate(Rule.MA20_RECLAIM, bars, symbol="TEST", as_of=bars[-1].bar_end)
        self.assertIsNotNone(signal)
        self.assertEqual(dict(signal.evidence)["ma"], "10.1")

    def test_rsi_bounce_requires_explicit_threshold_and_warmup(self):
        changes = ["-1"] * 13 + ["0.25", "5"]
        closes = [D("100")]
        for change in changes:
            closes.append(closes[-1] + D(change))
        bars = [make_bar(i, str(price)) for i, price in enumerate(closes)]
        signal = evaluate(Rule.RSI_BOUNCE, bars, symbol="TEST", as_of=bars[-1].bar_end,
                          params={"period": 14, "oversold": D("30")})
        self.assertIsNotNone(signal)
        with self.assertRaisesRegex(ValueError, "explicit"):
            evaluate(Rule.RSI_BOUNCE, bars, symbol="TEST", as_of=bars[-1].bar_end,
                     params={"period": 14})

    def test_orb_requires_complete_opening_range_and_volume(self):
        bars = [
            make_bar(0, "10", high="10.5", low="9.8", volume=100),
            make_bar(1, "10", high="10.4", low="9.9", volume=120),
            make_bar(2, "10.6", high="10.7", low="10.2", volume=500),
        ]
        signal = evaluate(Rule.ORB, bars, symbol="TEST", as_of=bars[-1].bar_end,
                          params={"session_open": bars[0].bar_start, "range_minutes": 10,
                                  "bar_minutes": 5, "min_volume": 400})
        self.assertIsNotNone(signal)
        no_volume = [bars[0], bars[1], make_bar(2, "10.6", high="10.7", low="10.2", volume=None)]
        self.assertIsNone(evaluate(Rule.ORB, no_volume, symbol="TEST", as_of=no_volume[-1].bar_end,
                                   params={"session_open": bars[0].bar_start, "range_minutes": 10,
                                           "bar_minutes": 5, "min_volume": 400}))

    def test_bull_flag_requires_impulse_consolidation_breakout_and_volume(self):
        closes = ["10", "11", "12", "13", "12.8", "12.7", "12.9", "13.4"]
        highs = ["10.2", "11.2", "12.2", "13.2", "13.0", "12.95", "13.0", "13.5"]
        lows = ["9.8", "10.8", "11.8", "12.8", "12.6", "12.55", "12.7", "13.1"]
        volumes = [1000, 1000, 1000, 1000, 500, 500, 500, 1000]
        bars = [make_bar(i, close, high=high, low=low, volume=vol)
                for i, (close, high, low, vol) in enumerate(zip(closes, highs, lows, volumes))]
        params = {"impulse_bars": 4, "flag_bars": 3, "min_impulse_pct": "10",
                  "max_retrace_pct": "10", "max_flag_volume_ratio": "0.8",
                  "breakout_volume_multiple": "1.5"}
        signal = evaluate(Rule.BULL_FLAG, bars, symbol="TEST", as_of=bars[-1].bar_end, params=params)
        self.assertIsNotNone(signal)
        self.assertEqual(dict(signal.evidence)["flag_high"], "13.0")


class CostAndVersionTests(unittest.TestCase):
    def test_cost_assumptions_are_explicit_and_commission_applies_per_fill(self):
        model = CostModel("cost-v1", D("100"), D("100"), D("0.5"), D("0"))
        entry = model.apply("buy", D("100"), D("1"))
        exit_ = model.apply("sell", D("110"), D("1"))
        self.assertEqual(entry.fill_price, D("101"))
        self.assertEqual(exit_.fill_price, D("109.0"))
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
