from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Context, Decimal, DivisionByZero, InvalidOperation, Overflow, ROUND_HALF_EVEN, localcontext
from enum import StrEnum
import hashlib
import json
from typing import Callable, Mapping, Sequence


D = Decimal
_BPS = D("10000")


def _decimal_context() -> Context:
    """Return a fresh fixed arithmetic context, independent of caller traps."""
    context = Context(prec=34, rounding=ROUND_HALF_EVEN)
    for signal in context.traps:
        context.traps[signal] = signal in {InvalidOperation, DivisionByZero, Overflow}
    return context


def _utc(value: datetime) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamp must be timezone-aware")
    return value.astimezone(timezone.utc)


def _decimal(value: Decimal | str | int) -> Decimal:
    try:
        result = value if isinstance(value, Decimal) else D(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError("invalid decimal") from exc
    if not result.is_finite():
        raise ValueError("non-finite decimal")
    return result


def _positive_int(params: Mapping[str, object], key: str) -> int:
    value = params.get(key)
    if type(value) is not int or value <= 0:
        raise ValueError(f"{key} must be a positive integer")
    return value


@dataclass(frozen=True, slots=True)
class Bar:
    """A normalized OHLCV bar with explicit close and provider-availability instants."""

    symbol: str
    bar_start: datetime
    bar_end: datetime
    available_at: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: int | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.symbol, str) or not self.symbol.strip():
            raise ValueError("symbol is required")
        for name in ("bar_start", "bar_end", "available_at"):
            object.__setattr__(self, name, _utc(getattr(self, name)))
        if self.bar_end <= self.bar_start:
            raise ValueError("bar_end must follow bar_start")
        if self.available_at < self.bar_end:
            raise ValueError("available_at cannot precede bar_end")
        for name in ("open", "high", "low", "close"):
            value = _decimal(getattr(self, name))
            if value <= 0:
                raise ValueError("prices must be positive")
            object.__setattr__(self, name, value)
        if self.low > min(self.open, self.close) or self.high < max(self.open, self.close):
            raise ValueError("inconsistent OHLC")
        if self.low > self.high:
            raise ValueError("low must not exceed high")
        if self.volume is not None and (type(self.volume) is not int or self.volume < 0):
            raise ValueError("volume must be a non-negative integer or unavailable")


class Rule(StrEnum):
    BREAKOUT_20_CLOSES = "breakout_20_closes"
    BULL_FLAG = "bull_flag"
    MA20_RECLAIM = "ma20_reclaim"
    RSI_BOUNCE = "rsi_bounce"
    ORB = "orb"
    QUANT_L1_RESIDUAL = "quant_l1_residual_v1"
    FILTER_PIPELINE_V2 = "filter_pipeline_v2"
    FILTER_PIPELINE_V1 = "filter_pipeline_v1"
    SESSION_ORB = "session_orb_v1"


@dataclass(frozen=True, slots=True)
class Signal:
    symbol: str
    rule: Rule
    decision_time: datetime
    bar_end: datetime
    evidence: tuple[tuple[str, str], ...]


