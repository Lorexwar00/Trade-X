"""Serialization and deterministic backtest boundary for the Strategy Lab API.

This module has no provider or broker adapters. Callers supply normalized bars;
all persisted simulated results remain separate from accounting records.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import fields, is_dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from enum import Enum
from typing import Any, Mapping
from uuid import uuid4

from app.request_limits import STRATEGY_LAB_MAX_BODY_BYTES
from app.strategy_lab.core import Bar, CostModel, Rule, StrategyVersion
from app.strategy_lab.evaluation import (
    CalendarGap,
    ExecutionPolicy,
    RunManifest,
    TradeSpec,
    cost_model_hash,
    evaluate_run,
)


def _jsonable(value: object) -> object:
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError("computed decimal must be finite")
        parts = value.as_tuple()
        if len(parts.digits) > 128 or parts.exponent < -128 or value.adjusted() > 128:
            raise ValueError("computed decimal exceeds the serialization limit")
        return format(value, "f")
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, timedelta):
        return value.total_seconds()
    if isinstance(value, Enum):
        return value.value
    if is_dataclass(value):
        return {item.name: _jsonable(getattr(value, item.name)) for item in fields(value)}
    if isinstance(value, Mapping):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_jsonable(item) for item in value]
    if value is None or type(value) in (str, int, bool):
        return value
    raise ValueError("value cannot be serialized as deterministic JSON")


def canonical_json(value: object) -> str:
    return json.dumps(_jsonable(value), sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def content_digest(value: object) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def _timestamp(value: object, name: str) -> datetime:
    if type(value) is not str:
        raise ValueError(f"{name} must be an ISO timestamp")
    text = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise ValueError(f"{name} must be an ISO timestamp") from None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{name} must include a timezone")
    return parsed.astimezone(timezone.utc)


def _decimal(value: object, name: str) -> Decimal:
    if type(value) not in (str, int) and not isinstance(value, Decimal):
        raise ValueError(f"{name} must be a decimal value")
    raw = str(value)
    if len(raw) > 128:
        raise ValueError(f"{name} exceeds the supported numeric range")
    try:
        result = Decimal(raw)
    except (InvalidOperation, ValueError):
        raise ValueError(f"{name} must be a decimal value") from None
    if not result.is_finite():
        raise ValueError(f"{name} must be finite")
    parts = result.as_tuple()
    if len(parts.digits) > 38 or parts.exponent < -18 or result.adjusted() > 18:
        raise ValueError(f"{name} exceeds the supported numeric range")
    return result


def _check_json_input_size(value: object, *, maximum_bytes: int = STRATEGY_LAB_MAX_BODY_BYTES) -> None:
    """Bound parsed request trees before hashing or allocating core objects."""
    pending = [value]
    total = 0
    visited = 0
    while pending:
        item = pending.pop()
        visited += 1
        if visited > 100_000:
            raise ValueError("request contains too many values")
        if type(item) is str:
            total += len(item.encode("utf-8"))
        elif type(item) is int:
            total += len(str(item))
        elif type(item) is bool or item is None:
            total += 5
        elif type(item) is float:
            raise ValueError("floating point request values are not accepted")
        elif isinstance(item, Mapping):
            for key, child in item.items():
                if type(key) is not str:
                    raise ValueError("request object keys must be text")
                total += len(key.encode("utf-8"))
                pending.append(child)
        elif isinstance(item, (tuple, list)):
            pending.extend(item)
        else:
            raise ValueError("request contains an unsupported value")
        if total > maximum_bytes:
            raise ValueError("request is larger than the local backtest limit")


def canonical_new_engine(rule: Rule) -> str:
    """Server-owned engine ID for NEW versions only.

    Historical legacy engine labels were user-supplied. Keep exact stored
    serialization, hashes and idempotent replay comparison; do not normalize
    existing rows or change the reader.
    """
    if rule in {Rule.BREAKOUT_20_CLOSES, Rule.BULL_FLAG, Rule.MA20_RECLAIM, Rule.RSI_BOUNCE, Rule.ORB}:
        return "engine-v1"
    if rule is Rule.QUANT_L1_RESIDUAL:
        from app.strategy_lab.quant_spec import QUANT_ENGINE_VERSION
        return QUANT_ENGINE_VERSION
    if rule is Rule.FILTER_PIPELINE_V2:
        from app.strategy_lab.advanced_pipeline import ENGINE
        return ENGINE
    if rule is Rule.FILTER_PIPELINE_V1:
        from app.strategy_lab.filter_pipeline_version import ENGINE
        return ENGINE
    if rule is Rule.SESSION_ORB:
        from app.strategy_lab.session_orb import ENGINE
        return ENGINE
    raise ValueError("unsupported strategy engine")


def require_new_version_engine(version: StrategyVersion) -> None:
    if version.engine_version != canonical_new_engine(version.rule):
        raise ValueError("engine version does not match the current strategy family")


def build_version(
    strategy_id: str,
    version_number: int,
    spec: Mapping[str, Any],
    *,
    version_id: str | None = None,
    created_at: datetime | None = None,
) -> StrategyVersion:
    parameters = spec.get("parameters")
    metadata = spec.get("model_metadata", {})
    if not isinstance(parameters, Mapping) or not isinstance(metadata, Mapping):
        raise ValueError("parameters and model metadata must be objects")
    if any(type(key) is not str or type(value) is not str for key, value in parameters.items()):
        raise ValueError("strategy parameters must be string pairs")
    if any(type(key) is not str or type(value) is not str for key, value in metadata.items()):
        raise ValueError("model metadata must be string pairs")
    rule = Rule(spec["rule"])
    if rule is Rule.FILTER_PIPELINE_V2:
        from app.strategy_lab.advanced_contract import canonical_parameters
        parameters = canonical_parameters(parameters)
    if rule is Rule.FILTER_PIPELINE_V1:
        from app.strategy_lab.filter_pipeline_version import canonical_parameters
        parameters = canonical_parameters(parameters)
    if rule is Rule.SESSION_ORB:
        from app.strategy_lab.session_orb import canonical_parameters
        parameters = canonical_parameters(parameters)
    return StrategyVersion(
        version_id=version_id or str(uuid4()),
        strategy_id=strategy_id,
        version_number=version_number,
        created_at=created_at or datetime.now(timezone.utc),
        rule=rule,
        parameters=tuple(sorted(parameters.items())),
        engine_version=spec["engine_version"],
        dataset_hash=spec.get("dataset_hash"),
        test_reference=spec.get("test_reference"),
        decision=spec.get("decision", "experimental"),
        reason=spec.get("reason", ""),
        model_metadata=tuple(sorted(metadata.items())),
    )


def version_spec(version: StrategyVersion) -> dict[str, object]:
    return {
        "version_id": version.version_id,
        "strategy_id": version.strategy_id,
        "version_number": version.version_number,
        "rule": version.rule.value,
        "parameters": dict(version.parameters),
        "engine_version": version.engine_version,
        "dataset_hash": version.dataset_hash,
        "test_reference": version.test_reference,
        "decision": version.decision,
        "reason": version.reason,
        "model_metadata": dict(version.model_metadata),
        "content_hash": version.content_hash,
    }


def version_from_record(record: Mapping[str, Any]) -> StrategyVersion:
    raw = record.get("version_spec")
    if not isinstance(raw, Mapping):
        raise ValueError("stored version is malformed")
    created_at = record.get("created_at", raw.get("created_at"))
    if isinstance(created_at, str):
        created_at = _timestamp(created_at, "created_at")
    if not isinstance(created_at, datetime):
        raise ValueError("stored version timestamp is malformed")
    version = build_version(
        str(record.get("strategy_id", raw.get("strategy_id"))),
        int(record.get("version_number", raw.get("version_number"))),
        raw,
        version_id=str(record.get("version_id", raw.get("version_id"))),
        created_at=created_at,
    )
    if version.rule in (Rule.FILTER_PIPELINE_V1,Rule.FILTER_PIPELINE_V2,Rule.SESSION_ORB):
        if (raw.get("parameters") != dict(version.parameters) or raw.get("content_hash") != version.content_hash
                or raw.get("version_id") != version.version_id or raw.get("strategy_id") != version.strategy_id
                or raw.get("version_number") != version.version_number):
            raise ValueError("stored pipeline version is non-canonical or inconsistent")
    return version


def _execution_policy(raw: Mapping[str, Any]) -> ExecutionPolicy:
    return ExecutionPolicy(
        spread_bps=None if raw.get("spread_bps") is None else _decimal(raw["spread_bps"], "spread_bps"),
        max_volume_participation=(
            None if raw.get("max_volume_participation") is None
            else _decimal(raw["max_volume_participation"], "max_volume_participation")
        ),
        max_entry_gap_bps=(
            None if raw.get("max_entry_gap_bps") is None
            else _decimal(raw["max_entry_gap_bps"], "max_entry_gap_bps")
        ),
        open_fill_assumption=raw.get("open_fill_assumption"),
    )


def evaluate_backtest(
    version: StrategyVersion,
    manifest_input: Mapping[str, Any],
    bars_input: list[Mapping[str, Any]],
    cost_input: Mapping[str, Any],
    *,owner_id=None,
) -> tuple[RunManifest, CostModel, object]:
    manifest,cost,result,_source=evaluate_backtest_with_source(version,manifest_input,bars_input,cost_input,owner_id=owner_id)
    return manifest,cost,result


def evaluate_backtest_with_source(
    version: StrategyVersion,
    manifest_input: Mapping[str, Any],
    bars_input: list[Mapping[str, Any]],
    cost_input: Mapping[str, Any],
    *,owner_id=None,
) -> tuple[RunManifest, CostModel, object, dict|None]:
    """Return evaluator-validated provenance for pipeline runs, never raw proof."""
    source=None
    if version.rule is Rule.SESSION_ORB: raise ValueError("use dedicated recurring session ORB preview; no generic backtest or forward")
    if version.rule is Rule.QUANT_L1_RESIDUAL: raise ValueError("use dedicated quantitative fixture/research endpoint")
    if version.rule is Rule.FILTER_PIPELINE_V2: raise ValueError("advanced pipeline supports signal preview only; no capital backtest or forward")
    _check_json_input_size({"manifest": manifest_input, "bars": bars_input, "cost_model": cost_input})
    if type(bars_input) is not list or type(cost_input) is not dict or type(manifest_input) is not dict:
        raise ValueError("backtest request sections must be JSON objects and an array")
    if version.rule is Rule.FILTER_PIPELINE_V1:
        from app.strategy_lab.filter_pipeline_version import (MAX_RUN_BARS, SIMULATION_SCHEMA,
            manual_source, parse_version_parameters, parse_simulation)
        pipeline, simulation = parse_version_parameters(dict(version.parameters))
        source=manual_source(manifest_input, simulation)
        if len(bars_input)>MAX_RUN_BARS:
            raise ValueError("invalid bounded pipeline run inputs")
        declared = parse_simulation({'schema':SIMULATION_SCHEMA,'market':manifest_input.get('market'),
            'entry_timing':'next_open','trade_spec':manifest_input.get('trade_spec'),
            'execution_policy':manifest_input.get('execution_policy'),'cost_model':cost_input})
        if declared != simulation:
            raise ValueError("manual simulation assumptions differ from immutable version")
    if len(bars_input) > 10000:
        raise ValueError("too many bars for one local backtest")
    interval_seconds = manifest_input.get("expected_interval_seconds")
    if type(interval_seconds) is not int or not 1 <= interval_seconds <= 604800:
        raise ValueError("expected interval must be a positive bounded integer")
    cost = CostModel(
        version=str(cost_input["version"]),
        buy_slippage_bps=(
            None if cost_input.get("buy_slippage_bps") is None
            else _decimal(cost_input["buy_slippage_bps"], "buy_slippage_bps")
        ),
        sell_slippage_bps=(
            None if cost_input.get("sell_slippage_bps") is None
            else _decimal(cost_input["sell_slippage_bps"], "sell_slippage_bps")
        ),
        commission_per_unit=(
            None if cost_input.get("commission_per_unit") is None
            else _decimal(cost_input["commission_per_unit"], "commission_per_unit")
        ),
        commission_bps=(
            None if cost_input.get("commission_bps") is None
            else _decimal(cost_input["commission_bps"], "commission_bps")
        ),
    )
    bars = tuple(
        Bar(
            symbol=item["symbol"],
            bar_start=_timestamp(item["bar_start"], "bar_start"),
            bar_end=_timestamp(item["bar_end"], "bar_end"),
            available_at=_timestamp(item["available_at"], "available_at"),
            open=_decimal(item["open"], "open"),
            high=_decimal(item["high"], "high"),
            low=_decimal(item["low"], "low"),
            close=_decimal(item["close"], "close"),
            volume=item.get("volume"),
        )
        for item in bars_input
    )
    if version.rule is Rule.FILTER_PIPELINE_V1:
        from app.strategy_lab.dataset_coverage import validate_optional_coverage
        proof=validate_optional_coverage(dict(manifest_input),pipeline,bars,version.content_hash)
        if proof is not None:source["dataset_coverage"]=proof
    if version.rule is not Rule.FILTER_PIPELINE_V1 and ('legacy_import_schema' in manifest_input or 'legacy_scope' in manifest_input):
        from app.strategy_lab.legacy_import import validate_legacy_source
        source=validate_legacy_source(version,manifest_input,bars,cost_input)
    gaps_raw = manifest_input.get("calendar_gaps", [])
    next_raw = manifest_input.get("expected_next_opens", [])
    revisions_raw = manifest_input.get("dataset_revisions", [])
    if not isinstance(gaps_raw, list) or not isinstance(next_raw, list) or not isinstance(revisions_raw, list):
        raise ValueError("manifest arrays are malformed")
    gaps = tuple(
        CalendarGap(
            symbol=item["symbol"],
            previous_bar_end=_timestamp(item["previous_bar_end"], "previous_bar_end"),
            next_bar_start=_timestamp(item["next_bar_start"], "next_bar_start"),
        )
        for item in gaps_raw
    )
    expected_next = tuple(
        (item[0], _timestamp(item[1], "signal_bar_end"), _timestamp(item[2], "next_open_start"))
        for item in next_raw
    )
    revisions = tuple((item[0], item[1]) for item in revisions_raw)
    trade_raw = manifest_input["trade_spec"]
    policy_raw = manifest_input["execution_policy"]
    trade = TradeSpec(
        direction=trade_raw["direction"],
        quantity=_decimal(trade_raw["quantity"], "quantity"),
        stop_distance=_decimal(trade_raw["stop_distance"], "stop_distance"),
        target_distance=_decimal(trade_raw["target_distance"], "target_distance"),
    )
    run_id = str(uuid4())
    manifest = RunManifest(
        run_id=run_id,
        run_kind="backtest",
        strategy_version_id=version.version_id,
        strategy_version_hash=version.content_hash,
        requested_start=_timestamp(manifest_input["requested_start"], "requested_start"),
        requested_end=_timestamp(manifest_input["requested_end"], "requested_end"),
        as_of=_timestamp(manifest_input["as_of"], "as_of"),
        expected_interval=timedelta(seconds=interval_seconds),
        dataset_revisions=revisions,
        dataset_snapshot_hash=manifest_input["dataset_snapshot_hash"],
        calendar_version=manifest_input["calendar_version"],
        calendar_gaps=gaps,
        cost_model_version=cost.version,
        cost_model_hash=cost_model_hash(cost),
        execution_policy=_execution_policy(policy_raw),
        trade_spec=trade,
        expected_next_opens=expected_next,
        freeze_at=None,
    )
    scope=None
    if owner_id is not None and version.rule is Rule.FILTER_PIPELINE_V1:
        from app.strategy_lab.resource_budget import CacheScope
        # Request-local cache only, source revision binds snapshots and
        # calendar claims; no reuse across owner, source or request.
        scope=CacheScope(owner_id,manifest_input['source_kind'],content_digest({'dataset':manifest.dataset_snapshot_hash,'calendar':manifest.calendar_version,'gaps':manifest.calendar_gaps,'revisions':manifest.dataset_revisions}),
                         'caller_asserted_results_only',version.engine_version,pipeline.symbol,pipeline.interval_seconds)
    result = evaluate_run(manifest, version, bars, cost,cache_scope=scope)
    return manifest, cost, result, source


def backtest_request_hash(
    version: StrategyVersion,
    manifest_input: Mapping[str, Any],
    bars_input: list[Mapping[str, Any]],
    cost_input: Mapping[str, Any],
) -> str:
    return content_digest({
        "version_hash": version.content_hash,
        "manifest": manifest_input,
        "bars": bars_input,
        "cost_model": cost_input,
    })


def result_payload(result: object) -> dict[str, object]:
    value = _jsonable(result)
    if not isinstance(value, dict):
        raise ValueError("evaluation result is malformed")
    return value


def manifest_payload(manifest: RunManifest) -> dict[str, object]:
    return _jsonable(manifest)  # type: ignore[return-value]


def pipeline_manifest_binding(manifest: RunManifest, source: Mapping[str, object], *, schema="filter-pipeline-manifest-v1") -> dict[str, str]:
    """Publish a source-bound manifest digest without changing legacy RunManifest.

    The core hash covers the existing immutable simulation manifest; the source
    hash covers the complete caller-declared rights/provenance envelope. Both
    are part of the published pipeline manifest digest, not a provider proof.
    """
    envelope = {"manifest_digest_schema":schema,
                "core_manifest_hash":manifest.manifest_hash,
                "source_declaration_hash":content_digest(source)}
    return {**envelope,"manifest_hash":content_digest(envelope)}
