"""Bounded, synchronous fixture-only forward batch; explicit invocation only.

The caller injects locally-authorized synthetic snapshots and a deterministic
executor. No provider, network, broker, timer, job or HTTP route is wired here.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from itertools import islice
import re
from typing import Callable, Iterable

from app import database
from app.strategy_lab.core import Bar
from app.strategy_lab.forward import (
    CheckpointResult, CommitState, ForwardCheckpointPort, ForwardExecutionResult,
    ForwardPlan, ForwardWork, PlanState, _utc, plan_forward_work, validated_forward_plan,
)
from app.strategy_lab.persistence import content_digest


MAX_FORWARD_BATCH = 32
MAX_FIXTURE_BARS = 2048


@dataclass(frozen=True, slots=True)
class ForwardFixture:
    """Immutable authorized LOCAL fixture, not evidence of live/source rights.

    Lookback bars may predate the run window. The evaluator is never given a
    bar closing after the run window, or one unavailable at the frozen cutoff.
    """
    fixture_id: str
    market: str
    bars: tuple[Bar, ...]

    def __post_init__(self) -> None:
        if type(self.fixture_id) is not str or not re.fullmatch(r"trade-x:fixture:[A-Za-z0-9._:-]{1,100}", self.fixture_id):
            raise ValueError("a declared local synthetic fixture identifier is required")
        if type(self.market) is not str or not re.fullmatch(r"[A-Z0-9][A-Z0-9._-]{0,31}", self.market):
            raise ValueError("fixture market must be canonical")
        if type(self.bars) is not tuple or not 1 <= len(self.bars) <= MAX_FIXTURE_BARS:
            raise ValueError("fixture bar count is outside bounds")
        if any(type(bar) is not Bar or len(bar.symbol) > 128 for bar in self.bars):
            raise ValueError("fixture bars must be bounded normalized Bar values")
        bars = tuple(sorted(self.bars, key=lambda bar: (bar.symbol, bar.bar_start, bar.bar_end)))
        for previous, current in zip(bars, bars[1:]):
            if previous.symbol == current.symbol and previous.bar_end > current.bar_start:
                raise ValueError("duplicate or overlapping fixture bars")
        object.__setattr__(self, "bars", bars)

    @property
    def snapshot_hash(self) -> str:
        return content_digest({"fixture_id": self.fixture_id, "market": self.market, "bars": self.bars})

    def validate_for(self, work: ForwardWork) -> None:
        if (self.market != work.market or self.snapshot_hash != work.snapshot_hash
            or work.captured_at is None or work.latest_available_at is None
            or max(bar.available_at for bar in self.bars) != work.latest_available_at):
            raise ValueError("fixture does not match the frozen work snapshot")
        if (any(bar.bar_end > work.window_end or bar.available_at > work.captured_at
                or bar.available_at > work.as_of for bar in self.bars)
            or not any(bar.bar_end > work.window_start for bar in self.bars)):
            raise ValueError("fixture has out-of-window or future data")


@dataclass(frozen=True, slots=True)
class ForwardCandidate:
    work: ForwardWork
    fixture: ForwardFixture | None = None

    def __post_init__(self) -> None:
        if type(self.work) is not ForwardWork or (self.fixture is not None and type(self.fixture) is not ForwardFixture):
            raise ValueError("candidate requires typed work and optional local fixture")


class BatchState(StrEnum):
    CHECKPOINT = "checkpoint"
    NOT_SELECTED = "not_selected"
    INVALID_INPUT = "invalid_input"
    NOT_AUTHORIZED = "not_authorized"
    RETRY = "retry"


@dataclass(frozen=True, slots=True)
class ForwardBatchItem:
    work_key: str
    state: BatchState
    checkpoint: CheckpointResult | None = None
    failure_stage: str | None = None

    @property
    def retryable(self) -> bool:
        return self.state is BatchState.RETRY or (
            self.checkpoint is not None and self.checkpoint.state is CommitState.DEFERRED
        )


Executor = Callable[[ForwardPlan, ForwardFixture], ForwardExecutionResult]
Planner = Callable[[ForwardWork], ForwardPlan]


def _failure(work: ForwardWork, stage: str, exc: Exception) -> ForwardBatchItem:
    if isinstance(exc, (database.StoreUnauthenticated, database.StoreNotFound)):
        state = BatchState.NOT_AUTHORIZED
    elif isinstance(exc, (database.StoreInvalidInput, ValueError, TypeError)):
        state = BatchState.INVALID_INPUT
    else:
        # Never expose credentials, raw provider/database messages or payloads.
        state = BatchState.RETRY
    return ForwardBatchItem(work.work_key, state, failure_stage=stage)


def run_forward_once(
    candidates: Iterable[ForwardCandidate], *, store: ForwardCheckpointPort,
    observed_at: datetime, executor: Executor,
    planner: Planner = plan_forward_work, limit: int = MAX_FORWARD_BATCH,
) -> tuple[ForwardBatchItem, ...]:
    """Run at most one explicit, bounded batch for a single authenticated owner.

    Sample the current selected version once per strategy through the scoped
    port; process only matching work. SQL rechecks historical boundary/current
    selection in its atomic commit and can replay a checkpoint after promotion.
    A later invocation selects only the then-active version; old versions have
    no new execution in a batch. No automatic retry is performed here.
    """
    now = _utc(observed_at, "observed_at")
    if type(limit) is not int or not 1 <= limit <= MAX_FORWARD_BATCH:
        raise ValueError("forward batch limit is outside bounds")
    items = tuple(islice(iter(candidates), limit + 1))
    if len(items) > limit:
        raise ValueError("forward batch exceeds limit; partition explicitly")
    if any(type(item) is not ForwardCandidate for item in items):
        raise ValueError("typed candidates required")
    if any(item.work.tenant_id != store.tenant_id for item in items):
        raise database.StoreUnauthenticated
    keys = [item.work.work_key for item in items]
    if len(keys) != len(set(keys)):
        raise ValueError("duplicate work keys in forward batch")
    outcomes: list[ForwardBatchItem] = []
    # Cache one owner-scoped selection (or read failure) per strategy in this
    # invocation. This cannot create multiple active versions for one strategy.
    selection: dict[str, str | None | Exception] = {}
    for item in sorted(items, key=lambda candidate: candidate.work.work_key):
        work = item.work
        if work.evaluated_at > now:
            outcomes.append(ForwardBatchItem(work.work_key, BatchState.INVALID_INPUT, failure_stage="clock"))
            continue
        if work.strategy_id not in selection:
            try:
                selection[work.strategy_id] = store.active_version_id(work.strategy_id)
            except Exception as exc:
                selection[work.strategy_id] = exc
        active = selection[work.strategy_id]
        if isinstance(active, Exception):
            outcomes.append(_failure(work, "selection", active))
            continue
        if active != work.version_id:
            outcomes.append(ForwardBatchItem(work.work_key, BatchState.NOT_SELECTED))
            continue
        try:
            plan = validated_forward_plan(work, planner(work))
        except Exception as exc:
            outcomes.append(_failure(work, "planning", exc))
            continue
        result = None
        if plan.state is PlanState.READY:
            try:
                if item.fixture is None:
                    raise ValueError("ready work requires authorized local fixture")
                item.fixture.validate_for(work)
            except Exception as exc:
                outcomes.append(_failure(work, "fixture", exc))
                continue
            try:
                result = executor(plan, item.fixture)
                if (type(result) is not ForwardExecutionResult
                    or result.work_key != work.work_key
                    or result.request_fingerprint != work.request_fingerprint):
                    raise ValueError("executor result does not match frozen work")
            except Exception as exc:
                outcomes.append(_failure(work, "execution", exc))
                continue
        try:
            checkpoint = store.commit_forward(work, plan, result)
            if (type(checkpoint) is not CheckpointResult or checkpoint.work_key != work.work_key
                or type(checkpoint.state) is not CommitState
                or (checkpoint.state in (CommitState.CREATED, CommitState.REPLAYED)
                    and (plan.state is not PlanState.READY or checkpoint.run_id != work.deterministic_run_id))):
                raise database.StoreUnavailable
            outcomes.append(ForwardBatchItem(work.work_key, BatchState.CHECKPOINT, checkpoint))
        except Exception as exc:
            outcomes.append(_failure(work, "commit", exc))
    return tuple(outcomes)
