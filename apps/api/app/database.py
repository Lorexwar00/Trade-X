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


class StoreResearchRegistrationConflict(StoreRevisionConflict):
    pass


class StoreArchived(Exception):
    pass


class StoreInvalidInput(Exception):
    pass


class StorePayloadTooLarge(StoreInvalidInput):
    pass


# Runtime-callable sentinels for the normal migrations (0001–0009, 0011–0012, 0014).
# The probe checks catalog metadata and grants only; it does not read tenant rows.
_RUNTIME_READINESS_FUNCTIONS = (
    "trade_x.get_my_profile(bytea,uuid)",
    "trade_x.get_my_strategies(bytea,uuid,integer)",
    "trade_x.list_my_strategy_summaries(bytea,uuid,timestamptz,uuid,integer)",
    "trade_x.list_my_strategy_runs(bytea,uuid,uuid,timestamptz,uuid,integer)",
    "trade_x.get_my_strategy_detail(bytea,uuid,uuid)",
    "trade_x.get_my_strategy_version_detail(bytea,uuid,uuid,uuid)",
    "trade_x.resolve_active_session_owner(bytea,text)",
    "trade_x.record_my_backtest_run(bytea,uuid,uuid,uuid,uuid,text,text,jsonb,jsonb,jsonb)",
    "trade_x.commit_my_forward_checkpoint(bytea,uuid,uuid,uuid,uuid,text,text,text,text,text,text,text,text,timestamptz,timestamptz,timestamptz,timestamptz,timestamptz,timestamptz,timestamptz,text,boolean,boolean,text,text,jsonb,jsonb,jsonb)",
    "trade_x.issue_google_session(bytea,text,timestamptz,timestamptz)",
    "trade_x.revoke_google_session(bytea,uuid)",
    "trade_x.list_my_strategy_summaries_archive(bytea,uuid,timestamptz,uuid,integer)",
    "trade_x.get_my_strategy_detail_archive(bytea,uuid,uuid)",
    "trade_x.set_my_strategy_archive(bytea,uuid,uuid,bigint,boolean)",
    "trade_x.rename_my_strategy(bytea,uuid,uuid,bigint,text)",
    "trade_x.list_my_watchlist_revisions(bytea,uuid)",
    "trade_x.set_my_watchlist_member(bytea,uuid,text,text,text,text,text,text,timestamptz,bigint,boolean,boolean,boolean)",
    "trade_x.get_my_derived_research_record(bytea,uuid,uuid,uuid,text)",
    "trade_x.reserve_my_research_holdout(bytea,uuid,uuid,uuid,text,bigint,uuid,text,text,text,text,text[],numeric,numeric,boolean)",
    "trade_x.record_my_derived_research(bytea,uuid,uuid,uuid,text,bigint,uuid,text,text,text,text,jsonb,boolean)",
    "trade_x.list_my_derived_research(bytea,uuid,uuid)",
    "trade_x.dispose_my_derived_research(bytea,uuid,uuid,uuid,bigint,text,timestamptz,boolean)",
    "trade_x.list_my_context_rank_records(bytea,uuid,uuid,text,text,timestamptz)",
    "trade_x.get_my_portfolio_research(bytea,uuid,uuid,text)",
    "trade_x.record_my_portfolio_research(bytea,uuid,uuid,text,text,text,jsonb,boolean)",
    "trade_x.list_my_portfolio_research(bytea,uuid)",
    "trade_x.dispose_my_portfolio_research(bytea,uuid,uuid,bigint,text,timestamptz,boolean)",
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
        if sqlstate == "TX003":
            raise StoreResearchRegistrationConflict from None
        if sqlstate == "TX002":
            raise StoreArchived from None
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
    # Forward runs can only be appended by the atomic checkpoint function.
    # This API-backed recorder is deliberately a backtest-only path.
    if run_kind != "backtest":
        raise StoreInvalidInput
    from psycopg.types.json import Jsonb

    return _run_one(
        "SELECT * FROM trade_x.record_my_backtest_run(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
        (
            principal.session_hash, principal.owner_id, run_id, strategy_id,
            version_id, idempotency_key, request_hash,
            Jsonb(manifest), Jsonb(result), Jsonb(provenance),
        ),
    )


def commit_forward_checkpoint(
    principal: AuthenticatedPrincipal,
    work: Any,
    plan: Any,
    manifest: dict[str, Any],
    result: dict[str, Any],
    provenance: dict[str, Any],
) -> dict[str, Any] | None:
    """Commit one already-evaluated forward unit through the atomic DB boundary.

    This is an internal persistence port, not an HTTP endpoint or scheduler. The
    SQL function authenticates the opaque session again and derives the tenant;
    this adapter only rejects an obvious principal/work mismatch early.
    """
    from app.strategy_lab.forward import ForwardPlan, ForwardWork, validated_forward_plan
    from app.strategy_lab.persistence import content_digest

    if type(principal) is not AuthenticatedPrincipal or type(principal.owner_id) is not UUID:
        raise StoreUnauthenticated
    if type(work) is not ForwardWork or type(plan) is not ForwardPlan:
        raise StoreInvalidInput
    if str(principal.owner_id) != work.tenant_id or plan.tenant_id != work.tenant_id:
        raise StoreUnauthenticated
    try:
        plan = validated_forward_plan(work, plan)
    except ValueError:
        raise StoreInvalidInput from None
    if any(type(value) is not dict for value in (manifest, result, provenance)):
        raise StoreInvalidInput
    from psycopg.types.json import Jsonb

    request_hash = content_digest({
        "work_key": plan.work_key,
        "request_fingerprint": plan.request_fingerprint,
        "manifest": manifest,
        "result": result,
        "provenance": provenance,
    })
    return _run_one(
        "SELECT * FROM trade_x.commit_my_forward_checkpoint(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
        (
            principal.session_hash, principal.owner_id,
            UUID(plan.deterministic_run_id), UUID(plan.strategy_id), UUID(plan.version_id),
            plan.state.value, plan.reason.value, plan.work_key,
            plan.request_fingerprint, request_hash, plan.idempotency_key,
            plan.market, plan.session_key, plan.window_start, plan.window_end,
            plan.as_of, plan.finalize_after, plan.evaluated_at,
            plan.captured_at, plan.latest_available_at, plan.window_status,
            plan.data_present, plan.calendar_gap, plan.rights_state,
            plan.snapshot_hash, Jsonb(manifest), Jsonb(result), Jsonb(provenance),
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
                "SELECT * FROM trade_x.list_my_strategy_summaries_archive(%s, %s, %s, %s, %s)",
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

def list_visible_strategy_runs(
    principal: AuthenticatedPrincipal,
    strategy_id: UUID,
    limit: int,
    cursor: tuple[datetime, UUID] | None,
) -> tuple[list[dict[str, Any]], bool]:
    try:
        cursor_created_at, cursor_id = cursor if cursor is not None else (None, None)
        with _connect() as connection:
            rows = connection.execute(
                "SELECT * FROM trade_x.list_my_visible_strategy_runs(%s, %s, %s, %s, %s, %s)",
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
        "SELECT * FROM trade_x.get_my_strategy_detail_archive(%s, %s, %s)",
        (principal.session_hash, principal.owner_id, strategy_id),
    )


def set_strategy_archive(principal:AuthenticatedPrincipal,strategy_id:UUID,expected_revision:int,archived:bool)->dict[str,Any]|None:
    return _run_one("SELECT * FROM trade_x.set_my_strategy_archive(%s,%s,%s,%s,%s)",
                    (principal.session_hash,principal.owner_id,strategy_id,expected_revision,archived))


def rename_strategy(principal:AuthenticatedPrincipal,strategy_id:UUID,expected_revision:int,name:str)->dict[str,Any]|None:
    return _run_one('SELECT * FROM trade_x.rename_my_strategy(%s,%s,%s,%s,%s)',(principal.session_hash,principal.owner_id,strategy_id,expected_revision,name))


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

def get_strategy_run_retention(principal:AuthenticatedPrincipal,strategy_id:UUID,run_id:UUID)->dict[str,Any]:
    row=_run_one('SELECT trade_x.get_my_strategy_run_retention(%s,%s,%s,%s) AS retention',(principal.session_hash,principal.owner_id,strategy_id,run_id))
    if type(row) is not dict or type(row.get('retention')) is not dict:raise StoreUnavailable
    return row['retention']


def dispose_strategy_run(principal:AuthenticatedPrincipal,strategy_id:UUID,run_id:UUID,revision:int,action:str,expiry:datetime|None)->dict[str,Any]:
    row=_run_one('SELECT trade_x.dispose_my_strategy_run(%s,%s,%s,%s,%s,%s,%s,true) AS retention',(principal.session_hash,principal.owner_id,strategy_id,run_id,revision,action,expiry))
    if type(row) is not dict or type(row.get('retention')) is not dict:raise StoreUnavailable
    return row['retention']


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


def issue_google_session(
    session_hash: bytes,
    subject: str,
    issued_at: datetime,
    expires_at: datetime,
) -> UUID | None:
    """Create/reuse the one allowlisted Google principal and issue an opaque session.

    The caller must pass claims from a locally verified Google ID token; the SQL
    boundary independently enforces the single stable Google subject and only
    grants the runtime this narrow SECURITY DEFINER function.
    """
    if (
        not isinstance(session_hash, bytes) or len(session_hash) != 32
        or not isinstance(subject, str) or not subject or len(subject) > 512
        or not isinstance(issued_at, datetime) or not isinstance(expires_at, datetime)
        or issued_at.tzinfo is None or expires_at.tzinfo is None
    ):
        raise StoreInvalidInput
    row = _run_one(
        "SELECT owner_id FROM trade_x.issue_google_session(%s, %s, %s, %s)",
        (session_hash, subject, issued_at, expires_at),
    )
    return row["owner_id"] if row is not None else None


def revoke_google_session(principal: AuthenticatedPrincipal) -> bool:
    """Revoke only the caller's currently active Google session."""
    row = _run_one(
        "SELECT trade_x.revoke_google_session(%s, %s) AS revoked",
        (principal.session_hash, principal.owner_id),
    )
    return bool(row and row["revoked"])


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
                      )
                      AND NOT pg_catalog.has_function_privilege(
                        current_user,
                        pg_catalog.to_regprocedure(
                          'trade_x.record_my_strategy_run(bytea,uuid,uuid,uuid,uuid,text,text,text,jsonb,jsonb,jsonb)'
                        )::oid,
                        'EXECUTE'
                      ) AS ready
                    FROM unnest(%s::text[]) AS required(signature)
                    """,
                    (list(_RUNTIME_READINESS_FUNCTIONS),),
                ).fetchone()
        return row is not None and row["ready"] is True
    except Exception:
        return False


def list_watchlist_revisions(principal:AuthenticatedPrincipal)->list[dict[str,Any]]:
    row=_run_one('SELECT trade_x.list_my_watchlist_revisions(%s,%s) AS observations',(principal.session_hash,principal.owner_id))
    if type(row) is not dict or type(row.get('observations')) is not list:raise StoreUnavailable
    return row['observations']

def set_watchlist_member(principal:AuthenticatedPrincipal,member:tuple)->list[dict[str,Any]]:
    row=_run_one('SELECT trade_x.set_my_watchlist_member(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) AS observations',(principal.session_hash,principal.owner_id,*member))
    if type(row) is not dict or type(row.get('observations')) is not list:raise StoreUnavailable
    return row['observations']

def get_forward_dashboard(principal:AuthenticatedPrincipal)->dict[str,Any]|None:
    # Normal migration intentionally has no scheduler tables/functions. Check
    # exact catalog capability; absent draft is distinct from a DB failure.
    try:
        with _connect() as connection:
            gate=connection.execute("SELECT to_regprocedure('trade_x.get_my_forward_dashboard(bytea,uuid)') IS NOT NULL AS installed").fetchone()
            if type(gate) is not dict or type(gate.get('installed')) is not bool:raise StoreUnavailable
            if not gate['installed']:return None
            row=connection.execute('SELECT trade_x.get_my_forward_dashboard(%s,%s) AS dashboard',(principal.session_hash,principal.owner_id)).fetchone()
            if type(row) is not dict or type(row.get('dashboard')) is not dict:raise StoreUnavailable
            return row['dashboard']
    except StoreUnavailable:raise
    except Exception as exc:
        if getattr(exc,'sqlstate',None)=='28000':raise StoreUnauthenticated from None
        if getattr(exc,'sqlstate',None) is not None:raise StoreUnavailable from None
        raise

def set_forward_alert_policy(principal:AuthenticatedPrincipal,values:tuple)->dict[str,Any]:
    row=_run_one('SELECT trade_x.set_my_forward_alert_policy(%s,%s,%s,%s,%s,%s,%s,%s,%s) AS policy',(principal.session_hash,principal.owner_id,*values))
    if type(row) is not dict or type(row.get('policy')) is not dict:raise StoreUnavailable
    return row['policy']

def acknowledge_forward_alert(principal:AuthenticatedPrincipal,alert_id:UUID)->bool:
    row=_run_one('SELECT trade_x.ack_my_forward_alert(%s,%s,%s) AS acknowledged',(principal.session_hash,principal.owner_id,alert_id))
    if type(row) is not dict or type(row.get('acknowledged')) is not bool:raise StoreUnavailable
    return row['acknowledged']


def get_derived_research_record(principal,strategy_id,record_id,request_hash=None):
    row=_run_one('SELECT trade_x.get_my_derived_research_record(%s,%s,%s,%s,%s) AS record',(principal.session_hash,principal.owner_id,strategy_id,record_id,request_hash))
    if type(row) is not dict or 'record' not in row or (row['record'] is not None and type(row['record']) is not dict):raise StoreUnavailable
    return row['record']

def reserve_research_holdout(principal,strategy_id,version,revision,record_id,request_hash,selection_digest,kind,source,symbols,start,end):
    row=_run_one('SELECT trade_x.reserve_my_research_holdout(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) AS registration',(principal.session_hash,principal.owner_id,strategy_id,UUID(version.version_id),version.content_hash,revision,record_id,request_hash,selection_digest,kind,source,symbols,start,end,True))
    if type(row) is not dict or type(row.get('registration')) is not dict:raise StoreUnavailable
    return row['registration']

def record_derived_research(principal,strategy_id,version,revision,record_id,request_hash,kind,source,summary_digest,summary):
    from psycopg.types.json import Jsonb
    row=_run_one('SELECT trade_x.record_my_derived_research(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) AS record',(principal.session_hash,principal.owner_id,strategy_id,UUID(version.version_id),version.content_hash,revision,record_id,request_hash,kind,source,summary_digest,Jsonb(summary),True))
    if type(row) is not dict or type(row.get('record')) is not dict:raise StoreUnavailable
    return row['record']

def list_derived_research(principal,strategy_id):
    row=_run_one('SELECT trade_x.list_my_derived_research(%s,%s,%s) AS history',(principal.session_hash,principal.owner_id,strategy_id))
    if type(row) is not dict or type(row.get('history')) is not dict:raise StoreUnavailable
    return row['history']


def dispose_derived_research(principal,strategy_id,record_id,revision,action,expiry):
    row=_run_one('SELECT trade_x.dispose_my_derived_research(%s,%s,%s,%s,%s,%s,%s,true) AS retention',(principal.session_hash,principal.owner_id,strategy_id,record_id,revision,action,expiry))
    if type(row) is not dict or type(row.get('retention')) is not dict:raise StoreUnavailable
    return row['retention']


def load_context_records(principal,strategy_id,scope,source,cutoff):
    row=_run_one('SELECT trade_x.list_my_context_rank_records(%s,%s,%s,%s,%s,%s) AS records',(principal.session_hash,principal.owner_id,strategy_id,scope,source,cutoff))
    if type(row) is not dict or type(row.get('records')) is not list:raise StoreUnavailable
    return row['records']


def get_portfolio_research(principal,record_id,request_hash=None):
    row=_run_one('SELECT trade_x.get_my_portfolio_research(%s,%s,%s,%s) AS record',(principal.session_hash,principal.owner_id,record_id,request_hash))
    if type(row) is not dict or 'record' not in row or (row['record'] is not None and type(row['record']) is not dict):raise StoreUnavailable
    return row['record']


def record_portfolio_research(principal,record_id,key_digest,request_hash,summary_digest,summary):
    from psycopg.types.json import Jsonb
    row=_run_one('SELECT trade_x.record_my_portfolio_research(%s,%s,%s,%s,%s,%s,%s,true) AS outcome',(principal.session_hash,principal.owner_id,record_id,key_digest,request_hash,summary_digest,Jsonb(summary)))
    if type(row) is not dict or type(row.get('outcome')) is not dict:raise StoreUnavailable
    out=row['outcome']
    if type(out.get('record')) is not dict or type(out.get('replayed')) is not bool:raise StoreUnavailable
    return out


def list_portfolio_research(principal):
    row=_run_one('SELECT trade_x.list_my_portfolio_research(%s,%s) AS history',(principal.session_hash,principal.owner_id))
    if type(row) is not dict or type(row.get('history')) is not dict:raise StoreUnavailable
    return row['history']


def dispose_portfolio_research(principal,record_id,revision,action,expiry):
    row=_run_one('SELECT trade_x.dispose_my_portfolio_research(%s,%s,%s,%s,%s,%s,true) AS retention',(principal.session_hash,principal.owner_id,record_id,revision,action,expiry))
    if type(row) is not dict or type(row.get('retention')) is not dict:raise StoreUnavailable
    return row['retention']
