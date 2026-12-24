from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Context, Decimal, DecimalException, DivisionByZero, InvalidOperation, Overflow, ROUND_HALF_EVEN, localcontext
from statistics import median
from typing import Sequence

D = Decimal


def _context() -> Context:
    context = Context(prec=34, rounding=ROUND_HALF_EVEN)
    for signal in context.traps:
        context.traps[signal] = signal in {InvalidOperation, DivisionByZero, Overflow}
    return context


def _decimal(value: object, name: str) -> Decimal:
    if type(value) is str and len(value) > 64:
        raise ValueError(f"{name} exceeds numeric input bound")
    if type(value) is Decimal:
        result = value
    elif type(value) is int or type(value) is str:
        try:
            result = D(value)
        except (InvalidOperation, ValueError):
            raise ValueError(f"{name} must be a finite decimal") from None
    else:
        raise ValueError(f"{name} must be Decimal, integer, or decimal text")
    if not result.is_finite() or len(result.as_tuple().digits) > 50:
        raise ValueError(f"{name} must be finite and bounded")
    if result and (result.adjusted() > 30 or result.adjusted() < -30):
        raise ValueError(f"{name} magnitude/exponent exceeds bound")
    return result

def _utc(value: object, name: str) -> datetime:
    if type(value) is not datetime or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return value.astimezone(timezone.utc)


@dataclass(frozen=True, slots=True)
class MetricResult:
    value: Decimal | None
    sample_count: int
    unavailable_reason: str | None = None
    unit: str = "unitless"
    method: str | None = None
    effective_sample_count: Decimal | None = None

    def __post_init__(self) -> None:
        if type(self.sample_count) is not int or self.sample_count < 0:
            raise ValueError("sample_count must be a non-negative integer")
        if (self.value is None) == (self.unavailable_reason is None):
            raise ValueError("provide exactly one of value or unavailable_reason")
        if self.value is not None and (type(self.value) is not Decimal or not self.value.is_finite()):
            raise ValueError("metric value must be finite Decimal")
        if self.unavailable_reason is not None and (type(self.unavailable_reason) is not str or not self.unavailable_reason):
            raise ValueError("unavailable_reason must be non-empty text")
        if type(self.unit) is not str or not self.unit:
            raise ValueError("unit must be non-empty text")
        if self.method is not None and (type(self.method) is not str or not self.method):
            raise ValueError("method must be non-empty text or None")
        if self.effective_sample_count is not None and (type(self.effective_sample_count) is not Decimal or not self.effective_sample_count.is_finite() or self.effective_sample_count < 0):
            raise ValueError("effective_sample_count must be finite non-negative Decimal or None")

def _ok(value: Decimal, sample_count: int, *, unit: str = "unitless", method: str | None = None,
        effective_sample_count: Decimal | None = None) -> MetricResult:
    if not value.is_finite():
        return MetricResult(None, sample_count, "non_finite_result", unit, method, effective_sample_count)
    return MetricResult(value, sample_count, None, unit, method, effective_sample_count)

def _unavailable(reason: str, sample_count: int = 0) -> MetricResult:
    return MetricResult(None, sample_count, reason)


def _values(values: Sequence[object], name: str, maximum: int = 10_000) -> tuple[Decimal, ...]:
    if isinstance(values, (str, bytes)) or not isinstance(values, Sequence) or type(maximum) is not int or not 1 <= maximum <= 100_000 or len(values) > maximum:
        raise ValueError(f"{name} must be a bounded sequence")
    return tuple(_decimal(item, name) for item in values)

def queue_imbalance(bid_size: object, ask_size: object) -> MetricResult:
    """Size-only L1 helper. Call l1_quote_imbalance for actual quote-quality gating."""
    bid, ask = _decimal(bid_size, "bid_size"), _decimal(ask_size, "ask_size")
    if bid < 0 or ask < 0: raise ValueError("quote sizes must be non-negative")
    try:
        with localcontext(_context()):
            total = bid + ask
            if total == 0: return _unavailable("both_quote_sizes_missing_or_zero", 1)
            return _ok((bid - ask) / total, 1, method="L1_size_imbalance")
    except DecimalException:
        return _unavailable("numeric_domain_error", 1)

def l1_quote_imbalance(bid_price: object, bid_size: object, ask_price: object, ask_size: object) -> MetricResult:
    bp, bs, ap, ass = (_decimal(bid_price,"bid_price"),_decimal(bid_size,"bid_size"),_decimal(ask_price,"ask_price"),_decimal(ask_size,"ask_size"))
    if min(bp,bs,ap,ass) < 0: raise ValueError("quote values must be non-negative")
    if bp <= 0 or ap <= 0 or bs <= 0 or ass <= 0: return _unavailable("one_sided_or_empty_quote",1)
    if bp > ap: return _unavailable("crossed_quote",1)
    return queue_imbalance(bs,ass)

