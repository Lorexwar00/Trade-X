"""Opt-in PostgreSQL integration tests for the foundation migration.

These tests never create a database. They run only when explicit disposable
admin and non-owner API DSNs are provided by the test runner.
"""

from __future__ import annotations

import hashlib
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode
from uuid import UUID, uuid4

from app.auth_boundary import AuthenticatedPrincipal
from app.database import StoreRevisionConflict, StoreUnauthenticated, get_profile, update_profile
from app.main import app
from app.migrate import MigrationError, apply_migrations
from asgi_harness import request, response_json


ADMIN_DSN = os.environ.get("TX_TEST_ADMIN_DATABASE_URL")
API_DSN = os.environ.get("TX_TEST_API_DATABASE_URL")
MIGRATOR_DSN = os.environ.get("TX_MIGRATOR_DATABASE_URL")


@unittest.skipUnless(ADMIN_DSN and API_DSN and MIGRATOR_DSN, "explicit disposable PostgreSQL DSNs not configured")
class FoundationPostgresTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import psycopg

        cls.psycopg = psycopg
        cls.previous_runtime_dsn = os.environ.get("TX_DATABASE_URL")
        cls.previous_cursor_key = os.environ.get("TX_CURSOR_HMAC_KEY")
        os.environ["TX_DATABASE_URL"] = API_DSN
        os.environ["TX_CURSOR_HMAC_KEY"] = "a" * 64
        cls.owners = [uuid4(), uuid4()]
        cls.sessions = [hashlib.sha256(uuid4().bytes + uuid4().bytes).digest() for _ in cls.owners]
        cls.account_ids = [uuid4(), uuid4(), uuid4()]
        now = datetime.now(timezone.utc)
        with psycopg.connect(ADMIN_DSN) as connection:
            for index, (owner_id, session_hash, subject) in enumerate(
                zip(cls.owners, cls.sessions, ("test-owner-a", "test-owner-b"))
            ):
                connection.execute(
                    "INSERT INTO trade_x.app_user (id, issuer, subject) VALUES (%s, %s, %s)",
                    (owner_id, "urn:trade-x:test-harness", f"{subject}-{uuid4()}"),
                )
                connection.execute(
                    "INSERT INTO trade_x.auth_session "
                    "(owner_id, issuer, session_id_hash, issued_at, expires_at) "
                    "VALUES (%s, %s, %s, %s, %s)",
                    (owner_id, "urn:trade-x:test-harness", session_hash, now, now + timedelta(hours=1)),
                )
                connection.execute(
                    "INSERT INTO trade_x.user_profile "
                    "(owner_id, format_locale, timezone_iana) VALUES (%s, %s, %s)",
                    (owner_id, "it-IT", "Europe/Rome"),
                )
                own_ids = cls.account_ids[:2] if index == 0 else cls.account_ids[2:]
                for item_index, account_id in enumerate(own_ids):
                    connection.execute(
                        "INSERT INTO trade_x.account "
                        "(id, owner_id, label, account_type_declared, base_currency, source_kind) "
                        "VALUES (%s, %s, %s, 'cash', 'EUR', 'manual')",
                        (account_id, owner_id, f"Conto {subject} {item_index}"),
                    )

    @classmethod
    def tearDownClass(cls):
        import psycopg

        with psycopg.connect(ADMIN_DSN) as connection:
            connection.execute("DELETE FROM trade_x.account WHERE id = ANY(%s)", (cls.account_ids,))
            connection.execute("DELETE FROM trade_x.user_profile WHERE owner_id = ANY(%s)", (cls.owners,))
            connection.execute("DELETE FROM trade_x.auth_session WHERE owner_id = ANY(%s)", (cls.owners,))
            connection.execute("DELETE FROM trade_x.app_user WHERE id = ANY(%s)", (cls.owners,))
        if cls.previous_runtime_dsn is None:
            os.environ.pop("TX_DATABASE_URL", None)
        else:
            os.environ["TX_DATABASE_URL"] = cls.previous_runtime_dsn
        if cls.previous_cursor_key is None:
            os.environ.pop("TX_CURSOR_HMAC_KEY", None)
        else:
            os.environ["TX_CURSOR_HMAC_KEY"] = cls.previous_cursor_key

    def principal(self, index: int) -> AuthenticatedPrincipal:
        return AuthenticatedPrincipal(owner_id=self.owners[index], session_hash=self.sessions[index])

    def test_run_history_security_definer_pages_ties_and_owners(self):
        strategy_ids = (uuid4(), uuid4())
        version_ids = (uuid4(), uuid4())
        run_ids_a = sorted((uuid4(), uuid4()), key=lambda value: value.int)
        run_id_b = uuid4()
        created_at = datetime(2099, 1, 1, tzinfo=timezone.utc)
        with self.psycopg.connect(ADMIN_DSN) as connection:
            try:
                for index, owner_id in enumerate(self.owners):
                    connection.execute(
                        "INSERT INTO trade_x.strategy (id, owner_id, name, created_at, updated_at) "
                        "VALUES (%s, %s, %s, %s, %s)",
                        (strategy_ids[index], owner_id, f"Run fixture {index}", created_at, created_at),
                    )
                    connection.execute(
                        "INSERT INTO trade_x.strategy_version "
                        "(id, strategy_id, owner_id, version_number, strategy_name, content_hash, spec, created_at) "
                        "VALUES (%s, %s, %s, 1, %s, %s, '{}'::jsonb, %s)",
                        (version_ids[index], strategy_ids[index], owner_id, f"Run fixture {index}", "a" * 64, created_at),
                    )
                for run_id in run_ids_a:
                    connection.execute(
                        "INSERT INTO trade_x.strategy_run "
                        "(id, owner_id, strategy_id, version_id, run_kind, idempotency_key, request_hash, "
                        "manifest, result, provenance, created_at) "
                        "VALUES (%s, %s, %s, %s, 'backtest', %s, %s, '{}'::jsonb, '{}'::jsonb, '{}'::jsonb, %s)",
                        (run_id, self.owners[0], strategy_ids[0], version_ids[0], str(run_id), "b" * 64, created_at),
                    )
                connection.execute(
                    "INSERT INTO trade_x.strategy_run "
                    "(id, owner_id, strategy_id, version_id, run_kind, idempotency_key, request_hash, "
                    "manifest, result, provenance, created_at) "
                    "VALUES (%s, %s, %s, %s, 'backtest', %s, %s, '{}'::jsonb, '{}'::jsonb, '{}'::jsonb, %s)",
                    (run_id_b, self.owners[1], strategy_ids[1], version_ids[1], str(run_id_b), "c" * 64, created_at),
                )
                connection.execute("SET LOCAL ROLE trade_x_app_runtime")
                first_rows = connection.execute(
                    "SELECT * FROM trade_x.list_my_strategy_runs(%s, %s, %s, NULL, NULL, 1)",
                    (self.sessions[0], self.owners[0], strategy_ids[0]),
                ).fetchall()
                first = first_rows[:1]
                self.assertEqual(first[0][0], run_ids_a[1])
                self.assertEqual(len(first_rows), 2)
                second = connection.execute(
                    "SELECT * FROM trade_x.list_my_strategy_runs(%s, %s, %s, %s, %s, 1)",
                    (self.sessions[0], self.owners[0], strategy_ids[0], first[0][5], first[0][0]),
                ).fetchall()
                self.assertEqual(second[0][0], run_ids_a[0])
                own_b = connection.execute(
                    "SELECT * FROM trade_x.list_my_strategy_runs(%s, %s, %s, NULL, NULL, 10)",
                    (self.sessions[1], self.owners[1], strategy_ids[1]),
                ).fetchall()
                self.assertEqual([row[0] for row in own_b], [run_id_b])
                with self.assertRaises(self.psycopg.Error) as raised:
                    connection.execute(
                        "SELECT * FROM trade_x.list_my_strategy_runs(%s, %s, %s, NULL, NULL, 10)",
                        (self.sessions[1], self.owners[1], strategy_ids[0]),
                    ).fetchall()
                self.assertEqual(raised.exception.sqlstate, "P0002")
            finally:
                connection.rollback()

    def test_strategy_read_pages_are_owner_scoped_and_version_order_is_stable(self):
        strategy_a, strategy_b = uuid4(), uuid4()
        version_a1, version_a2, version_b = uuid4(), uuid4(), uuid4()
        run_a = uuid4()
        now = datetime(2099, 1, 1, tzinfo=timezone.utc)
        with self.psycopg.connect(ADMIN_DSN) as connection:
            try:
                for strategy_id, owner_id, label in (
                    (strategy_a, self.owners[0], "Read A"),
                    (strategy_b, self.owners[1], "Read B"),
                ):
                    connection.execute(
                        "INSERT INTO trade_x.strategy (id, owner_id, name, created_at, updated_at) "
                        "VALUES (%s, %s, %s, %s, %s)",
                        (strategy_id, owner_id, label, now, now),
                    )
                for version_id, strategy_id, owner_id, number, label in (
                    (version_a1, strategy_a, self.owners[0], 1, "Read A v1"),
                    (version_a2, strategy_a, self.owners[0], 2, "Read A v2"),
                    (version_b, strategy_b, self.owners[1], 1, "Read B v1"),
                ):
                    connection.execute(
                        "INSERT INTO trade_x.strategy_version "
                        "(id, strategy_id, owner_id, version_number, strategy_name, content_hash, spec, created_at) "
                        "VALUES (%s, %s, %s, %s, %s, %s, '{\"rule\":\"breakout\"}'::jsonb, %s)",
                        (version_id, strategy_id, owner_id, number, label, "a" * 64, now),
                    )
                connection.execute(
                    "UPDATE trade_x.strategy SET active_version_id = %s WHERE id = %s",
                    (version_a2, strategy_a),
                )
                connection.execute(
                    "INSERT INTO trade_x.strategy_run "
                    "(id, owner_id, strategy_id, version_id, run_kind, idempotency_key, request_hash, "
                    "manifest, result, provenance, created_at) "
                    "VALUES (%s, %s, %s, %s, 'backtest', %s, %s, '{}'::jsonb, "
                    "'{\"fixture\":\"synthetic\"}'::jsonb, '{\"simulation_only\":true}'::jsonb, %s)",
                    (run_a, self.owners[0], strategy_a, version_a1, str(run_a), "b" * 64, now),
                )
                connection.execute("SET LOCAL ROLE trade_x_app_runtime")

                ledger_before = connection.execute(
                    "SELECT * FROM trade_x.list_my_strategy_runs(%s, %s, %s, NULL, NULL, 100)",
                    (self.sessions[0], self.owners[0], strategy_a),
                ).fetchall()
                self.assertEqual([row[0] for row in ledger_before], [run_a])
                strategy = connection.execute(
                    "SELECT * FROM trade_x.get_my_strategy_detail(%s, %s, %s)",
                    (self.sessions[0], self.owners[0], strategy_a),
                ).fetchone()
                self.assertEqual(strategy[0], strategy_a)
                self.assertEqual(strategy[3], version_a2)

                first_rows = connection.execute(
                    "SELECT * FROM trade_x.list_my_strategy_versions(%s, %s, %s, NULL, 1)",
                    (self.sessions[0], self.owners[0], strategy_a),
                ).fetchall()
                self.assertEqual(len(first_rows), 2)
                self.assertEqual([row[2] for row in first_rows], [2, 1])
                self.assertTrue(first_rows[0][6])
                second_rows = connection.execute(
                    "SELECT * FROM trade_x.list_my_strategy_versions(%s, %s, %s, %s, 1)",
                    (self.sessions[0], self.owners[0], strategy_a, first_rows[0][2]),
                ).fetchall()
                self.assertEqual([row[2] for row in second_rows], [1])
                self.assertFalse(second_rows[0][6])

                unpromoted_rows = connection.execute(
                    "SELECT * FROM trade_x.list_my_strategy_versions(%s, %s, %s, NULL, 10)",
                    (self.sessions[1], self.owners[1], strategy_b),
                ).fetchall()
                self.assertEqual(len(unpromoted_rows), 1)
                self.assertIs(unpromoted_rows[0][6], False)

                ledger_after = connection.execute(
                    "SELECT * FROM trade_x.list_my_strategy_runs(%s, %s, %s, NULL, NULL, 100)",
                    (self.sessions[0], self.owners[0], strategy_a),
                ).fetchall()
                self.assertEqual(ledger_before, ledger_after)
                connection.execute("SAVEPOINT foreign_header_read")
                with self.assertRaises(self.psycopg.Error) as header_error:
                    connection.execute(
                        "SELECT * FROM trade_x.get_my_strategy_detail(%s, %s, %s)",
                        (self.sessions[1], self.owners[1], strategy_a),
                    ).fetchone()
                self.assertEqual(header_error.exception.sqlstate, "P0002")
                connection.execute("ROLLBACK TO SAVEPOINT foreign_header_read")
                connection.execute("SAVEPOINT foreign_versions_read")
                with self.assertRaises(self.psycopg.Error) as versions_error:
                    connection.execute(
                        "SELECT * FROM trade_x.list_my_strategy_versions(%s, %s, %s, NULL, 10)",
                        (self.sessions[1], self.owners[1], strategy_a),
                    ).fetchall()
                self.assertEqual(versions_error.exception.sqlstate, "P0002")
                connection.execute("ROLLBACK TO SAVEPOINT foreign_versions_read")
                connection.rollback()
            finally:
                connection.rollback()

    def test_strategy_version_and_run_details_are_owner_scoped_read_only_and_bounded(self):
        strategy_a, strategy_a_other, strategy_b = uuid4(), uuid4(), uuid4()
        version_a1, version_a2, version_a_other, version_b, version_large = (
            uuid4(), uuid4(), uuid4(), uuid4(), uuid4()
        )
        run_a, run_a_other, run_b, run_large = uuid4(), uuid4(), uuid4(), uuid4()
        now = datetime(2099, 2, 1, tzinfo=timezone.utc)
        with self.psycopg.connect(ADMIN_DSN) as connection:
            try:
                for strategy_id, owner_id, label in (
                    (strategy_a, self.owners[0], "Detail A"),
                    (strategy_a_other, self.owners[0], "Detail A other"),
                    (strategy_b, self.owners[1], "Detail B"),
                ):
                    connection.execute(
                        "INSERT INTO trade_x.strategy (id, owner_id, name, created_at, updated_at) "
                        "VALUES (%s, %s, %s, %s, %s)",
                        (strategy_id, owner_id, label, now, now),
                    )
                for version_id, strategy_id, owner_id, number, label in (
                    (version_a1, strategy_a, self.owners[0], 1, "Detail A v1"),
                    (version_a2, strategy_a, self.owners[0], 2, "Detail A v2"),
                    (version_a_other, strategy_a_other, self.owners[0], 1, "Detail A other v1"),
                    (version_b, strategy_b, self.owners[1], 1, "Detail B v1"),
                ):
                    connection.execute(
                        "INSERT INTO trade_x.strategy_version "
                        "(id, strategy_id, owner_id, version_number, strategy_name, content_hash, spec, created_at) "
                        "VALUES (%s, %s, %s, %s, %s, %s, '{\"rule\":\"breakout\"}'::jsonb, %s)",
                        (version_id, strategy_id, owner_id, number, label, "a" * 64, now),
                    )
                connection.execute(
                    "UPDATE trade_x.strategy SET active_version_id = %s WHERE id = %s",
                    (version_a2, strategy_a),
                )
                connection.execute(
                    "UPDATE trade_x.strategy SET active_version_id = %s WHERE id = %s",
                    (version_a_other, strategy_a_other),
                )
                connection.execute(
                    "INSERT INTO trade_x.strategy_version "
                    "(id, strategy_id, owner_id, version_number, strategy_name, content_hash, spec, created_at) "
                    "VALUES (%s, %s, %s, 3, %s, %s, jsonb_build_object('payload', repeat('x', 1900001)), %s)",
                    (version_large, strategy_a, self.owners[0], "Detail A v3", "d" * 64, now),
                )
                for run_id, strategy_id, version_id, owner_id in (
                    (run_a, strategy_a, version_a1, self.owners[0]),
                    (run_a_other, strategy_a_other, version_a_other, self.owners[0]),
                    (run_b, strategy_b, version_b, self.owners[1]),
                ):
                    connection.execute(
                        "INSERT INTO trade_x.strategy_run "
                        "(id, owner_id, strategy_id, version_id, run_kind, idempotency_key, request_hash, "
                        "manifest, result, provenance, created_at) "
                        "VALUES (%s, %s, %s, %s, 'backtest', %s, %s, '{}'::jsonb, "
                        "'{\"trades\":[]}'::jsonb, '{\"simulation_only\":true}'::jsonb, %s)",
                        (run_id, owner_id, strategy_id, version_id, str(run_id), "b" * 64, now),
                    )
                connection.execute(
                    "INSERT INTO trade_x.strategy_run "
                    "(id, owner_id, strategy_id, version_id, run_kind, idempotency_key, request_hash, "
                    "manifest, result, provenance, created_at) "
                    "VALUES (%s, %s, %s, %s, 'backtest', %s, %s, '{}'::jsonb, "
                    "jsonb_build_object('payload', repeat('x', 1900001)), '{}'::jsonb, %s)",
                    (run_large, self.owners[0], strategy_a, version_a1, str(run_large), "c" * 64, now),
                )
                connection.execute("SET LOCAL ROLE trade_x_app_runtime")

                ledger_before = connection.execute(
                    "SELECT * FROM trade_x.list_my_strategy_runs(%s, %s, %s, NULL, NULL, 100)",
                    (self.sessions[0], self.owners[0], strategy_a),
                ).fetchall()
                self.assertEqual({row[0] for row in ledger_before}, {run_a, run_large})
                header_before = connection.execute(
                    "SELECT * FROM trade_x.get_my_strategy_detail(%s, %s, %s)",
                    (self.sessions[0], self.owners[0], strategy_a),
                ).fetchone()
                self.assertEqual(header_before[3], version_a2)

                version = connection.execute(
                    "SELECT * FROM trade_x.get_my_strategy_version_detail(%s, %s, %s, %s)",
                    (self.sessions[0], self.owners[0], strategy_a, version_a1),
                ).fetchone()
                self.assertEqual(version[0], version_a1)
                self.assertEqual(version[5], {"rule": "breakout"})
                self.assertFalse(version[7])
                active_version = connection.execute(
                    "SELECT * FROM trade_x.get_my_strategy_version_detail(%s, %s, %s, %s)",
                    (self.sessions[0], self.owners[0], strategy_a, version_a2),
                ).fetchone()
                self.assertIs(active_version[7], True)

                run = connection.execute(
                    "SELECT * FROM trade_x.get_my_strategy_run_detail(%s, %s, %s, %s)",
                    (self.sessions[0], self.owners[0], strategy_a, run_a),
                ).fetchone()
                repeated_run = connection.execute(
                    "SELECT * FROM trade_x.get_my_strategy_run_detail(%s, %s, %s, %s)",
                    (self.sessions[0], self.owners[0], strategy_a, run_a),
                ).fetchone()
                self.assertEqual(run, repeated_run)
                self.assertEqual(run[7], {"trades": []})
                ledger_after = connection.execute(
                    "SELECT * FROM trade_x.list_my_strategy_runs(%s, %s, %s, NULL, NULL, 100)",
                    (self.sessions[0], self.owners[0], strategy_a),
                ).fetchall()
                self.assertEqual(ledger_before, ledger_after)
                header_after = connection.execute(
                    "SELECT * FROM trade_x.get_my_strategy_detail(%s, %s, %s)",
                    (self.sessions[0], self.owners[0], strategy_a),
                ).fetchone()
                self.assertEqual(header_before[3], header_after[3])

                def assert_sqlstate(savepoint, sql, params, expected):
                    connection.execute(f"SAVEPOINT {savepoint}")
                    with self.assertRaises(self.psycopg.Error) as raised:
                        connection.execute(sql, params).fetchall()
                    self.assertEqual(raised.exception.sqlstate, expected)
                    connection.execute(f"ROLLBACK TO SAVEPOINT {savepoint}")

                assert_sqlstate(
                    "foreign_version_owner",
                    "SELECT * FROM trade_x.get_my_strategy_version_detail(%s, %s, %s, %s)",
                    (self.sessions[1], self.owners[1], strategy_a, version_a1),
                    "P0002",
                )
                assert_sqlstate(
                    "foreign_version_strategy",
                    "SELECT * FROM trade_x.get_my_strategy_version_detail(%s, %s, %s, %s)",
                    (self.sessions[0], self.owners[0], strategy_a, version_a_other),
                    "P0002",
                )
                assert_sqlstate(
                    "foreign_run_owner",
                    "SELECT * FROM trade_x.get_my_strategy_run_detail(%s, %s, %s, %s)",
                    (self.sessions[1], self.owners[1], strategy_a, run_a),
                    "P0002",
                )
                assert_sqlstate(
                    "foreign_run_strategy",
                    "SELECT * FROM trade_x.get_my_strategy_run_detail(%s, %s, %s, %s)",
                    (self.sessions[0], self.owners[0], strategy_a, run_a_other),
                    "P0002",
                )
                assert_sqlstate(
                    "large_version_detail",
                    "SELECT * FROM trade_x.get_my_strategy_version_detail(%s, %s, %s, %s)",
                    (self.sessions[0], self.owners[0], strategy_a, version_large),
                    "TX001",
                )
                assert_sqlstate(
                    "large_run_detail",
                    "SELECT * FROM trade_x.get_my_strategy_run_detail(%s, %s, %s, %s)",
                    (self.sessions[0], self.owners[0], strategy_a, run_large),
                    "TX001",
                )
            finally:
                connection.rollback()

    def test_strategy_pages_use_uuid_tiebreak_and_isolate_owners(self):
        owner_a_ids = sorted((uuid4(), uuid4()), key=lambda value: value.int)
        owner_b_id = uuid4()
        strategy_ids = (*owner_a_ids, owner_b_id)
        created_at = datetime(2099, 1, 1, tzinfo=timezone.utc)
        with self.psycopg.connect(ADMIN_DSN) as connection:
            for strategy_id, owner_id, name in (
                (owner_a_ids[0], self.owners[0], "A older UUID"),
                (owner_a_ids[1], self.owners[0], "A newer UUID"),
                (owner_b_id, self.owners[1], "B strategy"),
            ):
                connection.execute(
                    "INSERT INTO trade_x.strategy (id, owner_id, name, created_at, updated_at) "
                    "VALUES (%s, %s, %s, %s, %s)",
                    (strategy_id, owner_id, name, created_at, created_at),
                )
        try:
            status1, _, body1 = request(
                app, "GET", "/api/v1/me/strategies?limit=1", principal=self.principal(0)
            )
            page1 = response_json(body1)
            status2, _, body2 = request(
                app,
                "GET",
                "/api/v1/me/strategies?" + urlencode({"limit": 1, "cursor": page1["next_cursor"]}),
                principal=self.principal(0),
            )
            page2 = response_json(body2)
            status_b, _, body_b = request(app, "GET", "/api/v1/me/strategies", principal=self.principal(1))
            page_b = response_json(body_b)
            foreign_query = urlencode({"limit": 1, "cursor": page1["next_cursor"]})
            status_foreign, _, body_foreign = request(
                app, "GET", "/api/v1/me/strategies?" + foreign_query, principal=self.principal(1)
            )
            self.assertEqual((status1, status2, status_b), (200, 200, 200))
            self.assertEqual(page1["items"][0]["id"], str(owner_a_ids[1]))
            self.assertEqual(page2["items"][0]["id"], str(owner_a_ids[0]))
            self.assertFalse(page2["has_more"])
            self.assertEqual([item["id"] for item in page_b["items"]], [str(owner_b_id)])
            self.assertNotIn("versions", page1["items"][0])
            self.assertNotIn("promotions", page1["items"][0])
            self.assertEqual(status_foreign, 400)
            self.assertEqual(response_json(body_foreign)["error"]["code"], "invalid_cursor")
        finally:
            with self.psycopg.connect(ADMIN_DSN) as connection:
                connection.execute("DELETE FROM trade_x.strategy WHERE id = ANY(%s)", (list(strategy_ids),))

    def test_anonymous_and_client_supplied_owner_fail_closed(self):
        status, headers, body = request(
            app,
            "GET",
            "/api/v1/me/profile",
            headers={"X-Owner-ID": str(self.owners[0])},
        )
        self.assertEqual(status, 401)
        self.assertEqual(response_json(body)["error"]["code"], "unauthenticated")
        self.assertEqual(headers["cache-control"], "no-store")

    def test_profile_and_accounts_are_resolved_from_verified_session(self):
        status_a, headers_a, profile_a = request(app, "GET", "/api/v1/me/profile", principal=self.principal(0))
        status_b, _headers_b, profile_b = request(app, "GET", "/api/v1/me/profile", principal=self.principal(1))
        self.assertEqual((status_a, status_b), (200, 200))
        self.assertEqual(headers_a["etag"], '"1"')
        data_a, data_b = response_json(profile_a), response_json(profile_b)
        self.assertEqual(data_a["id"], str(self.owners[0]))
        self.assertEqual(data_b["id"], str(self.owners[1]))

        status_a, _headers, first_page_body = request(
            app, "GET", "/api/v1/me/accounts?limit=1", principal=self.principal(0)
        )
        self.assertEqual(status_a, 200)
        first_page = response_json(first_page_body)
        self.assertEqual(len(first_page["items"]), 1)
        self.assertTrue(first_page["has_more"])
        self.assertIsNotNone(first_page["next_cursor"])

        query = urlencode({"limit": 1, "cursor": first_page["next_cursor"]})
        status_a, _headers, second_page_body = request(
            app, "GET", f"/api/v1/me/accounts?{query}", principal=self.principal(0)
        )
        second_page = response_json(second_page_body)
        self.assertEqual(status_a, 200)
        self.assertEqual(len(second_page["items"]), 1)
        self.assertFalse(second_page["has_more"])
        self.assertIsNone(second_page["next_cursor"])
        self.assertEqual(
            {first_page["items"][0]["id"], second_page["items"][0]["id"]},
            {str(self.account_ids[0]), str(self.account_ids[1])},
        )

        status_b, _headers, accounts_b = request(
            app, "GET", "/api/v1/me/accounts", principal=self.principal(1)
        )
        self.assertEqual(status_b, 200)
        self.assertEqual([item["id"] for item in response_json(accounts_b)["items"]], [str(self.account_ids[2])])

        foreign_query = urlencode({"limit": 1, "cursor": first_page["next_cursor"]})
        status_foreign, _headers, foreign_body = request(
            app, "GET", f"/api/v1/me/accounts?{foreign_query}", principal=self.principal(1)
        )
        self.assertEqual(status_foreign, 400)
        self.assertEqual(response_json(foreign_body)["error"]["code"], "invalid_cursor")

    def test_owner_id_mismatch_with_session_fails_closed(self):
        mismatched = AuthenticatedPrincipal(owner_id=self.owners[0], session_hash=self.sessions[1])
        with self.assertRaises(StoreUnauthenticated):
            get_profile(mismatched)
        status, _headers, body = request(app, "GET", "/api/v1/me/profile", principal=mismatched)
        self.assertEqual(status, 401)
        self.assertEqual(response_json(body)["error"]["code"], "unauthenticated")

    def test_revoked_expired_and_disabled_sessions_fail_closed(self):
        owner_id, session_hash = self.owners[0], self.sessions[0]
        with self.psycopg.connect(ADMIN_DSN) as connection:
            connection.execute(
                "UPDATE trade_x.auth_session SET revoked_at = statement_timestamp() "
                "WHERE session_id_hash = %s",
                (session_hash,),
            )
        with self.assertRaises(StoreUnauthenticated):
            get_profile(self.principal(0))
        with self.psycopg.connect(ADMIN_DSN) as connection:
            connection.execute(
                "UPDATE trade_x.auth_session SET revoked_at = NULL, "
                "issued_at = statement_timestamp() - interval '2 hours', "
                "expires_at = statement_timestamp() - interval '1 hour' "
                "WHERE session_id_hash = %s",
                (session_hash,),
            )
        with self.assertRaises(StoreUnauthenticated):
            get_profile(self.principal(0))
        with self.psycopg.connect(ADMIN_DSN) as connection:
            connection.execute(
                "UPDATE trade_x.auth_session SET issued_at = statement_timestamp() - interval '1 second', "
                "expires_at = statement_timestamp() + interval '1 hour' "
                "WHERE session_id_hash = %s",
                (session_hash,),
            )
            connection.execute("UPDATE trade_x.app_user SET status = 'disabled' WHERE id = %s", (owner_id,))
        try:
            with self.assertRaises(StoreUnauthenticated):
                get_profile(self.principal(0))
        finally:
            with self.psycopg.connect(ADMIN_DSN) as connection:
                connection.execute("UPDATE trade_x.app_user SET status = 'active' WHERE id = %s", (owner_id,))

    def test_profile_database_function_uses_revision_compare_and_swap(self):
        updated = update_profile(
            self.principal(0), 1, {"profile_display_currency": "USD"}
        )
        self.assertEqual(updated["revision"], 2)
        with self.assertRaises(StoreRevisionConflict):
            update_profile(self.principal(0), 1, {"profile_display_currency": "EUR"})
        current = get_profile(self.principal(0))
        self.assertEqual(current["revision"], 2)
        self.assertEqual(current["profile_display_currency"], "USD")

    def test_profile_database_function_can_clear_nullable_preferences(self):
        updated = update_profile(
            self.principal(1),
            1,
            {"format_locale": None, "timezone_iana": None, "profile_display_currency": None},
        )
        self.assertEqual(updated["revision"], 2)
        self.assertIsNone(updated["format_locale"])
        self.assertIsNone(updated["timezone_iana"])
        self.assertIsNone(updated["profile_display_currency"])

    def test_runtime_role_cannot_write_account_table_directly(self):
        forbidden_queries = (
            ("SELECT id FROM trade_x.account LIMIT 1", ()),
            (
                "INSERT INTO trade_x.account "
                "(owner_id, label, account_type_declared, source_kind) "
                "VALUES (%s, 'forbidden', 'cash', 'manual')",
                (self.owners[0],),
            ),
            ("UPDATE trade_x.account SET label = 'forbidden' WHERE id = %s", (self.account_ids[0],)),
            ("DELETE FROM trade_x.account WHERE id = %s", (self.account_ids[0],)),
            ("SET ROLE trade_x_foundation_function_owner", ()),
            ("SET ROLE trade_x_identity_function_owner", ()),
            ("SELECT session_id_hash FROM trade_x.auth_session LIMIT 1", ()),
            ("SELECT id FROM trade_x.app_user LIMIT 1", ()),
            ("SELECT * FROM trade_x.resolve_owner_for_session(%s)", (self.sessions[0],)),
        )
        for sql, params in forbidden_queries:
            with self.subTest(sql=sql), self.assertRaises(self.psycopg.errors.InsufficientPrivilege):
                with self.psycopg.connect(API_DSN) as connection:
                    connection.execute(sql, params)

    def test_migration_runner_is_idempotent_and_checks_recorded_hashes(self):
        migration_dir = Path(__file__).resolve().parents[1] / "migrations"
        self.assertEqual(apply_migrations(MIGRATOR_DSN, migration_dir), [])
        with tempfile.TemporaryDirectory(prefix="tx-migration-check-") as temporary:
            altered = Path(temporary) / "0001_foundation.sql"
            altered.write_bytes((migration_dir / "0001_foundation.sql").read_bytes() + b"\n-- altered\n")
            with self.assertRaisesRegex(MigrationError, "checksum or state mismatch"):
                apply_migrations(MIGRATOR_DSN, Path(temporary))

    def test_migration_runner_rolls_back_partial_ddl_on_failure(self):
        migration_dir = Path(__file__).resolve().parents[1] / "migrations"
        with tempfile.TemporaryDirectory(prefix="tx-migration-rollback-") as temporary:
            temporary_path = Path(temporary)
            migrations = sorted(migration_dir.glob("*.sql"))
            for migration in migrations:
                (temporary_path / migration.name).write_bytes(migration.read_bytes())
            next_number = max(int(item.name.split("_", 1)[0]) for item in migrations) + 1
            probe = temporary_path / f"{next_number:04d}_failure_probe.sql"
            probe.write_text(
                "CREATE TABLE trade_x.tx_rollback_probe (id integer); SELECT 1 / 0;\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(MigrationError, "SQLSTATE 22012"):
                apply_migrations(MIGRATOR_DSN, temporary_path)
        with self.psycopg.connect(ADMIN_DSN) as connection:
            exists = connection.execute("SELECT to_regclass('trade_x.tx_rollback_probe') IS NOT NULL").fetchone()[0]
        self.assertFalse(exists)


if __name__ == "__main__":
    unittest.main()