def _validate_rule_params(rule: Rule, params: Mapping[str, object]) -> Mapping[str, object]:
    if not isinstance(rule, Rule):
        raise ValueError("rule must be a supported Rule")
    if not isinstance(params, Mapping):
        raise ValueError("parameters must be a mapping")
    if rule is Rule.QUANT_L1_RESIDUAL: raise ValueError("quantitative family requires typed quote/trade research engine, not candle rule evaluator")
    if rule in (Rule.FILTER_PIPELINE_V1,Rule.FILTER_PIPELINE_V2): raise ValueError("filter pipeline requires its typed sequential evaluator")

    if rule is Rule.SESSION_ORB: raise ValueError("use dedicated recurring session ORB evaluator")

    allowed_required = {
        Rule.BREAKOUT_20_CLOSES: ({"lookback"}, set()),
        Rule.MA20_RECLAIM: ({"period"}, set()),
        Rule.RSI_BOUNCE: ({"period", "oversold"}, {"period", "oversold"}),
        Rule.ORB: (
            {"session_open", "session_end", "range_minutes", "bar_minutes", "min_volume"},
            {"session_open", "session_end", "range_minutes", "bar_minutes", "min_volume"},
        ),
        Rule.BULL_FLAG: (
            {"impulse_bars", "flag_bars", "min_impulse_pct", "max_retrace_pct",
             "max_flag_volume_ratio", "breakout_volume_multiple"},
            {"impulse_bars", "flag_bars", "min_impulse_pct", "max_retrace_pct",
             "max_flag_volume_ratio", "breakout_volume_multiple"},
        ),
    }
    allowed, required = allowed_required[rule]
    unknown = set(params) - allowed
    missing = required - set(params)
    if unknown:
        raise ValueError("unknown parameters: " + ", ".join(sorted(str(key) for key in unknown)))
    if missing:
        raise ValueError("missing parameters: " + ", ".join(sorted(missing)))

    if rule is Rule.BREAKOUT_20_CLOSES and "lookback" in params:
        _positive_int(params, "lookback")
    if rule is Rule.MA20_RECLAIM and "period" in params:
        _positive_int(params, "period")
    if rule is Rule.RSI_BOUNCE:
        _positive_int(params, "period")
        threshold = _decimal(params["oversold"])  # type: ignore[arg-type]
        if not D("0") <= threshold <= D("100"):
            raise ValueError("oversold threshold must be in [0, 100]")
    if rule is Rule.ORB:
        session_open = params["session_open"]
        session_end = params["session_end"]
        if not isinstance(session_open, datetime) or not isinstance(session_end, datetime):
            raise ValueError("ORB session bounds must be aware datetimes")
        open_utc, end_utc = _utc(session_open), _utc(session_end)
        range_minutes = _positive_int(params, "range_minutes")
        bar_minutes = _positive_int(params, "bar_minutes")
        min_volume = params["min_volume"]
        if type(min_volume) is not int or min_volume < 0:
            raise ValueError("min_volume must be a non-negative integer")
        if range_minutes % bar_minutes:
            raise ValueError("range_minutes must be a multiple of bar_minutes")
        if open_utc >= end_utc or open_utc + timedelta(minutes=range_minutes) >= end_utc:
            raise ValueError("opening range must end before the session close")
    if rule is Rule.BULL_FLAG:
        _positive_int(params, "impulse_bars")
        _positive_int(params, "flag_bars")
        min_impulse = _decimal(params["min_impulse_pct"])  # type: ignore[arg-type]
        max_retrace = _decimal(params["max_retrace_pct"])  # type: ignore[arg-type]
        max_flag_volume = _decimal(params["max_flag_volume_ratio"])  # type: ignore[arg-type]
        breakout_volume = _decimal(params["breakout_volume_multiple"])  # type: ignore[arg-type]
        if min_impulse < 0 or not D("0") <= max_retrace < D("100"):
            raise ValueError("invalid impulse or retracement threshold")
        if max_flag_volume < 0 or breakout_volume < 0:
            raise ValueError("volume thresholds must be non-negative")
    return params


def _validate_version_parameters(rule: Rule, pairs: tuple[tuple[str, str], ...]) -> None:
    if rule is Rule.SESSION_ORB:
        from app.strategy_lab.session_orb import canonical_parameters
        if dict(pairs) != canonical_parameters(dict(pairs)):
            raise ValueError("recurring ORB parameters must be canonical")
        return
    if rule is Rule.FILTER_PIPELINE_V2:
        from app.strategy_lab.advanced_contract import canonical_parameters
        if dict(pairs) != canonical_parameters(dict(pairs)):
            raise ValueError("advanced pipeline version parameters must be canonical")
        return
    if rule is Rule.FILTER_PIPELINE_V1:
        from app.strategy_lab.filter_pipeline_version import canonical_parameters
        if dict(pairs) != canonical_parameters(dict(pairs)):
            raise ValueError("pipeline version parameters must be canonical")
        return
    if rule is Rule.QUANT_L1_RESIDUAL:
        from app.strategy_lab.quant_spec import parse_quant_spec
        parse_quant_spec("validation-only",dict(pairs)); return
    raw = dict(pairs)
    integer_keys = {"lookback", "period", "range_minutes", "bar_minutes", "min_volume",
                    "impulse_bars", "flag_bars"}
    decimal_keys = {"oversold", "min_impulse_pct", "max_retrace_pct",
                    "max_flag_volume_ratio", "breakout_volume_multiple"}
    typed: dict[str, object] = {}
    for key, value in raw.items():
        if key in integer_keys:
            try:
                parsed = int(value)
            except ValueError:
                raise ValueError(f"{key} must be an integer") from None
            if str(parsed) != value:
                raise ValueError(f"{key} must use a canonical integer string")
            typed[key] = parsed
        elif key in decimal_keys:
            typed[key] = _decimal(value)
        elif key in {"session_open", "session_end"}:
            try:
                parsed_time = datetime.fromisoformat(value.replace("Z", "+00:00"))
            except ValueError:
                raise ValueError(f"{key} must be an ISO-8601 datetime") from None
            _utc(parsed_time)
            typed[key] = parsed_time
        else:
            raise ValueError(f"unknown parameter: {key}")
    _validate_rule_params(rule, typed)