@dataclass(frozen=True, slots=True)
class TheilSenRegression:
    slope: MetricResult
    intercept: MetricResult
    sample_count: int

def theil_sen_regression(x_values: Sequence[object], y_values: Sequence[object], *, min_points: int = 3, max_points: int = 128) -> TheilSenRegression:
    """Robust y-on-x slope and intercept; equal x pairs are omitted, not divided by zero."""
    if type(max_points) is not int or not 3 <= max_points <= 128 or type(min_points) is not int or not 3 <= min_points <= max_points:
        raise ValueError("regression point bounds are invalid")
    xs, ys = _values(x_values,"x_values",max_points), _values(y_values,"y_values",max_points)
    if len(xs) != len(ys): raise ValueError("paired x/y windows must have the same length")
    if len(xs) < min_points:
        u=_unavailable("insufficient_samples",len(xs)); return TheilSenRegression(u,u,len(xs))
    try:
        with localcontext(_context()):
            slopes=[(ys[j]-ys[i])/(xs[j]-xs[i]) for i in range(len(xs)-1) for j in range(i+1,len(xs)) if xs[j] != xs[i]]
            if not slopes:
                u=_unavailable("no_distinct_x_pairs",len(xs)); return TheilSenRegression(u,u,len(xs))
            beta=median(slopes)
            alpha=median([y-beta*x for x,y in zip(xs,ys)])
            return TheilSenRegression(_ok(beta,len(xs),method="Theil-Sen paired slope"),_ok(alpha,len(xs),method="Theil-Sen median intercept"),len(xs))
    except DecimalException:
        u=_unavailable("numeric_domain_error",len(xs)); return TheilSenRegression(u,u,len(xs))

def theil_sen_slope(values: Sequence[object], *, seconds_per_step: object = 1,
                    min_points: int = 3, max_points: int = 128) -> MetricResult:
    """Robust time trend for equally spaced observations; not a benchmark beta."""
    if type(max_points) is not int or not 3 <= max_points <= 128 or type(min_points) is not int or not 2 <= min_points <= max_points:
        raise ValueError("slope point bounds are invalid")
    items=_values(values,"values",max_points); step=_decimal(seconds_per_step,"seconds_per_step")
    if step <= 0: raise ValueError("slope time step must be positive")
    if len(items) < min_points: return _unavailable("insufficient_samples",len(items))
    try:
        with localcontext(_context()):
            slopes=[(items[j]-items[i])/(D(j-i)*step) for i in range(len(items)-1) for j in range(i+1,len(items))]
            return _ok(median(slopes),len(items),unit="value_per_second",method="Theil-Sen time trend")
    except DecimalException:
        return _unavailable("numeric_domain_error",len(items))

def residual_zscore(
    history_asset_returns: Sequence[object], history_benchmark_returns: Sequence[object],
    current_asset_return: object, current_benchmark_return: object, *,
    alpha: object, beta: object, min_history: int = 20,
) -> MetricResult:
    """Current residual z vs prior residual window; alpha/beta must be prefit OOS-safe."""
    asset = _values(history_asset_returns, "history_asset_returns", 2_000)
    benchmark = _values(history_benchmark_returns, "history_benchmark_returns", 2_000)
    if len(asset) != len(benchmark):
        raise ValueError("history windows must have the same length")
    if type(min_history) is not int or min_history < 3:
        raise ValueError("min_history must be at least three")
    if len(asset) < min_history:
        return _unavailable("insufficient_prior_history", len(asset))
    a, b = _decimal(alpha, "alpha"), _decimal(beta, "beta")
    current_asset = _decimal(current_asset_return, "current_asset_return")
    current_benchmark = _decimal(current_benchmark_return, "current_benchmark_return")
    with localcontext(_context()):
        residuals = tuple(x - (a + b * y) for x, y in zip(asset, benchmark))
        mean = sum(residuals, D("0")) / D(len(residuals))
        variance = sum(((x - mean) ** 2 for x in residuals), D("0")) / D(len(residuals) - 1)
        if variance <= 0:
            return _unavailable("prior_residual_variance_not_positive", len(residuals))
        current = current_asset - (a + b * current_benchmark)
        return _ok((current - mean) / variance.sqrt(), len(residuals))


