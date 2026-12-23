"""Small, request-scoped PostgreSQL access for the foundation API.

The API role is intentionally not a table owner. Owner-scoped access is done
through migration-defined SECURITY DEFINER functions that resolve the opaque
session hash in PostgreSQL and set transaction-local RLS context.
"""

from __future__ import annotations

import os
from datetime import datetime
from typing import Any
from uuid import UUID

from app.auth_boundary import AuthenticatedPrincipal


class StoreUnavailable(Exception):
    pass


class StoreUnauthenticated(Exception):
    pass


class StoreNotFound(Exception):
    pass


class StoreRevisionConflict(Exception):
    pass


class StoreInvalidInput(Exception):
    pass


class StorePayloadTooLarge(StoreInvalidInput):
    pass


# One runtime-callable sentinel from each required migration (0001 through 0007).
# The probe checks catalog metadata and grants only; it does not read tenant rows.
_RUNTIME_READINESS_FUNCTIONS = (
    "trade_x.get_my_profile(bytea,uuid)",
    "trade_x.get_my_strategies(bytea,uuid,integer)",
    "trade_x.list_my_strategy_summaries(bytea,uuid,timestamptz,uuid,integer)",
    "trade_x.list_my_strategy_runs(bytea,uuid,uuid,timestamptz,uuid,integer)",
    "trade_x.get_my_strategy_detail(bytea,uuid,uuid)",
    "trade_x.get_my_strategy_version_detail(bytea,uuid,uuid,uuid)",
    "trade_x.resolve_active_session_owner(bytea,text)",
)


def _connect():
    dsn = os.environ.get("TX_DATABASE_URL")
    if not dsn:
        raise StoreUnavailable

    # Imported lazily so pure parser and auth-boundary tests need no live DB.
    import psycopg
    from psycopg.rows import dict_row

    try:
        return psycopg.connect(dsn, connect_timeout=5, row_factory=dict_row)
    except (psycopg.OperationalError, psycopg.InterfaceError):
        raise StoreUnavailable from None


def _run_one(sql: str, params: tuple[Any, ...]) -> dict[str, Any] | None:
    try:
        with _connect() as connection:
            return connection.execute(sql, params).fetchone()
    except StoreUnavailable:
        raise
    except Exception as exc:
        sqlstate = getattr(exc, "sqlstate", None)
        if sqlstate == "28000":
            raise StoreUnauthenticated from None
        if sqlstate == "40001":
            raise StoreRevisionConflict from None
        if sqlstate == "P0002":
            raise StoreNotFound from None
        if sqlstate == "22023":
            raise StoreInvalidInput from None
        if sqlstate == "TX001":
            raise StorePayloadTooLarge from None
        if sqlstate is not None:
            raise StoreUnavailable from None
        raise


def get_profile(principal: AuthenticatedPrincipal) -> dict[str, Any] | None:
    row = _run_one(
        "SELECT * FROM trade_x.get_my_profile(%s, %s)",
        (principal.session_hash, principal.owner_id),
    )
    return row


def update_profile(
    principal: AuthenticatedPrincipal,
    expected_revision: int,
    patch: dict[str, Any],
) -> dict[str, Any] | None:
    import psycopg
    from psycopg.types.json import Jsonb

    row = _run_one(
        "SELECT * FROM trade_x.update_my_profile(%s, %s, %s, %s)",
        (principal.session_hash, principal.owner_id, expected_revision, Jsonb(patch)),
    )
    return row


def list_accounts(
    principal: AuthenticatedPrincipal,
    limit: int,
    cursor: tuple[datetime, UUID] | None,
) -> tuple[list[dict[str, Any]], bool]:
    try:
        import psycopg
        from psycopg.rows import dict_row

        dsn = os.environ.get("TX_DATABASE_URL")
        if not dsn:
            raise StoreUnavailable
        with psycopg.connect(dsn, connect_timeout=5, row_factory=dict_row) as connection:
            cursor_created_at, cursor_id = cursor if cursor is not None else (None, None)
            rows = connection.execute(
                "SELECT * FROM trade_x.list_my_accounts(%s, %s, %s, %s, %s)",
                (principal.session_hash, principal.owner_id, cursor_created_at, cursor_id, limit),
            ).fetchall()
            has_more = bool(rows and rows[-1]["has_more"])
            return rows, has_more
    except StoreUnavailable:
        raise
    except (psycopg.OperationalError, psycopg.InterfaceError):
        raise StoreUnavailable from None
    except Exception as exc:
        sqlstate = getattr(exc, "sqlstate", None)
        if sqlstate == "28000":
            raise StoreUnauthenticated from None
        if sqlstate is not None:
            raise StoreUnavailable from None
        raise