def _eligible(
    bars: Sequence[Bar],
    symbol: str,
    *,
    decision_time: datetime,
    expected_bar_end: datetime,
) -> list[Bar]:
    cutoff = _utc(decision_time)
    expected_end = _utc(expected_bar_end)
    if expected_end > cutoff:
        raise ValueError("expected bar cannot close after decision time")
    result = sorted(
        (
            bar for bar in bars
            if bar.symbol == symbol
            and bar.bar_end <= expected_end
            and bar.available_at <= cutoff
        ),
        key=lambda bar: (bar.bar_end, bar.bar_start),
    )
    ends = [bar.bar_end for bar in result]
    if len(ends) != len(set(ends)):
        raise ValueError("duplicate closed bar for symbol")
    return result


def _continuous(
    bars: Sequence[Bar],
    interval: timedelta,
    scheduled_gap: Callable[[datetime, datetime], bool] | None,
) -> bool:
    if interval <= timedelta(0) or any(bar.bar_end - bar.bar_start != interval for bar in bars):
        return False
    for previous, current in zip(bars, bars[1:]):
        if current.bar_start == previous.bar_end:
            continue
        if scheduled_gap is not None and scheduled_gap(previous.bar_end, current.bar_start):
            continue
        return False
    return True


def _continuous_suffix(
    bars: Sequence[Bar],
    interval: timedelta,
    scheduled_gap: Callable[[datetime, datetime], bool] | None,
) -> Sequence[Bar]:
    """Return only the newest series segment with known bar continuity."""
    if not bars or interval <= timedelta(0):
        return ()
    if bars[-1].bar_end - bars[-1].bar_start != interval:
        return ()
    start = len(bars) - 1
    for index in range(len(bars) - 1, 0, -1):
        previous, current = bars[index - 1], bars[index]
        if (previous.bar_end - previous.bar_start != interval
                or current.bar_end - current.bar_start != interval):
            break
        if current.bar_start == previous.bar_end:
            start = index - 1
            continue
        if scheduled_gap is not None and scheduled_gap(previous.bar_end, current.bar_start):
            start = index - 1
            continue
        break
    return bars[start:]


def _sma(values: Sequence[Decimal], length: int) -> Decimal:
    if length <= 0 or len(values) < length:
        raise ValueError("insufficient SMA observations")
    with localcontext(_decimal_context()) as ctx:
        ctx.prec = 34
        ctx.rounding = ROUND_HALF_EVEN
        return sum(values[-length:], D("0")) / D(length)


