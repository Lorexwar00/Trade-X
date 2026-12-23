from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D, localcontext
import unittest

from app.strategy_lab.core import Bar, CostModel, Rule, StrategyVersion
from app.strategy_lab.evaluation import (
    ContextObservation, EvaluationResult, ExecutionPolicy, ForwardCheckpointStore,
    CalendarGap, RunDeduplicator, RunManifest, TradeSpec, bootstrap_mean, contextual_evidence,
    compare_context_windows,
    cost_model_hash, dataset_snapshot_hash, deduplicate_bars, evaluate_run, walk_forward_windows,
)


UTC = timezone.utc
T0 = datetime(2026, 1, 5, 14, 30, tzinfo=UTC)
INTERVAL = timedelta(minutes=5)


class FixtureMarketBar(Bar):
    __slots__ = ()


def bar(
    index: int, open_: str, high: str, low: str, close: str,
    *, volume: int | None = 100, delay_seconds: int = 0,
    symbol: str = "TEST", market_type=Bar,
) -> Bar:
    start = T0 + index * INTERVAL
    end = start + INTERVAL
    return market_type(
        symbol, start, end, end + timedelta(seconds=delay_seconds),
        D(open_), D(high), D(low), D(close), volume,
    )


def make_fixture(
    *,
    direction: str = "long",
    exit_high: str = "12.2",
    exit_low: str = "10.4",
    delayed_signal: bool = False,
    omit_entry: bool = False,
    gap_after_entry: bool = False,
    cost_model: CostModel | None = None,
    run_kind: str = "backtest",
    freeze_at: datetime | None = None,
    exit_delay_seconds: int = 0,
):
    version = StrategyVersion(
        version_id="v1", strategy_id="s1", version_number=1,
        created_at=T0, rule=Rule.BREAKOUT_20_CLOSES,
        parameters=(("lookback", "20"),), engine_version="engine-v1",
    )
    bars = [bar(i, "10", "10", "9", "10") for i in range(20)]
    bars.append(bar(
        20, "10", "11", "10", "11",
        delay_seconds=60 if delayed_signal else 0,
    ))
    entry_bar = bar(21, "11", "11.2", "10.8", "11")
    if not omit_entry:
        bars.append(entry_bar)
    if gap_after_entry:
        # This missing interval is intentionally absent from the calendar fixture.
        bars.append(bar(
            23, "11", exit_high, exit_low, "10.8",
            delay_seconds=exit_delay_seconds,
        ))
    else:
        bars.append(bar(
            22, "11", exit_high, exit_low, "10.8",
            delay_seconds=exit_delay_seconds,
        ))

    costs = cost_model or CostModel(
        "cost-v1", D("0"), D("0"), D("0.5"), D("0")
    )
    all_end = bars[-1].bar_end
    as_of = all_end + timedelta(seconds=60)
    manifest = RunManifest(
        run_id=f"run-{direction}-{run_kind}",
        run_kind=run_kind,
        strategy_version_id=version.version_id,
        strategy_version_hash=version.content_hash,
        requested_start=T0,
        requested_end=all_end + timedelta(seconds=1),
        as_of=as_of,
        expected_interval=INTERVAL,
        dataset_revisions=(("TEST", "rev1"),),
        dataset_snapshot_hash=dataset_snapshot_hash(
            bars, as_of=as_of, expected_interval=INTERVAL,
        ),
        calendar_version="fixture-calendar-v1",
        calendar_gaps=(),
        cost_model_version=costs.version,
        cost_model_hash=cost_model_hash(costs),
        execution_policy=ExecutionPolicy(
            spread_bps=D("0"),
            max_volume_participation=D("1"),
            max_entry_gap_bps=D("1000"),
            open_fill_assumption="quantity_fully_filled",
        ),
        trade_spec=TradeSpec(
            direction=direction, quantity=D("1"),
            stop_distance=D("0.5"), target_distance=D("1"),
        ),
        expected_next_opens=(("TEST", bars[20].bar_end, entry_bar.bar_start),),
        freeze_at=freeze_at,
    )
    expected = {("TEST", bars[20].bar_end): entry_bar.bar_start}
    return manifest, version, bars, costs, expected


