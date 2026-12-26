from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType
from typing import Mapping, Sequence
from zoneinfo import ZoneInfo

from app.strategy_lab.core import Rule, Signal, StrategyVersion, evaluate
from app.strategy_lab.markets import (
    FIXTURE_PROVENANCE,
    INSTRUMENTS,
    MARKETS,
    DataOrigin,
    GateState,
    Instrument,
    Market,
    MarketBar,
    Provenance,
    Verification,
    is_fresh_as_of,
    is_market_open,
)


FIXTURE_UNIVERSES: Mapping[str, tuple[str, ...]] = MappingProxyType({
    "USA": ("XNAS:SYNUS",),
    "EUROPE": ("XMIL:SYNIT", "XETR:SYNDE"),
    "CHINA_HK": ("XHKG:SYNHK", "XSHG:600000", "XSHE:000001"),
    "ITALY_GERMANY": ("XMIL:SYNIT", "XETR:SYNDE"),
})


class ScanOutcome(StrEnum):
    SIGNAL = "signal"
    NO_SIGNAL = "no_signal"
    EXCLUDED = "excluded"


class ScanReason(StrEnum):
    SIGNAL = "signal"
    NO_TRIGGER = "no_trigger"
    MISSING_SNAPSHOT = "missing_snapshot"
    AMBIGUOUS_SNAPSHOT = "ambiguous_snapshot"
    MISSING_BARS = "missing_bars"
    NOT_AVAILABLE_AS_OF = "not_available_as_of"
    NOT_AVAILABLE_AT_CAPTURE = "not_available_at_snapshot_capture"
    STALE = "stale"
    GAP = "gap"
    INCOMPLETE = "incomplete"
    DUPLICATE_BAR = "duplicate_bar"
    OUTSIDE_SESSION = "outside_session"
    IDENTITY_MISMATCH = "identity_mismatch"
    PROVENANCE_MISMATCH = "provenance_mismatch"
    DATA_RIGHTS_DENIED = "data_rights_denied"
    DATA_RIGHTS_UNKNOWN = "data_rights_unknown"
    FIXTURE_MODE_REQUIRED = "fixture_mode_required"
    PROVIDER_DISABLED = "provider_disabled"
    AMBIGUOUS_ACTIVE_VERSION = "ambiguous_active_version"
    INVALID_VERSION_PARAMETERS = "invalid_version_parameters"
    FILTER_PIPELINE_NOT_SUPPORTED = "filter_pipeline_not_supported"
    SESSION_ORB_NOT_SUPPORTED = "session_orb_preview_not_scanner"


@dataclass(frozen=True, slots=True)
class InstrumentSnapshot:
    """One immutable, explicitly versioned fixture snapshot for one registry instrument."""

    snapshot_id: str
    snapshot_version: int
    captured_at: datetime
    instrument_id: str
    mic: str
    symbol: str
    currency: str
    interval: timedelta
    expected_bar_end: datetime
    bars: tuple[MarketBar, ...]
    provenance: Provenance = FIXTURE_PROVENANCE

    def __post_init__(self) -> None:
        for name in ("snapshot_id", "instrument_id", "mic", "symbol", "currency"):
            value = getattr(self, name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"{name} must be non-empty text")
        if type(self.snapshot_version) is not int or self.snapshot_version <= 0:
            raise ValueError("snapshot_version must be a positive integer")
        if type(self.interval) is not timedelta or self.interval <= timedelta(0):
            raise ValueError("interval must be an explicit positive timedelta")
        for name in ("captured_at", "expected_bar_end"):
            value = getattr(self, name)
            if type(value) is not datetime or value.tzinfo is None or value.utcoffset() is None:
                raise ValueError(f"{name} must be timezone-aware")
            object.__setattr__(self, name, value.astimezone(timezone.utc))
        if type(self.bars) is not tuple or any(type(item) is not MarketBar for item in self.bars):
            raise ValueError("bars must be a tuple of MarketBar values")
        if type(self.provenance) is not Provenance:
            raise ValueError("snapshot requires Provenance")


