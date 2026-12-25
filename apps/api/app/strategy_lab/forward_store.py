"""Owner-bound typed checkpoint adapter; no route, provider or scheduler."""
from __future__ import annotations

from uuid import UUID

from app import database
from app.auth_boundary import AuthenticatedPrincipal
from app.strategy_lab.forward import (
    CheckpointResult, CommitState, ForwardExecutionResult, ForwardPlan,
    ForwardWork, PlanReason, PlanState, validated_forward_plan,
)


class PostgresForwardCheckpointPort:
    """Use the trusted internal principal; 0008 authenticates it again in SQL.

    This port does not widen any database permissions. Non-ready plans call
    the same authenticated boundary with empty JSON and never consume a key.
    SQL alone decides replay versus races with a strategy promotion.
    """

    def __init__(self, principal: AuthenticatedPrincipal) -> None:
        if type(principal) is not AuthenticatedPrincipal or type(principal.owner_id) is not UUID:
            raise database.StoreUnauthenticated
        self._principal = principal

    @property
    def tenant_id(self) -> str:
        return str(self._principal.owner_id)

    def active_version_id(self, strategy_id: str) -> str | None:
        try:
            if type(strategy_id) is not str or str(UUID(strategy_id)) != strategy_id:
                raise ValueError
            identifier = UUID(strategy_id)
        except (ValueError, TypeError, AttributeError):
            raise database.StoreInvalidInput from None
        row = database.get_strategy_detail(self._principal, identifier)
        if row is None:
            raise database.StoreNotFound
        active = row.get("active_version_id")
        if row.get("id") != identifier or "active_version_id" not in row or (active is not None and type(active) is not UUID):
            raise database.StoreUnavailable
        return None if active is None else str(active)

    def commit_forward(
        self, work: ForwardWork, plan: ForwardPlan, result: ForwardExecutionResult | None
    ) -> CheckpointResult:
        if type(work) is not ForwardWork or type(plan) is not ForwardPlan:
            raise database.StoreInvalidInput
        if work.tenant_id != self.tenant_id or plan.tenant_id != self.tenant_id:
            raise database.StoreUnauthenticated
        try:
            plan = validated_forward_plan(work, plan)
        except ValueError:
            raise database.StoreInvalidInput from None
        if plan.state is PlanState.READY:
            if (type(result) is not ForwardExecutionResult
                or result.work_key != plan.work_key
                or result.request_fingerprint != plan.request_fingerprint):
                raise database.StoreInvalidInput
            manifest = {
                "run_kind": "forward", "simulation_only": True, "synthetic": True,
                "work_key": plan.work_key, "request_fingerprint": plan.request_fingerprint,
                "snapshot_hash": plan.snapshot_hash, "market": plan.market,
                "session_key": plan.session_key,
                "window_start": plan.window_start.isoformat(),
                "window_end": plan.window_end.isoformat(), "as_of": plan.as_of.isoformat(),
            }
            payload = {"simulation_only": True, "synthetic": True, "evaluation": result.payload()}
            provenance = {"simulation_only": True, "synthetic": True,
                          "provider_verified": False, "rights_scope": "local_fixture_only"}
        else:
            if result is not None:
                raise database.StoreInvalidInput
            manifest, payload, provenance = {}, {}, {}
        try:
            row = database.commit_forward_checkpoint(
                self._principal, work, plan, manifest, payload, provenance
            )
        except database.StoreRevisionConflict:
            return CheckpointResult(CommitState.CONFLICT, plan.work_key, None)
        return _decode_outcome(plan, row)


def _decode_outcome(plan: ForwardPlan, row: dict | None) -> CheckpointResult:
    # Unexpected database responses fail closed rather than report success.
    try:
        if type(row) is not dict or type(row["replayed"]) is not bool:
            raise ValueError
        state = CommitState(row["outcome_state"])
        reason = PlanReason(row["outcome_reason"])
        run_id = row["run_id"]
        replayed = row["replayed"]
        if state in (CommitState.CREATED, CommitState.REPLAYED):
            if (plan.state is not PlanState.READY or reason is not PlanReason.READY
                or type(run_id) is not UUID or str(run_id) != plan.deterministic_run_id
                or replayed != (state is CommitState.REPLAYED)):
                raise ValueError
            return CheckpointResult(state, plan.work_key, str(run_id), reason)
        if run_id is not None or replayed or reason is PlanReason.READY:
            raise ValueError
        if plan.state is not PlanState.READY:
            expected = (CommitState.DEFERRED if plan.state is PlanState.DEFERRED
                        else CommitState.EXCLUDED)
            if state is not expected or reason is not plan.reason:
                raise ValueError
        elif state is CommitState.DEFERRED:
            if reason not in (PlanReason.WINDOW_OPEN, PlanReason.FINALIZATION_PENDING):
                raise ValueError
        elif state is CommitState.EXCLUDED:
            if reason not in (PlanReason.FUTURE_DATA, PlanReason.MISSING_DATA,
                              PlanReason.CALENDAR_GAP, PlanReason.RIGHTS_UNKNOWN,
                              PlanReason.RIGHTS_DENIED, PlanReason.VERSION_NOT_ACTIVE_AT_BOUNDARY):
                raise ValueError
        elif state is CommitState.VERSION_NO_LONGER_ACTIVE:
            if reason is not PlanReason.VERSION_NO_LONGER_ACTIVE_AT_COMMIT:
                raise ValueError
        else:
            raise ValueError
        return CheckpointResult(state, plan.work_key, None, reason)
    except (ValueError, KeyError, TypeError):
        raise database.StoreUnavailable from None
