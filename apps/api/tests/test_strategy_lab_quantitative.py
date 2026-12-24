import unittest
from datetime import datetime, timezone
from decimal import Decimal

from app.strategy_lab.quantitative import (
    MetricResult, PlattCalibration, adaptive_threshold, expected_shortfall,
    expected_value, half_kelly, parkinson_variance, queue_imbalance,
    residual_zscore, roll_spread, theil_sen_slope, theil_sen_regression,
    half_kelly_moments, l1_quote_imbalance,
)

D = Decimal
UTC = timezone.utc


class MetricResultTests(unittest.TestCase):
    def test_exactly_one_of_value_or_reason_is_required(self):
        with self.assertRaises(ValueError):
            MetricResult(D("1"), 1, "not available")
        with self.assertRaises(ValueError):
            MetricResult(None, 1, None)


class QuoteAndSlopeTests(unittest.TestCase):
    def test_l1_queue_imbalance_uses_sizes_and_handles_zero(self):
        self.assertEqual(queue_imbalance("8", "2").value, D("0.6"))
        unavailable = queue_imbalance(0, 0)
        self.assertIsNone(unavailable.value)
        self.assertEqual(unavailable.unavailable_reason, "both_quote_sizes_missing_or_zero")
        with self.assertRaises(ValueError):
            queue_imbalance(-1, 2)

    def test_theil_sen_slope_is_deterministic_and_robust_to_one_outlier(self):
        result = theil_sen_slope(["1", "2", "3", "40"], seconds_per_step=1)
        self.assertEqual(result.sample_count, 4)
        self.assertEqual(result.value, D("7"))  # median of the six pairwise slopes
        linear = theil_sen_slope(["1", "3", "5", "7"], seconds_per_step=2)
        self.assertEqual(linear.value, D("1"))
        self.assertEqual(theil_sen_slope([1, 2]).unavailable_reason, "insufficient_samples")


class ResidualAndCalibrationTests(unittest.TestCase):
    def test_residual_z_requires_prior_variability(self):
        insufficient = residual_zscore(["0.01"], ["0.01"], "0.03", "0.02", alpha=0, beta=1)
        self.assertEqual(insufficient.unavailable_reason, "insufficient_prior_history")
        flat = residual_zscore(["0.01"] * 20, ["0.02"] * 20, "0.03", "0.02", alpha=0, beta=1)
        self.assertEqual(flat.unavailable_reason, "prior_residual_variance_not_positive")

    def test_residual_zscore_compares_current_residual_to_separate_history(self):
        history = [D("-0.01"), D("0"), D("0.01")] * 7
        benchmark = [D("0")] * 21
        result = residual_zscore(history, benchmark, "0.02", "0", alpha=0, beta=1)
        self.assertIsNotNone(result.value)
        self.assertGreater(result.value, 0)
        self.assertEqual(result.sample_count, 21)

    def test_platt_probability_refuses_non_prior_or_small_calibration(self):
        calibration = PlattCalibration(D("1"), D("0"), datetime(2026, 1, 1, tzinfo=UTC), 100, outcomes_complete_through=datetime(2026, 1, 1, tzinfo=UTC))
        result = calibration.probability("0", decision_time=datetime(2026, 1, 2, tzinfo=UTC))
        self.assertEqual(result.value, D("0.5"))
        leaked = calibration.probability("1", decision_time=datetime(2026, 1, 1, tzinfo=UTC))
        self.assertEqual(leaked.unavailable_reason, "calibration_not_strictly_prior_to_decision")
        tiny = PlattCalibration(D("1"), D("0"), datetime(2025, 1, 1, tzinfo=UTC), 3)
        self.assertEqual(tiny.probability("1", decision_time=datetime(2026, 1, 1, tzinfo=UTC)).unavailable_reason,
                         "calibration_sample_too_small")