def create_strategy(
    principal: AuthenticatedPrincipal,
    strategy_id: UUID,
    version_id: UUID,
    name: str,
    version_number: int,
    version_spec: dict[str, Any],
    content_hash: str,
) -> dict[str, Any] | None:
    from psycopg.types.json import Jsonb

    return _run_one(
        "SELECT * FROM trade_x.create_strategy(%s, %s, %s, %s, %s, %s, %s, %s)",
        (
            principal.session_hash, principal.owner_id, strategy_id, version_id,
            name, version_number, Jsonb(version_spec), content_hash,
        ),
    )


def append_strategy_version(
    principal: AuthenticatedPrincipal,
    strategy_id: UUID,
    expected_revision: int,
    idempotency_key: str,
    version_id: UUID,
    version_number: int,
    name: str,
    version_spec: dict[str, Any],
    content_hash: str,
) -> dict[str, Any] | None:
    from psycopg.types.json import Jsonb

    return _run_one(
        "SELECT * FROM trade_x.append_strategy_version(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
        (
            principal.session_hash, principal.owner_id, strategy_id, expected_revision,
            idempotency_key,
            version_id, version_number, Jsonb(version_spec), content_hash, name,
        ),
    )


def promote_strategy_version(
    principal: AuthenticatedPrincipal,
    strategy_id: UUID,
    version_id: UUID,
    expected_revision: int,
    reason: str,
) -> dict[str, Any] | None:
    return _run_one(
        "SELECT * FROM trade_x.promote_strategy_version(%s, %s, %s, %s, %s, %s)",
        (
            principal.session_hash, principal.owner_id, strategy_id,
            version_id, expected_revision, reason,
        ),
    )


def list_strategies(
    principal: AuthenticatedPrincipal,
    limit: int = 1000,
) -> list[dict[str, Any]]:
    try:
        with _connect() as connection:
            return connection.execute(
                "SELECT * FROM trade_x.get_my_strategies(%s, %s, %s)",
                (principal.session_hash, principal.owner_id, limit),
            ).fetchall()
    except StoreUnavailable:
        raise
    except Exception as exc:
        sqlstate = getattr(exc, "sqlstate", None)
        if sqlstate == "28000":
            raise StoreUnauthenticated from None
        if sqlstate == "40001":
            raise StoreRevisionConflict from None
        if sqlstate == "P0002":
            raise StoreNotFound from None
        if sqlstate == "22023":
            raise StoreInvalidInput from None
        if sqlstate is not None:
            raise StoreUnavailable from None
        raise


def get_strategy(
    principal: AuthenticatedPrincipal,
    strategy_id: UUID,
) -> dict[str, Any] | None:
    return _run_one(
        "SELECT * FROM trade_x.get_my_strategy(%s, %s, %s)",
        (principal.session_hash, principal.owner_id, strategy_id),
    )


def record_strategy_run(
    principal: AuthenticatedPrincipal,
    run_id: UUID,
    strategy_id: UUID,
    version_id: UUID,
    run_kind: str,
    idempotency_key: str,
    request_hash: str,
    manifest: dict[str, Any],
    result: dict[str, Any],
    provenance: dict[str, Any],
) -> dict[str, Any] | None:
    from psycopg.types.json import Jsonb

    return _run_one(
        "SELECT * FROM trade_x.record_my_strategy_run(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
        (
            principal.session_hash, principal.owner_id, run_id, strategy_id,
            version_id, run_kind, idempotency_key, request_hash,
            Jsonb(manifest), Jsonb(result), Jsonb(provenance),
        ),
    )