def rehash(manifest: RunManifest, bars: list[Bar]) -> RunManifest:
    return replace(
        manifest,
        dataset_snapshot_hash=dataset_snapshot_hash(
            bars, as_of=manifest.as_of, expected_interval=manifest.expected_interval,
        ),
    )


class EvaluationTests(unittest.TestCase):
    def test_marketbar_subclass_is_accepted(self):
        item = bar(0, "10", "10", "9", "10", market_type=FixtureMarketBar)
        result = deduplicate_bars([item], expected_interval=INTERVAL)
        self.assertIsInstance(result[0], FixtureMarketBar)

    def test_long_target_and_commissions_are_applied_once(self):
        manifest, version, bars, costs, expected = make_fixture(
            exit_high="12.2", exit_low="10.6"
        )
        result = evaluate_run(manifest, version, bars, costs, expected_next_open=expected)
        cycle = result.closed_cycles[0]
        self.assertEqual(cycle.exit_reason, "target")
        self.assertEqual(cycle.entry.fill_time, bars[21].bar_start)
        self.assertEqual(cycle.exit.fill_price, D("12"))
        self.assertEqual(cycle.gross_pnl, D("1"))
        self.assertEqual(cycle.net_pnl, D("0"))
        self.assertTrue(result.simulated_ledger_only)

    def test_long_stop_wins_when_same_bar_hits_both_barriers(self):
        manifest, version, bars, costs, expected = make_fixture()
        result = evaluate_run(manifest, version, bars, costs, expected_next_open=expected)
        cycle = result.closed_cycles[0]
        self.assertEqual(cycle.exit_reason, "stop")
        self.assertEqual(cycle.exit.fill_price, D("10.5"))
        self.assertEqual(cycle.net_pnl, D("-1.5"))

    def test_short_target(self):
        manifest, version, bars, costs, expected = make_fixture(
            direction="short", exit_high="11.2", exit_low="9.8"
        )
        result = evaluate_run(manifest, version, bars, costs, expected_next_open=expected)
        cycle = result.closed_cycles[0]
        self.assertEqual(cycle.exit_reason, "target")
        self.assertEqual(cycle.exit.fill_price, D("10"))
        self.assertEqual(cycle.net_pnl, D("0"))

    def test_missing_expected_open_skips_entry(self):
        manifest, version, bars, costs, _ = make_fixture(omit_entry=True)
        manifest = replace(manifest, expected_next_opens=())
        result = evaluate_run(manifest, version, bars, costs, expected_next_open={})
        self.assertFalse(result.closed_cycles)
        self.assertTrue(any(x.reason == "expected_next_open_unresolved" for x in result.skipped))

    def test_late_signal_is_not_used_at_its_decision_time(self):
        manifest, version, bars, costs, expected = make_fixture(delayed_signal=True)
        result = evaluate_run(manifest, version, bars, costs, expected_next_open=expected)
        self.assertFalse(result.closed_cycles)
        self.assertTrue(any(x.reason == "bar_unavailable_at_decision" for x in result.skipped))

    def test_unlisted_gap_after_entry_fails_closed_for_exit(self):
        manifest, version, bars, costs, expected = make_fixture(gap_after_entry=True)
        result = evaluate_run(manifest, version, bars, costs, expected_next_open=expected)
        self.assertTrue(result.open_cycles)
        self.assertTrue(any(x.reason == "uncalendarized_exit_gap" for x in result.skipped))

    def test_unmodeled_costs_do_not_become_zero(self):
        costs = CostModel("cost-v1", None, D("0"), D("0"), D("0"))
        manifest, version, bars, _, expected = make_fixture(cost_model=costs)
        result = evaluate_run(manifest, version, bars, costs, expected_next_open=expected)
        self.assertFalse(result.closed_cycles)
        self.assertTrue(any(x.reason == "cost_model_unmodeled" for x in result.skipped))

    def test_entry_gap_limit_blocks_fill(self):
        manifest, version, bars, costs, expected = make_fixture()
        changed_entry = bar(21, "15", "15.2", "14.8", "15")
        bars = [item for item in bars if item.bar_start != changed_entry.bar_start]
        bars.append(changed_entry)
        manifest = rehash(manifest, bars)
        result = evaluate_run(manifest, version, bars, costs, expected_next_open=expected)
        self.assertTrue(any(x.reason == "entry_gap_unmodeled_or_limit" for x in result.skipped))
        self.assertFalse(result.closed_cycles)

    def test_conflicting_duplicate_bar_is_rejected(self):
        _, _, bars, _, _ = make_fixture()
        with self.assertRaises(ValueError):
            deduplicate_bars(
                bars + [bar(20, "10", "12", "9", "11")],
                expected_interval=INTERVAL,
            )

    def test_future_snapshot_revision_does_not_change_base_run(self):
        manifest, version, bars, costs, expected = make_fixture()
        baseline = evaluate_run(
            manifest, version, bars, costs, expected_next_open=expected
        )
        self.assertTrue(baseline.closed_cycles)

        future_revision = bar(
            20, "10", "20", "9", "20", delay_seconds=7200
        )
        with_revision = evaluate_run(
            manifest, version, bars + [future_revision], costs,
            expected_next_open=expected,
        )
        self.assertEqual(with_revision, baseline)

    def test_forward_run_requires_active_version_and_new_decision_data(self):
        freeze = T0 + timedelta(minutes=90)
        manifest, version, bars, costs, expected = make_fixture(
            run_kind="forward", freeze_at=freeze
        )
        with self.assertRaises(ValueError):
            evaluate_run(
                manifest, version, bars, costs,
                expected_next_open=expected, active_version_id="v2",
            )
        result = evaluate_run(
            manifest, version, bars, costs,
            expected_next_open=expected, active_version_id="v1",
        )
        self.assertTrue(result.simulated_ledger_only)

    def test_open_fill_does_not_consult_completed_entry_bar_volume(self):
        manifest, version, bars, costs, expected = make_fixture()
        baseline = evaluate_run(manifest, version, bars, costs, expected_next_open=expected)
        changed = list(bars)
        changed[21] = bar(21, "11", "11.2", "10.8", "11", volume=None)
        changed_manifest = rehash(manifest, changed)
        result = evaluate_run(
            changed_manifest, version, changed, costs, expected_next_open=expected
        )
        self.assertEqual(result.closed_cycles, baseline.closed_cycles)
        self.assertTrue(result.closed_cycles)

    def test_open_fill_requires_a_declared_full_quantity_assumption(self):
        manifest, version, bars, costs, expected = make_fixture()
        manifest = replace(
            manifest,
            execution_policy=ExecutionPolicy(D("0"), D("1"), D("1000")),
        )
        result = evaluate_run(manifest, version, bars, costs, expected_next_open=expected)
        self.assertTrue(any(
            item.reason == "open_liquidity_assumption_unmodeled"
            for item in result.skipped
        ))
        self.assertFalse(result.closed_cycles)

    def test_delayed_exit_after_requested_end_remains_open(self):
        manifest, version, bars, costs, expected = make_fixture(exit_delay_seconds=30)
        result = evaluate_run(manifest, version, bars, costs, expected_next_open=expected)
        self.assertFalse(result.closed_cycles)
        self.assertTrue(result.open_cycles)

        in_window = replace(
            manifest, requested_end=bars[-1].available_at + timedelta(seconds=1)
        )
        settled = evaluate_run(
            in_window, version, bars, costs, expected_next_open=expected
        )
        self.assertTrue(settled.closed_cycles)
        self.assertEqual(settled.closed_cycles[0].exit.fill_time, bars[-1].available_at)

    def test_open_through_target_precedes_later_intrabar_stop(self):
        manifest, version, bars, costs, expected = make_fixture()
        changed = list(bars)
        changed[-1] = bar(22, "12.5", "12.5", "10.4", "11")
        manifest = rehash(manifest, changed)
        result = evaluate_run(manifest, version, changed, costs, expected_next_open=expected)
        self.assertEqual(result.closed_cycles[0].exit_reason, "target")
        self.assertEqual(result.closed_cycles[0].exit.fill_price, D("12.5"))

    def test_manifest_hash_binds_bar_content(self):
        manifest, version, bars, costs, expected = make_fixture()
        changed = list(bars)
        changed[20] = bar(20, "10", "12", "10", "12")
        with self.assertRaisesRegex(ValueError, "snapshot hash"):
            evaluate_run(manifest, version, changed, costs, expected_next_open=expected)

    def test_later_next_open_requires_calendar_gap_and_cannot_skip_known_bar(self):
        manifest, version, bars, costs, _ = make_fixture()
        later_start = bars[22].bar_start
        later_opens = (("TEST", bars[20].bar_end, later_start),)
        with self.assertRaisesRegex(ValueError, "calendar gap"):
            replace(manifest, expected_next_opens=later_opens)

        gap = CalendarGap("TEST", bars[20].bar_end, later_start)
        later_manifest = replace(
            manifest, expected_next_opens=later_opens, calendar_gaps=(gap,)
        )
        result = evaluate_run(later_manifest, version, bars, costs)
        self.assertTrue(any(
            item.reason == "expected_next_open_not_immediate"
            for item in result.skipped
        ))
        self.assertFalse(result.closed_cycles)

    def test_gap_after_closed_cycle_and_requested_end_is_not_reported(self):
        manifest, version, bars, costs, expected = make_fixture()
        late_isolated = bar(24, "11", "11.2", "10.8", "11")
        changed = [*bars, late_isolated]
        manifest = rehash(
            replace(manifest, as_of=late_isolated.available_at + timedelta(seconds=1)),
            changed,
        )
        result = evaluate_run(manifest, version, changed, costs, expected_next_open=expected)
        self.assertTrue(result.closed_cycles)
        self.assertFalse(any(
            item.reason == "uncalendarized_exit_gap" for item in result.skipped
        ))

    def test_exit_uses_earliest_available_trigger_not_latest_bar_order(self):
        manifest, version, bars, costs, expected = make_fixture()
        target_bar = bar(22, "11", "12.2", "10.6", "11", delay_seconds=480)
        earlier_stop = bar(23, "11", "11.2", "10.4", "10.8")
        changed = [*bars[:-1], target_bar, earlier_stop]
        end = target_bar.available_at + timedelta(seconds=1)
        manifest = rehash(
            replace(manifest, requested_end=end, as_of=end), changed
        )
        result = evaluate_run(manifest, version, changed, costs, expected_next_open=expected)
        self.assertTrue(result.closed_cycles)
        cycle = result.closed_cycles[0]
        self.assertEqual(cycle.exit_reason, "stop")
        self.assertEqual(cycle.exit.fill_bar_end, earlier_stop.bar_end)
        self.assertEqual(cycle.exit.fill_time, earlier_stop.available_at)

    def test_manifest_freezes_nested_revisions_and_next_open_map(self):
        manifest, version, bars, costs, expected = make_fixture()
        with self.assertRaisesRegex(ValueError, "immutable string pairs"):
            replace(manifest, dataset_revisions=((["TEST"], "rev1"),))
        changed = {("TEST", bars[20].bar_end): bars[22].bar_start}
        with self.assertRaisesRegex(ValueError, "frozen manifest"):
            evaluate_run(manifest, version, bars, costs, expected_next_open=changed)

    def test_liquidity_comparison_uses_fixed_decimal_context(self):
        manifest, version, bars, costs, expected = make_fixture()
        changed = list(bars)
        changed[-1] = bar(22, "11", "12.2", "10.4", "10.8", volume=5)
        spec = TradeSpec("long", D("1.000001"), D("0.5"), D("1"))
        policy = ExecutionPolicy(
            D("0"), D("0.20000021"), D("1000"),
            open_fill_assumption="quantity_fully_filled",
        )
        manifest = rehash(
            replace(manifest, trade_spec=spec, execution_policy=policy), changed
        )
        normal = evaluate_run(manifest, version, changed, costs, expected_next_open=expected)
        with localcontext() as context:
            context.prec = 4
            low_precision = evaluate_run(
                manifest, version, changed, costs, expected_next_open=expected
            )
        self.assertEqual(low_precision, normal)
        self.assertTrue(normal.closed_cycles)

    def test_run_deduplication(self):
        manifest, version, bars, costs, expected = make_fixture()
        result = evaluate_run(manifest, version, bars, costs, expected_next_open=expected)
        store = RunDeduplicator()
        self.assertIs(store.commit(manifest, result), result)
        self.assertIs(store.commit(manifest, result), result)
        wrong = EvaluationResult("other-run", manifest.manifest_hash, (), (), ())
        with self.assertRaisesRegex(ValueError, "identity"):
            RunDeduplicator().commit(manifest, wrong)
        conflicting = EvaluationResult(
            manifest.run_id, manifest.manifest_hash, (), (), (),
        )
        with self.assertRaisesRegex(ValueError, "conflicts"):
            store.commit(manifest, conflicting)

    def test_forward_checkpoint_requires_active_version_and_is_idempotent(self):
        store = ForwardCheckpointStore()
        args = dict(
            strategy_id="s1", version_id="v1", active_version_id="v1",
            stable_window_key="2026-01", result_hash="abc",
        )
        self.assertTrue(store.record(**args))
        self.assertFalse(store.record(**args))
        with self.assertRaises(ValueError):
            store.record(**{**args, "active_version_id": "v2"})

    def test_walk_forward_overlap_is_labelled_dependent(self):
        windows = walk_forward_windows(
            T0, T0 + timedelta(days=40),
            train=timedelta(days=10), test=timedelta(days=10), step=timedelta(days=5),
        )
        self.assertTrue(windows)
        self.assertTrue(all(window.dependent for window in windows))

    def test_seeded_bootstrap_is_reproducible(self):
        outcomes = (D("-1"), D("2"), D("3"))
        self.assertEqual(
            bootstrap_mean(outcomes, seed=19, iterations=20),
            bootstrap_mean(outcomes, seed=19, iterations=20),
        )

    def test_context_is_as_of_and_version_scoped(self):
        observations = (
            ContextObservation("v1", T0, "2026-01", "regular", "US", "trend", D("2")),
            ContextObservation("v1", T0 + timedelta(days=1), "2026-01", "regular", "US", "trend", D("-1")),
            ContextObservation("v2", T0, "2026-01", "regular", "US", "trend", D("99")),
            ContextObservation("v1", T0 + timedelta(days=2), "2026-02", "regular", "US", "trend", D("8")),
        )
        evidence = contextual_evidence(
            observations, version_id="v1", as_of=T0 + timedelta(days=1)
        )
        self.assertEqual(len(evidence), 1)
        self.assertEqual(evidence[0].sample_count, 2)
        self.assertEqual(evidence[0].mean, D("0.5"))

    def test_context_windows_compare_declared_months_across_years(self):
        observations = (
            ContextObservation(
                "v1", datetime(2016, 9, 1, tzinfo=UTC),
                "2016-08", "regular", "US", "trend", D("2"),
            ),
            ContextObservation(
                "v1", datetime(2016, 9, 2, tzinfo=UTC),
                "2016-08", "regular", "US", "trend", D("4"),
            ),
            ContextObservation(
                "v1", datetime(2026, 9, 1, tzinfo=UTC),
                "2026-08", "regular", "US", "trend", D("10"),
            ),
            ContextObservation(
                "v1", datetime(2026, 9, 2, tzinfo=UTC),
                "2026-08", "regular", "US", "trend", D("14"),
            ),
            ContextObservation(
                "v1", datetime(2026, 4, 1, tzinfo=UTC),
                "2026-03", "regular", "US", "trend", D("8"),
            ),
            ContextObservation(
                "v1", datetime(2026, 10, 2, tzinfo=UTC),
                "2026-10", "regular", "US", "trend", D("999"),
            ),
            ContextObservation(
                "v2", datetime(2026, 9, 3, tzinfo=UTC),
                "2026-08", "regular", "US", "trend", D("500"),
            ),
        )
        args = dict(
            version_id="v1", historical_start_month="2016-01",
            recent_start_month="2026-01", recent_end_month="2026-10",
            available_as_of=datetime(2026, 10, 1, tzinfo=UTC),
        )

        seasonal = compare_context_windows(
            observations, month_grouping="month_of_year", **args
        )
        by_season = {item.month: item for item in seasonal}
        self.assertEqual(set(by_season), {"03", "08"})
        august = by_season["08"]
        self.assertEqual(august.month_grouping, "month_of_year")
        self.assertEqual(august.historical_sample_count, 2)
        self.assertEqual(august.historical_mean, D("3"))
        self.assertEqual(august.recent_sample_count, 2)
        self.assertEqual(august.recent_mean, D("12"))
        self.assertEqual(august.delta, D("9"))
        self.assertFalse(august.insufficient_sample)
        march = by_season["03"]
        self.assertEqual(march.recent_sample_count, 1)
        self.assertIsNone(march.recent_standard_error)
        self.assertIsNone(march.delta)
        self.assertTrue(march.insufficient_sample)

        annual = compare_context_windows(
            observations, month_grouping="year_month", **args
        )
        self.assertEqual(
            [item.month for item in annual],
            ["2016-08", "2026-03", "2026-08"],
        )
        self.assertEqual(
            [(item.historical_sample_count, item.recent_sample_count) for item in annual],
            [(2, 0), (0, 1), (0, 2)],
        )

    def test_context_window_comparison_is_version_as_of_and_context_scoped(self):
        available_base = datetime(2027, 1, 5, 14, 30, tzinfo=UTC)
        observations = (
            ContextObservation(
                "v1", available_base, "2025-12", "regular", "US", "trend", D("2")
            ),
            ContextObservation(
                "v1", available_base + timedelta(days=1), "2025-12",
                "regular", "US", "trend", D("4"),
            ),
            ContextObservation(
                "v1", available_base + timedelta(days=2), "2026-12",
                "regular", "US", "trend", D("12"),
            ),
            ContextObservation(
                "v1", available_base + timedelta(days=3), "2026-12",
                "regular", "US", "trend", D("12"),
            ),
            ContextObservation(
                "v1", available_base + timedelta(days=5), "2026-12",
                "regular", "US", "trend", D("999"),
            ),
            ContextObservation(
                "v2", available_base + timedelta(days=3), "2026-12",
                "regular", "US", "trend", D("500"),
            ),
            ContextObservation(
                "v1", available_base + timedelta(days=1), "2025-12",
                "regular", "EU", "trend", D("8"),
            ),
        )
        args = dict(
            version_id="v1", historical_start_month="2025-12",
            recent_start_month="2026-12", recent_end_month="2026-12",
            available_as_of=available_base + timedelta(days=4),
            month_grouping="month_of_year",
        )
        evidence = compare_context_windows(observations, **args)
        by_market = {item.market: item for item in evidence}
        us = by_market["US"]
        self.assertEqual(us.month, "12")
        self.assertEqual(us.month_grouping, "month_of_year")
        self.assertEqual(us.historical_sample_count, 2)
        self.assertEqual(us.historical_mean, D("3"))
        self.assertEqual(us.recent_sample_count, 2)
        self.assertEqual(us.recent_mean, D("12"))
        self.assertEqual(us.delta, D("9"))
        self.assertFalse(us.insufficient_sample)
        self.assertEqual(us.historical_standard_error, D("1"))
        self.assertEqual(us.recent_standard_error, D("0"))
        eu = by_market["EU"]
        self.assertEqual(eu.historical_sample_count, 1)
        self.assertEqual(eu.recent_sample_count, 0)
        self.assertIsNone(eu.delta)
        self.assertTrue(eu.insufficient_sample)
        self.assertEqual(
            evidence, compare_context_windows(tuple(reversed(observations)), **args)
        )

    def test_context_months_support_earliest_calendar_year(self):
        available_as_of = datetime(1, 2, 15, tzinfo=UTC)
        observations = (
            ContextObservation(
                "v1", available_as_of, "0001-01",
                "regular", "US", "trend", D("1"),
            ),
            ContextObservation(
                "v1", available_as_of, "0001-02",
                "regular", "US", "trend", D("2"),
            ),
        )
        evidence = compare_context_windows(
            observations, version_id="v1",
            historical_start_month="0001-01",
            recent_start_month="0001-02",
            recent_end_month="0001-02",
            available_as_of=available_as_of,
            month_grouping="year_month",
        )
        self.assertEqual(
            [item.month for item in evidence], ["0001-01", "0001-02"]
        )

    def test_context_window_comparison_rejects_invalid_month_labels_and_modes(self):
        args = dict(
            version_id="v1", historical_start_month="2026-01",
            recent_start_month="2026-02", recent_end_month="2026-12",
            available_as_of=datetime(2027, 1, 5, 14, 30, tzinfo=UTC),
            month_grouping="year_month",
        )
        invalid_labels = (
            "2026-00", "2026-13", "0000-08", "26-08",
            "2026-08 ", "2026-0A", "２０２６-０８",
        )
        for label in invalid_labels:
            with self.subTest(label=label):
                observation = ContextObservation(
                    "v1", T0, label, "regular", "US", "trend", D("1")
                )
                with self.assertRaises(ValueError):
                    compare_context_windows((observation,), **args)
        observation = ContextObservation(
            "v1", T0, "2026-03", "regular", "US", "trend", D("1")
        )
        with self.assertRaisesRegex(ValueError, "month_grouping"):
            compare_context_windows(
                (observation,), **{**args, "month_grouping": "ambiguous"}
            )
        with self.assertRaisesRegex(ValueError, "increasing boundaries"):
            compare_context_windows(
                (), **{**args, "recent_start_month": "2026-01"}
            )
        with self.assertRaisesRegex(ValueError, "beyond available_as_of month"):
            compare_context_windows(
                (), **{**args, "recent_end_month": "2027-02"}
            )

    def test_context_window_stats_keep_exact_decimal_accumulation(self):
        context = ("regular", "US")
        recent_available = datetime(2027, 1, 5, 14, 30, tzinfo=UTC)
        one = D("10000000000000000000000000000000000000000")
        one_plus = D("10000000000000000000000000000000000000001")
        observations = (
            ContextObservation("v1", T0, "2025-12", *context, "cancel", D("-1E40")),
            ContextObservation(
                "v1", T0 + timedelta(hours=1), "2025-12",
                *context, "cancel", D("1"),
            ),
            ContextObservation(
                "v1", T0 + timedelta(hours=2), "2025-12",
                *context, "cancel", D("1E40"),
            ),
            ContextObservation("v1", T0, "2025-12", *context, "adjacent", one),
            ContextObservation(
                "v1", T0 + timedelta(hours=1), "2025-12",
                *context, "adjacent", one_plus,
            ),
            ContextObservation("v1", T0, "2025-12", *context, "shift", one),
            ContextObservation(
                "v1", T0 + timedelta(hours=1), "2025-12",
                *context, "shift", one,
            ),
            ContextObservation(
                "v1", recent_available + timedelta(days=1), "2026-12",
                *context, "shift", one_plus,
            ),
            ContextObservation(
                "v1", recent_available + timedelta(days=1, hours=1), "2026-12",
                *context, "shift", one_plus,
            ),
        )
        evidence = compare_context_windows(
            observations, version_id="v1",
            historical_start_month="2025-12", recent_start_month="2026-12",
            recent_end_month="2026-12",
            available_as_of=recent_available + timedelta(days=2),
            month_grouping="month_of_year",
        )
        by_regime = {item.regime: item for item in evidence}
        self.assertEqual(
            by_regime["cancel"].historical_mean,
            D("0.3333333333333333333333333333333333"),
        )
        self.assertEqual(by_regime["adjacent"].historical_standard_error, D("0.5"))
        self.assertEqual(
            by_regime["shift"].historical_mean, by_regime["shift"].recent_mean
        )
        self.assertEqual(by_regime["shift"].delta, D("1"))

    def test_strict_decimal_rejects_float_and_bool(self):
        with self.assertRaises(ValueError):
            TradeSpec("long", 1.0, D("1"), D("2"))  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            ExecutionPolicy(D("0"), True, D("10"))  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
