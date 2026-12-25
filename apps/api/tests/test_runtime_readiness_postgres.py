from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from app.database import (
    StoreUnavailable,
    _RUNTIME_READINESS_FUNCTIONS,
    runtime_database_ready,
)


API_DSN = os.environ.get("TX_TEST_API_DATABASE_URL")
PRIVILEGED_API_DSN = os.environ.get("TX_TEST_API_PRIVILEGED_DATABASE_URL")
MIGRATOR_DSN = os.environ.get("TX_MIGRATOR_DATABASE_URL")


@unittest.skipUnless(
    API_DSN and PRIVILEGED_API_DSN and MIGRATOR_DSN,
    "API, privileged API and migrator test DSNs are required",
)
class RuntimeReadinessPostgresTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        import psycopg

        cls.psycopg = psycopg
        cls.previous_runtime_dsn = os.environ.get("TX_DATABASE_URL")
        os.environ["TX_DATABASE_URL"] = API_DSN

    @classmethod
    def tearDownClass(cls) -> None:
        if cls.previous_runtime_dsn is None:
            os.environ.pop("TX_DATABASE_URL", None)
        else:
            os.environ["TX_DATABASE_URL"] = cls.previous_runtime_dsn

    def test_runtime_role_has_sentinels_without_direct_table_read(self) -> None:
        self.assertTrue(runtime_database_ready())

        with self.psycopg.connect(API_DSN) as connection:
            with self.assertRaises(self.psycopg.errors.InsufficientPrivilege):
                with connection.transaction():
                    connection.execute(
                        "SELECT version FROM trade_x.schema_migration_history LIMIT 1"
                    ).fetchall()

    def test_role_with_runtime_and_migrator_memberships_fails_closed(self) -> None:
        os.environ["TX_DATABASE_URL"] = API_DSN
        self.assertTrue(runtime_database_ready())

        with self.psycopg.connect(PRIVILEGED_API_DSN) as connection:
            memberships = connection.execute(
                """
                SELECT
                  pg_catalog.pg_has_role(
                    session_user, 'trade_x_app_runtime', 'USAGE'
                  ),
                  pg_catalog.pg_has_role(
                    session_user, 'trade_x_app_migrator', 'SET'
                  ),
                  current_user = session_user,
                  pg_catalog.has_function_privilege(
                    session_user,
                    'trade_x.get_my_profile(bytea,uuid)',
                    'EXECUTE'
                  ),
                  NOT pg_catalog.has_table_privilege(
                    session_user, 'trade_x.schema_migration_history', 'SELECT'
                  )
                """
            ).fetchone()
        self.assertEqual(memberships, (True, True, True, True, True))

        os.environ["TX_DATABASE_URL"] = PRIVILEGED_API_DSN
        try:
            self.assertFalse(runtime_database_ready())
        finally:
            os.environ["TX_DATABASE_URL"] = API_DSN

    def test_missing_migration_sentinel_and_missing_database_fail_closed(self) -> None:
        absent_sentinel = "trade_x.not_applied_readiness_probe(bytea)"
        with patch(
            "app.database._RUNTIME_READINESS_FUNCTIONS",
            _RUNTIME_READINESS_FUNCTIONS + (absent_sentinel,),
        ):
            self.assertFalse(runtime_database_ready())

        with patch("app.database._connect", side_effect=StoreUnavailable):
            self.assertFalse(runtime_database_ready())


if __name__ == "__main__":
    unittest.main()