def list_strategy_summaries(
    principal: AuthenticatedPrincipal,
    limit: int,
    cursor: tuple[datetime, UUID] | None,
) -> tuple[list[dict[str, Any]], bool]:
    try:
        cursor_created_at, cursor_id = cursor if cursor is not None else (None, None)
        with _connect() as connection:
            rows = connection.execute(
                "SELECT * FROM trade_x.list_my_strategy_summaries(%s, %s, %s, %s, %s)",
                (principal.session_hash, principal.owner_id, cursor_created_at, cursor_id, limit),
            ).fetchall()
        has_more = len(rows) > limit
        return rows[:limit], has_more
    except StoreUnavailable:
        raise
    except Exception as exc:
        sqlstate = getattr(exc, "sqlstate", None)
        if sqlstate == "28000":
            raise StoreUnauthenticated from None
        if sqlstate == "22023":
            raise StoreInvalidInput from None
        if sqlstate is not None:
            raise StoreUnavailable from None
        raise

def list_strategy_runs(
    principal: AuthenticatedPrincipal,
    strategy_id: UUID,
    limit: int,
    cursor: tuple[datetime, UUID] | None,
) -> tuple[list[dict[str, Any]], bool]:
    try:
        cursor_created_at, cursor_id = cursor if cursor is not None else (None, None)
        with _connect() as connection:
            rows = connection.execute(
                "SELECT * FROM trade_x.list_my_strategy_runs(%s, %s, %s, %s, %s, %s)",
                (principal.session_hash, principal.owner_id, strategy_id, cursor_created_at, cursor_id, limit),
            ).fetchall()
        has_more = len(rows) > limit
        return rows[:limit], has_more
    except StoreUnavailable:
        raise
    except Exception as exc:
        sqlstate = getattr(exc, "sqlstate", None)
        if sqlstate == "28000":
            raise StoreUnauthenticated from None
        if sqlstate == "P0002":
            raise StoreNotFound from None
        if sqlstate == "22023":
            raise StoreInvalidInput from None
        if sqlstate is not None:
            raise StoreUnavailable from None
        raise

def get_strategy_detail(
    principal: AuthenticatedPrincipal,
    strategy_id: UUID,
) -> dict[str, Any] | None:
    return _run_one(
        "SELECT * FROM trade_x.get_my_strategy_detail(%s, %s, %s)",
        (principal.session_hash, principal.owner_id, strategy_id),
    )


def list_strategy_versions(
    principal: AuthenticatedPrincipal,
    strategy_id: UUID,
    limit: int,
    before_version_number: int | None,
) -> tuple[list[dict[str, Any]], bool]:
    try:
        with _connect() as connection:
            rows = connection.execute(
                "SELECT * FROM trade_x.list_my_strategy_versions(%s, %s, %s, %s, %s)",
                (
                    principal.session_hash, principal.owner_id, strategy_id,
                    before_version_number, limit,
                ),
            ).fetchall()
        has_more = len(rows) > limit
        return rows[:limit], has_more
    except StoreUnavailable:
        raise
    except Exception as exc:
        sqlstate = getattr(exc, "sqlstate", None)
        if sqlstate == "28000":
            raise StoreUnauthenticated from None
        if sqlstate == "P0002":
            raise StoreNotFound from None
        if sqlstate == "22023":
            raise StoreInvalidInput from None
        if sqlstate is not None:
            raise StoreUnavailable from None
        raise

def get_strategy_version_detail(
    principal: AuthenticatedPrincipal,
    strategy_id: UUID,
    version_id: UUID,
) -> dict[str, Any] | None:
    return _run_one(
        "SELECT * FROM trade_x.get_my_strategy_version_detail(%s, %s, %s, %s)",
        (principal.session_hash, principal.owner_id, strategy_id, version_id),
    )


def get_strategy_run_detail(
    principal: AuthenticatedPrincipal,
    strategy_id: UUID,
    run_id: UUID,
) -> dict[str, Any] | None:
    return _run_one(
        "SELECT * FROM trade_x.get_my_strategy_run_detail(%s, %s, %s, %s)",
        (principal.session_hash, principal.owner_id, strategy_id, run_id),
    )

def resolve_session_owner(session_hash: bytes, expected_issuer: str) -> UUID | None:
    """Resolve an active owner from a server-derived session hash and configured issuer."""
    if (
        not isinstance(session_hash, bytes)
        or len(session_hash) != 32
        or not isinstance(expected_issuer, str)
        or not expected_issuer.strip()
        or len(expected_issuer) > 2048
    ):
        return None
    row = _run_one(
        "SELECT owner_id FROM trade_x.resolve_active_session_owner(%s, %s)",
        (session_hash, expected_issuer),
    )
    return row["owner_id"] if row is not None else None


