"""Opt-in PostgreSQL acceptance tests for migration 0008.

These tests require explicit disposable admin and non-owner API DSNs. They do
not create a database or run against a production credential. Fixtures are
append-only by design and therefore should only be used with disposable CI DBs.
"""

from __future__ import annotations

import hashlib
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import unittest
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5


ADMIN_DSN = os.environ.get("TX_TEST_ADMIN_DATABASE_URL")
API_DSN = os.environ.get("TX_TEST_API_DATABASE_URL")


@unittest.skipUnless(ADMIN_DSN and API_DSN, "explicit disposable PostgreSQL DSNs not configured")
class ForwardCheckpointPostgresTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import psycopg
        from psycopg.types.json import Jsonb

        cls.psycopg = psycopg
        cls.Jsonb = staticmethod(Jsonb)

    def _fixture(self):
        owner_id, other_owner_id = uuid4(), uuid4()
        session_hash = hashlib.sha256(uuid4().bytes + uuid4().bytes).digest()
        other_session_hash = hashlib.sha256(uuid4().bytes + uuid4().bytes).digest()
        strategy_id, other_strategy_id = uuid4(), uuid4()
        version_a, version_b, other_version = uuid4(), uuid4(), uuid4()
        now = datetime.now(timezone.utc)
        boundary = datetime(2025, 1, 2, 14, 30, tzinfo=timezone.utc)
        with self.psycopg.connect(ADMIN_DSN) as connection:
            for identity, session in ((owner_id, session_hash), (other_owner_id, other_session_hash)):
                connection.execute(
                    "INSERT INTO trade_x.app_user (id, issuer, subject) VALUES (%s, %s, %s)",
                    (identity, "urn:trade-x:forward-test", str(uuid4())),
                )
                connection.execute(
                    "INSERT INTO trade_x.auth_session "
                    "(owner_id, issuer, session_id_hash, issued_at, expires_at) "
                    "VALUES (%s, %s, %s, %s, %s)",
                    (identity, "urn:trade-x:forward-test", session, now, now + timedelta(days=1)),
                )
            for strategy, owner, name in (
                (strategy_id, owner_id, "Forward test owner"),
                (other_strategy_id, other_owner_id, "Forward test other owner"),
            ):
                connection.execute(
                    "INSERT INTO trade_x.strategy (id, owner_id, name) VALUES (%s, %s, %s)",
                    (strategy, owner, name),
                )
            for version, strategy, owner, number in (
                (version_a, strategy_id, owner_id, 1),
                (version_b, strategy_id, owner_id, 2),
                (other_version, other_strategy_id, other_owner_id, 1),
            ):
                connection.execute(
                    "INSERT INTO trade_x.strategy_version "
                    "(id, strategy_id, owner_id, version_number, strategy_name, content_hash, spec) "
                    "VALUES (%s, %s, %s, %s, %s, %s, '{}'::jsonb)",
                    (version, strategy, owner, number, "Forward test", f"{number:064x}"),
                )
            connection.execute(
                "UPDATE trade_x.strategy SET active_version_id = %s WHERE id = %s",
                (version_a, strategy_id),
            )
            connection.execute(
                "INSERT INTO trade_x.strategy_promotion_audit "
                "(id, owner_id, strategy_id, previous_version_id, active_version_id, reason, promoted_at) "
                "VALUES (%s, %s, %s, NULL, %s, 'test activation', %s)",
                (uuid4(), owner_id, strategy_id, version_a, boundary - timedelta(days=1)),
            )
            connection.execute(
                "UPDATE trade_x.strategy SET active_version_id = %s WHERE id = %s",
                (other_version, other_strategy_id),
            )
            connection.execute(
                "INSERT INTO trade_x.strategy_promotion_audit "
                "(id, owner_id, strategy_id, previous_version_id, active_version_id, reason, promoted_at) "
                "VALUES (%s, %s, %s, NULL, %s, 'test activation', %s)",
                (uuid4(), other_owner_id, other_strategy_id, other_version, boundary - timedelta(days=1)),
            )
        return {
            "owner": owner_id, "other_owner": other_owner_id,
            "session": session_hash, "other_session": other_session_hash,
            "strategy": strategy_id, "other_strategy": other_strategy_id,
            "version_a": version_a, "version_b": version_b,
            "boundary": boundary,
        }

    def _forward_args(self, fixture, *, key_suffix="a", **changes):
        start = fixture["boundary"]
        end = start + timedelta(hours=1)
        cutoff = end + timedelta(minutes=15)
        as_of = cutoff + timedelta(minutes=5)
        work_key = hashlib.sha256(f"tx6b:{fixture['owner']}:{key_suffix}".encode()).hexdigest()
        values = [
            fixture["session"], fixture["owner"],
            uuid5(NAMESPACE_URL, "trade-x-forward:" + work_key), fixture["strategy"],
            fixture["version_a"], "ready", "ready", work_key,
            hashlib.sha256(f"fingerprint:{key_suffix}".encode()).hexdigest(),
            hashlib.sha256(f"request:{key_suffix}".encode()).hexdigest(),
            "forward:" + work_key, "XNYS", f"2025-01-02:regular:{key_suffix}",
            start, end, as_of, cutoff, as_of, as_of, end, "closed", True, False,
            "approved", hashlib.sha256(f"snapshot:{key_suffix}".encode()).hexdigest(),
            {"run_kind": "forward", "synthetic": True},
            {"synthetic": True}, {"simulation_only": True},
        ]
        for index, value in changes.items():
            values[index] = value
        return values

    @classmethod
    def _call(cls, connection, args):
        return connection.execute(
            "SELECT * FROM trade_x.commit_my_forward_checkpoint(" + ",".join(["%s"] * 28) + ")",
            [cls.Jsonb(value) if isinstance(value, dict) else value for value in args],
        ).fetchone()

    def test_tenant_replay_defer_cutoff_permissions_and_atomic_rollback(self):
        fixture = self._fixture()
        base = self._forward_args(fixture)

        with self.psycopg.connect(API_DSN) as connection:
            created = self._call(connection, base)
            self.assertEqual(created[0:2], ("created", "ready"))
            self.assertFalse(created[3])

        # New logical visibility is strictly backtest-only. Direct runtime
        # cannot dispose a forward checkpoint or alter its immutable replay.
        with self.psycopg.connect(API_DSN) as connection:
            retention=connection.execute('SELECT trade_x.get_my_strategy_run_retention(%s,%s,%s,%s)',(fixture['session'],fixture['owner'],fixture['strategy'],base[2])).fetchone()[0]
            self.assertEqual(retention,{'revision':0,'state':'visible','expires_at':None,'managed':False,'read_only_reason':'forward_or_checkpoint_read_only','physical_erasure_verified':False})
            with self.assertRaises(self.psycopg.errors.InvalidParameterValue),connection.transaction():
                connection.execute('SELECT trade_x.dispose_my_strategy_run(%s,%s,%s,%s,0,%s,NULL,true)',(fixture['session'],fixture['owner'],fixture['strategy'],base[2],'hide')).fetchone()
            self.assertEqual(self._call(connection,base)[0],'replayed')

        # A deferred attempt does not consume the work key. The same key with
        # final data then creates exactly one run/checkpoint pair.
        deferred = self._forward_args(fixture, key_suffix="retry")
        deferred[5], deferred[6] = "deferred", "missing_data"
        deferred[18], deferred[19], deferred[21] = None, None, False
        with self.psycopg.connect(API_DSN) as connection:
            outcome = self._call(connection, deferred)
            self.assertEqual(outcome[0:2], ("deferred", "missing_data"))
        ready = self._forward_args(fixture, key_suffix="retry")
        with self.psycopg.connect(API_DSN) as connection:
            outcome = self._call(connection, ready)
            self.assertEqual(outcome[0:2], ("created", "ready"))

        denied = self._forward_args(fixture, key_suffix="denied")
        denied[23] = "denied"
        future = self._forward_args(fixture, key_suffix="future-cutoff")
        future[17] = future[15] - timedelta(seconds=1)
        with self.psycopg.connect(API_DSN) as connection:
            self.assertEqual(self._call(connection, denied), ("excluded", "rights_denied", None, False))
            self.assertEqual(self._call(connection, future), ("excluded", "future_data", None, False))

        # A later promotion must not turn an identical checkpoint replay into a conflict.
        with self.psycopg.connect(ADMIN_DSN) as connection:
            promoted_at = fixture["boundary"] + timedelta(days=2)
            connection.execute(
                "INSERT INTO trade_x.strategy_promotion_audit "
                "(id, owner_id, strategy_id, previous_version_id, active_version_id, reason, promoted_at) "
                "VALUES (%s, %s, %s, %s, %s, 'synthetic replacement', %s)",
                (uuid4(), fixture["owner"], fixture["strategy"], fixture["version_a"],
                 fixture["version_b"], promoted_at),
            )
            connection.execute(
                "UPDATE trade_x.strategy SET active_version_id = %s WHERE id = %s",
                (fixture["version_b"], fixture["strategy"]),
            )
        with self.psycopg.connect(API_DSN) as connection:
            replay = self._call(connection, base)
            self.assertEqual(replay[0:2], ("replayed", "ready"))
            self.assertEqual(replay[2], base[2])
            self.assertTrue(replay[3])

        # A new version promoted after this historical window is excluded at
        # the boundary even though it is current now.
        boundary_excluded = self._forward_args(fixture, key_suffix="boundary")
        boundary_excluded[4] = fixture["version_b"]
        with self.psycopg.connect(API_DSN) as connection:
            outcome = self._call(connection, boundary_excluded)
            self.assertEqual(outcome[0:2], ("excluded", "version_not_active_at_boundary"))

        stale = self._forward_args(fixture, key_suffix="stale")
        with self.psycopg.connect(API_DSN) as connection:
            outcome = self._call(connection, stale)
            self.assertEqual(outcome, ("version_no_longer_active", "version_no_longer_active_at_commit", None, False))


        # Explicit status is required and an open window is deferred without a write.
        open_args = self._forward_args(fixture, key_suffix="open")
        open_args[20] = "open"
        with self.psycopg.connect(API_DSN) as connection:
            outcome = self._call(connection, open_args)
            self.assertEqual(outcome[0:2], ("deferred", "window_open"))
            null_status = self._forward_args(fixture, key_suffix="null-status")
            null_status[20] = None
            with self.assertRaises(self.psycopg.Error) as raised:
                self._call(connection, null_status)
            self.assertEqual(raised.exception.sqlstate, "22023")
            connection.rollback()

        # Tenant comes from the authenticated session; a caller cannot use the
        # second tenant's session to commit a first tenant's strategy.
        foreign = self._forward_args(fixture, key_suffix="foreign")
        foreign[0], foreign[1] = fixture["other_session"], fixture["other_owner"]
        with self.psycopg.connect(API_DSN) as connection:
            with self.assertRaises(self.psycopg.Error) as raised:
                self._call(connection, foreign)
            self.assertEqual(raised.exception.sqlstate, "P0002")
            connection.rollback()

        # Generic recorder is not callable by runtime; the narrow wrapper still
        # supports ordinary backtests but cannot select run_kind=forward.
        with self.psycopg.connect(API_DSN) as connection:
            with self.assertRaises(self.psycopg.Error) as raised:
                connection.execute(
                    "SELECT * FROM trade_x.record_my_strategy_run(%s,%s,%s,%s,%s,'forward',%s,%s,%s,%s,%s)",
                    (fixture["session"], fixture["owner"], uuid4(), fixture["strategy"],
                     fixture["version_b"], "not-allowed-forward", "a" * 64,
                     self.Jsonb({"run_kind": "forward"}), self.Jsonb({"synthetic": True}), self.Jsonb({"simulation_only": True})),
                )
            self.assertEqual(raised.exception.sqlstate, "42501")
            connection.rollback()
            backtest_id = uuid4()
            row = connection.execute(
                "SELECT * FROM trade_x.record_my_backtest_run(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (fixture["session"], fixture["owner"], backtest_id, fixture["strategy"],
                 fixture["version_b"], "backtest-" + str(backtest_id), "b" * 64,
                 self.Jsonb({"run_kind": "backtest"}), self.Jsonb({"synthetic": True}), self.Jsonb({"simulation_only": True})),
            ).fetchone()
            self.assertEqual(row[3], "backtest")

        # A caller rollback removes the run and its checkpoint together.
        rollback_fixture = self._fixture()
        rollback_args = self._forward_args(rollback_fixture, key_suffix="rollback")
        with self.psycopg.connect(API_DSN) as connection:
            outcome = self._call(connection, rollback_args)
            self.assertEqual(outcome[0], "created")
            connection.rollback()
        with self.psycopg.connect(ADMIN_DSN) as connection:
            connection.execute("SELECT set_config('app.owner_id', %s, true)", (str(rollback_fixture["owner"]),))
            for table, field in (("strategy_run", "id"), ("strategy_forward_checkpoint", "run_id")):
                count = connection.execute(
                    f"SELECT count(*) FROM trade_x.{table} WHERE {field} = %s",
                    (rollback_args[2],),
                ).fetchone()[0]
                self.assertEqual(count, 0, table)

    def test_typed_forward_run_once_persists_replays_and_serializes_promotion(self):
        from dataclasses import replace
        from unittest.mock import patch

        from app.auth_boundary import AuthenticatedPrincipal
        from app.strategy_lab.core import Bar
        from app.strategy_lab.forward import (
            CommitState, ForwardExecutionResult, ForwardWork, PlanReason, plan_forward_work,
        )
        from app.strategy_lab.forward_runner import (
            BatchState, ForwardCandidate, ForwardFixture, run_forward_once,
        )
        from app.strategy_lab.forward_store import PostgresForwardCheckpointPort

        f = self._fixture()
        start = f["boundary"]
        end = start + timedelta(hours=1)
        cutoff = end + timedelta(minutes=10)
        observed = cutoff + timedelta(minutes=1)
        source = ForwardFixture("trade-x:fixture:pg-runner", "XNYS", (
            Bar("SYN", start, end, end, "100", "101", "99", "100", 1),
        ))
        work = ForwardWork(str(f["owner"]), str(f["strategy"]), str(f["version_a"]),
            "XNYS", "pg-typed-runner", start, end, cutoff, cutoff, observed,
            source.snapshot_hash, cutoff, end, True, False, "approved", True)
        principal = AuthenticatedPrincipal(f["owner"], f["session"])
        port = PostgresForwardCheckpointPort(principal)
        def evaluate(plan, _data):
            return ForwardExecutionResult.from_plan(plan, {"simulated_return": "0"})

        with patch.dict(os.environ, {"TX_DATABASE_URL": API_DSN}):
            deferred = replace(work, evaluated_at=end - timedelta(seconds=1))
            attempt = run_forward_once([ForwardCandidate(deferred)], store=port,
                observed_at=observed, executor=evaluate)[0]
            self.assertEqual(attempt.checkpoint.state, CommitState.DEFERRED)
            self.assertTrue(attempt.retryable)
            denied = replace(work, rights_state="denied")
            excluded = run_forward_once([ForwardCandidate(denied)], store=port,
                observed_at=observed, executor=evaluate)[0]
            self.assertEqual(excluded.checkpoint.state, CommitState.EXCLUDED)
            self.assertEqual(excluded.checkpoint.reason, PlanReason.RIGHTS_DENIED)
            candidate = ForwardCandidate(work, source)
            created = run_forward_once([candidate], store=port, observed_at=observed, executor=evaluate)[0]
            self.assertEqual(created.checkpoint.state, CommitState.CREATED)
            self.assertEqual(created.checkpoint.run_id, work.deterministic_run_id)
            replay = run_forward_once([candidate], store=port, observed_at=observed, executor=evaluate)[0]
            self.assertEqual(replay.checkpoint.state, CommitState.REPLAYED)
            plan = plan_forward_work(work)
            conflict = port.commit_forward(work, plan,
                ForwardExecutionResult.from_plan(plan, {"simulated_return": "different"}))
            self.assertEqual(conflict.state, CommitState.CONFLICT)

            # Promotion between owner-scoped selection and atomic commit must
            # reject a new old-version window, without consuming its key.
            stale = replace(work, session_key="pg-typed-stale")
            def promote_then_evaluate(plan, data):
                with self.psycopg.connect(ADMIN_DSN) as connection:
                    connection.execute(
                        "INSERT INTO trade_x.strategy_promotion_audit "
                        "(id, owner_id, strategy_id, previous_version_id, active_version_id, reason, promoted_at) "
                        "VALUES (%s,%s,%s,%s,%s,'synthetic promotion',%s)",
                        (uuid4(), f["owner"], f["strategy"], f["version_a"], f["version_b"],
                         start + timedelta(days=2)),
                    )
                    connection.execute("UPDATE trade_x.strategy SET active_version_id = %s WHERE id = %s",
                                       (f["version_b"], f["strategy"]))
                return evaluate(plan, data)
            stale_attempt = run_forward_once([ForwardCandidate(stale, source)], store=port,
                observed_at=observed, executor=promote_then_evaluate)[0]
            self.assertEqual(stale_attempt.checkpoint.state, CommitState.VERSION_NO_LONGER_ACTIVE)
            # The original checkpoint is still replayable by the typed port;
            # fresh batches select the current version and do not re-evaluate old ones.
            self.assertEqual(port.commit_forward(work, plan, evaluate(plan, source)).state, CommitState.REPLAYED)
            self.assertEqual(run_forward_once([candidate], store=port, observed_at=observed,
                executor=evaluate)[0].state, BatchState.NOT_SELECTED)

        with self.psycopg.connect(ADMIN_DSN) as connection:
            connection.execute("SELECT set_config('app.owner_id', %s, true)", (str(f["owner"]),))
            for table, field in (("strategy_forward_checkpoint", "run_id"), ("strategy_run", "id")):
                self.assertEqual(connection.execute(f"SELECT count(*) FROM trade_x.{table} WHERE {field} = %s",
                    (UUID(work.deterministic_run_id),)).fetchone()[0], 1)
                self.assertEqual(connection.execute(f"SELECT count(*) FROM trade_x.{table} WHERE {field} = %s",
                    (UUID(stale.deterministic_run_id),)).fetchone()[0], 0)

    def test_reserved_namespace_slot_replay_and_legacy_collision(self):
        fixture = self._fixture()
        base = self._forward_args(fixture)
        with self.psycopg.connect(API_DSN) as connection:
            with self.assertRaises(self.psycopg.Error) as raised:
                connection.execute(
                    "SELECT * FROM trade_x.record_my_backtest_run(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    (fixture["session"], fixture["owner"], uuid4(), fixture["strategy"],
                     fixture["version_a"], base[10], "a" * 64,
                     self.Jsonb({"run_kind": "backtest"}), self.Jsonb({"synthetic": True}),
                     self.Jsonb({"simulation_only": True})),
                )
            self.assertEqual(raised.exception.sqlstate, "22023")
            connection.rollback()
            self.assertEqual(self._call(connection, base)[0], "created")

        volatile = list(base)
        volatile[17] += timedelta(seconds=1)
        with self.psycopg.connect(API_DSN) as connection:
            self.assertEqual(self._call(connection, volatile), ("replayed", "ready", base[2], True))

        # Keep caller-provided hashes identical to prove SQL compares the
        # persisted fields and JSON contents, not merely untrusted hashes.
        for index, replacement in (
            (11, "XNAS"), (12, "different-session"),
            (13, base[13] - timedelta(seconds=1)),
            (14, base[14] - timedelta(seconds=1)),
            (16, base[16] - timedelta(seconds=1)),
            (18, base[18] - timedelta(seconds=1)),
            (19, base[19] - timedelta(seconds=1)),
            (25, {"run_kind": "forward", "changed": True}),
            (26, {"changed": True}), (27, {"changed": True}),
        ):
            changed = list(base)
            changed[index] = replacement
            with self.subTest(field=index), self.psycopg.connect(API_DSN) as connection:
                with self.assertRaises(self.psycopg.Error) as raised:
                    self._call(connection, changed)
                self.assertEqual(raised.exception.sqlstate, "40001")
                connection.rollback()
        changed_cutoff = list(base)
        changed_cutoff[15] += timedelta(seconds=1)
        changed_cutoff[17] += timedelta(seconds=1)
        with self.psycopg.connect(API_DSN) as connection:
            with self.assertRaises(self.psycopg.Error) as raised:
                self._call(connection, changed_cutoff)
            self.assertEqual(raised.exception.sqlstate, "40001")
            connection.rollback()

        alternate = self._forward_args(fixture, key_suffix="alternate-slot")
        alternate[12] = base[12]
        with self.psycopg.connect(API_DSN) as connection:
            with self.assertRaises(self.psycopg.Error) as raised:
                self._call(connection, alternate)
            self.assertEqual(raised.exception.sqlstate, "40001")
            connection.rollback()

        # A legacy backtest may already have consumed a reserved key.
        # Seed it directly in disposable admin DB; new recorder must fail
        # without modifying the old audit row or adding a checkpoint.
        legacy = self._forward_args(fixture, key_suffix="legacy")
        legacy_id = uuid4()
        with self.psycopg.connect(ADMIN_DSN) as connection:
            connection.execute("SELECT set_config('app.owner_id', %s, true)", (str(fixture["owner"]),))
            connection.execute(
                "INSERT INTO trade_x.strategy_run (id,owner_id,strategy_id,version_id,run_kind,"
                "idempotency_key,request_hash,manifest,result,provenance) "
                "VALUES (%s,%s,%s,%s,'backtest',%s,%s,'{}'::jsonb,'{}'::jsonb,'{}'::jsonb)",
                (legacy_id, fixture["owner"], fixture["strategy"], fixture["version_a"], legacy[10], "c" * 64),
            )
        with self.psycopg.connect(API_DSN) as connection:
            with self.assertRaises(self.psycopg.Error) as raised:
                self._call(connection, legacy)
            self.assertEqual(raised.exception.sqlstate, "40001")
            connection.rollback()
        with self.psycopg.connect(ADMIN_DSN) as connection:
            connection.execute("SELECT set_config('app.owner_id', %s, true)", (str(fixture["owner"]),))
            stored = connection.execute(
                "SELECT id,run_kind,request_hash FROM trade_x.strategy_run WHERE owner_id=%s AND idempotency_key=%s",
                (fixture["owner"], legacy[10]),
            ).fetchall()
            self.assertEqual(stored, [(legacy_id, "backtest", "c" * 64)])
            count = connection.execute(
                "SELECT count(*) FROM trade_x.strategy_forward_checkpoint WHERE owner_id=%s AND work_key=%s",
                (fixture["owner"], legacy[7]),
            ).fetchone()[0]
            self.assertEqual(count, 0)

    def test_same_key_concurrent_calls_are_serialized(self):
        fixture = self._fixture()
        args = self._forward_args(fixture, key_suffix="race")

        def invoke():
            with self.psycopg.connect(API_DSN) as connection:
                row = self._call(connection, args)
                return row[0], row[2], row[3]

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(lambda _index: invoke(), (0, 1)))
        self.assertEqual(sorted(row[0] for row in outcomes), ["created", "replayed"])
        self.assertEqual(len({row[1] for row in outcomes}), 1)
        self.assertEqual(sum(bool(row[2]) for row in outcomes), 1)


if __name__ == "__main__":
    unittest.main()
