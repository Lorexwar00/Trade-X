from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import (
    Context, Decimal, DivisionByZero, InvalidOperation, Overflow,
    ROUND_HALF_EVEN, localcontext,
)
from fractions import Fraction
import hashlib
import json
import random
from statistics import mean as _statistics_mean, stdev as _statistics_stdev
from typing import Literal, Mapping, Sequence

from app.strategy_lab.core import Bar, CostModel, Rule, Signal, StrategyVersion, evaluate
from app.strategy_lab.filter_pipeline import PipelineTrace, Verdict, evaluate_pipeline, Operator


D = Decimal
_BPS = D("10000")
_DECIMAL_CONTEXT = Context(prec=34, rounding=ROUND_HALF_EVEN)
_DECIMAL_CONTEXT.traps[InvalidOperation] = True
_DECIMAL_CONTEXT.traps[DivisionByZero] = True
_DECIMAL_CONTEXT.traps[Overflow] = True


def _utc(value: datetime) -> datetime:
    if type(value) is not datetime or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamp must be a timezone-aware datetime")
    return value.astimezone(timezone.utc)


def _decimal(value: object, name: str) -> Decimal:
    # Integers are exact; bool and float are rejected even though bool is an int.
    if type(value) is Decimal:
        result = value
    elif type(value) is int or type(value) is str:
        try:
            result = D(value)
        except (InvalidOperation, ValueError) as exc:
            raise ValueError(f"{name} must be a finite decimal") from exc
    else:
        raise ValueError(f"{name} must be Decimal, integer, or decimal text")
    if not result.is_finite():
        raise ValueError(f"{name} must be finite")
    return result


def _jsonable(value: object) -> object:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime):
        return _utc(value).isoformat()
    if isinstance(value, timedelta):
        return value.total_seconds()
    if isinstance(value, tuple):
        return [_jsonable(item) for item in value]
    if isinstance(value, dict):
        return {
            str(key): _jsonable(item)
            for key, item in sorted(value.items(), key=lambda pair: str(pair[0]))
        }
    return value


def cost_model_hash(model: CostModel) -> str:
    fields = (
        model.buy_slippage_bps, model.sell_slippage_bps,
        model.commission_per_unit, model.commission_bps,
    )
    normalized: list[str | None] = []
    for index, value in enumerate(fields):
        name = ("buy slippage", "sell slippage", "commission per unit", "commission bps")[index]
        if value is None:
            normalized.append(None)
            continue
        amount = _decimal(value, name)
        if amount < 0:
            raise ValueError(f"{name} must be non-negative")
        normalized.append(str(amount))
    if type(model.version) is not str or not model.version:
        raise ValueError("cost model version is required")
    raw = json.dumps(
        {"version": model.version, "values": normalized},
        sort_keys=True, separators=(",", ":"),
    ).encode()
    return hashlib.sha256(raw).hexdigest()


def _validate_bar(bar: Bar, expected_interval: timedelta) -> None:
    # MarketBar subclasses Bar, so exact type equality is intentionally avoided.
    if not isinstance(bar, Bar):
        raise ValueError("dataset entries must be Bar instances")
    if type(bar.symbol) is not str or not bar.symbol.strip():
        raise ValueError("bar symbol is required")
    for name in ("bar_start", "bar_end", "available_at"):
        _utc(getattr(bar, name))
    if bar.bar_end <= bar.bar_start or bar.available_at < bar.bar_end:
        raise ValueError("invalid bar timestamps")
    if bar.bar_end - bar.bar_start != expected_interval:
        raise ValueError("bar interval differs from the frozen run cadence")
    for name in ("open", "high", "low", "close"):
        value = getattr(bar, name)
        # Bar's core constructor normalizes some raw values. This validates the
        # stored representation but cannot recover the input's original type.
        if type(value) is not Decimal or not value.is_finite() or value <= 0:
            raise ValueError(f"bar {name} must be a positive finite Decimal")
    if bar.volume is not None and (type(bar.volume) is not int or bar.volume < 0):
        raise ValueError("bar volume must be a non-negative integer or None")
    if bar.low > min(bar.open, bar.close) or bar.high < max(bar.open, bar.close):
        raise ValueError("inconsistent OHLC")


@dataclass(frozen=True, slots=True)
class CalendarGap:
    symbol: str
    previous_bar_end: datetime
    next_bar_start: datetime

    def __post_init__(self) -> None:
        if type(self.symbol) is not str or not self.symbol.strip():
            raise ValueError("calendar gap symbol is required")
        object.__setattr__(self, "previous_bar_end", _utc(self.previous_bar_end))
        object.__setattr__(self, "next_bar_start", _utc(self.next_bar_start))
        if self.previous_bar_end >= self.next_bar_start:
            raise ValueError("calendar gap bounds must be increasing")


@dataclass(frozen=True, slots=True)
class TradeSpec:
    direction: Literal["long", "short"]
    quantity: Decimal
    stop_distance: Decimal
    target_distance: Decimal

    def __post_init__(self) -> None:
        if self.direction not in {"long", "short"}:
            raise ValueError("direction must be long or short")
        for name in ("quantity", "stop_distance", "target_distance"):
            amount = _decimal(getattr(self, name), name)
            if amount <= 0:
                raise ValueError(f"{name} must be positive")
            object.__setattr__(self, name, amount)


