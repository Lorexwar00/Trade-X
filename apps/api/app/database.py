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