@dataclass(frozen=True, slots=True)
class PlattCalibration:
    """Pre-fitted Platt coefficients; caller must prove labels finished before decision."""
    slope: Decimal
    intercept: Decimal
    trained_through: datetime
    training_sample_count: int
    outcomes_complete_through: datetime | None = None

    def __post_init__(self) -> None:
        if type(self.slope) is not Decimal or not self.slope.is_finite(): raise ValueError("slope must be finite Decimal")
        if type(self.intercept) is not Decimal or not self.intercept.is_finite(): raise ValueError("intercept must be finite Decimal")
        _utc(self.trained_through,"trained_through")
        if type(self.training_sample_count) is not int or self.training_sample_count < 0: raise ValueError("training_sample_count must be non-negative")
        if self.outcomes_complete_through is not None: _utc(self.outcomes_complete_through,"outcomes_complete_through")

    def probability(self, score: object, *, decision_time: datetime, min_training_samples: int = 20) -> MetricResult:
        decision=_utc(decision_time,"decision_time")
        if type(min_training_samples) is not int or min_training_samples < 1: raise ValueError("min_training_samples must be positive")
        if self.training_sample_count < min_training_samples: return _unavailable("calibration_sample_too_small",self.training_sample_count)
        if self.outcomes_complete_through is None: return _unavailable("calibration_label_horizon_unverified",self.training_sample_count)
        if _utc(self.trained_through,"trained_through") >= decision or _utc(self.outcomes_complete_through,"outcomes_complete_through") >= decision:
            return _unavailable("calibration_not_strictly_prior_to_decision",self.training_sample_count)
        raw_score=_decimal(score,"score")
        try:
            with localcontext(_context()):
                z=self.slope*raw_score+self.intercept
                if z >= 0: probability=D("1")/(D("1")+(-z).exp())
                else:
                    exponential=z.exp(); probability=exponential/(D("1")+exponential)
                return _ok(probability,self.training_sample_count,method="Platt calibration; prior completed labels")
        except DecimalException: return _unavailable("numeric_domain_error",self.training_sample_count)

def roll_spread(prices: Sequence[object]) -> MetricResult:
    """Roll effective spread estimate; unavailable when lag-one covariance is nonnegative."""
    items = _values(prices, "prices", 2_000)
    if any(item <= 0 for item in items):
        raise ValueError("transaction prices must be positive")
    if len(items) < 4:
        return _unavailable("insufficient_trade_prices", len(items))
    with localcontext(_context()):
        changes = tuple(items[i] - items[i - 1] for i in range(1, len(items)))
        earlier, later = changes[:-1], changes[1:]
        count = len(earlier)
        mean_earlier = sum(earlier, D("0")) / D(count)
        mean_later = sum(later, D("0")) / D(count)
        covariance = sum(((x - mean_earlier) * (y - mean_later)
                          for x, y in zip(earlier, later)), D("0")) / D(count - 1)
        if covariance >= 0:
            return _unavailable("roll_covariance_not_negative", count)
        return _ok(D("2") * (-covariance).sqrt(), count)


def expected_value(probability: object, average_win: object, average_loss: object,
                   cost_per_trade: object = 0) -> MetricResult:
    """Net arithmetic EV per trade, using out-of-sample win/loss estimates supplied by caller."""
    p = _decimal(probability, "probability")
    win, loss, cost = (_decimal(average_win, "average_win"),
                       _decimal(average_loss, "average_loss"),
                       _decimal(cost_per_trade, "cost_per_trade"))
    if not D("0") <= p <= D("1") or win <= 0 or loss <= 0 or cost < 0:
        raise ValueError("EV inputs are outside valid bounds")
    with localcontext(_context()):
        return _ok(p * win - (D("1") - p) * loss - cost, 0)


def adaptive_threshold(base: object, observed_acceptance: object, target_acceptance: object,
                       learning_rate: object, *, minimum: object, maximum: object) -> MetricResult:
    """One prior-only recurrence step: τ' = clip(τ + η(A−α), bounds)."""
    tau,A,alpha,eta,low,high=(_decimal(base,"base"),_decimal(observed_acceptance,"observed_acceptance"),_decimal(target_acceptance,"target_acceptance"),_decimal(learning_rate,"learning_rate"),_decimal(minimum,"minimum"),_decimal(maximum,"maximum"))
    if not D("0") <= low <= high <= D("1") or not all(D("0") <= x <= D("1") for x in (tau,A,alpha)) or not D("0") <= eta <= D("0.25"):
        raise ValueError("threshold inputs outside bounded probability/learning-rate range")
    try:
        with localcontext(_context()):
            value=min(high,max(low,tau+eta*(A-alpha)))
            return _ok(value,0,method="acceptance-rate recurrence τ+η(A−α), prior context only")
    except DecimalException: return _unavailable("numeric_domain_error",0)