@dataclass(frozen=True, slots=True)
class ExecutionPolicy:
    # Open fills cannot use the completed bar's future total volume. The explicit
    # assumption below means the requested quantity is fully filled at that open.
    spread_bps: Decimal | None
    max_volume_participation: Decimal | None
    max_entry_gap_bps: Decimal | None
    open_fill_assumption: Literal["quantity_fully_filled"] | None = None

    def __post_init__(self) -> None:
        for name in ("spread_bps", "max_volume_participation", "max_entry_gap_bps"):
            value = getattr(self, name)
            if value is None:
                continue
            amount = _decimal(value, name)
            if amount < 0:
                raise ValueError(f"{name} must be non-negative")
            object.__setattr__(self, name, amount)
        if (
            self.max_volume_participation is not None
            and self.max_volume_participation > 1
        ):
            raise ValueError("volume participation cannot exceed 1")
        if self.open_fill_assumption is not None and (
            type(self.open_fill_assumption) is not str
            or self.open_fill_assumption != "quantity_fully_filled"
        ):
            raise ValueError("unsupported open fill liquidity assumption")


@dataclass(frozen=True, slots=True)
class RunManifest:
    run_id: str
    run_kind: Literal["backtest", "forward"]
    strategy_version_id: str
    strategy_version_hash: str
    requested_start: datetime
    requested_end: datetime
    as_of: datetime
    expected_interval: timedelta
    dataset_revisions: tuple[tuple[str, str], ...]
    dataset_snapshot_hash: str
    calendar_version: str
    calendar_gaps: tuple[CalendarGap, ...]
    cost_model_version: str
    cost_model_hash: str
    execution_policy: ExecutionPolicy
    trade_spec: TradeSpec
    expected_next_opens: tuple[tuple[str, datetime, datetime], ...]
    freeze_at: datetime | None = None

    def __post_init__(self) -> None:
        for name in ("requested_start", "requested_end", "as_of"):
            object.__setattr__(self, name, _utc(getattr(self, name)))
        if self.freeze_at is not None:
            object.__setattr__(self, "freeze_at", _utc(self.freeze_at))
        if self.run_kind not in {"backtest", "forward"}:
            raise ValueError("unsupported run kind")
        if self.requested_start >= self.requested_end:
            raise ValueError("requested interval must be non-empty")
        if self.as_of < self.requested_end:
            raise ValueError("as_of must cover the requested interval")
        if type(self.expected_interval) is not timedelta or self.expected_interval <= timedelta(0):
            raise ValueError("expected interval must be a positive timedelta")
        for name in (
            "run_id", "strategy_version_id", "strategy_version_hash",
            "dataset_snapshot_hash", "calendar_version", "cost_model_version", "cost_model_hash",
        ):
            if type(getattr(self, name)) is not str or not getattr(self, name):
                raise ValueError(f"{name} is required")
        if type(self.dataset_revisions) is not tuple:
            raise ValueError("dataset revisions must be immutable")
        if any(
            type(item) is not tuple or len(item) != 2
            or type(item[0]) is not str or not item[0]
            or type(item[1]) is not str or not item[1]
            for item in self.dataset_revisions
        ):
            raise ValueError("dataset revisions must contain immutable string pairs")
        if (
            tuple(sorted(self.dataset_revisions)) != self.dataset_revisions
            or len(set(self.dataset_revisions)) != len(self.dataset_revisions)
        ):
            raise ValueError("dataset revisions must be sorted and unique")
        if (
            len(self.dataset_snapshot_hash) != 64
            or any(character not in "0123456789abcdef" for character in self.dataset_snapshot_hash)
        ):
            raise ValueError("dataset snapshot hash must be lowercase SHA-256 hex")
        if type(self.calendar_gaps) is not tuple:
            raise ValueError("calendar gaps must be immutable")
        if any(type(gap) is not CalendarGap for gap in self.calendar_gaps):
            raise ValueError("calendar gaps must contain CalendarGap values")
        gap_keys = tuple(
            (gap.symbol, gap.previous_bar_end, gap.next_bar_start)
            for gap in self.calendar_gaps
        )
        if tuple(sorted(gap_keys)) != gap_keys or len(set(gap_keys)) != len(gap_keys):
            raise ValueError("calendar gaps must be sorted and unique")
        if type(self.execution_policy) is not ExecutionPolicy or type(self.trade_spec) is not TradeSpec:
            raise ValueError("execution policy and trade spec must be immutable declared values")
        if type(self.expected_next_opens) is not tuple:
            raise ValueError("expected next opens must be immutable")
        normalized_next: list[tuple[str, datetime, datetime]] = []
        for item in self.expected_next_opens:
            if type(item) is not tuple or len(item) != 3:
                raise ValueError("expected next opens must be immutable triples")
            symbol, signal_end, open_start = item
            if type(symbol) is not str or not symbol.strip():
                raise ValueError("expected next-open symbol is required")
            signal_end = _utc(signal_end)
            open_start = _utc(open_start)
            if open_start < signal_end:
                raise ValueError("expected next open cannot precede the signal close")
            normalized_next.append((symbol, signal_end, open_start))
        frozen_next = tuple(normalized_next)
        next_keys = tuple((item[0], item[1]) for item in frozen_next)
        if (
            tuple(sorted(frozen_next)) != frozen_next
            or len(set(next_keys)) != len(next_keys)
        ):
            raise ValueError("expected next opens must be sorted and unique")
        object.__setattr__(self, "expected_next_opens", frozen_next)
        gap_lookup = set(gap_keys)
        if any(
            open_start > signal_end
            and (symbol, signal_end, open_start) not in gap_lookup
            for symbol, signal_end, open_start in frozen_next
        ):
            raise ValueError("non-contiguous expected next opens require a calendar gap")
        if self.run_kind == "forward" and self.freeze_at is None:
            raise ValueError("forward run requires freeze_at")

    @property
    def manifest_hash(self) -> str:
        policy = self.execution_policy
        spec = self.trade_spec
        payload = {
            "run_id": self.run_id,
            "run_kind": self.run_kind,
            "strategy_version_id": self.strategy_version_id,
            "strategy_version_hash": self.strategy_version_hash,
            "requested_start": self.requested_start,
            "requested_end": self.requested_end,
            "as_of": self.as_of,
            "expected_interval": self.expected_interval,
            "dataset_revisions": self.dataset_revisions,
            "dataset_snapshot_hash": self.dataset_snapshot_hash,
            "calendar_version": self.calendar_version,
            "calendar_gaps": tuple(
                (gap.symbol, gap.previous_bar_end, gap.next_bar_start)
                for gap in self.calendar_gaps
            ),
            "cost_model_version": self.cost_model_version,
            "cost_model_hash": self.cost_model_hash,
            "execution_policy": (
                policy.spread_bps,
                policy.max_volume_participation,
                policy.max_entry_gap_bps,
                policy.open_fill_assumption,
            ),
            "expected_next_opens": self.expected_next_opens,
            "trade_spec": (
                spec.direction, spec.quantity, spec.stop_distance, spec.target_distance,
            ),
            "freeze_at": self.freeze_at,
        }
        raw = json.dumps(
            _jsonable(payload), sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode()
        return hashlib.sha256(raw).hexdigest()


@dataclass(frozen=True, slots=True)
class SimulatedFill:
    symbol: str
    phase: Literal["entry", "exit"]
    side: Literal["buy", "sell"]
    quantity: Decimal
    reference_price: Decimal
    spread_adjusted_reference: Decimal
    fill_price: Decimal
    commission: Decimal
    fill_time: datetime
    fill_bar_end: datetime
    gap_bps: Decimal
    timing: Literal["next_open", "bar_available"]


@dataclass(frozen=True, slots=True)
class ClosedCycle:
    symbol: str
    direction: Literal["long", "short"]
    entry: SimulatedFill
    exit: SimulatedFill
    stop_price: Decimal
    target_price: Decimal
    gross_pnl: Decimal
    net_pnl: Decimal
    exit_reason: Literal["stop", "target"]


@dataclass(frozen=True, slots=True)
class OpenCycle:
    symbol: str
    direction: Literal["long", "short"]
    entry: SimulatedFill
    stop_price: Decimal
    target_price: Decimal
    reason: str


@dataclass(frozen=True, slots=True)
class SkippedSignal:
    symbol: str
    signal_bar_end: datetime
    reason: str


@dataclass(frozen=True, slots=True)
class EvaluationResult:
    run_id: str
    manifest_hash: str
    closed_cycles: tuple[ClosedCycle, ...]
    open_cycles: tuple[OpenCycle, ...]
    skipped: tuple[SkippedSignal, ...]
    simulated_ledger_only: bool = True
    limitations: tuple[str, ...] = (
        "in-memory only",
        "no account ledger or provider access",
        "no FX, tick/lot, portfolio cash, or MTM accounting",
        "OHLC stop/target ambiguity resolves stop-first",
    )


@dataclass(frozen=True, slots=True)
class PipelineEvaluationResult(EvaluationResult):
    """Extra diagnostics only for the new pipeline family; legacy result shape is unchanged."""
    filter_traces: tuple[PipelineTrace, ...] = ()
    filter_busy_skipped_count: int = 0


def _validate_cost_model(model: CostModel) -> None:
    if not isinstance(model, CostModel):
        raise ValueError("cost model must be a CostModel")
    if type(model.version) is not str or not model.version:
        raise ValueError("cost model version is required")
    for name in (
        "buy_slippage_bps", "sell_slippage_bps",
        "commission_per_unit", "commission_bps",
    ):
        value = getattr(model, name)
        if value is None:
            continue
        amount = _decimal(value, name)
        if amount < 0:
            raise ValueError(f"{name} must be non-negative")


def _version_params(version: StrategyVersion) -> dict[str, object]:
    result: dict[str, object] = {}
    integer_keys = {
        "lookback", "period", "range_minutes", "bar_minutes", "min_volume",
        "impulse_bars", "flag_bars",
    }
    decimal_keys = {
        "oversold", "min_impulse_pct", "max_retrace_pct",
        "max_flag_volume_ratio", "breakout_volume_multiple",
    }
    datetime_keys = {"session_open", "session_end"}
    for key, value in version.parameters:
        if type(value) is not str:
            raise ValueError("version parameters must be canonical strings")
        if key in integer_keys:
            parsed = int(value)
            if str(parsed) != value:
                raise ValueError(f"{key} must be a canonical integer")
            result[key] = parsed
        elif key in decimal_keys:
            result[key] = _decimal(value, key)
        elif key in datetime_keys:
            result[key] = datetime.fromisoformat(value.replace("Z", "+00:00"))
        else:
            raise ValueError(f"unsupported strategy parameter: {key}")
    return result


def deduplicate_bars(
    bars: Sequence[Bar], *, expected_interval: timedelta,
) -> tuple[Bar, ...]:
    if not isinstance(bars, (list, tuple)):
        raise ValueError("bars must be a list or tuple")
    if type(expected_interval) is not timedelta or expected_interval <= timedelta(0):
        raise ValueError("expected interval must be positive")
    by_key: dict[tuple[str, datetime], Bar] = {}
    for item in bars:
        _validate_bar(item, expected_interval)
        key = (item.symbol, item.bar_end)
        previous = by_key.get(key)
        if previous is not None and previous != item:
            raise ValueError(f"conflicting duplicate bar: {key}")
        by_key[key] = item

    ordered = sorted(by_key.values(), key=lambda item: (item.symbol, item.bar_end))
    previous_by_symbol: dict[str, Bar] = {}
    for item in ordered:
        previous = previous_by_symbol.get(item.symbol)
        if previous is not None and item.bar_start < previous.bar_end:
            raise ValueError("overlapping bars")
        previous_by_symbol[item.symbol] = item
    return tuple(sorted(ordered, key=lambda item: (item.bar_end, item.symbol)))


def dataset_snapshot_hash(
    bars: Sequence[Bar], *, as_of: datetime, expected_interval: timedelta,
) -> str:
    """Hash the validated, point-in-time bar snapshot used by an evaluation."""
    if not isinstance(bars, (list, tuple)):
        raise ValueError("bars must be a list or tuple")
    cutoff = _utc(as_of)
    visible = tuple(item for item in bars if _utc(item.available_at) <= cutoff)
    ordered = deduplicate_bars(visible, expected_interval=expected_interval)
    records: list[dict[str, object]] = []
    for item in ordered:
        record: dict[str, object] = {
            "symbol": item.symbol,
            "bar_start": _utc(item.bar_start).isoformat(),
            "bar_end": _utc(item.bar_end).isoformat(),
            "available_at": _utc(item.available_at).isoformat(),
            "open": str(item.open),
            "high": str(item.high),
            "low": str(item.low),
            "close": str(item.close),
            "volume": item.volume,
        }
        provenance = getattr(item, "provenance", None)
        if provenance is not None:
            record["provenance"] = {
                name: getattr(getattr(provenance, name), "value",
                              getattr(provenance, name, None))
                for name in ("source_id", "origin", "verification", "rights", "live")
            }
        for name in ("instrument_id", "mic", "interval", "feed", "adjustment"):
            if hasattr(item, name):
                value = getattr(item, name)
                if isinstance(value, timedelta):
                    value = value.total_seconds()
                else:
                    value = getattr(value, "value", value)
                record[name] = value
        records.append(record)
    raw = json.dumps(
        records, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode()
    return hashlib.sha256(raw).hexdigest()


def _fill(
    *,
    symbol: str,
    phase: Literal["entry", "exit"],
    side: Literal["buy", "sell"],
    bar: Bar,
    reference: Decimal,
    gap_reference: Decimal,
    quantity: Decimal,
    policy: ExecutionPolicy,
    cost_model: CostModel,
    timing: Literal["next_open", "bar_available"],
) -> tuple[SimulatedFill | None, str | None]:
    reference = _decimal(reference, "fill reference")
    gap_reference = _decimal(gap_reference, "gap reference")
    quantity = _decimal(quantity, "quantity")
    if reference <= 0 or gap_reference <= 0 or quantity <= 0:
        raise ValueError("fill inputs must be positive")
    if policy.spread_bps is None:
        return None, "spread_unmodeled"
    if timing == "next_open":
        if policy.open_fill_assumption != "quantity_fully_filled":
            return None, "open_liquidity_assumption_unmodeled"
    else:
        if policy.max_volume_participation is None:
            return None, "liquidity_unmodeled"
        if bar.volume is None:
            return None, "volume_unavailable"
        with localcontext(_DECIMAL_CONTEXT):
            if bar.volume == 0 or quantity > D(bar.volume) * policy.max_volume_participation:
                return None, "liquidity_limit"

    with localcontext(_DECIMAL_CONTEXT):
        gap_bps = abs((reference - gap_reference) / gap_reference * _BPS)
        if phase == "entry" and (
            policy.max_entry_gap_bps is None
            or gap_bps > policy.max_entry_gap_bps
        ):
            return None, "entry_gap_unmodeled_or_limit"

        direction = D("1") if side == "buy" else D("-1")
        spread_adjusted = reference + direction * reference * policy.spread_bps / (D("2") * _BPS)
        # CostModel.apply uses a nested localcontext. The safe context above
        # prevents caller-modified precision/traps from changing its result.
        cost = cost_model.apply(side, spread_adjusted, quantity)
        if cost.status != "valid" or cost.fill_price is None or cost.commission is None:
            return None, "cost_model_unmodeled"
        fill_price = _decimal(cost.fill_price, "fill price")
        commission = _decimal(cost.commission, "commission")
        if fill_price <= 0 or commission < 0:
            raise ValueError("invalid computed fill or commission")

    fill_time = bar.bar_start if timing == "next_open" else bar.available_at
    return SimulatedFill(
        symbol, phase, side, quantity, reference, spread_adjusted,
        fill_price, commission, fill_time, bar.bar_end, gap_bps, timing,
    ), None


def _stop_target(entry_price: Decimal, spec: TradeSpec) -> tuple[Decimal, Decimal]:
    with localcontext(_DECIMAL_CONTEXT):
        if spec.direction == "long":
            stop, target = entry_price - spec.stop_distance, entry_price + spec.target_distance
        else:
            stop, target = entry_price + spec.stop_distance, entry_price - spec.target_distance
        if min(stop, target) <= 0:
            raise ValueError("stop or target is non-positive")
        return stop, target


def _exit_trigger(
    item: Bar, *, direction: str, stop: Decimal, target: Decimal,
) -> tuple[Literal["stop", "target"], Decimal] | None:
    # Stop first if one OHLC candle touches both stop and target.
    if direction == "long":
        # A gap through a barrier is resolved at the open before later OHLC
        # movement; stop-first applies only when intrabar ordering is unknown.
        if item.open <= stop:
            return "stop", item.open
        if item.open >= target:
            return "target", item.open
        if item.low <= stop:
            return "stop", stop
        if item.high >= target:
            return "target", target
    else:
        if item.open >= stop:
            return "stop", item.open
        if item.open <= target:
            return "target", item.open
        if item.high >= stop:
            return "stop", stop
        if item.low <= target:
            return "target", target
    return None


def evaluate_run(
    manifest: RunManifest,
    version: StrategyVersion,
    bars: Sequence[Bar],
    cost_model: CostModel,
    *,
    expected_next_open: Mapping[tuple[str, datetime], datetime] | None = None,
    active_version_id: str | None = None,
    cache_scope=None,
) -> EvaluationResult:
    if not isinstance(manifest, RunManifest) or not isinstance(version, StrategyVersion):
        raise ValueError("manifest and version types are invalid")
    _validate_cost_model(cost_model)
    if manifest.strategy_version_id != version.version_id:
        raise ValueError("manifest/version mismatch")
    if manifest.strategy_version_hash != version.content_hash:
        raise ValueError("manifest/version hash mismatch")
    if manifest.cost_model_version != cost_model.version:
        raise ValueError("manifest/cost version mismatch")
    if manifest.cost_model_hash != cost_model_hash(cost_model):
        raise ValueError("manifest/cost hash mismatch")

    if version.rule is Rule.SESSION_ORB: raise ValueError("use dedicated recurring session ORB preview; no generic backtest or forward")
    if version.rule is Rule.FILTER_PIPELINE_V2:
        raise ValueError("advanced pipeline signal preview only; no capital backtest or forward")
    pipeline = None
    if version.rule is Rule.FILTER_PIPELINE_V1:
        from app.strategy_lab.filter_pipeline_version import (MAX_RUN_BARS, MAX_RUN_DECISIONS, MAX_RUN_WORK,
            parse_version_parameters, validate_manifest)
        pipeline, simulation = parse_version_parameters(dict(version.parameters))
        validate_manifest(pipeline, simulation, manifest, cost_model)
        if not isinstance(bars, (list, tuple)) or not 1 <= len(bars) <= MAX_RUN_BARS or any(not isinstance(bar, Bar) or bar.symbol != pipeline.symbol for bar in bars):
            raise ValueError("pipeline bars must be bounded and match the pinned instrument")

    if manifest.run_kind == "forward":
        if manifest.freeze_at is None or version.created_at > manifest.freeze_at:
            raise ValueError("forward run requires a pre-freeze version")
        if active_version_id != version.version_id:
            raise ValueError("forward run must use the active version")

    # Filter by the frozen snapshot first; post-snapshot revisions are invisible.
    snapshot = tuple(item for item in bars if _utc(item.available_at) <= manifest.as_of)
    known_bars = deduplicate_bars(snapshot, expected_interval=manifest.expected_interval)
    actual_snapshot_hash = dataset_snapshot_hash(
        bars, as_of=manifest.as_of, expected_interval=manifest.expected_interval,
    )
    if actual_snapshot_hash != manifest.dataset_snapshot_hash:
        raise ValueError("dataset snapshot hash mismatch")
    by_symbol: dict[str, list[Bar]] = {}
    by_symbol_start: dict[tuple[str, datetime], Bar] = {}
    for item in known_bars:
        by_symbol.setdefault(item.symbol, []).append(item)
        by_symbol_start[(item.symbol, item.bar_start)] = item

    if pipeline is not None:
        decisions = sum(manifest.requested_start <= row.bar_end < manifest.requested_end for row in known_bars)
        per_decision = sum(2 if f.operator in (Operator.CROSS_UP, Operator.CROSS_DOWN) else 1 for stage in pipeline.stages for f in stage.filters)
        if not 1 <= decisions <= MAX_RUN_DECISIONS or len(known_bars) * decisions * per_decision > MAX_RUN_WORK:
            raise ValueError("pipeline backtest decision/work limit; partition the window")
    metric_cache=None
    if cache_scope is not None:
        from app.strategy_lab.resource_budget import ScopedMetricCache
        if pipeline is None:raise ValueError('request cache only supports pipeline')
        metric_cache=ScopedMetricCache(cache_scope)
    params = {} if pipeline is not None else _version_params(version)
    allowed_gaps = {
        (gap.symbol, gap.previous_bar_end, gap.next_bar_start)
        for gap in manifest.calendar_gaps
    }

    def gap_for(symbol: str):
        return lambda previous_end, next_start: (
            symbol, _utc(previous_end), _utc(next_start)
        ) in allowed_gaps

    frozen_next = {
        (symbol, signal_end): open_start
        for symbol, signal_end, open_start in manifest.expected_next_opens
    }
    if expected_next_open is not None:
        if not isinstance(expected_next_open, Mapping):
            raise ValueError("expected next-open map must be a mapping")
        provided_next = tuple(sorted(
            (symbol, _utc(signal_end), _utc(open_start))
            for (symbol, signal_end), open_start in expected_next_open.items()
        ))
        if provided_next != manifest.expected_next_opens:
            raise ValueError("expected next-open map differs from the frozen manifest")
    next_open = frozen_next

    closed: list[ClosedCycle] = []
    open_cycles: list[OpenCycle] = []
    skipped: list[SkippedSignal] = []
    seen_signals: set[tuple[str, datetime, str]] = set()
    busy_until: dict[str, datetime] = {}
    filter_traces: list[PipelineTrace] = []
    filter_busy_skipped_count = 0

    for decision_bar in known_bars:
        decision_time = decision_bar.bar_end
        if not (manifest.requested_start <= decision_time < manifest.requested_end):
            continue
        if manifest.run_kind == "forward":
            # Historical bars may warm indicators; decisions and fills must be
            # from data newly available after the freeze.
            if decision_time <= manifest.freeze_at:
                continue
            if decision_bar.available_at <= manifest.freeze_at:
                skipped.append(SkippedSignal(
                    decision_bar.symbol, decision_time, "forward_bar_not_new_since_freeze"
                ))
                continue
        if decision_bar.available_at > decision_time:
            skipped.append(SkippedSignal(
                decision_bar.symbol, decision_time, "bar_unavailable_at_decision"
            ))
            if pipeline is not None:
                filter_traces.append(evaluate_pipeline(pipeline, by_symbol[decision_bar.symbol],
                    as_of=decision_time, expected_bar_end=decision_bar.bar_end,
                    scheduled_gap=gap_for(decision_bar.symbol),metric_cache=metric_cache,cache_scope=cache_scope))
            continue
        if busy_until.get(
            decision_bar.symbol, datetime.min.replace(tzinfo=timezone.utc)
        ) > decision_time:
            if pipeline is not None:
                filter_busy_skipped_count += 1
            continue

        symbol_gaps = gap_for(decision_bar.symbol)
        try:
            if pipeline is not None:
                trace = evaluate_pipeline(pipeline, by_symbol[decision_bar.symbol],
                    as_of=decision_time, expected_bar_end=decision_bar.bar_end, scheduled_gap=symbol_gaps,metric_cache=metric_cache,cache_scope=cache_scope)
                filter_traces.append(trace)
                signal = Signal(decision_bar.symbol,version.rule,decision_time,decision_bar.bar_end,
                                (("pipeline_verdict","pass"),)) if trace.verdict is Verdict.PASS else None
            else:
                signal = evaluate(
                    version.rule,
                    by_symbol[decision_bar.symbol],
                    symbol=decision_bar.symbol,
                    as_of=decision_time,
                    expected_bar_end=decision_bar.bar_end,
                    expected_interval=manifest.expected_interval,
                    params=params,
                    scheduled_gap=symbol_gaps,
                )
        except (InvalidOperation, DivisionByZero, Overflow):
            skipped.append(SkippedSignal(
                decision_bar.symbol, decision_time, "decimal_evaluation_error"
            ))
            continue
        if signal is None:
            continue

        signal_key = (signal.symbol, signal.bar_end, signal.rule.value)
        if signal_key in seen_signals:
            continue
        seen_signals.add(signal_key)

        entry_start = next_open.get((signal.symbol, signal.bar_end))
        if entry_start is None or entry_start < signal.bar_end:
            skipped.append(SkippedSignal(
                signal.symbol, signal.bar_end, "expected_next_open_unresolved"
            ))
            continue
        intervening_bar = any(
            item.bar_start >= signal.bar_end and item.bar_start < entry_start
            for item in by_symbol[signal.symbol]
        )
        if intervening_bar:
            skipped.append(SkippedSignal(
                signal.symbol, signal.bar_end, "expected_next_open_not_immediate"
            ))
            continue
        entry_bar = by_symbol_start.get((signal.symbol, entry_start))
        if entry_bar is None or entry_bar.available_at > manifest.as_of:
            skipped.append(SkippedSignal(
                signal.symbol, signal.bar_end, "expected_open_missing_or_stale"
            ))
            continue
        if entry_bar.bar_start >= manifest.requested_end:
            skipped.append(SkippedSignal(
                signal.symbol, signal.bar_end, "next_open_outside_window"
            ))
            continue
        if (
            manifest.run_kind == "forward"
            and entry_bar.available_at <= manifest.freeze_at
        ):
            skipped.append(SkippedSignal(
                signal.symbol, signal.bar_end, "forward_entry_data_not_new_since_freeze"
            ))
            continue

        entry_side: Literal["buy", "sell"] = (
            "buy" if manifest.trade_spec.direction == "long" else "sell"
        )
        entry_fill, error = _fill(
            symbol=signal.symbol, phase="entry", side=entry_side, bar=entry_bar,
            reference=entry_bar.open, gap_reference=decision_bar.close,
            quantity=manifest.trade_spec.quantity, policy=manifest.execution_policy,
            cost_model=cost_model, timing="next_open",
        )
        if entry_fill is None:
            skipped.append(SkippedSignal(
                signal.symbol, signal.bar_end, error or "entry_blocked"
            ))
            continue

        stop, target = _stop_target(entry_fill.fill_price, manifest.trade_spec)
        symbol_bars = by_symbol[signal.symbol]
        entry_index = symbol_bars.index(entry_bar)
        exit_fill: SimulatedFill | None = None
        exit_reason: Literal["stop", "target"] | None = None
        blocked_by_gap = False

        # The entry bar is deliberately excluded. It provides only the opening
        # price; its earlier/intrabar OHLC cannot also trigger an exit.
        exit_candidates: list[tuple[datetime, datetime, Bar, str, Decimal]] = []
        continuity_end = entry_bar.bar_end
        gap_observed_at: datetime | None = None
        # Validate only bars whose availability lies inside the run window.
        # A later uncalendarized gap cannot contaminate an exit already known.
        for exit_bar in symbol_bars[entry_index + 1:]:
            if (
                exit_bar.available_at > manifest.as_of
                or exit_bar.available_at >= manifest.requested_end
            ):
                continue
            if (
                exit_bar.bar_start != continuity_end
                and not symbol_gaps(continuity_end, exit_bar.bar_start)
            ):
                gap_observed_at = exit_bar.available_at
                break
            continuity_end = exit_bar.bar_end
            trigger = _exit_trigger(
                exit_bar, direction=manifest.trade_spec.direction,
                stop=stop, target=target,
            )
            if trigger is None:
                continue
            reason, exit_reference = trigger
            exit_candidates.append((
                exit_bar.available_at, exit_bar.bar_end, exit_bar, reason, exit_reference
            ))

        earliest_exit = min(exit_candidates, key=lambda item: (item[0], item[1])) if exit_candidates else None
        if gap_observed_at is not None and (
            earliest_exit is None or earliest_exit[0] >= gap_observed_at
        ):
            skipped.append(SkippedSignal(
                signal.symbol, signal.bar_end, "uncalendarized_exit_gap"
            ))
            blocked_by_gap = True
            earliest_exit = None

        if earliest_exit is not None:
            _, _, exit_bar, reason, exit_reference = earliest_exit
            exit_side: Literal["buy", "sell"] = "sell" if entry_side == "buy" else "buy"
            exit_fill, error = _fill(
                symbol=signal.symbol, phase="exit", side=exit_side, bar=exit_bar,
                reference=exit_reference, gap_reference=entry_fill.fill_price,
                quantity=manifest.trade_spec.quantity, policy=manifest.execution_policy,
                cost_model=cost_model, timing="bar_available",
            )
            if exit_fill is None:
                skipped.append(SkippedSignal(
                    signal.symbol, signal.bar_end, error or "exit_blocked"
                ))
            else:
                exit_reason = reason

        if exit_fill is None:
            open_cycles.append(OpenCycle(
                signal.symbol, manifest.trade_spec.direction, entry_fill,
                stop, target,
                "uncalendarized gap" if blocked_by_gap
                else "no modeled exit in requested window",
            ))
            busy_until[signal.symbol] = manifest.requested_end
            continue

        with localcontext(_DECIMAL_CONTEXT):
            if manifest.trade_spec.direction == "long":
                gross = (
                    exit_fill.fill_price - entry_fill.fill_price
                ) * manifest.trade_spec.quantity
            else:
                gross = (
                    entry_fill.fill_price - exit_fill.fill_price
                ) * manifest.trade_spec.quantity
            net = gross - entry_fill.commission - exit_fill.commission

        closed.append(ClosedCycle(
            signal.symbol, manifest.trade_spec.direction, entry_fill, exit_fill,
            stop, target, gross, net, exit_reason or "stop",
        ))
        busy_until[signal.symbol] = exit_fill.fill_time

    if pipeline is not None:
        return PipelineEvaluationResult(manifest.run_id,manifest.manifest_hash,tuple(closed),tuple(open_cycles),tuple(skipped),
            filter_traces=tuple(filter_traces),filter_busy_skipped_count=filter_busy_skipped_count)
    return EvaluationResult(
        manifest.run_id, manifest.manifest_hash,
        tuple(closed), tuple(open_cycles), tuple(skipped),
    )


@dataclass
class RunDeduplicator:
    _runs: dict[str, tuple[str, EvaluationResult]] = field(default_factory=dict)

    def commit(self, manifest: RunManifest, result: EvaluationResult) -> EvaluationResult:
        if type(manifest) is not RunManifest or type(result) is not EvaluationResult:
            raise ValueError("run commit requires declared manifest and result values")
        if result.run_id != manifest.run_id or result.manifest_hash != manifest.manifest_hash:
            raise ValueError("result identity does not match the frozen manifest")
        previous = self._runs.get(manifest.run_id)
        if previous is not None:
            old_hash, old_result = previous
            if old_hash != manifest.manifest_hash:
                raise ValueError("run_id reused with a different manifest")
            if old_result != result:
                raise ValueError("run retry conflicts with the saved result")
            return old_result
        self._runs[manifest.run_id] = (manifest.manifest_hash, result)
        return result


@dataclass
class ForwardCheckpointStore:
    """Single-process scaffold; production needs DB uniqueness and locking."""

    _windows: dict[tuple[str, str, str], str] = field(default_factory=dict)

    def record(
        self, *, strategy_id: str, version_id: str, active_version_id: str,
        stable_window_key: str, result_hash: str,
    ) -> bool:
        if version_id != active_version_id:
            raise ValueError("checkpoint version is not active")
        key = (strategy_id, version_id, stable_window_key)
        previous = self._windows.get(key)
        if previous is not None:
            if previous != result_hash:
                raise ValueError("forward retry conflicts with saved result")
            return False
        self._windows[key] = result_hash
        return True


@dataclass(frozen=True, slots=True)
class WalkForwardWindow:
    train_start: datetime
    train_end: datetime
    test_start: datetime
    test_end: datetime
    dependent: bool


def walk_forward_windows(
    start: datetime, end: datetime, *,
    train: timedelta, test: timedelta, step: timedelta,
) -> tuple[WalkForwardWindow, ...]:
    start, end = _utc(start), _utc(end)
    if type(train) is not timedelta or type(test) is not timedelta or type(step) is not timedelta:
        raise ValueError("walk-forward durations must be timedeltas")
    if min(train, test, step) <= timedelta(0) or start >= end:
        raise ValueError("invalid walk-forward bounds")
    windows = []
    test_start = start + train
    while test_start + test <= end:
        windows.append(WalkForwardWindow(
            start, test_start, test_start, test_start + test, step < test
        ))
        test_start += step
    return tuple(windows)


def bootstrap_mean(
    outcomes: Sequence[Decimal], *, seed: int, iterations: int,
) -> tuple[Decimal, ...]:
    if type(seed) is not int or type(iterations) is not int or iterations <= 0:
        raise ValueError("seed must be int and iterations positive")
    values = tuple(_decimal(item, "outcome") for item in outcomes)
    if not values:
        raise ValueError("outcomes are required")
    rng = random.Random(seed)
    means = []
    with localcontext(_DECIMAL_CONTEXT):
        for _ in range(iterations):
            sample = [values[rng.randrange(len(values))] for _ in values]
            means.append(sum(sample, D("0")) / D(len(sample)))
    return tuple(means)


@dataclass(frozen=True, slots=True)
class ContextObservation:
    version_id: str
    available_at: datetime
    month: str
    session: str
    market: str
    regime: str
    net_realized_pnl: Decimal


@dataclass(frozen=True, slots=True)
class ContextEvidence:
    month: str
    session: str
    market: str
    regime: str
    sample_count: int
    mean: Decimal
    standard_error: Decimal | None
    limited_sample: bool


def contextual_evidence(
    observations: Sequence[ContextObservation], *, version_id: str, as_of: datetime,
) -> tuple[ContextEvidence, ...]:
    cutoff = _utc(as_of)
    groups: dict[tuple[str, str, str, str], list[Decimal]] = {}
    for item in observations:
        if not isinstance(item, ContextObservation):
            raise ValueError("invalid context observation")
        available = _utc(item.available_at)
        if item.version_id != version_id or available > cutoff:
            continue
        if any(type(value) is not str or not value for value in (
            item.month, item.session, item.market, item.regime
        )):
            raise ValueError("context labels must be non-empty text")
        groups.setdefault(
            (item.month, item.session, item.market, item.regime), []
        ).append(_decimal(item.net_realized_pnl, "context P&L"))

    evidence = []
    with localcontext(_DECIMAL_CONTEXT):
        for key in sorted(groups):
            values = groups[key]
            count = len(values)
            mean = sum(values, D("0")) / D(count)
            if count < 2:
                stderr = None
            else:
                variance = sum((value - mean) ** 2 for value in values) / D(count - 1)
                stderr = variance.sqrt() / D(count).sqrt()
            evidence.append(ContextEvidence(*key, count, mean, stderr, count < 2))
    return tuple(evidence)


@dataclass(frozen=True, slots=True)
class ContextWindowComparison:
    """Per-context evidence across explicit event-month and availability windows."""

    month_grouping: Literal["year_month", "month_of_year"]
    month: str
    session: str
    market: str
    regime: str
    historical_start_month: str
    recent_start_month: str
    recent_end_month: str
    available_as_of: datetime
    historical_sample_count: int
    historical_mean: Decimal | None
    historical_standard_error: Decimal | None
    recent_sample_count: int
    recent_mean: Decimal | None
    recent_standard_error: Decimal | None
    delta: Decimal | None
    insufficient_sample: bool


def _context_month_index(value: object) -> int:
    if (
        type(value) is not str
        or len(value) != 7
        or value[4] != "-"
        or any(char not in "0123456789" for char in value[:4] + value[5:])
    ):
        raise ValueError("context month must use ASCII YYYY-MM")
    year, month = int(value[:4]), int(value[5:])
    if not 1 <= year <= 9999 or not 1 <= month <= 12:
        raise ValueError("context month is outside the supported calendar")
    return year * 12 + month - 1


def _context_window_stats(
    values: Sequence[Decimal],
) -> tuple[int, Decimal | None, Decimal | None]:
    ordered = tuple(sorted(values))
    count = len(ordered)
    if count == 0:
        return 0, None, None
    with localcontext(_DECIMAL_CONTEXT):
        mean_value = _statistics_mean(ordered)
        if count < 2:
            return count, mean_value, None
        standard_error = _statistics_stdev(ordered) / D(count).sqrt()
        return count, mean_value, standard_error


def compare_context_windows(
    observations: Sequence[ContextObservation], *, version_id: str,
    historical_start_month: str, recent_start_month: str,
    recent_end_month: str, available_as_of: datetime,
    month_grouping: Literal["year_month", "month_of_year"],
) -> tuple[ContextWindowComparison, ...]:
    """Compare declared event months in disjoint windows, scoped by version and availability.

    Historical event months are [historical_start_month, recent_start_month);
    recent event months are [recent_start_month, recent_end_month]. The declared
    ContextObservation.month determines event-month membership and grouping.
    available_as_of filters only when the observation became available; it never
    supplies or changes the event month. month_grouping selects an exact YYYY-MM
    bucket or an MM bucket that compares the same calendar month across years.
    Evidence is descriptive, not a ranking, recommendation, drift verdict, or
    parameter change.
    """
    if type(version_id) is not str or not version_id.strip():
        raise ValueError("version_id is required")
    if type(month_grouping) is not str or month_grouping not in (
        "year_month", "month_of_year"
    ):
        raise ValueError("month_grouping must be year_month or month_of_year")
    historical_index = _context_month_index(historical_start_month)
    recent_index = _context_month_index(recent_start_month)
    recent_end_index = _context_month_index(recent_end_month)
    cutoff = _utc(available_as_of)
    as_of_month_index = cutoff.year * 12 + cutoff.month - 1
    if not historical_index < recent_index <= recent_end_index:
        raise ValueError("context month windows must have increasing boundaries")
    if recent_end_index > as_of_month_index:
        raise ValueError("context month windows cannot extend beyond available_as_of month")

    groups: dict[
        tuple[str, str, str, str], tuple[list[Decimal], list[Decimal]]
    ] = {}
    for item in observations:
        if not isinstance(item, ContextObservation):
            raise ValueError("invalid context observation")
        available = _utc(item.available_at)
        if item.version_id != version_id or available > cutoff:
            continue
        if any(type(value) is not str or not value for value in (
            item.session, item.market, item.regime
        )):
            raise ValueError("context labels must be non-empty text")
        event_month_index = _context_month_index(item.month)
        if not historical_index <= event_month_index <= recent_end_index:
            continue
        bucket = item.month if month_grouping == "year_month" else item.month[5:]
        key = (bucket, item.session, item.market, item.regime)
        historical_values, recent_values = groups.setdefault(key, ([], []))
        target = recent_values if event_month_index >= recent_index else historical_values
        target.append(_decimal(item.net_realized_pnl, "context P&L"))

    comparisons: list[ContextWindowComparison] = []
    for key in sorted(groups):
        historical_values, recent_values = groups[key]
        historical_count, historical_mean, historical_error = _context_window_stats(
            historical_values
        )
        recent_count, recent_mean, recent_error = _context_window_stats(recent_values)
        delta = None
        if historical_count and recent_count:
            historical_exact_mean = (
                sum((Fraction(value) for value in historical_values), Fraction())
                / historical_count
            )
            recent_exact_mean = (
                sum((Fraction(value) for value in recent_values), Fraction())
                / recent_count
            )
            exact_delta = recent_exact_mean - historical_exact_mean
            with localcontext(_DECIMAL_CONTEXT):
                delta = D(exact_delta.numerator) / D(exact_delta.denominator)
        comparisons.append(ContextWindowComparison(
            month_grouping,
            *key,
            historical_start_month,
            recent_start_month,
            recent_end_month,
            cutoff,
            historical_count,
            historical_mean,
            historical_error,
            recent_count,
            recent_mean,
            recent_error,
            delta,
            historical_count < 2 or recent_count < 2,
        ))
    return tuple(comparisons)