@dataclass(frozen=True, slots=True)
class ScanResult:
    outcome: ScanOutcome
    reason: ScanReason
    strategy_id: str
    version_id: str
    rule: Rule
    instrument_id: str
    symbol: str
    mic: str
    currency: str
    snapshot_id: str | None
    snapshot_version: int | None
    source_id: str | None
    session_id: str | None
    event_time: datetime | None
    as_of: datetime
    signal: Signal | None


_INT_PARAMETER_KEYS = {
    "lookback", "period", "range_minutes", "bar_minutes", "min_volume",
    "impulse_bars", "flag_bars",
}
_DECIMAL_PARAMETER_KEYS = {
    "oversold", "min_impulse_pct", "max_retrace_pct",
    "max_flag_volume_ratio", "breakout_volume_multiple",
}
_DATETIME_PARAMETER_KEYS = {"session_open", "session_end"}


def _utc(value: datetime, name: str) -> datetime:
    if type(value) is not datetime or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be a timezone-aware datetime")
    return value.astimezone(timezone.utc)


def _typed_parameters(version: StrategyVersion) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in version.parameters:
        try:
            if key in _INT_PARAMETER_KEYS:
                result[key] = int(value)
            elif key in _DECIMAL_PARAMETER_KEYS:
                result[key] = Decimal(value)
            elif key in _DATETIME_PARAMETER_KEYS:
                result[key] = datetime.fromisoformat(value.replace("Z", "+00:00"))
            else:
                raise ValueError(f"unsupported parameter {key}")
        except (ValueError, ArithmeticError):
            raise ValueError("invalid version parameters") from None
    return result


def _session_id(market: Market, start: datetime, end: datetime) -> str | None:
    start_utc, end_utc = _utc(start, "bar_start"), _utc(end, "bar_end")
    zone = ZoneInfo(market.timezone)
    local_start, local_end = start_utc.astimezone(zone), end_utc.astimezone(zone)
    if local_start.date() != local_end.date() or not is_market_open(market.mic, start_utc):
        return None
    start_time = local_start.timetz().replace(tzinfo=None)
    end_time = local_end.timetz().replace(tzinfo=None)
    for index, segment in enumerate(market.sessions):
        if segment.opens <= start_time and end_time <= segment.closes:
            return f"{local_start.date().isoformat()}:{index}"
    return None


def _scheduled_gap(market: Market, left: datetime, right: datetime) -> bool:
    left_utc, right_utc = _utc(left, "gap start"), _utc(right, "gap end")
    if right_utc <= left_utc or right_utc - left_utc > timedelta(days=7):
        return False
    zone = ZoneInfo(market.timezone)
    day = left_utc.astimezone(zone).date()
    last_day = right_utc.astimezone(zone).date()
    holidays = {item.day for item in market.holiday_fixtures}
    while day <= last_day:
        if day.weekday() in market.weekdays and day not in holidays:
            for segment in market.sessions:
                opens = datetime.combine(day, segment.opens, tzinfo=zone).astimezone(timezone.utc)
                closes = datetime.combine(day, segment.closes, tzinfo=zone).astimezone(timezone.utc)
                if opens < right_utc and closes > left_utc:
                    return False
        day += timedelta(days=1)
    return True


def _has_gap(bars: Sequence[MarketBar], market: Market) -> bool:
    for previous, current in zip(bars, bars[1:]):
        if current.bar_start != previous.bar_end and not _scheduled_gap(
            market, previous.bar_end, current.bar_start
        ):
            return True
    return False


def _required_bars(version: StrategyVersion, params: Mapping[str, object]) -> int | None:
    if version.rule is Rule.BREAKOUT_20_CLOSES:
        return int(params.get("lookback", 20)) + 1
    if version.rule is Rule.MA20_RECLAIM:
        return int(params.get("period", 20)) + 1
    if version.rule is Rule.RSI_BOUNCE:
        return int(params["period"]) + 2
    if version.rule is Rule.BULL_FLAG:
        return int(params["impulse_bars"]) + int(params["flag_bars"]) + 1
    return None