def _wilder_rsi(values: Sequence[Decimal], period: int) -> list[Decimal | None]:
    """Wilder RSI with an explicit local Decimal context and complete warm-up."""
    if type(period) is not int or period <= 0:
        raise ValueError("RSI period must be positive")
    result: list[Decimal | None] = [None] * len(values)
    if len(values) <= period:
        return result

    with localcontext(_decimal_context()) as ctx:
        ctx.prec = 34
        ctx.rounding = ROUND_HALF_EVEN
        changes = [values[index] - values[index - 1] for index in range(1, len(values))]
        gains = [max(change, D("0")) for change in changes]
        losses = [max(-change, D("0")) for change in changes]
        avg_gain = sum(gains[:period], D("0")) / D(period)
        avg_loss = sum(losses[:period], D("0")) / D(period)

        def value(gain: Decimal, loss: Decimal) -> Decimal:
            if loss == 0:
                return D("50") if gain == 0 else D("100")
            return D("100") - D("100") / (D("1") + gain / loss)

        result[period] = value(avg_gain, avg_loss)
        for index in range(period + 1, len(values)):
            gain = gains[index - 1]
            loss = losses[index - 1]
            avg_gain = (avg_gain * D(period - 1) + gain) / D(period)
            avg_loss = (avg_loss * D(period - 1) + loss) / D(period)
            result[index] = value(avg_gain, avg_loss)
    return result


