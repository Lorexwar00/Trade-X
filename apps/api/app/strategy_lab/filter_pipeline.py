"""Pure, bounded same-decision candle-filter pipeline.

This draft is not registered in an API, strategy engine, scanner or scheduler.
It evaluates only supplied, normalized Bar evidence; it does not certify
source, timestamp mapping, calendar or data rights. No persistence or orders.
Disabled controls belong to UI drafts and are omitted before canonicalization.
Temporal THEN is deliberately not part of this version.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal as D, DecimalException, localcontext
from enum import StrEnum
import json
import re
from typing import Callable, Sequence

from app.strategy_lab.core import (Bar, _continuous_suffix, _decimal_context,
                                   _eligible, _sma, _utc, _wilder_rsi)

SCHEMA = 'filter-pipeline-v1'
MAX_STAGES = 6
MAX_FILTERS_PER_STAGE = 4
MIN_PERIOD = 2
MAX_PERIOD = 200
MAX_BARS = 5_000
MAX_WORK = 200_000
MAX_SPEC_BYTES = 16_384
INTERVALS = frozenset({60, 300, 900, 3600})
_SYMBOL = re.compile(r'[A-Z0-9][A-Z0-9._:/-]{0,31}')
_DECIMAL = re.compile(r'-?(?:0|[1-9][0-9]{0,13})(?:\.[0-9]{1,12})?')


class Metric(StrEnum):
    SMA_GAP = 'close_vs_sma_pct'
    PRIOR_CLOSE_GAP = 'close_vs_prior_max_close_pct'
    RSI = 'rsi_wilder'
    RELATIVE_VOLUME = 'relative_volume'


class Operator(StrEnum):
    GT = 'gt'
    GE = 'ge'
    LT = 'lt'
    LE = 'le'
    BETWEEN = 'between'
    CROSS_UP = 'cross_up'
    CROSS_DOWN = 'cross_down'


class GroupMode(StrEnum):
    ALL = 'all'
    ANY = 'any'


class Verdict(StrEnum):
    PASS = 'pass'
    FAIL = 'fail'
    UNKNOWN = 'unknown'
    SKIPPED = 'skipped'


@dataclass(frozen=True, slots=True)
class MetricDefinition:
    unit: str
    minimum_threshold: D
    maximum_threshold: D
    requires_volume: bool = False


# Percent difference, RSI points, and dimensionless volume multiplier are
# distinct units. Do not silently interpret input as percent/ratio interchange.
_DEFINITIONS = {
    Metric.SMA_GAP: MetricDefinition('percent', D('-100'), D('1000000')),
    Metric.PRIOR_CLOSE_GAP: MetricDefinition('percent', D('-100'), D('1000000')),
    Metric.RSI: MetricDefinition('rsi_points', D('0'), D('100')),
    Metric.RELATIVE_VOLUME: MetricDefinition('ratio', D('0'), D('1000000'), True),
}
_CROSS = (Operator.CROSS_UP, Operator.CROSS_DOWN)


def _decimal_text(value: D) -> str:
    if not value:
        return '0'
    text = format(value, 'f')
    return text.rstrip('0').rstrip('.') if '.' in text else text


def _parse_decimal(value: object) -> D:
    if type(value) is not str or _DECIMAL.fullmatch(value) is None:
        raise ValueError('threshold must be ordinary finite decimal text')
    return D(value)


def _check_threshold(value: D, metric: Metric) -> None:
    if type(value) is not D or not value.is_finite() or value.as_tuple().exponent < -12:
        raise ValueError('bounded decimal threshold required')
    definition = _DEFINITIONS[metric]
    if not definition.minimum_threshold <= value <= definition.maximum_threshold:
        raise ValueError('threshold outside metric unit/range')
    if _DECIMAL.fullmatch(_decimal_text(value)) is None:
        raise ValueError('threshold outside decimal precision')


def _shape(value: object, keys: set[str], field: str) -> dict:
    if type(value) is not dict or set(value) != keys:
        raise ValueError('invalid exact ' + field + ' shape')
    return value


def _array(value: object, limit: int, field: str) -> list:
    if type(value) is not list or not 1 <= len(value) <= limit:
        raise ValueError('invalid ' + field + ' count')
    return value


def _enum(kind, value: object):
    if type(value) is not str:
        raise ValueError('canonical enum text required')
    return kind(value)


@dataclass(frozen=True, slots=True)
class FilterSpec:
    metric: Metric
    period: int
    operator: Operator
    threshold: D
    upper: D | None = None

    def __post_init__(self) -> None:
        if type(self.metric) is not Metric or type(self.operator) is not Operator:
            raise ValueError('supported typed filter required')
        if type(self.period) is not int or not MIN_PERIOD <= self.period <= MAX_PERIOD:
            raise ValueError('period must be an integer in 2..200')
        _check_threshold(self.threshold, self.metric)
        if self.operator is Operator.BETWEEN:
            _check_threshold(self.upper, self.metric)
            if self.threshold >= self.upper:
                raise ValueError('between lower threshold must precede upper')
        elif self.upper is not None:
            raise ValueError('upper threshold only supported by between')

    def document(self) -> dict:
        doc = {'metric': self.metric.value, 'period': self.period,
               'operator': self.operator.value, 'threshold': _decimal_text(self.threshold)}
        if self.upper is not None:
            doc['upper'] = _decimal_text(self.upper)
        return doc


@dataclass(frozen=True, slots=True)
class StageSpec:
    mode: GroupMode
    filters: tuple[FilterSpec, ...]

    def __post_init__(self) -> None:
        if type(self.mode) is not GroupMode or type(self.filters) is not tuple:
            raise ValueError('typed immutable stage required')
        if not 1 <= len(self.filters) <= MAX_FILTERS_PER_STAGE or any(type(x) is not FilterSpec for x in self.filters):
            raise ValueError('invalid active filters per stage')

    def document(self) -> dict:
        return {'mode': self.mode.value, 'filters': [f.document() for f in self.filters]}


@dataclass(frozen=True, slots=True)
class PipelineSpec:
    symbol: str
    interval_seconds: int
    stages: tuple[StageSpec, ...]

    def __post_init__(self) -> None:
        if type(self.symbol) is not str or _SYMBOL.fullmatch(self.symbol) is None:
            raise ValueError('canonical instrument symbol required')
        if type(self.interval_seconds) is not int or self.interval_seconds not in INTERVALS:
            raise ValueError('fixed closed-bar interval must be 60, 300, 900 or 3600 seconds')
        if type(self.stages) is not tuple or not 1 <= len(self.stages) <= MAX_STAGES or any(type(x) is not StageSpec for x in self.stages):
            raise ValueError('invalid immutable stage count')

    def document(self) -> dict:
        return {'schema': SCHEMA, 'symbol': self.symbol, 'interval_seconds': self.interval_seconds,
                'stages': [stage.document() for stage in self.stages]}

    def canonical_json(self) -> str:
        return json.dumps(self.document(), sort_keys=True, separators=(',', ':'), ensure_ascii=True)


def parse_pipeline(data: object) -> PipelineSpec:
    """Strict active-only v1 AST, independent of visual layout and IDs."""
    doc = _shape(data, {'schema', 'symbol', 'interval_seconds', 'stages'}, 'pipeline')
    if doc['schema'] != SCHEMA:
        raise ValueError('unsupported filter pipeline schema')
    stages = []
    for raw_stage in _array(doc['stages'], MAX_STAGES, 'stage'):
        stage = _shape(raw_stage, {'mode', 'filters'}, 'stage')
        filters = []
        for raw_filter in _array(stage['filters'], MAX_FILTERS_PER_STAGE, 'filter'):
            if type(raw_filter) is not dict:
                raise ValueError('invalid filter shape')
            operator = _enum(Operator, raw_filter.get('operator'))
            keys = {'metric', 'period', 'operator', 'threshold'} | ({'upper'} if operator is Operator.BETWEEN else set())
            f = _shape(raw_filter, keys, 'filter')
            filters.append(FilterSpec(_enum(Metric, f['metric']), f['period'], operator,
                                      _parse_decimal(f['threshold']),
                                      _parse_decimal(f['upper']) if operator is Operator.BETWEEN else None))
        stages.append(StageSpec(_enum(GroupMode, stage['mode']), tuple(filters)))
    return PipelineSpec(doc['symbol'], doc['interval_seconds'], tuple(stages))


def _unique_pairs(pairs: list) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate AST key')
        result[key] = value
    return result


def _bad_constant(value: str):
    raise ValueError('non-finite JSON constant')


def parse_pipeline_json(value: str) -> PipelineSpec:
    if type(value) is not str or len(value) > MAX_SPEC_BYTES or len(value.encode('utf-8')) > MAX_SPEC_BYTES:
        raise ValueError('bounded pipeline JSON required')
    try:
        return parse_pipeline(json.loads(value, object_pairs_hook=_unique_pairs,
                                         parse_constant=_bad_constant))
    except (RecursionError, UnicodeError) as exc:
        raise ValueError('invalid pipeline JSON') from exc


def catalog() -> dict:
    """Fresh serializable schema/capabilities; no UI-specific mutable metadata."""
    return {'schema': SCHEMA, 'interval_seconds': sorted(INTERVALS),
            'max_stages': MAX_STAGES, 'max_filters_per_stage': MAX_FILTERS_PER_STAGE,
            'period_min': MIN_PERIOD, 'period_max': MAX_PERIOD,
            'group_modes': [x.value for x in GroupMode], 'operators': [x.value for x in Operator],
            'metrics': {metric.value: {'unit': definition.unit,
                'threshold_min': _decimal_text(definition.minimum_threshold),
                'threshold_max': _decimal_text(definition.maximum_threshold),
                'requires_volume': definition.requires_volume}
                for metric, definition in _DEFINITIONS.items()}}


@dataclass(frozen=True, slots=True)
class FilterTrace:
    filter_index: int
    spec: FilterSpec
    verdict: Verdict
    value: D | None = None
    previous_value: D | None = None
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class StageTrace:
    stage_index: int
    mode: GroupMode
    verdict: Verdict
    filters: tuple[FilterTrace, ...]
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class PipelineTrace:
    verdict: Verdict
    symbol: str
    as_of: datetime
    expected_bar_end: datetime
    stages: tuple[StageTrace, ...]


@dataclass(frozen=True, slots=True)
class _Series:
    rows: tuple[Bar, ...]
    eligible_count: int
    reason: str | None = None


def _series(bars: Sequence[Bar], spec: PipelineSpec, as_of: datetime,
            expected_end: datetime, gap: Callable[[datetime, datetime], bool] | None) -> _Series:
    eligible = _eligible(bars, spec.symbol, decision_time=as_of, expected_bar_end=expected_end)
    if not eligible or eligible[-1].bar_end != expected_end:
        return _Series((), len(eligible), 'expected_bar_unavailable')
    interval = timedelta(seconds=spec.interval_seconds)
    if eligible[-1].bar_end - eligible[-1].bar_start != interval:
        return _Series((), len(eligible), 'unexpected_bar_interval')
    approved_gap = None if gap is None else lambda left, right: left < right and gap(left, right) is True
    suffix = tuple(_continuous_suffix(eligible, interval, approved_gap))
    return _Series(suffix, len(eligible))


def _metric(series: _Series, metric: Metric, period: int) -> tuple[D | None, str | None]:
    if series.reason:
        return None, series.reason
    rows = series.rows
    required = period if metric is Metric.SMA_GAP else period + 1
    if len(rows) < required:
        return None, 'incomplete_continuity' if series.eligible_count >= required else 'insufficient_warmup'
    try:
        with localcontext(_decimal_context()):
            if metric is Metric.SMA_GAP:
                reference = _sma([bar.close for bar in rows[-period:]], period)
                value = (rows[-1].close / reference - D(1)) * D(100)
            elif metric is Metric.PRIOR_CLOSE_GAP:
                reference = max(bar.close for bar in rows[-period - 1:-1])
                value = (rows[-1].close / reference - D(1)) * D(100)
            elif metric is Metric.RSI:
                # No truncation to period+1: Wilder smoothing carries forward
                # through the contiguous, available warm-up history.
                value = _wilder_rsi([bar.close for bar in rows], period)[-1]
                if value is None:
                    return None, 'insufficient_warmup'
            else:
                relevant = rows[-period - 1:]
                if any(bar.volume is None for bar in relevant):
                    return None, 'volume_unavailable'
                reference = sum((D(bar.volume) for bar in relevant[:-1]), D(0)) / D(period)
                if reference <= 0:
                    return None, 'volume_reference_zero'
                value = D(relevant[-1].volume) / reference
            if not value.is_finite():
                return None, 'metric_nonfinite'
            return value, None
    except (DecimalException, ValueError, OverflowError):
        return None, 'metric_arithmetic_unavailable'


def _matches(f: FilterSpec, current: D, previous: D | None) -> bool:
    op = f.operator
    threshold = f.threshold
    if op is Operator.GT:
        return current > threshold
    if op is Operator.GE:
        return current >= threshold
    if op is Operator.LT:
        return current < threshold
    if op is Operator.LE:
        return current <= threshold
    if op is Operator.BETWEEN:
        assert f.upper is not None
        return threshold <= current <= f.upper
    assert previous is not None
    if op is Operator.CROSS_UP:
        return previous <= threshold < current
    return previous >= threshold > current


def evaluate_pipeline(spec: PipelineSpec, bars: Sequence[Bar], *, as_of: datetime,
                      expected_bar_end: datetime,
                      scheduled_gap: Callable[[datetime, datetime], bool] | None = None,
                      metric_cache=None,cache_scope=None) -> PipelineTrace:
    """Evaluate ordered groups at one pinned instant, with three-valued logic.

    ALL fails on any known false; ANY passes on any known true. Otherwise an
    unknown prevents a definitive result. The next stage is reached only on
    PASS. Each cross compares the current metric to the prior closed bar's
    *own* availability cutoff, never to a later reconstruction of it.
    """
    if type(spec) is not PipelineSpec or not isinstance(bars, Sequence) or isinstance(bars, (str, bytes)):
        raise ValueError('typed spec and normalized bars required')
    if len(bars) > MAX_BARS or any(not isinstance(bar, Bar) for bar in bars):
        raise ValueError('invalid or oversized bar sequence')
    if scheduled_gap is not None and not callable(scheduled_gap):
        raise ValueError('calendar gap predicate must be callable')
    work = len(bars) * sum(2 if f.operator in _CROSS else 1 for stage in spec.stages for f in stage.filters)
    if work > MAX_WORK:
        raise ValueError('filter pipeline work budget exceeded')
    cutoff, expected_end = _utc(as_of), _utc(expected_bar_end)
    if expected_end > cutoff:
        raise ValueError('future decision bar')
    current = _series(bars, spec, cutoff, expected_end, scheduled_gap)
    if metric_cache is not None:
        from app.strategy_lab.resource_budget import ScopedMetricCache,CacheScope,MetricKey
        if type(metric_cache) is not ScopedMetricCache or type(cache_scope) is not CacheScope or cache_scope.symbol!=spec.symbol or cache_scope.interval!=spec.interval_seconds or cache_scope.formula!='filter-pipeline-v1':
            raise ValueError('request cache scope differs from pipeline')
    elif cache_scope is not None:raise ValueError('cache scope without cache')
    prior: _Series | None = None
    prior_cutoff: datetime | None = None
    cache: dict[tuple[Metric, int, bool], tuple[D | None, str | None]] = {}

    def value_for(f: FilterSpec, previous: bool) -> tuple[D | None, str | None]:
        nonlocal prior,prior_cutoff
        key = (f.metric, f.period, previous)
        if key not in cache:
            source = current
            if previous:
                if prior is None:
                    if len(current.rows) < 2:
                        prior = _Series((), 0, 'previous_bar_unavailable')
                    else:
                        prev_end = current.rows[-2].bar_end
                        prior_cutoff=prev_end
                        prior = _series(bars, spec, prev_end, prev_end, scheduled_gap)
                source = prior
            if metric_cache is not None and (not previous or prior_cutoff is not None):
                key_cutoff=prior_cutoff if previous else cutoff
                key_end=prior_cutoff if previous else expected_end
                cache[key]=metric_cache.get_or_compute(cache_scope,MetricKey(f.metric.value,f.period,key_cutoff,key_end),lambda:_metric(source,f.metric,f.period))
            else:cache[key] = _metric(source, f.metric, f.period)
        return cache[key]

    traces = []
    pipeline_verdict = Verdict.PASS
    for stage_index, stage in enumerate(spec.stages):
        if pipeline_verdict is not Verdict.PASS:
            traces.append(StageTrace(stage_index, stage.mode, Verdict.SKIPPED,
                tuple(FilterTrace(i, f, Verdict.SKIPPED, reason='stage_not_reached') for i, f in enumerate(stage.filters)),
                'stage_not_reached'))
            continue
        decisive: Verdict | None = None
        has_unknown = False
        filter_traces = []
        for i, f in enumerate(stage.filters):
            if decisive is not None:
                filter_traces.append(FilterTrace(i, f, Verdict.SKIPPED, reason='group_decided'))
                continue
            value, reason = value_for(f, False)
            previous_value = None
            if value is not None and f.operator in _CROSS:
                previous_value, prior_reason = value_for(f, True)
                if previous_value is None:
                    reason = 'previous_' + (prior_reason or 'metric_unavailable')
            if value is None or (f.operator in _CROSS and previous_value is None):
                verdict = Verdict.UNKNOWN
                has_unknown = True
            else:
                verdict = Verdict.PASS if _matches(f, value, previous_value) else Verdict.FAIL
                reason = None
            filter_traces.append(FilterTrace(i, f, verdict, value, previous_value, reason))
            if (stage.mode is GroupMode.ALL and verdict is Verdict.FAIL) or (stage.mode is GroupMode.ANY and verdict is Verdict.PASS):
                decisive = verdict
        stage_verdict = decisive if decisive is not None else (Verdict.UNKNOWN if has_unknown else (Verdict.PASS if stage.mode is GroupMode.ALL else Verdict.FAIL))
        traces.append(StageTrace(stage_index, stage.mode, stage_verdict, tuple(filter_traces)))
        pipeline_verdict = stage_verdict
    return PipelineTrace(pipeline_verdict, spec.symbol, cutoff, expected_end, tuple(traces))