def runtime_database_ready() -> bool:
    """Check required schema sentinels and least-privilege runtime access."""
    try:
        with _connect() as connection:
            with connection.transaction():
                connection.execute("SET LOCAL statement_timeout = '1500ms'")
                row = connection.execute(
                    """
                    SELECT
                      pg_catalog.to_regclass('trade_x.schema_migration_history') IS NOT NULL
                      AND current_user = session_user
                      AND pg_catalog.pg_has_role(
                        session_user, 'trade_x_app_runtime', 'USAGE'
                      )
                      AND NOT pg_catalog.pg_has_role(
                        session_user, 'trade_x_app_migrator', 'MEMBER'
                      )
                      AND NOT pg_catalog.pg_has_role(
                        session_user, 'trade_x_schema_owner', 'MEMBER'
                      )
                      AND NOT pg_catalog.pg_has_role(
                        session_user, 'trade_x_identity_function_owner', 'MEMBER'
                      )
                      AND NOT pg_catalog.pg_has_role(
                        session_user, 'trade_x_foundation_function_owner', 'MEMBER'
                      )
                      AND COALESCE(
                        pg_catalog.bool_and(
                          CASE
                            WHEN pg_catalog.to_regprocedure(required.signature) IS NULL
                              THEN FALSE
                            ELSE pg_catalog.has_function_privilege(
                              current_user,
                              pg_catalog.to_regprocedure(required.signature)::oid,
                              'EXECUTE'
                            )
                          END
                        ),
                        FALSE
                      )
                      AND NOT pg_catalog.has_table_privilege(
                        current_user, 'trade_x.schema_migration_history', 'SELECT'
                      )
                      AND NOT pg_catalog.has_any_column_privilege(
                        current_user, 'trade_x.schema_migration_history', 'SELECT'
                      )
                      AND NOT pg_catalog.has_table_privilege(
                        current_user, 'trade_x.auth_session', 'SELECT'
                      )
                      AND NOT pg_catalog.has_any_column_privilege(
                        current_user, 'trade_x.auth_session', 'SELECT'
                      )
                      AND NOT pg_catalog.has_table_privilege(
                        current_user, 'trade_x.app_user', 'SELECT'
                      )
                      AND NOT pg_catalog.has_any_column_privilege(
                        current_user, 'trade_x.app_user', 'SELECT'
                      )
                      AND NOT pg_catalog.has_table_privilege(
                        current_user, 'trade_x.user_profile', 'SELECT'
                      )
                      AND NOT pg_catalog.has_any_column_privilege(
                        current_user, 'trade_x.user_profile', 'SELECT'
                      )
                      AND NOT pg_catalog.has_table_privilege(
                        current_user, 'trade_x.account', 'SELECT'
                      )
                      AND NOT pg_catalog.has_any_column_privilege(
                        current_user, 'trade_x.account', 'SELECT'
                      )
                      AND NOT pg_catalog.has_table_privilege(
                        current_user, 'trade_x.strategy', 'SELECT'
                      )
                      AND NOT pg_catalog.has_any_column_privilege(
                        current_user, 'trade_x.strategy', 'SELECT'
                      )
                      AND NOT pg_catalog.has_table_privilege(
                        current_user, 'trade_x.strategy_version', 'SELECT'
                      )
                      AND NOT pg_catalog.has_any_column_privilege(
                        current_user, 'trade_x.strategy_version', 'SELECT'
                      )
                      AND NOT pg_catalog.has_table_privilege(
                        current_user, 'trade_x.strategy_promotion_audit', 'SELECT'
                      )
                      AND NOT pg_catalog.has_any_column_privilege(
                        current_user, 'trade_x.strategy_promotion_audit', 'SELECT'
                      )
                      AND NOT pg_catalog.has_table_privilege(
                        current_user, 'trade_x.strategy_run', 'SELECT'
                      )
                      AND NOT pg_catalog.has_any_column_privilege(
                        current_user, 'trade_x.strategy_run', 'SELECT'
                      ) AS ready
                    FROM unnest(%s::text[]) AS required(signature)
                    """,
                    (list(_RUNTIME_READINESS_FUNCTIONS),),
                ).fetchone()
        return row is not None and row["ready"] is True
    except Exception:
        return False
