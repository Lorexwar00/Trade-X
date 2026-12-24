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
from uuid import NAMESPACE_URL, uuid4, uuid5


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
