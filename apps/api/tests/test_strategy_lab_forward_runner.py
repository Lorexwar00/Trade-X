from dataclasses import replace
from datetime import datetime, timedelta, timezone
import unittest
from unittest.mock import patch
from uuid import UUID

from app import database
from app.auth_boundary import AuthenticatedPrincipal
from app.strategy_lab.core import Bar
from app.strategy_lab.forward import (
    CheckpointResult, CommitState, ForwardExecutionResult, ForwardWork,
    PlanReason, PlanState, plan_forward_work,
)
from app.strategy_lab.forward_runner import (
    BatchState, ForwardCandidate, ForwardFixture, run_forward_once,
)
from app.strategy_lab.forward_store import PostgresForwardCheckpointPort


OWNER = UUID(int=1)
OTHER = UUID(int=2)
STRATEGY = UUID(int=3)
VERSION = UUID(int=4)
ALTERNATIVE = UUID(int=5)
START = datetime(2025, 1, 2, 14, 30, tzinfo=timezone.utc)
END = START + timedelta(hours=1)
FINAL = END + timedelta(minutes=10)
NOW = FINAL + timedelta(minutes=1)


def fixture(*, end=END):
    return ForwardFixture("trade-x:fixture:test", "XNYS", (
        Bar("SYN", START, end, end, "100", "101", "99", "100", 1),
    ))


def work(source=None, **changes):
    source = fixture() if source is None else source
    item = ForwardWork(str(OWNER), str(STRATEGY), str(VERSION), "XNYS", "regular",
        START, END, FINAL, FINAL, NOW, source.snapshot_hash, FINAL,
        max(bar.available_at for bar in source.bars), True, False, "approved", True)
    return replace(item, **changes)


def result(plan, _fixture=None):
    return ForwardExecutionResult.from_plan(plan, {"simulated_return": "0"})


class FakePort:
    tenant_id = str(OWNER)

    def __init__(self):
        self.selection_calls = []
        self.commits = []
        self.checkpoint_override = {}

    def active_version_id(self, strategy_id):
        self.selection_calls.append(strategy_id)
        return str(VERSION)

    def commit_forward(self, item, plan, payload):
        self.commits.append((item, plan, payload))
        if plan.work_key in self.checkpoint_override:
            outcome = self.checkpoint_override[plan.work_key]
            if isinstance(outcome, Exception):
                raise outcome
            return outcome
        if plan.state is PlanState.DEFERRED:
            return CheckpointResult(CommitState.DEFERRED, item.work_key, None, plan.reason)
        if plan.state is PlanState.EXCLUDED:
            return CheckpointResult(CommitState.EXCLUDED, item.work_key, None, plan.reason)
        return CheckpointResult(CommitState.CREATED, item.work_key, item.deterministic_run_id, PlanReason.READY)