def parkinson_variance(highs: Sequence[object], lows: Sequence[object]) -> MetricResult:
    """Mean Parkinson range variance; excludes overnight gaps and can understate jump risk."""
    hi, lo = _values(highs, "highs", 2_000), _values(lows, "lows", 2_000)
    if len(hi) != len(lo):
        raise ValueError("high and low windows must have the same length")
    if not hi:
        return _unavailable("no_range_observations")
    if any(h <= 0 or l <= 0 or h < l for h, l in zip(hi, lo)):
        raise ValueError("high/low ranges must be positive and ordered")
    with localcontext(_context()):
        denominator = D("4") * D("2").ln()
        values = tuple((h / l).ln() ** 2 / denominator for h, l in zip(hi, lo))
        return _ok(sum(values, D("0")) / D(len(values)), len(values))


def half_kelly(probability: object, average_win: object, average_loss: object,
               cost_per_trade: object = 0, *, max_fraction: object = "0.02") -> MetricResult:
    """Binary-outcome half Kelly, fraction of bankroll at risk; assumes fixed win/loss outcomes."""
    p,win,loss,cost,cap=(_decimal(probability,"probability"),_decimal(average_win,"average_win"),_decimal(average_loss,"average_loss"),_decimal(cost_per_trade,"cost_per_trade"),_decimal(max_fraction,"max_fraction"))
    if not D("0") <= p <= D("1") or win <= 0 or loss <= 0 or cost < 0 or not D("0") <= cap <= D("0.02"): raise ValueError("binary Kelly inputs/cap outside valid bounds")
    try:
        with localcontext(_context()):
            net_win,net_loss=win-cost,loss+cost
            if net_win <= 0: return _unavailable("non_positive_net_win",0)
            b=net_win/net_loss; full=(p*b-(D("1")-p))/b
            return _ok(min(cap,max(D("0"),full/D("2"))),0,unit="bankroll_fraction_at_risk",method="binary half-Kelly; fixed payoff ratio; capped")
    except DecimalException: return _unavailable("numeric_domain_error",0)

def half_kelly_moments(expected_return: object, return_variance: object, *, max_fraction: object = "0.02") -> MetricResult:
    """Moment-based half Kelly: max(0, μ/(2σ²)), not binary payoff Kelly."""
    mu,var,cap=(_decimal(expected_return,"expected_return"),_decimal(return_variance,"return_variance"),_decimal(max_fraction,"max_fraction"))
    if var < 0 or not D("0") <= cap <= D("0.02"): raise ValueError("moment Kelly variance/cap outside valid bounds")
    if var == 0: return _unavailable("return_variance_not_positive",0)
    try:
        with localcontext(_context()):
            return _ok(min(cap,max(D("0"),mu/(D("2")*var))),0,unit="notional_fraction",method="moment half-Kelly μ/(2σ²), exposure fraction; capped")
    except DecimalException: return _unavailable("numeric_domain_error",0)

def expected_shortfall(returns: Sequence[object], *, confidence: object = "0.975",
                       min_observations: int = 200, min_tail_observations: int = 5) -> MetricResult:
    """Historical lower-tail ES as positive loss magnitude; exact fractional tail mass."""
    items=_values(returns,"returns",100_000); level=_decimal(confidence,"confidence")
    if not D("0") < level < D("1") or type(min_observations) is not int or min_observations < 1 or type(min_tail_observations) is not int or min_tail_observations < 1:
        raise ValueError("ES confidence/sample requirement is invalid")
    if len(items) < min_observations: return _unavailable("insufficient_tail_sample",len(items))
    try:
        with localcontext(_context()):
            mass=D(len(items))*(D("1")-level)
            if mass < D(min_tail_observations): return _unavailable("insufficient_effective_tail_sample",len(items))
            ordered=sorted(items); whole=int(mass); fraction=mass-D(whole)
            tail_sum=sum(ordered[:whole],D("0"))
            if fraction and whole < len(ordered): tail_sum += fraction*ordered[whole]
            es=max(D("0"),-tail_sum/mass)
            return _ok(es,len(items),unit="positive_return_loss",method="historical ES; fractional tail mass",effective_sample_count=mass)
    except DecimalException: return _unavailable("numeric_domain_error",len(items))