def evaluate(
    rule: Rule,
    bars: Sequence[Bar],
    *,
    symbol: str,
    as_of: datetime,
    expected_bar_end: datetime,
    expected_interval: timedelta,
    params: Mapping[str, object] | None = None,
    scheduled_gap: Callable[[datetime, datetime], bool] | None = None,
) -> Signal | None:
    """Evaluate one expected closed bar, using only data available by decision time.

    A caller must supply the expected bar end and interval. Without an explicit
    market-calendar gap predicate, any missing interval suppresses the signal.
    This typed core is not the selected tx-strategy-dsl-v1 parser, a backtest
    runner, a persistent registry, or an order adapter.
    """
    if not isinstance(symbol, str) or not symbol.strip():
        raise ValueError("symbol is required")
    if not isinstance(expected_interval, timedelta) or expected_interval <= timedelta(0):
        raise ValueError("expected_interval must be a positive timedelta")
    if scheduled_gap is not None and not callable(scheduled_gap):
        raise ValueError("scheduled_gap must be callable")
    params = {} if params is None else params
    _validate_rule_params(rule, params)
    cutoff = _utc(as_of)
    expected_end = _utc(expected_bar_end)
    series = _eligible(
        bars, symbol, decision_time=cutoff, expected_bar_end=expected_end
    )
    if not series or series[-1].bar_end != expected_end:
        return None
    current = series[-1]
    if current.bar_end - current.bar_start != expected_interval:
        return None
    closes = [bar.close for bar in series]
    evidence: dict[str, str]

    if rule is Rule.BREAKOUT_20_CLOSES:
        lookback = params.get("lookback", 20)
        if type(lookback) is not int or lookback <= 0:
            raise ValueError("lookback must be a positive integer")
        if len(closes) < lookback + 1:
            return None
        window = series[-lookback - 1:]
        if not _continuous(window, expected_interval, scheduled_gap):
            return None
        ceiling = max(closes[-lookback - 1:-1])
        if current.close <= ceiling:
            return None
        evidence = {"prior_close_high": str(ceiling), "close": str(current.close),
                    "lookback": str(lookback)}

    elif rule is Rule.MA20_RECLAIM:
        period = params.get("period", 20)
        if type(period) is not int or period <= 0:
            raise ValueError("period must be a positive integer")
        if len(closes) < period + 1:
            return None
        window = series[-period - 1:]
        if not _continuous(window, expected_interval, scheduled_gap):
            return None
        previous_ma = _sma(closes[-period - 1:-1], period)
        current_ma = _sma(closes[-period:], period)
        previous_close = closes[-2]
        if not (previous_close <= previous_ma and current.close > current_ma):
            return None
        evidence = {"previous_close": str(previous_close), "previous_ma": str(previous_ma),
                    "close": str(current.close), "ma": str(current_ma), "period": str(period)}

    elif rule is Rule.RSI_BOUNCE:
        period = _positive_int(params, "period")
        oversold = _decimal(params["oversold"])  # type: ignore[arg-type]
        if len(closes) < period + 2:
            return None
        continuous = _continuous_suffix(series, expected_interval, scheduled_gap)
        if len(continuous) < period + 2:
            return None
        rsi_series = _wilder_rsi([bar.close for bar in continuous], period)
        if rsi_series[-2] is None or rsi_series[-1] is None:
            return None
        if not (rsi_series[-2] <= oversold and rsi_series[-1] > oversold):
            return None
        evidence = {"previous_rsi": str(rsi_series[-2]), "rsi": str(rsi_series[-1]),
                    "oversold": str(oversold), "period": str(period)}

    elif rule is Rule.ORB:
        session_open = _utc(params["session_open"])  # type: ignore[arg-type]
        session_end = _utc(params["session_end"])  # type: ignore[arg-type]
        range_minutes = _positive_int(params, "range_minutes")
        bar_minutes = _positive_int(params, "bar_minutes")
        min_volume = params["min_volume"]
        if type(min_volume) is not int or min_volume < 0:
            raise ValueError("min_volume must be a non-negative integer")
        interval = timedelta(minutes=bar_minutes)
        if expected_interval != interval or range_minutes % bar_minutes:
            raise ValueError("ORB bar interval must match the configured bar_minutes")
        range_end = session_open + timedelta(minutes=range_minutes)
        if not (range_end <= current.bar_start and current.bar_end <= session_end):
            return None
        expected = range_minutes // bar_minutes
        range_bars = [bar for bar in series
                      if session_open <= bar.bar_start and bar.bar_end <= range_end]
        range_bars.sort(key=lambda bar: bar.bar_start)
        if len(range_bars) != expected or any(bar.volume is None for bar in range_bars):
            return None
        for index, bar in enumerate(range_bars):
            expected_start = session_open + interval * index
            if bar.bar_start != expected_start or bar.bar_end != expected_start + interval:
                return None
        session_bars = [
            bar for bar in series
            if session_open <= bar.bar_start and bar.bar_end <= current.bar_end
        ]
        if not session_bars or session_bars[0] != range_bars[0] or session_bars[-1] != current:
            return None
        if not _continuous(session_bars, expected_interval, scheduled_gap):
            return None
        if current.volume is None or current.volume < min_volume:
            return None
        range_high = max(bar.high for bar in range_bars)
        if current.close <= range_high:
            return None
        evidence = {"range_high": str(range_high), "close": str(current.close),
                    "volume": str(current.volume), "min_volume": str(min_volume),
                    "range_minutes": str(range_minutes)}

    elif rule is Rule.BULL_FLAG:
        impulse_bars = _positive_int(params, "impulse_bars")
        flag_bars = _positive_int(params, "flag_bars")
        min_impulse_pct = _decimal(params["min_impulse_pct"])  # type: ignore[arg-type]
        max_retrace_pct = _decimal(params["max_retrace_pct"])  # type: ignore[arg-type]
        max_flag_volume_ratio = _decimal(params["max_flag_volume_ratio"])  # type: ignore[arg-type]
        breakout_volume_multiple = _decimal(params["breakout_volume_multiple"])  # type: ignore[arg-type]
        if len(series) < impulse_bars + flag_bars + 1:
            return None
        window = series[-impulse_bars - flag_bars - 1:]
        if not _continuous(window, expected_interval, scheduled_gap):
            return None
        required = impulse_bars + flag_bars + 1
        impulse = series[-required:-flag_bars - 1]
        flag = series[-flag_bars - 1:-1]
        if any(bar.volume is None for bar in (*impulse, *flag)) or current.volume is None:
            return None
        with localcontext(_decimal_context()) as ctx:
            ctx.prec = 34
            ctx.rounding = ROUND_HALF_EVEN
            impulse_start = impulse[0].close
            impulse_end = impulse[-1].close
            impulse_high = max(bar.high for bar in impulse)
            flag_low = min(bar.low for bar in flag)
            flag_high = max(bar.high for bar in flag)
            impulse_return = (impulse_end / impulse_start - D("1")) * D("100")
            retrace_pct = (impulse_high - flag_low) / impulse_high * D("100")
            impulse_volume = sum((bar.volume or 0) for bar in impulse) / D(len(impulse))
            flag_volume = sum((bar.volume or 0) for bar in flag) / D(len(flag))
            if impulse_volume <= 0:
                return None
            volume_ratio = flag_volume / impulse_volume
            valid = (
                impulse_return >= min_impulse_pct
                and flag_high <= impulse_high
                and retrace_pct <= max_retrace_pct
                and volume_ratio <= max_flag_volume_ratio
                and current.close > flag_high
                and D(current.volume) >= flag_volume * breakout_volume_multiple
            )
        if not valid:
            return None
        evidence = {"impulse_return_pct": str(impulse_return),
                    "max_retrace_pct": str(retrace_pct),
                    "flag_volume_ratio": str(volume_ratio),
                    "flag_high": str(flag_high), "close": str(current.close),
                    "breakout_volume": str(current.volume)}

    else:
        raise ValueError(f"unsupported rule: {rule}")

    return Signal(symbol=symbol, rule=rule, decision_time=cutoff,
                  bar_end=current.bar_end, evidence=tuple(sorted(evidence.items())))