def _provenance_reason(
    provenance: Provenance, *, allow_synthetic_fixtures: bool,
) -> ScanReason | None:
    if provenance.rights is GateState.DENIED:
        return ScanReason.DATA_RIGHTS_DENIED
    if provenance.origin is DataOrigin.SYNTHETIC:
        if provenance != FIXTURE_PROVENANCE:
            return ScanReason.DATA_RIGHTS_UNKNOWN
        return None if allow_synthetic_fixtures else ScanReason.FIXTURE_MODE_REQUIRED
    if provenance.rights is not GateState.APPROVED or provenance.verification is not Verification.VERIFIED:
        return ScanReason.DATA_RIGHTS_UNKNOWN
    return ScanReason.PROVIDER_DISABLED


def _late_bar_fills_unscheduled_gap(
    snapshot: InstrumentSnapshot,
    bars: Sequence[MarketBar],
    instrument: Instrument,
    market: Market,
    cutoff: datetime,
    event_time: datetime,
) -> bool:
    """Return true only when late data exactly fills a real missing bar slot."""
    for bar in snapshot.bars:
        if not (
            snapshot.captured_at < bar.available_at <= cutoff
            and bar.bar_end <= event_time
            and bar.instrument_id == instrument.instrument_id
            and bar.mic == instrument.mic
            and bar.symbol == instrument.symbol
            and bar.interval == snapshot.interval
            and bar.provenance == snapshot.provenance
            and _session_id(market, bar.bar_start, bar.bar_end) is not None
        ):
            continue
        for previous, current in zip(bars, bars[1:]):
            if (
                previous.bar_end < current.bar_start
                and not _scheduled_gap(market, previous.bar_end, current.bar_start)
                and bar.bar_start == previous.bar_end
                and bar.bar_end == current.bar_start
            ):
                return True
    return False


def _result(
    instrument: Instrument,
    version: StrategyVersion,
    as_of: datetime,
    outcome: ScanOutcome,
    reason: ScanReason,
    snapshot: InstrumentSnapshot | None = None,
    *,
    session_id: str | None = None,
    event_time: datetime | None = None,
    signal: Signal | None = None,
) -> ScanResult:
    return ScanResult(
        outcome=outcome,
        reason=reason,
        strategy_id=version.strategy_id,
        version_id=version.version_id,
        rule=version.rule,
        instrument_id=instrument.instrument_id,
        symbol=instrument.symbol,
        mic=instrument.mic,
        currency=instrument.currency,
        snapshot_id=snapshot.snapshot_id if snapshot else None,
        snapshot_version=snapshot.snapshot_version if snapshot else None,
        source_id=snapshot.provenance.source_id if snapshot else None,
        session_id=session_id,
        event_time=event_time,
        as_of=as_of,
        signal=signal,
    )


def _preflight_reason(
    version: StrategyVersion,
    params: Mapping[str, object],
    bars: Sequence[MarketBar],
    market: Market,
    snapshot: InstrumentSnapshot,
    session_id: str,
) -> ScanReason | None:
    required = _required_bars(version, params)
    if required is not None:
        window = bars[-required:]
        if _has_gap(window, market):
            return ScanReason.GAP
        if len(bars) < required:
            return ScanReason.INCOMPLETE
        return None

    session_open = params.get("session_open")
    session_end = params.get("session_end")
    if not isinstance(session_open, datetime) or not isinstance(session_end, datetime):
        return ScanReason.INVALID_VERSION_PARAMETERS
    zone = ZoneInfo(market.timezone)
    local_day = date.fromisoformat(session_id.split(":", 1)[0])
    segment_index = int(session_id.rsplit(":", 1)[1])
    segment = market.sessions[segment_index]
    actual_open = datetime.combine(local_day, segment.opens, tzinfo=zone).astimezone(timezone.utc)
    actual_close = datetime.combine(local_day, segment.closes, tzinfo=zone).astimezone(timezone.utc)
    if _utc(session_open, "session_open") != actual_open or _utc(session_end, "session_end") != actual_close:
        return ScanReason.INVALID_VERSION_PARAMETERS
    session_bars = tuple(
        bar for bar in bars
        if actual_open <= bar.bar_start and bar.bar_end <= snapshot.expected_bar_end
    )
    if not session_bars or session_bars[0].bar_start != actual_open:
        return ScanReason.GAP
    if _has_gap(session_bars, market):
        return ScanReason.GAP
    elapsed = snapshot.expected_bar_end - actual_open
    if elapsed <= timedelta(0) or elapsed % snapshot.interval:
        return ScanReason.INCOMPLETE
    if len(session_bars) != elapsed // snapshot.interval:
        return ScanReason.GAP
    return None


