"""Pure planning and runner boundary for resumable forward windows.

This module has no provider, broker, database, or scheduler adapter. It plans one
explicit tenant/strategy/version/market/session/window unit. Deferred inputs do
not consume a checkpoint key; a later call can retry with a frozen final snapshot.
The next tranche must supply the atomic PostgreSQL checkpoint port described by
ForwardCheckpointPort.
"""
from __future__ import annotations

from dataclasses import dataclass, fields
from datetime import datetime, timezone
from enum import StrEnum
from hashlib import sha256
import json
import re
from typing import Iterable, Protocol
from uuid import NAMESPACE_URL, UUID, uuid5


_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_MARKET = re.compile(r"^[A-Z0-9][A-Z0-9._-]{0,31}$")


class PlanState(StrEnum):
    READY = "ready"
    DEFERRED = "deferred"
    EXCLUDED = "excluded"


class PlanReason(StrEnum):
    READY = "ready"
    FINALIZATION_PENDING = "finalization_pending"
    WINDOW_OPEN = "window_open"
    MISSING_DATA = "missing_data"
    FUTURE_DATA = "future_data"
    CALENDAR_GAP = "calendar_gap"
    RIGHTS_UNKNOWN = "rights_unknown"
    RIGHTS_DENIED = "rights_denied"
    VERSION_NOT_ACTIVE_AT_BOUNDARY = "version_not_active_at_boundary"
    VERSION_NO_LONGER_ACTIVE_AT_COMMIT = "version_no_longer_active_at_commit"


class CommitState(StrEnum):
    CREATED = "created"
    REPLAYED = "replayed"
    DEFERRED = "deferred"
    EXCLUDED = "excluded"
    CONFLICT = "conflict"
    VERSION_NO_LONGER_ACTIVE = "version_no_longer_active"


def _utc(value: datetime, name: str) -> datetime:
    if type(value) is not datetime or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be a timezone-aware datetime")
    return value.astimezone(timezone.utc)


def _stamp(value: datetime) -> str:
    return _utc(value, "timestamp").isoformat(timespec="microseconds").replace("+00:00", "Z")