@dataclass(frozen=True, slots=True)
class CostResult:
    status: str
    reference_price: Decimal
    fill_price: Decimal | None
    commission: Decimal | None
    limitations: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class CostModel:
    """Explicit per-fill assumptions; missing inputs remain unmodeled, not zero."""

    version: str
    buy_slippage_bps: Decimal | None
    sell_slippage_bps: Decimal | None
    commission_per_unit: Decimal | None
    commission_bps: Decimal | None

    def apply(self, side: str, reference_price: Decimal, quantity: Decimal) -> CostResult:
        reference_price = _decimal(reference_price)
        quantity = _decimal(quantity)
        if side not in {"buy", "sell"} or reference_price <= 0 or quantity <= 0:
            raise ValueError("invalid side, price, or quantity")
        slippage = self.buy_slippage_bps if side == "buy" else self.sell_slippage_bps
        if slippage is None or self.commission_per_unit is None or self.commission_bps is None:
            return CostResult("unmodeled", reference_price, None, None, ("cost_input_missing",))
        slippage = _decimal(slippage)
        per_unit = _decimal(self.commission_per_unit)
        commission_bps = _decimal(self.commission_bps)
        if min(slippage, per_unit, commission_bps) < 0:
            raise ValueError("cost assumptions must be non-negative")
        direction = D("1") if side == "buy" else D("-1")
        with localcontext(_decimal_context()) as ctx:
            ctx.prec = 34
            ctx.rounding = ROUND_HALF_EVEN
            fill_price = reference_price * (D("1") + direction * slippage / _BPS)
            commission = quantity * per_unit + reference_price * quantity * commission_bps / _BPS
        if fill_price <= 0:
            raise ValueError("slippage assumption creates a non-positive fill")
        return CostResult("valid", reference_price, fill_price, commission)