class SpreadAndDecisionMetricsTests(unittest.TestCase):
    def test_roll_spread_only_when_lag_one_covariance_negative(self):
        result = roll_spread([100, 101, 100, 101, 100])
        self.assertIsNotNone(result.value)
        self.assertGreater(result.value, 0)
        positive_or_zero = roll_spread([100, 101, 102, 103, 104])
        self.assertEqual(positive_or_zero.unavailable_reason, "roll_covariance_not_negative")
        self.assertEqual(roll_spread([100, 101, 100]).unavailable_reason, "insufficient_trade_prices")

    def test_expected_value_includes_cost_and_validates_probability(self):
        self.assertEqual(expected_value("0.6", "10", "5", "1").value, D("3.0"))
        self.assertLess(expected_value("0.2", "10", "5", "1").value, 0)
        with self.assertRaises(ValueError):
            expected_value("1.1", 10, 5)

    def test_adaptive_threshold_clamps_to_predeclared_bounds(self):
        self.assertEqual(adaptive_threshold("0.55", "0.9", "0.6", "0.2", minimum="0.4", maximum="0.6").value,
                         D("0.6"))
        self.assertEqual(adaptive_threshold("0.55", "0.2", "0.6", "0.2", minimum="0.4", maximum="0.6").value,
                         D("0.47"))
        with self.assertRaises(ValueError):
            adaptive_threshold("0.5", 0, "0.6", "0.2", minimum="0.7", maximum="0.6")

    def test_half_kelly_is_zero_floored_and_capped_after_costs(self):
        result = half_kelly("0.6", "10", "5", "1", max_fraction="0.02")
        self.assertEqual(result.value, D("0.02"))
        self.assertEqual(half_kelly("0.1", "10", "5").value, D("0"))
        self.assertEqual(half_kelly("0.9", "1", "2", "1").unavailable_reason,
                         "non_positive_net_win")
        with self.assertRaises(ValueError):
            half_kelly("0.6", "10", "5", max_fraction="1.1")


class VolatilityAndTailTests(unittest.TestCase):
    def test_parkinson_variance_validates_ranges_and_is_zero_for_flat_range(self):
        flat = parkinson_variance([100], [100])
        self.assertEqual(flat.value, D("0"))
        varied = parkinson_variance([110, 105], [90, 100])
        self.assertIsNotNone(varied.value)
        self.assertGreater(varied.value, 0)
        with self.assertRaises(ValueError):
            parkinson_variance([90], [100])
        self.assertEqual(parkinson_variance([], []).unavailable_reason, "no_range_observations")

    def test_es_975_requires_tail_sample_and_returns_positive_loss_magnitude(self):
        values = [D("-1")] * 5 + [D("0.01")] * 195
        result = expected_shortfall(values)
        self.assertEqual(result.sample_count, 200)
        self.assertEqual(result.value, D("1"))
        small = expected_shortfall(["-0.2", "0.1"])
        self.assertEqual(small.unavailable_reason, "insufficient_tail_sample")
        positive = expected_shortfall(["0.01"] * 200)
        self.assertEqual(positive.value, D("0"))


class RevisedMetricTests(unittest.TestCase):
    def test_paired_regression_and_ties(self):
        r=theil_sen_regression([1,2,3,4],[3,5,7,9])
        self.assertEqual(r.slope.value,D("2"))
        self.assertEqual(r.intercept.value,D("1"))
        self.assertEqual(theil_sen_regression([1,1,2],[3,3,5]).slope.value,D("2"))
        self.assertEqual(theil_sen_regression([1,1,1],[3,4,5]).slope.unavailable_reason,"no_distinct_x_pairs")
        with self.assertRaises(ValueError):
            theil_sen_slope([1,2,3],max_points=129)

    def test_calibration_without_horizon(self):
        cal=PlattCalibration(D("1"),D("0"),datetime(2026,1,1,tzinfo=UTC),100)
        self.assertEqual(cal.probability("1",decision_time=datetime(2026,1,2,tzinfo=UTC)).unavailable_reason,"calibration_label_horizon_unverified")

    def test_kelly_variants_and_units(self):
        binary=half_kelly("0.6","10","5","1")
        self.assertEqual(binary.unit,"bankroll_fraction_at_risk")
        self.assertEqual(half_kelly_moments("0.1","0.02").value,D("0.02"))
        self.assertEqual(half_kelly_moments("0.1","0.02").unit,"notional_fraction")
        self.assertEqual(half_kelly_moments("-0.1","0.02").value,D("0"))
        self.assertEqual(half_kelly_moments("0.1","0").unavailable_reason,"return_variance_not_positive")

    def test_fractional_tail(self):
        es=expected_shortfall([-1,0,1],confidence="0.5",min_observations=3,min_tail_observations=1)
        self.assertEqual(es.value,D("0.6666666666666666666666666666666667"))
        self.assertEqual(es.effective_sample_count,D("1.5"))
        self.assertEqual(expected_shortfall([-1]*200,confidence="0.999999").unavailable_reason,"insufficient_effective_tail_sample")

if __name__ == "__main__":
    unittest.main()