class ForwardRunnerTests(unittest.TestCase):
    def test_batch_selects_once_and_only_evaluates_ready_active_fixture(self):
        src = fixture()
        ready = work(src)
        deferred = work(src, session_key="deferred", evaluated_at=END - timedelta(seconds=1))
        excluded = work(src, session_key="missing", data_present=False)
        inactive = work(src, session_key="inactive", version_id=str(ALTERNATIVE))
        no_boundary = work(src, session_key="boundary", version_active_at_boundary=False)
        candidates = [ForwardCandidate(w, src if w == ready else None)
                      for w in (ready, deferred, excluded, inactive, no_boundary)]
        port, evaluated = FakePort(), []
        def execute(plan, data):
            evaluated.append(plan.work_key)
            return result(plan, data)
        outcomes = run_forward_once(reversed(candidates), store=port, observed_at=NOW, executor=execute)
        by_key = {outcome.work_key: outcome for outcome in outcomes}
        self.assertEqual(list(by_key), sorted(by_key))
        self.assertEqual(port.selection_calls, [str(STRATEGY)])
        self.assertEqual(evaluated, [ready.work_key])
        self.assertEqual(by_key[ready.work_key].checkpoint.state, CommitState.CREATED)
        self.assertTrue(by_key[deferred.work_key].retryable)
        self.assertEqual(by_key[excluded.work_key].checkpoint.state, CommitState.EXCLUDED)
        self.assertFalse(by_key[excluded.work_key].retryable)
        self.assertEqual(by_key[no_boundary.work_key].checkpoint.reason, PlanReason.VERSION_NOT_ACTIVE_AT_BOUNDARY)
        self.assertEqual(by_key[inactive.work_key].state, BatchState.NOT_SELECTED)
        self.assertEqual(len(port.commits), 4)
        self.assertTrue(all(payload is None for _, plan, payload in port.commits if plan.state is not PlanState.READY))

    def test_future_or_mismatched_fixtures_never_reach_executor(self):
        src = fixture()
        future = fixture(end=END + timedelta(seconds=1))
        too_late = work(future, session_key="post-window") # metadata otherwise ready
        wrong_hash = work(src, session_key="tampered", snapshot_hash="f" * 64)
        wrong_clock = work(src, session_key="future-clock", evaluated_at=NOW + timedelta(seconds=1))
        port = FakePort()
        evaluated = []
        outcomes = run_forward_once((ForwardCandidate(too_late, future), ForwardCandidate(wrong_hash, src),
            ForwardCandidate(wrong_clock, src)), store=port, observed_at=NOW,
            executor=lambda p, f: evaluated.append(p))
        self.assertEqual(evaluated, [])
        self.assertEqual(port.commits, [])
        self.assertEqual({item.state for item in outcomes}, {BatchState.INVALID_INPUT})
        self.assertEqual({item.failure_stage for item in outcomes}, {"fixture", "clock"})

    def test_atomic_outcomes_and_isolated_failures(self):
        src = fixture()
        good, stale, replay, fail, invalid = (work(src, session_key=key) for key in
            ("good", "stale", "replay", "fail", "invalid"))
        port = FakePort()
        port.checkpoint_override[stale.work_key] = CheckpointResult(CommitState.VERSION_NO_LONGER_ACTIVE,
            stale.work_key, None, PlanReason.VERSION_NO_LONGER_ACTIVE_AT_COMMIT)
        port.checkpoint_override[replay.work_key] = CheckpointResult(CommitState.REPLAYED,
            replay.work_key, replay.deterministic_run_id, PlanReason.READY)
        port.checkpoint_override[fail.work_key] = database.StoreUnavailable()
        def evaluate(plan, data):
            return result(plan_forward_work(good) if plan.work_key == invalid.work_key else plan, data)
        outcomes = run_forward_once([ForwardCandidate(w, src) for w in (good, stale, replay, fail, invalid)],
            store=port, observed_at=NOW, executor=evaluate)
        by_key = {x.work_key: x for x in outcomes}
        self.assertEqual(by_key[good.work_key].checkpoint.state, CommitState.CREATED)
        self.assertEqual(by_key[stale.work_key].checkpoint.state, CommitState.VERSION_NO_LONGER_ACTIVE)
        self.assertFalse(by_key[stale.work_key].retryable)
        self.assertEqual(by_key[replay.work_key].checkpoint.state, CommitState.REPLAYED)
        self.assertTrue(by_key[fail.work_key].retryable)
        self.assertEqual(by_key[fail.work_key].failure_stage, "commit")
        self.assertEqual(by_key[invalid.work_key].state, BatchState.INVALID_INPUT)
        self.assertEqual(by_key[invalid.work_key].failure_stage, "execution")
        self.assertEqual(len(port.commits), 4)

    def test_mixed_owner_duplicates_and_oversize_reject_before_reads_or_evaluation(self):
        src, port = fixture(), FakePort()
        candidate = ForwardCandidate(work(src), src)
        foreign = ForwardCandidate(work(src, tenant_id=str(OTHER)), src)
        for items, expected, limit in (((candidate, foreign), database.StoreUnauthenticated, 2),
            ((candidate, candidate), ValueError, 2), ((candidate, foreign), ValueError, 1)):
            with self.subTest(expected=expected, limit=limit):
                with self.assertRaises(expected):
                    run_forward_once(items, store=port, observed_at=NOW, executor=result, limit=limit)
        self.assertEqual(port.selection_calls, [])
        self.assertEqual(port.commits, [])
        outcome = run_forward_once([candidate], store=port, observed_at=NOW, executor=result,
            planner=lambda w: replace(plan_forward_work(w), state="ready"))[0]
        self.assertEqual(outcome.failure_stage, "planning")
        self.assertEqual(port.commits, [])


