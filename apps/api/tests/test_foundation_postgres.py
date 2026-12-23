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
from uuid import uuid4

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
