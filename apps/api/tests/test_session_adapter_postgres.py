from __future__ import annotations

import hashlib
import os
import unittest
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from app.database import resolve_session_owner


ADMIN_DSN = os.environ.get("TX_TEST_ADMIN_DATABASE_URL")
API_DSN = os.environ.get("TX_TEST_API_DATABASE_URL")
MIGRATOR_DSN = os.environ.get("TX_MIGRATOR_DATABASE_URL")


@unittest.skipUnless(
    ADMIN_DSN and API_DSN and MIGRATOR_DSN,
    "explicit disposable PostgreSQL DSNs not configured",
)
class SessionOwnerResolutionPostgresTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import psycopg

        cls.psycopg = psycopg
        cls.previous_runtime_dsn = os.environ.get("TX_DATABASE_URL")
        os.environ["TX_DATABASE_URL"] = API_DSN
        cls.owners = (uuid4(), uuid4(), uuid4())
        cls.session_hashes = tuple(
            hashlib.sha256(uuid4().bytes + uuid4().bytes).digest()
            for _ in range(5)
        )
        now = datetime.now(timezone.utc)
        with psycopg.connect(ADMIN_DSN) as connection:
            for index, owner_id in enumerate(cls.owners[:2]):
                connection.execute(
                    "INSERT INTO trade_x.app_user (id, issuer, subject) VALUES (%s, %s, %s)",
                    (owner_id, "urn:trade-x:test-harness", f"session-owner-{index}-{uuid4()}"),
                )
            connection.execute(
                "INSERT INTO trade_x.auth_session "
                "(owner_id, issuer, session_id_hash, issued_at, expires_at) "
                "VALUES (%s, %s, %s, %s, %s)",
                (cls.owners[0], "urn:trade-x:test-harness", cls.session_hashes[0], now, now + timedelta(hours=1)),
            )
            connection.execute(
                "INSERT INTO trade_x.auth_session "
                "(owner_id, issuer, session_id_hash, issued_at, expires_at) "
                "VALUES (%s, %s, %s, %s, %s)",
                (cls.owners[1], "urn:trade-x:test-harness", cls.session_hashes[1], now, now + timedelta(hours=1)),
            )
            connection.execute(
                "INSERT INTO trade_x.auth_session "
                "(owner_id, issuer, session_id_hash, issued_at, expires_at, revoked_at) "
                "VALUES (%s, %s, %s, %s, %s, %s)",
                (cls.owners[0], "urn:trade-x:test-harness", cls.session_hashes[2], now, now + timedelta(hours=1), now),
            )
            connection.execute(
                "INSERT INTO trade_x.auth_session "
                "(owner_id, issuer, session_id_hash, issued_at, expires_at) "
                "VALUES (%s, %s, %s, %s, %s)",
                (cls.owners[0], "urn:trade-x:test-harness", cls.session_hashes[3], now - timedelta(hours=2), now - timedelta(hours=1)),
            )
            connection.execute(
                "INSERT INTO trade_x.app_user (id, issuer, subject, status) "
                "VALUES (%s, %s, %s, 'disabled')",
                (cls.owners[2], "urn:trade-x:test-harness", f"disabled-session-owner-{uuid4()}"),
            )
            connection.execute(
                "INSERT INTO trade_x.auth_session "
                "(owner_id, issuer, session_id_hash, issued_at, expires_at) "
                "VALUES (%s, %s, %s, %s, %s)",
                (cls.owners[2], "urn:trade-x:test-harness", cls.session_hashes[4], now, now + timedelta(hours=1)),
            )

    @classmethod
    def tearDownClass(cls):
        import psycopg

        with psycopg.connect(ADMIN_DSN) as connection:
            connection.execute(
                "DELETE FROM trade_x.auth_session WHERE owner_id = ANY(%s)",
                (list(cls.owners),),
            )
            connection.execute(
                "DELETE FROM trade_x.app_user WHERE id = ANY(%s)",
                (list(cls.owners),),
            )
        if cls.previous_runtime_dsn is None:
            os.environ.pop("TX_DATABASE_URL", None)
        else:
            os.environ["TX_DATABASE_URL"] = cls.previous_runtime_dsn

    def test_active_owner_only_for_current_sessions_and_runtime_has_no_table_access(self):
        issuer = "urn:trade-x:test-harness"
        self.assertEqual(resolve_session_owner(self.session_hashes[0], issuer), self.owners[0])
        self.assertEqual(resolve_session_owner(self.session_hashes[1], issuer), self.owners[1])
        self.assertIsNone(resolve_session_owner(self.session_hashes[0], "urn:trade-x:other-issuer"))
        self.assertIsNone(resolve_session_owner(hashlib.sha256(uuid4().bytes).digest(), issuer))
        self.assertIsNone(resolve_session_owner(b"x" * 31, issuer))
        self.assertIsNone(resolve_session_owner(self.session_hashes[2], issuer))
        self.assertIsNone(resolve_session_owner(self.session_hashes[3], issuer))
        self.assertIsNone(resolve_session_owner(self.session_hashes[4], issuer))

        with self.psycopg.connect(API_DSN) as connection:
            with self.assertRaises(self.psycopg.Error) as table_error:
                with connection.transaction():
                    connection.execute("SELECT owner_id FROM trade_x.auth_session").fetchall()
            self.assertEqual(table_error.exception.sqlstate, "42501")
        with self.psycopg.connect(API_DSN) as connection:
            with self.assertRaises(self.psycopg.Error) as resolver_error:
                with connection.transaction():
                    connection.execute(
                        "SELECT * FROM trade_x.resolve_owner_for_session(%s)",
                        (self.session_hashes[0],),
                    ).fetchall()
            self.assertEqual(resolver_error.exception.sqlstate, "42501")


if __name__ == "__main__":
    unittest.main()