def scan_universe(
    universe: Sequence[str],
    snapshots: Sequence[InstrumentSnapshot],
    active_versions: Sequence[StrategyVersion],
    *,
    as_of: datetime,
    max_age: timedelta,
    allow_synthetic_fixtures: bool = False,
) -> tuple[ScanResult, ...]:
    """Evaluate an explicit registry universe against an as-of fixture snapshot.

    Callers must select versions active at the requested as_of from their trusted
    registry. Providers are disabled here. Synthetic fixtures require explicit
    opt-in; this does not change their UNKNOWN rights marker or approve a provider.
    ORB bounds remain immutable absolute session parameters: cross-market or daily
    rebinding requires a separately versioned strategy and is not performed here.
    """
    cutoff = _utc(as_of, "as_of")
    if type(max_age) is not timedelta or max_age <= timedelta(0):
        raise ValueError("max_age must be an explicit positive timedelta")
    if type(allow_synthetic_fixtures) is not bool:
        raise ValueError("allow_synthetic_fixtures must be bool")
    if not isinstance(universe, Sequence) or isinstance(universe, (str, bytes)):
        raise ValueError("universe must be an explicit sequence of instrument IDs")
    universe_ids = tuple(universe)
    if any(type(item) is not str or item not in INSTRUMENTS for item in universe_ids):
        raise ValueError("universe contains an unknown instrument ID")
    if len(set(universe_ids)) != len(universe_ids):
        raise ValueError("universe instrument IDs must be unique")
    if not isinstance(snapshots, Sequence) or not isinstance(active_versions, Sequence):
        raise ValueError("snapshots and active_versions must be sequences")
    if any(type(item) is not InstrumentSnapshot for item in snapshots):
        raise ValueError("snapshots must contain InstrumentSnapshot values")
    if any(type(item) is not StrategyVersion for item in active_versions):
        raise ValueError("active_versions must contain StrategyVersion values")

    eligible_versions = tuple(
        version for version in active_versions if version.created_at <= cutoff
    )
    if len({item.version_id for item in eligible_versions}) != len(eligible_versions):
        raise ValueError("active version IDs must be unique")
    as_of_snapshots = tuple(
        snapshot for snapshot in snapshots if snapshot.captured_at <= cutoff
    )
    allowed_ids = set(universe_ids)
    if any(item.instrument_id not in allowed_ids for item in as_of_snapshots):
        raise ValueError("snapshot is outside the explicit universe")

    versions_by_strategy: dict[str, list[StrategyVersion]] = {}
    for version in eligible_versions:
        versions_by_strategy.setdefault(version.strategy_id, []).append(version)
    snapshots_by_instrument: dict[str, list[InstrumentSnapshot]] = {}
    for snapshot in as_of_snapshots:
        snapshots_by_instrument.setdefault(snapshot.instrument_id, []).append(snapshot)

    results: list[ScanResult] = []
    for instrument_id in universe_ids:
        instrument = INSTRUMENTS[instrument_id]
        market = MARKETS[instrument.mic]
        instrument_snapshots = snapshots_by_instrument.get(instrument_id, [])
        for version in sorted(
            eligible_versions, key=lambda item: (item.strategy_id, item.version_id)
        ):
            if len(versions_by_strategy[version.strategy_id]) > 1:
                results.append(_result(
                    instrument, version, cutoff, ScanOutcome.EXCLUDED,
                    ScanReason.AMBIGUOUS_ACTIVE_VERSION,
                ))
                continue
            if version.rule is Rule.SESSION_ORB:
                results.append(_result(instrument,version,cutoff,ScanOutcome.EXCLUDED,ScanReason.SESSION_ORB_NOT_SUPPORTED))
                continue
            if version.rule in (Rule.FILTER_PIPELINE_V1,Rule.FILTER_PIPELINE_V2):
                results.append(_result(instrument,version,cutoff,ScanOutcome.EXCLUDED,
                    ScanReason.FILTER_PIPELINE_NOT_SUPPORTED))
                continue
            usable_snapshots = tuple(
                item for item in instrument_snapshots if item.expected_bar_end <= cutoff
            )
            if not usable_snapshots:
                reason = (
                    ScanReason.NOT_AVAILABLE_AS_OF if instrument_snapshots
                    else ScanReason.MISSING_SNAPSHOT
                )
                results.append(_result(
                    instrument, version, cutoff, ScanOutcome.EXCLUDED, reason,
                ))
                continue
            if len(usable_snapshots) != 1:
                results.append(_result(
                    instrument, version, cutoff, ScanOutcome.EXCLUDED,
                    ScanReason.AMBIGUOUS_SNAPSHOT,
                ))
                continue
            snapshot = usable_snapshots[0]
            event_time = snapshot.expected_bar_end
            session = _session_id(
                market, event_time - snapshot.interval, event_time
            )
            if (
                snapshot.mic != instrument.mic
                or snapshot.symbol != instrument.symbol
                or snapshot.currency != instrument.currency
            ):
                results.append(_result(
                    instrument, version, cutoff, ScanOutcome.EXCLUDED,
                    ScanReason.IDENTITY_MISMATCH, snapshot,
                    session_id=session, event_time=event_time,
                ))
                continue
            rights_reason = _provenance_reason(
                snapshot.provenance,
                allow_synthetic_fixtures=allow_synthetic_fixtures,
            )
            if rights_reason is not None:
                results.append(_result(
                    instrument, version, cutoff, ScanOutcome.EXCLUDED,
                    rights_reason, snapshot, session_id=session, event_time=event_time,
                ))
                continue
            visible_bars = tuple(
                bar for bar in snapshot.bars
                if bar.available_at <= cutoff and bar.available_at <= snapshot.captured_at
            )
            if any(bar.provenance != snapshot.provenance for bar in visible_bars):
                results.append(_result(
                    instrument, version, cutoff, ScanOutcome.EXCLUDED,
                    ScanReason.PROVENANCE_MISMATCH, snapshot,
                    session_id=session, event_time=event_time,
                ))
                continue
            if any(
                bar.instrument_id != instrument.instrument_id
                or bar.mic != instrument.mic
                or bar.symbol != instrument.symbol
                or bar.interval != snapshot.interval
                for bar in visible_bars
            ):
                results.append(_result(
                    instrument, version, cutoff, ScanOutcome.EXCLUDED,
                    ScanReason.IDENTITY_MISMATCH, snapshot,
                    session_id=session, event_time=event_time,
                ))
                continue
            if event_time > cutoff:
                results.append(_result(
                    instrument, version, cutoff, ScanOutcome.EXCLUDED,
                    ScanReason.NOT_AVAILABLE_AS_OF, snapshot,
                    session_id=session, event_time=event_time,
                ))
                continue
            if session is None:
                results.append(_result(
                    instrument, version, cutoff, ScanOutcome.EXCLUDED,
                    ScanReason.OUTSIDE_SESSION, snapshot, event_time=event_time,
                ))
                continue
            eligible = tuple(sorted(
                (
                    bar for bar in visible_bars
                    if bar.bar_end <= event_time
                ),
                key=lambda bar: (bar.bar_end, bar.bar_start),
            ))
            ends = tuple(bar.bar_end for bar in eligible)
            if len(ends) != len(set(ends)):
                results.append(_result(
                    instrument, version, cutoff, ScanOutcome.EXCLUDED,
                    ScanReason.DUPLICATE_BAR, snapshot,
                    session_id=session, event_time=event_time,
                ))
                continue
            expected = tuple(bar for bar in eligible if bar.bar_end == event_time)
            if not expected:
                if any(
                    bar.bar_end == event_time
                    and snapshot.captured_at < bar.available_at <= cutoff
                    for bar in snapshot.bars
                ):
                    reason = ScanReason.NOT_AVAILABLE_AT_CAPTURE
                elif any(
                    bar.bar_end == event_time and bar.available_at > cutoff
                    for bar in snapshot.bars
                ):
                    reason = ScanReason.NOT_AVAILABLE_AS_OF
                elif eligible:
                    reason = ScanReason.GAP
                else:
                    reason = ScanReason.MISSING_BARS
                results.append(_result(
                    instrument, version, cutoff, ScanOutcome.EXCLUDED, reason, snapshot,
                    session_id=session, event_time=event_time,
                ))
                continue
            current = expected[0]
            if not is_fresh_as_of(current, as_of=cutoff, max_age=max_age):
                results.append(_result(
                    instrument, version, cutoff, ScanOutcome.EXCLUDED,
                    ScanReason.STALE, snapshot, session_id=session, event_time=event_time,
                ))
                continue
            if any(
                _session_id(market, bar.bar_start, bar.bar_end) is None
                for bar in eligible
            ):
                results.append(_result(
                    instrument, version, cutoff, ScanOutcome.EXCLUDED,
                    ScanReason.OUTSIDE_SESSION, snapshot,
                    session_id=session, event_time=event_time,
                ))
                continue
            try:
                params = _typed_parameters(version)
            except ValueError:
                results.append(_result(
                    instrument, version, cutoff, ScanOutcome.EXCLUDED,
                    ScanReason.INVALID_VERSION_PARAMETERS, snapshot,
                    session_id=session, event_time=event_time,
                ))
                continue
            preflight = _preflight_reason(
                version, params, eligible, market, snapshot, session
            )
            required = _required_bars(version, params)
            preflight_bars = eligible[-required:] if required is not None else eligible
            if preflight is ScanReason.GAP and _late_bar_fills_unscheduled_gap(
                snapshot, preflight_bars, instrument, market, cutoff, event_time
            ):
                preflight = ScanReason.NOT_AVAILABLE_AT_CAPTURE
            if preflight is not None:
                results.append(_result(
                    instrument, version, cutoff, ScanOutcome.EXCLUDED,
                    preflight, snapshot, session_id=session, event_time=event_time,
                ))
                continue
            try:
                signal = evaluate(
                    version.rule, eligible, symbol=instrument.symbol, as_of=cutoff,
                    expected_bar_end=event_time, expected_interval=snapshot.interval,
                    params=params,
                    scheduled_gap=lambda left, right: _scheduled_gap(market, left, right),
                )
            except ValueError:
                results.append(_result(
                    instrument, version, cutoff, ScanOutcome.EXCLUDED,
                    ScanReason.INVALID_VERSION_PARAMETERS, snapshot,
                    session_id=session, event_time=event_time,
                ))
                continue
            if signal is None:
                results.append(_result(
                    instrument, version, cutoff, ScanOutcome.NO_SIGNAL,
                    ScanReason.NO_TRIGGER, snapshot, session_id=session,
                    event_time=event_time,
                ))
            else:
                results.append(_result(
                    instrument, version, cutoff, ScanOutcome.SIGNAL,
                    ScanReason.SIGNAL, snapshot, session_id=session,
                    event_time=event_time, signal=signal,
                ))

    return tuple(sorted(
        results,
        key=lambda item: (
            item.mic, item.instrument_id, item.strategy_id, item.version_id,
            item.event_time or datetime.min.replace(tzinfo=timezone.utc),
        ),
    ))