@dataclass(frozen=True, slots=True)
class StrategyVersion:
    """Immutable version evidence. Persistence and database concurrency are external gates."""

    version_id: str
    strategy_id: str
    version_number: int
    created_at: datetime
    rule: Rule
    parameters: tuple[tuple[str, str], ...]
    engine_version: str
    dataset_hash: str | None = None
    test_reference: str | None = None
    decision: str = "experimental"
    reason: str = ""
    model_metadata: tuple[tuple[str, str], ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "created_at", _utc(self.created_at))
        if any(type(value) is not str or not value for value in
               (self.version_id, self.strategy_id, self.engine_version)):
            raise ValueError("version identity and engine metadata are required strings")
        if type(self.version_number) is not int or self.version_number <= 0:
            raise ValueError("version number must be a positive integer")
        if not isinstance(self.rule, Rule):
            raise ValueError("rule must be a supported Rule")
        if type(self.parameters) is not tuple or any(
            type(item) is not tuple or len(item) != 2
            or type(item[0]) is not str or type(item[1]) is not str
            for item in self.parameters
        ):
            raise ValueError("parameters must be a tuple of string pairs")
        if type(self.model_metadata) is not tuple or any(
            type(item) is not tuple or len(item) != 2
            or type(item[0]) is not str or type(item[1]) is not str
            for item in self.model_metadata
        ):
            raise ValueError("model metadata must be a tuple of string pairs")
        if tuple(sorted(self.parameters)) != self.parameters:
            raise ValueError("parameters must be sorted")
        if tuple(sorted(self.model_metadata)) != self.model_metadata:
            raise ValueError("model metadata must be sorted")
        if len({key for key, _ in self.parameters}) != len(self.parameters):
            raise ValueError("duplicate parameter")
        if len({key for key, _ in self.model_metadata}) != len(self.model_metadata):
            raise ValueError("duplicate model metadata")
        if self.dataset_hash is not None and type(self.dataset_hash) is not str:
            raise ValueError("dataset hash must be immutable text")
        if self.test_reference is not None and type(self.test_reference) is not str:
            raise ValueError("test reference must be immutable text")
        if type(self.decision) is not str or type(self.reason) is not str:
            raise ValueError("decision and reason must be immutable text")
        if self.rule is Rule.QUANT_L1_RESIDUAL and self.engine_version != "quant-research-v1": raise ValueError("unsupported quantitative engine version")
        if self.rule is Rule.FILTER_PIPELINE_V2 and self.engine_version != "filter-pipeline-v2": raise ValueError("unsupported advanced pipeline engine version")
        if self.rule is Rule.FILTER_PIPELINE_V1 and self.engine_version != "filter-pipeline-v1": raise ValueError("unsupported filter pipeline engine version")
        if self.rule is Rule.SESSION_ORB and self.engine_version != "session-orb-v1": raise ValueError("unsupported recurring ORB engine version")
        _validate_version_parameters(self.rule, self.parameters)

    @property
    def content_hash(self) -> str:
        payload = {
            "strategy_id": self.strategy_id,
            "version_number": self.version_number,
            "rule": self.rule.value,
            "parameters": self.parameters,
            "engine_version": self.engine_version,
            "dataset_hash": self.dataset_hash,
            "test_reference": self.test_reference,
            "decision": self.decision,
            "reason": self.reason,
            "model_metadata": self.model_metadata,
        }
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        return hashlib.sha256(raw).hexdigest()


@dataclass(frozen=True, slots=True)
class PromotionEvent:
    strategy_id: str
    previous_version_id: str | None
    active_version_id: str
    at: datetime
    reason: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "at", _utc(self.at))
        if not self.reason.strip():
            raise ValueError("promotion reason is required")


@dataclass
class StrategyRegistry:
    """In-memory invariant scaffold; it is not a persistent or concurrent repository."""

    _versions: dict[str, StrategyVersion] = field(default_factory=dict)
    _events: list[PromotionEvent] = field(default_factory=list)

    def add(self, version: StrategyVersion) -> None:
        if version.version_id in self._versions:
            raise ValueError("version_id is immutable and already exists")
        same_strategy = [item for item in self._versions.values() if item.strategy_id == version.strategy_id]
        expected = max((item.version_number for item in same_strategy), default=0) + 1
        if version.version_number != expected:
            raise ValueError("version number must be the next immutable version")
        self._versions[version.version_id] = version

    def promote(self, version_id: str, *, at: datetime, reason: str) -> PromotionEvent:
        if version_id not in self._versions:
            raise KeyError(version_id)
        version = self._versions[version_id]
        at = _utc(at)
        if at < version.created_at:
            raise ValueError("promotion cannot precede version creation")
        previous = self.active_version(version.strategy_id)
        previous_events = [event for event in self._events if event.strategy_id == version.strategy_id]
        if previous_events and at <= previous_events[-1].at:
            raise ValueError("promotion events must be strictly chronological")
        event = PromotionEvent(
            strategy_id=version.strategy_id,
            previous_version_id=previous.version_id if previous else None,
            active_version_id=version_id,
            at=at,
            reason=reason,
        )
        self._events.append(event)
        return event

    def active_version(self, strategy_id: str) -> StrategyVersion | None:
        events = [event for event in self._events if event.strategy_id == strategy_id]
        return self._versions[events[-1].active_version_id] if events else None

    def active_at(self, strategy_id: str, at: datetime) -> StrategyVersion | None:
        cutoff = _utc(at)
        events = [
            event for event in self._events
            if event.strategy_id == strategy_id and event.at <= cutoff
        ]
        return self._versions[events[-1].active_version_id] if events else None

    @property
    def promotion_history(self) -> tuple[PromotionEvent, ...]:
        return tuple(self._events)