def _digest(value: object) -> str:
    payload = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return sha256(payload.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class ForwardWork:
    """Explicit inputs for one forward window; no market data is fetched here."""

    tenant_id: str
    strategy_id: str
    version_id: str
    market: str
    session_key: str
    window_start: datetime
    window_end: datetime
    as_of: datetime
    finalize_after: datetime
    evaluated_at: datetime
    snapshot_hash: str
    captured_at: datetime | None
    latest_available_at: datetime | None
    data_present: bool
    calendar_gap: bool
    rights_state: str
    version_active_at_boundary: bool

    def __post_init__(self) -> None:
        for name in ("tenant_id", "strategy_id", "version_id"):
            value = getattr(self, name)
            try:
                normalized = str(UUID(value))
            except (TypeError, ValueError, AttributeError):
                raise ValueError(f"{name} must be a UUID") from None
            object.__setattr__(self, name, normalized)
        if type(self.market) is not str or not _MARKET.fullmatch(self.market):
            raise ValueError("market must be a canonical uppercase registry key")
        if type(self.session_key) is not str or not self.session_key or len(self.session_key) > 128:
            raise ValueError("session_key must be bounded non-empty text")
        for name in ("window_start", "window_end", "as_of", "finalize_after", "evaluated_at"):
            object.__setattr__(self, name, _utc(getattr(self, name), name))
        for name in ("captured_at", "latest_available_at"):
            value = getattr(self, name)
            if value is not None:
                object.__setattr__(self, name, _utc(value, name))
        if self.window_start >= self.window_end:
            raise ValueError("window must be non-empty")
        if self.finalize_after < self.window_end:
            raise ValueError("finalization cutoff cannot precede the window end")
        if type(self.snapshot_hash) is not str or not _SHA256.fullmatch(self.snapshot_hash):
            raise ValueError("snapshot_hash must be lowercase SHA-256 hex")
        for name in ("data_present", "calendar_gap", "version_active_at_boundary"):
            if type(getattr(self, name)) is not bool:
                raise ValueError(f"{name} must be bool")
        if type(self.rights_state) is not str or self.rights_state not in {"approved", "denied", "unknown"}:
            raise ValueError("rights_state must be approved, denied, or unknown")

    @property
    def work_key(self) -> str:
        """Stable identity excludes data revision/as-of so a window has one slot."""
        return _digest({
            "tenant_id": self.tenant_id,
            "strategy_id": self.strategy_id,
            "version_id": self.version_id,
            "market": self.market,
            "session_key": self.session_key,
            "window_start": _stamp(self.window_start),
            "window_end": _stamp(self.window_end),
        })

    @property
    def idempotency_key(self) -> str:
        return "forward:" + self.work_key

    @property
    def deterministic_run_id(self) -> str:
        # UUIDv5 makes a retried ready unit refer to the same run identity.
        return str(uuid5(NAMESPACE_URL, "trade-x-forward:" + self.work_key))

    @property
    def request_fingerprint(self) -> str:
        """Frozen data and entitlement identity used for checkpoint replay checks."""
        return _digest({
            "work_key": self.work_key,
            "as_of": _stamp(self.as_of),
            "finalize_after": _stamp(self.finalize_after),
            "snapshot_hash": self.snapshot_hash,
            "captured_at": None if self.captured_at is None else _stamp(self.captured_at),
            "latest_available_at": (
                None if self.latest_available_at is None else _stamp(self.latest_available_at)
            ),
            "data_present": self.data_present,
            "calendar_gap": self.calendar_gap,
            "rights_state": self.rights_state,
            "version_active_at_boundary": self.version_active_at_boundary,
        })


@dataclass(frozen=True, slots=True)
class ForwardPlan:
    tenant_id: str
    strategy_id: str
    version_id: str
    market: str
    session_key: str
    window_start: datetime
    window_end: datetime
    snapshot_hash: str
    version_active_at_boundary: bool
    work_key: str
    idempotency_key: str
    deterministic_run_id: str
    request_fingerprint: str
    state: PlanState
    reason: PlanReason
    as_of: datetime
    finalize_after: datetime
    evaluated_at: datetime
    captured_at: datetime | None
    latest_available_at: datetime | None
    data_present: bool
    calendar_gap: bool
    rights_state: str
    window_status: str


@dataclass(frozen=True, slots=True)
class ForwardExecutionResult:
    """Immutable, bounded result of an injected fixture-only evaluator.

    The evaluator cannot override the adapter-owned manifest or provenance.
    Canonical serialization makes retries insensitive to object key order.
    """

    work_key: str
    request_fingerprint: str
    result_json: str

    def __post_init__(self) -> None:
        from app.request_limits import STRATEGY_LAB_MAX_BODY_BYTES
        from app.strategy_lab.persistence import _check_json_input_size, canonical_json

        for name in ("work_key", "request_fingerprint"):
            value = getattr(self, name)
            if type(value) is not str or not _SHA256.fullmatch(value):
                raise ValueError(f"{name} must be lowercase SHA-256 hex")
        if type(self.result_json) is not str or len(self.result_json.encode("utf-8")) > STRATEGY_LAB_MAX_BODY_BYTES:
            raise ValueError("result JSON exceeds the supported size")
        try:
            payload = json.loads(self.result_json)
            if type(payload) is not dict:
                raise ValueError("evaluation must be an object")
            _check_json_input_size(payload)
            if canonical_json(payload) != self.result_json:
                raise ValueError("evaluation must use canonical JSON")
        except (ValueError, RecursionError, UnicodeError):
            raise ValueError("invalid bounded canonical evaluation JSON") from None

    @classmethod
    def from_plan(cls, plan: ForwardPlan, result: dict[str, object]) -> ForwardExecutionResult:
        from app.strategy_lab.persistence import _check_json_input_size, canonical_json

        if type(plan) is not ForwardPlan or plan.state is not PlanState.READY or type(result) is not dict:
            raise ValueError("a ready plan and object result are required")
        _check_json_input_size(result)
        return cls(plan.work_key, plan.request_fingerprint, canonical_json(result))

    def payload(self) -> dict[str, object]:
        # Return a fresh object, never the evaluator's mutable original.
        return json.loads(self.result_json)


@dataclass(frozen=True, slots=True)
class CheckpointResult:
    state: CommitState
    work_key: str
    run_id: str | None
    reason: PlanReason | None = None


class ForwardCheckpointPort(Protocol):
    """Contract for the persistent checkpoint boundary; this module implements no SQL store.

    commit_forward must authenticate/derive the tenant, take a strategy lock before
    checking the unique work key, replay an identical checkpoint before consulting
    the current active pointer, and reject a changed snapshot/result hash. For a new
    row it must verify the version active at window_start from promotion history,
    then recheck that it remains active at commit. A version valid at the boundary
    but replaced before commit returns VERSION_NO_LONGER_ACTIVE. The run insert and
    checkpoint insert must commit atomically. Runtime callers must not have a direct
    forward-run write path; backtests retain a separate permitted path.
    """

    @property
    def tenant_id(self) -> str:
        ...

    def active_version_id(self, strategy_id: str) -> str | None:
        ...

    def commit_forward(
        self, work: ForwardWork, plan: ForwardPlan, result: ForwardExecutionResult | None
    ) -> CheckpointResult:
        ...


def _deferred_or_excluded(
    work: ForwardWork, reason: PlanReason, *, permanent: bool
) -> ForwardPlan:
    return ForwardPlan(
        tenant_id=work.tenant_id,
        strategy_id=work.strategy_id,
        version_id=work.version_id,
        market=work.market,
        session_key=work.session_key,
        window_start=work.window_start,
        window_end=work.window_end,
        snapshot_hash=work.snapshot_hash,
        version_active_at_boundary=work.version_active_at_boundary,
        work_key=work.work_key,
        idempotency_key=work.idempotency_key,
        deterministic_run_id=work.deterministic_run_id,
        request_fingerprint=work.request_fingerprint,
        state=PlanState.EXCLUDED if permanent else PlanState.DEFERRED,
        reason=reason,
        as_of=work.as_of,
        finalize_after=work.finalize_after,
        evaluated_at=work.evaluated_at,
        captured_at=work.captured_at,
        latest_available_at=work.latest_available_at,
        data_present=work.data_present,
        calendar_gap=work.calendar_gap,
        rights_state=work.rights_state,
        window_status="closed" if work.evaluated_at >= work.window_end else "open",
    )


def plan_forward_work(work: ForwardWork) -> ForwardPlan:
    """Plan one unit without writing checkpoints or claiming that data is persisted."""
    if type(work) is not ForwardWork:
        raise ValueError("work must be ForwardWork")
    if work.evaluated_at < work.window_end:
        return _deferred_or_excluded(work, PlanReason.WINDOW_OPEN, permanent=False)
    if work.as_of > work.evaluated_at:
        # A future as-of claim is never final; wait for the caller's clock to reach it.
        return _deferred_or_excluded(work, PlanReason.FUTURE_DATA, permanent=False)
    if not work.version_active_at_boundary:
        return _deferred_or_excluded(
            work, PlanReason.VERSION_NOT_ACTIVE_AT_BOUNDARY, permanent=True
        )
    reason: PlanReason | None = None
    if not work.data_present or work.captured_at is None or work.latest_available_at is None:
        reason = PlanReason.MISSING_DATA
    elif (
        work.captured_at > work.as_of
        or work.latest_available_at > work.as_of
        or work.latest_available_at > work.captured_at
    ):
        reason = PlanReason.FUTURE_DATA
    elif work.calendar_gap:
        reason = PlanReason.CALENDAR_GAP
    elif work.rights_state == "unknown":
        reason = PlanReason.RIGHTS_UNKNOWN
    elif work.rights_state == "denied":
        reason = PlanReason.RIGHTS_DENIED

    finalized = work.evaluated_at >= work.finalize_after and work.as_of >= work.finalize_after
    if reason is not None:
        # Until both the declared source cutoff and the caller's observation time
        # reach finalization, these outcomes remain retryable and consume no key.
        return _deferred_or_excluded(work, reason, permanent=finalized)
    if not finalized:
        return _deferred_or_excluded(
            work, PlanReason.FINALIZATION_PENDING, permanent=False
        )
    return ForwardPlan(
        tenant_id=work.tenant_id,
        strategy_id=work.strategy_id,
        version_id=work.version_id,
        market=work.market,
        session_key=work.session_key,
        window_start=work.window_start,
        window_end=work.window_end,
        snapshot_hash=work.snapshot_hash,
        version_active_at_boundary=work.version_active_at_boundary,
        work_key=work.work_key,
        idempotency_key=work.idempotency_key,
        deterministic_run_id=work.deterministic_run_id,
        request_fingerprint=work.request_fingerprint,
        state=PlanState.READY,
        reason=PlanReason.READY,
        as_of=work.as_of,
        finalize_after=work.finalize_after,
        evaluated_at=work.evaluated_at,
        captured_at=work.captured_at,
        latest_available_at=work.latest_available_at,
        data_present=work.data_present,
        calendar_gap=work.calendar_gap,
        rights_state=work.rights_state,
        window_status="closed",
    )


def plan_forward_batch(work_items: Iterable[ForwardWork]) -> tuple[ForwardPlan, ...]:
    """Return order-independent plans and reject duplicate unit identities."""
    items = tuple(work_items)
    if any(type(item) is not ForwardWork for item in items):
        raise ValueError("batch must contain ForwardWork values")
    keys = [item.work_key for item in items]
    if len(keys) != len(set(keys)):
        raise ValueError("batch contains duplicate forward work keys")
    return tuple(sorted((plan_forward_work(item) for item in items), key=lambda item: item.work_key))


def validated_forward_plan(work: ForwardWork, plan: ForwardPlan) -> ForwardPlan:
    """Reject noncanonical field types even where Python equality coerces them."""
    canonical = plan_forward_work(work)
    if type(plan) is not ForwardPlan or plan != canonical or any(
        type(getattr(plan, field.name)) is not type(getattr(canonical, field.name))
        for field in fields(ForwardPlan)
    ):
        raise ValueError("plan does not match canonical work")
    return canonical
