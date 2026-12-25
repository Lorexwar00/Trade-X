from dataclasses import replace
from datetime import datetime, timedelta, timezone
from uuid import uuid4
import unittest

from app.strategy_lab.forward import (
    ForwardWork,
    PlanReason,
    PlanState,
    plan_forward_batch,
    plan_forward_work,
)


UTC = timezone.utc
START = datetime(2026, 12, 23, 14, 30, tzinfo=UTC)
END = START + timedelta(hours=6)
FINAL = END + timedelta(minutes=20)
AS_OF = FINAL
NOW = FINAL + timedelta(minutes=1)


def work(**changes):
    base = ForwardWork(
        tenant_id=str(uuid4()),
        strategy_id=str(uuid4()),
        version_id=str(uuid4()),
        market="XNYS",
        session_key="2026-12-23:regular",
        window_start=START,
        window_end=END,
        as_of=AS_OF,
        finalize_after=FINAL,
        evaluated_at=NOW,
        snapshot_hash="a" * 64,
        captured_at=FINAL,
        latest_available_at=END,
        data_present=True,
        calendar_gap=False,
        rights_state="approved",
        version_active_at_boundary=True,
    )
    return replace(base, **changes)


class ForwardPlannerTests(unittest.TestCase):
    def test_ready_plan_is_deterministic_and_scoped_by_tenant_version_market_session_window(self):
        item = work()
        first, second = plan_forward_work(item), plan_forward_work(item)
        self.assertEqual(first, second)
        self.assertEqual(first.state, PlanState.READY)
        self.assertEqual(first.reason, PlanReason.READY)
        self.assertEqual(len(first.work_key), 64)
        self.assertEqual(first.idempotency_key, "forward:" + first.work_key)
        self.assertEqual(first.deterministic_run_id, second.deterministic_run_id)

        variants = (
            replace(item, tenant_id=str(uuid4())),
            replace(item, strategy_id=str(uuid4())),
            replace(item, version_id=str(uuid4())),
            replace(item, market="XNAS"),
            replace(item, session_key="2026-12-23:after-hours"),
            replace(item, window_start=START - timedelta(days=1)),
            replace(item, window_end=END + timedelta(days=1),
                    finalize_after=FINAL + timedelta(days=1)),
        )
        self.assertEqual(len({item.work_key, *(candidate.work_key for candidate in variants)}),
                         1 + len(variants))

    def test_snapshot_revision_changes_fingerprint_but_not_window_identity(self):
        item = work()
        revised = replace(item, as_of=AS_OF + timedelta(minutes=1),
                          snapshot_hash="b" * 64, captured_at=AS_OF + timedelta(minutes=1),
                          finalize_after=FINAL + timedelta(minutes=1),
                          evaluated_at=FINAL + timedelta(minutes=2))
        self.assertEqual(item.work_key, revised.work_key)
        self.assertNotEqual(item.request_fingerprint, revised.request_fingerprint)
        self.assertEqual(plan_forward_work(revised).state, PlanState.READY)

    def test_before_finalization_transient_conditions_are_deferred_and_retryable(self):
        early = FINAL - timedelta(minutes=1)
        cases = (
            ({"data_present": False}, PlanReason.MISSING_DATA),
            ({"latest_available_at": AS_OF + timedelta(minutes=1)}, PlanReason.FUTURE_DATA),
            ({"calendar_gap": True}, PlanReason.CALENDAR_GAP),
            ({"rights_state": "unknown"}, PlanReason.RIGHTS_UNKNOWN),
            ({"rights_state": "denied"}, PlanReason.RIGHTS_DENIED),
        )
        for changes, reason in cases:
            with self.subTest(reason=reason):
                item = work(**changes, evaluated_at=early, as_of=early, captured_at=early)
                plan = plan_forward_work(item)
                self.assertEqual(plan.state, PlanState.DEFERRED)
                self.assertEqual(plan.reason, reason)
                self.assertEqual(plan.work_key, item.work_key)
                # A later call can use the same unit key with a corrected snapshot.
                retried = replace(item, evaluated_at=NOW, as_of=FINAL,
                                  captured_at=FINAL, latest_available_at=END,
                                  data_present=True, calendar_gap=False, rights_state="approved")
                self.assertEqual(plan_forward_work(retried).state, PlanState.READY)

    def test_finalized_inputs_get_specific_terminal_exclusion_reasons(self):
        cases = (
            ({"data_present": False}, PlanReason.MISSING_DATA),
            ({"latest_available_at": AS_OF + timedelta(seconds=1)}, PlanReason.FUTURE_DATA),
            ({"captured_at": AS_OF + timedelta(seconds=1)}, PlanReason.FUTURE_DATA),
            ({"calendar_gap": True}, PlanReason.CALENDAR_GAP),
            ({"rights_state": "unknown"}, PlanReason.RIGHTS_UNKNOWN),
            ({"rights_state": "denied"}, PlanReason.RIGHTS_DENIED),
        )
        for changes, reason in cases:
            with self.subTest(reason=reason):
                plan = plan_forward_work(work(**changes))
                self.assertEqual(plan.state, PlanState.EXCLUDED)
                self.assertEqual(plan.reason, reason)

    def test_inactive_at_window_boundary_is_excluded_before_evaluation(self):
        boundary = plan_forward_work(work(version_active_at_boundary=False))
        future_window = plan_forward_work(
            work(version_active_at_boundary=False, evaluated_at=START - timedelta(seconds=1))
        )
        self.assertEqual(boundary.state, PlanState.EXCLUDED)
        self.assertEqual(boundary.reason, PlanReason.VERSION_NOT_ACTIVE_AT_BOUNDARY)
        self.assertEqual(future_window.state, PlanState.DEFERRED)
        self.assertEqual(future_window.reason, PlanReason.WINDOW_OPEN)

    def test_open_window_and_snapshot_before_cutoff_do_not_finalize(self):
        open_window = plan_forward_work(work(evaluated_at=END - timedelta(seconds=1)))
        stale_snapshot = plan_forward_work(work(as_of=FINAL - timedelta(seconds=1)))
        future_as_of = plan_forward_work(work(as_of=NOW + timedelta(seconds=1)))
        post_capture_data = plan_forward_work(
            work(captured_at=END, latest_available_at=FINAL - timedelta(seconds=1))
        )
        self.assertEqual((open_window.state, open_window.reason),
                         (PlanState.DEFERRED, PlanReason.WINDOW_OPEN))
        self.assertEqual((stale_snapshot.state, stale_snapshot.reason),
                         (PlanState.DEFERRED, PlanReason.FUTURE_DATA))
        self.assertEqual((future_as_of.state, future_as_of.reason),
                         (PlanState.DEFERRED, PlanReason.FUTURE_DATA))
        self.assertEqual((post_capture_data.state, post_capture_data.reason),
                         (PlanState.EXCLUDED, PlanReason.FUTURE_DATA))

    def test_batch_order_is_stable_and_duplicate_work_is_rejected(self):
        first, second = work(), work()
        expected = tuple(sorted((plan_forward_work(first), plan_forward_work(second)),
                                key=lambda item: item.work_key))
        self.assertEqual(plan_forward_batch((first, second)), expected)
        self.assertEqual(plan_forward_batch((second, first)), expected)
        with self.assertRaisesRegex(ValueError, "duplicate"):
            plan_forward_batch((first, first))

    def test_invalid_identity_time_rights_and_boolean_inputs_fail_closed(self):
        item = work()
        with self.assertRaisesRegex(ValueError, "UUID"):
            replace(item, tenant_id="tenant")
        with self.assertRaisesRegex(ValueError, "timezone-aware"):
            replace(item, as_of=datetime(2026, 12, 23))
        with self.assertRaisesRegex(ValueError, "rights_state"):
            replace(item, rights_state="maybe")
        with self.assertRaisesRegex(ValueError, "must be bool"):
            replace(item, calendar_gap=1)


if __name__ == "__main__":
    unittest.main()