class TypedForwardStoreTests(unittest.TestCase):
    def setUp(self):
        self.principal = AuthenticatedPrincipal(OWNER, b"a" * 32)
        self.port = PostgresForwardCheckpointPort(self.principal)
        self.work = work()
        self.plan = plan_forward_work(self.work)

    @patch("app.database.commit_forward_checkpoint")
    def test_scoped_adapter_uses_bound_result_and_returns_every_sql_state(self, commit):
        payload = {"z": "hello", "a": [1, 2]}
        execution = ForwardExecutionResult.from_plan(self.plan, payload)
        payload["a"].append(99)
        for state, reason, run_id, replayed in (
            (CommitState.CREATED, PlanReason.READY, UUID(self.work.deterministic_run_id), False),
            (CommitState.REPLAYED, PlanReason.READY, UUID(self.work.deterministic_run_id), True),
            (CommitState.EXCLUDED, PlanReason.VERSION_NOT_ACTIVE_AT_BOUNDARY, None, False),
            (CommitState.EXCLUDED, PlanReason.FUTURE_DATA, None, False),
            (CommitState.DEFERRED, PlanReason.WINDOW_OPEN, None, False),
            (CommitState.VERSION_NO_LONGER_ACTIVE, PlanReason.VERSION_NO_LONGER_ACTIVE_AT_COMMIT, None, False),
        ):
            commit.return_value = dict(outcome_state=state.value, outcome_reason=reason.value,
                                       run_id=run_id, replayed=replayed)
            output = self.port.commit_forward(self.work, self.plan, execution)
            self.assertEqual((output.state, output.reason, output.run_id),
                (state, reason, None if run_id is None else str(run_id)))
            principal, item, plan, manifest, saved, provenance = commit.call_args.args
            self.assertEqual((principal, item, plan), (self.principal, self.work, self.plan))
            self.assertEqual(manifest["request_fingerprint"], self.work.request_fingerprint)
            self.assertEqual(saved, {"simulation_only": True, "synthetic": True,
                                     "evaluation": {"a": [1, 2], "z": "hello"}})
            self.assertFalse(provenance["provider_verified"])
        commit.side_effect = database.StoreRevisionConflict
        self.assertEqual(self.port.commit_forward(self.work, self.plan, execution).state, CommitState.CONFLICT)

    @patch("app.database.commit_forward_checkpoint")
    def test_non_ready_requires_no_result_preserves_exclusion_and_rejects_mismatches(self, commit):
        denied = replace(self.work, rights_state="denied")
        denied_plan = plan_forward_work(denied)
        commit.return_value = dict(outcome_state="excluded", outcome_reason="rights_denied",
                                   run_id=None, replayed=False)
        output = self.port.commit_forward(denied, denied_plan, None)
        self.assertEqual(output.state, CommitState.EXCLUDED)
        self.assertEqual(commit.call_args.args[3:], ({}, {}, {}))
        commit.reset_mock()
        with self.assertRaises(database.StoreInvalidInput):
            self.port.commit_forward(denied, denied_plan, result(self.plan))
        with self.assertRaises(database.StoreInvalidInput):
            self.port.commit_forward(self.work, replace(self.plan, work_key="f" * 64), result(self.plan))
        with self.assertRaises(database.StoreInvalidInput):
            self.port.commit_forward(self.work, replace(self.plan, data_present=1), result(self.plan))
        with self.assertRaises(database.StoreInvalidInput):
            self.port.commit_forward(self.work, self.plan, result(plan_forward_work(work(session_key="different"))))
        foreign = replace(self.work, tenant_id=str(OTHER))
        with self.assertRaises(database.StoreUnauthenticated):
            self.port.commit_forward(foreign, plan_forward_work(foreign), result(plan_forward_work(foreign)))
        with self.assertRaises(database.StoreUnauthenticated):
            PostgresForwardCheckpointPort({"owner": str(OWNER)})
        commit.assert_not_called()

    @patch("app.database.get_strategy_detail")
    def test_selection_owner_bound_and_wrong_database_response_fails_closed(self, detail):
        detail.return_value = {"id": STRATEGY, "active_version_id": VERSION}
        self.assertEqual(self.port.active_version_id(str(STRATEGY)), str(VERSION))
        detail.assert_called_once_with(self.principal, STRATEGY)
        detail.return_value = {"id": STRATEGY, "active_version_id": None}
        self.assertIsNone(self.port.active_version_id(str(STRATEGY)))
        detail.return_value = {"id": OTHER, "active_version_id": VERSION}
        with self.assertRaises(database.StoreUnavailable):
            self.port.active_version_id(str(STRATEGY))
        with patch("app.database.commit_forward_checkpoint", return_value={"outcome_state": "created",
                "outcome_reason": "ready", "run_id": OTHER, "replayed": False}):
            with self.assertRaises(database.StoreUnavailable):
                self.port.commit_forward(self.work, self.plan, result(self.plan))


if __name__ == "__main__":
    unittest.main()
