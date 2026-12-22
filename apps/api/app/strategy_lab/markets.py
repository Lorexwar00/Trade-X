from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from types import MappingProxyType
from typing import Mapping
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
import json
import re

from app.strategy_lab.core import Bar


class DataOrigin(StrEnum):
    SYNTHETIC = "synthetic"
    PROVIDER = "provider"


class Verification(StrEnum):
    UNVERIFIED = "unverified"
    VERIFIED = "verified"


class GateState(StrEnum):
    UNKNOWN = "unknown"
    APPROVED = "approved"
    DENIED = "denied"


@dataclass(frozen=True, slots=True)
class Provenance:
    source_id: str
    origin: DataOrigin
    verification: Verification
    rights: GateState
    live: bool = False

    def __post_init__(self) -> None:
        if type(self.source_id) is not str or not self.source_id.strip():
            raise ValueError("source_id must be non-empty text")
        if type(self.origin) is not DataOrigin or type(self.verification) is not Verification:
            raise ValueError("origin and verification must use their enums")
        if type(self.rights) is not GateState or type(self.live) is not bool:
            raise ValueError("rights and live must use their declared types")
        if self.origin is DataOrigin.SYNTHETIC and (
            self.live or self.verification is not Verification.UNVERIFIED
            or self.rights is not GateState.UNKNOWN
        ):
            raise ValueError("synthetic fixtures must remain unverified, non-live, and rights-unknown")


FIXTURE_PROVENANCE = Provenance(
    source_id="trade-x:synthetic:markets-v1",
    origin=DataOrigin.SYNTHETIC,
    verification=Verification.UNVERIFIED,
    rights=GateState.UNKNOWN,
)


def _iana_timezone(value: object, field: str) -> ZoneInfo:
    if type(value) is not str or not value:
        raise ValueError(f"{field} must be an IANA timezone string")
    try:
        return ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError):
        raise ValueError(f"{field} must be a valid IANA timezone") from None


def _aware_utc(value: object, field: str) -> datetime:
    if type(value) is not datetime or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be a timezone-aware datetime")
    return value.astimezone(timezone.utc)


def _decimal(value: object, field: str) -> Decimal:
    if type(value) is Decimal:
        result = value
    elif type(value) is int:
        result = Decimal(value)
    elif type(value) is str:
        try:
            result = Decimal(value)
        except InvalidOperation:
            raise ValueError(f"{field} must be a finite decimal") from None
    else:
        raise ValueError(f"{field} must be Decimal, integer, or decimal text")
    if not result.is_finite():
        raise ValueError(f"{field} must be finite")
    return result


@dataclass(frozen=True, slots=True)
class SessionSegment:
    # Local wall-clock times in the parent Market.timezone.
    opens: time
    closes: time

    def __post_init__(self) -> None:
        if type(self.opens) is not time or type(self.closes) is not time:
            raise ValueError("session bounds must be datetime.time values")
        if self.opens.tzinfo is not None or self.closes.tzinfo is not None:
            raise ValueError("session bounds must be local wall-clock times without tzinfo")
        if self.opens >= self.closes:
            raise ValueError("session segment must end after it opens")


@dataclass(frozen=True, slots=True)
class HolidayFixture:
    day: date
    label: str = "synthetic-closure-fixture"
    provenance: Provenance = FIXTURE_PROVENANCE

    def __post_init__(self) -> None:
        if type(self.day) is not date:
            raise ValueError("holiday fixture day must be a date, not datetime")
        if type(self.label) is not str or not self.label.strip():
            raise ValueError("holiday fixture label must be non-empty text")
        if type(self.provenance) is not Provenance:
            raise ValueError("holiday fixture requires Provenance")
        if self.provenance.origin is not DataOrigin.SYNTHETIC:
            raise ValueError("these closure fixtures must be synthetic")


@dataclass(frozen=True, slots=True)
class Market:
    mic: str
    country: str
    currency: str
    timezone: str
    sessions: tuple[SessionSegment, ...]
    holiday_fixtures: tuple[HolidayFixture, ...]
    provenance: Provenance = FIXTURE_PROVENANCE
    weekdays: tuple[int, ...] = (0, 1, 2, 3, 4)

    def __post_init__(self) -> None:
        if type(self.mic) is not str or not re.fullmatch(r"[A-Z0-9]{4}", self.mic):
            raise ValueError("MIC must be four uppercase alphanumeric characters")
        if type(self.country) is not str or not re.fullmatch(r"[A-Z]{2}", self.country):
            raise ValueError("country must be an uppercase two-letter code")
        if type(self.currency) is not str or not re.fullmatch(r"[A-Z]{3}", self.currency):
            raise ValueError("currency must be an uppercase three-letter code")
        _iana_timezone(self.timezone, "timezone")
        if type(self.sessions) is not tuple or not self.sessions:
            raise ValueError("sessions must be a non-empty tuple")
        if any(type(item) is not SessionSegment for item in self.sessions):
            raise ValueError("sessions may contain only SessionSegment values")
        if tuple(sorted(self.sessions, key=lambda item: item.opens)) != self.sessions:
            raise ValueError("session segments must be ordered")
        for previous, current in zip(self.sessions, self.sessions[1:]):
            if previous.closes > current.opens:
                raise ValueError("session segments cannot overlap")
        if type(self.holiday_fixtures) is not tuple or any(
            type(item) is not HolidayFixture for item in self.holiday_fixtures
        ):
            raise ValueError("holiday_fixtures must be a tuple of HolidayFixture values")
        if len({item.day for item in self.holiday_fixtures}) != len(self.holiday_fixtures):
            raise ValueError("duplicate holiday fixture date")
        if type(self.provenance) is not Provenance:
            raise ValueError("market requires Provenance")
        if self.provenance.origin is not DataOrigin.SYNTHETIC:
            raise ValueError("registry market fixtures must remain synthetic")
        if type(self.weekdays) is not tuple or any(type(day) is not int for day in self.weekdays):
            raise ValueError("weekdays must be a tuple of integers")
        if len(set(self.weekdays)) != len(self.weekdays) or any(
            day < 0 or day > 6 for day in self.weekdays
        ):
            raise ValueError("weekdays must be unique values from 0 to 6")


class AssetClass(StrEnum):
    EQUITY = "equity"


class CorporateActionKind(StrEnum):
    SPLIT = "split"
    CASH_DIVIDEND = "cash_dividend"


@dataclass(frozen=True, slots=True)
class CorporateAction:
    kind: CorporateActionKind
    effective_date: date
    source_id: str
    split_ratio: Decimal | None = None
    cash_amount: Decimal | None = None
    currency: str | None = None
    provenance: Provenance = FIXTURE_PROVENANCE

    def __post_init__(self) -> None:
        if type(self.kind) is not CorporateActionKind:
            raise ValueError("kind must be a CorporateActionKind")
        if type(self.effective_date) is not date:
            raise ValueError("effective_date must be a date, not datetime")
        if type(self.source_id) is not str or not self.source_id.strip():
            raise ValueError("corporate action requires source_id")
        if type(self.provenance) is not Provenance:
            raise ValueError("corporate action requires Provenance")
        if self.provenance.origin is not DataOrigin.SYNTHETIC:
            raise ValueError("registry corporate actions must remain synthetic")
        if self.kind is CorporateActionKind.SPLIT:
            ratio = _decimal(self.split_ratio, "split_ratio")
            if ratio <= 0 or self.cash_amount is not None or self.currency is not None:
                raise ValueError("split requires a positive ratio and no cash fields")
            object.__setattr__(self, "split_ratio", ratio)
        else:
            amount = _decimal(self.cash_amount, "cash_amount")
            if amount < 0 or type(self.currency) is not str or not re.fullmatch(r"[A-Z]{3}", self.currency):
                raise ValueError("cash dividend requires non-negative amount and currency")
            if self.split_ratio is not None:
                raise ValueError("cash dividend cannot include a split ratio")
            object.__setattr__(self, "cash_amount", amount)


@dataclass(frozen=True, slots=True)
class Instrument:
    instrument_id: str
    mic: str
    symbol: str
    isin: str | None
    asset_class: AssetClass
    currency: str
    timezone: str
    tick_size: Decimal
    lot_size: Decimal
    corporate_actions: tuple[CorporateAction, ...] = ()
    provenance: Provenance = FIXTURE_PROVENANCE

    def __post_init__(self) -> None:
        for name in ("instrument_id", "symbol"):
            value = getattr(self, name)
            if type(value) is not str or not value.strip():
                raise ValueError(f"{name} must be non-empty text")
        if type(self.mic) is not str or not re.fullmatch(r"[A-Z0-9]{4}", self.mic):
            raise ValueError("MIC must be four uppercase alphanumeric characters")
        if type(self.asset_class) is not AssetClass:
            raise ValueError("asset_class must be an AssetClass")
        if type(self.currency) is not str or not re.fullmatch(r"[A-Z]{3}", self.currency):
            raise ValueError("currency must be an uppercase three-letter code")
        _iana_timezone(self.timezone, "instrument timezone")
        if self.isin is not None and (
            type(self.isin) is not str or not re.fullmatch(r"[A-Z]{2}[A-Z0-9]{10}", self.isin)
        ):
            raise ValueError("ISIN must be 12 uppercase alphanumeric characters or None")
        for name in ("tick_size", "lot_size"):
            value = getattr(self, name)
            if type(value) is not Decimal or not value.is_finite() or value <= 0:
                raise ValueError(f"{name} must be a finite positive Decimal")
        if type(self.corporate_actions) is not tuple or any(
            type(action) is not CorporateAction for action in self.corporate_actions
        ):
            raise ValueError("corporate_actions must be a tuple of CorporateAction values")
        if type(self.provenance) is not Provenance or self.provenance.origin is not DataOrigin.SYNTHETIC:
            raise ValueError("registry instruments must have synthetic Provenance")


@dataclass(frozen=True, slots=True, kw_only=True)
class MarketBar(Bar):
    """Core Bar plus explicit market interval and source metadata."""

    instrument_id: str
    mic: str
    interval: timedelta
    provenance: Provenance = FIXTURE_PROVENANCE
    feed: str = "synthetic-fixture"
    adjustment: str = "unverified"
    trade_count: int | None = None
    vwap: Decimal | None = None

    def __post_init__(self) -> None:
        if type(self.instrument_id) is not str or not self.instrument_id.strip():
            raise ValueError("instrument_id must be non-empty text")
        if type(self.mic) is not str or not re.fullmatch(r"[A-Z0-9]{4}", self.mic):
            raise ValueError("MIC must be four uppercase alphanumeric characters")
        if type(self.interval) is not timedelta or self.interval <= timedelta(0):
            raise ValueError("interval must be an explicit positive timedelta")
        for name in ("bar_start", "bar_end", "available_at"):
            value = getattr(self, name)
            if type(value) is not datetime or value.tzinfo is None or value.utcoffset() is None:
                raise ValueError(f"{name} must be a timezone-aware datetime")
        for name in ("open", "high", "low", "close"):
            if type(getattr(self, name)) is not Decimal:
                raise ValueError(f"{name} must be a Decimal")
        if type(self.provenance) is not Provenance:
            raise ValueError("bar requires Provenance")
        if type(self.feed) is not str or not self.feed.strip():
            raise ValueError("feed must be non-empty text")
        if type(self.adjustment) is not str or not self.adjustment.strip():
            raise ValueError("adjustment must be non-empty text")
        if self.trade_count is not None and (
            type(self.trade_count) is not int or self.trade_count < 0
        ):
            raise ValueError("trade_count must be a non-negative integer or None")
        if self.vwap is not None and (
            type(self.vwap) is not Decimal or not self.vwap.is_finite() or self.vwap <= 0
        ):
            raise ValueError("vwap must be a finite positive Decimal or None")
        Bar.__post_init__(self)
        if self.bar_end - self.bar_start != self.interval:
            raise ValueError("bar interval must equal bar_end - bar_start")
        if self.provenance.origin is DataOrigin.SYNTHETIC and self.provenance.live:
            raise ValueError("synthetic bars cannot be marked live")


def _holiday(day: str) -> HolidayFixture:
    # Test vector only; not a claim about an official exchange calendar.
    return HolidayFixture(date.fromisoformat(day))


def _market(
    mic: str,
    country: str,
    currency: str,
    timezone_name: str,
    segments: tuple[tuple[str, str], ...],
    closure_fixture: str,
) -> Market:
    return Market(
        mic=mic,
        country=country,
        currency=currency,
        timezone=timezone_name,
        sessions=tuple(
            SessionSegment(time.fromisoformat(opens), time.fromisoformat(closes))
            for opens, closes in segments
        ),
        holiday_fixtures=(_holiday(closure_fixture),),
    )


_MARKET_ROWS = (
    _market("XNAS", "US", "USD", "America/New_York", (("09:30", "16:00"),), "2026-01-19"),
    _market("XMIL", "IT", "EUR", "Europe/Rome", (("09:00", "17:30"),), "2026-04-06"),
    _market("XETR", "DE", "EUR", "Europe/Berlin", (("09:00", "17:30"),), "2026-04-03"),
    _market("XHKG", "HK", "HKD", "Asia/Hong_Kong", (("09:30", "12:00"), ("13:00", "16:00")), "2026-02-17"),
    _market("XSHG", "CN", "CNY", "Asia/Shanghai", (("09:30", "11:30"), ("13:00", "15:00")), "2026-02-17"),
    _market("XSHE", "CN", "CNY", "Asia/Shanghai", (("09:30", "11:30"), ("13:00", "15:00")), "2026-02-17"),
)

_INSTRUMENT_ROWS = (
    Instrument(
        "XNAS:SYNUS", "XNAS", "SYNUS", None, AssetClass.EQUITY, "USD",
        "America/New_York", Decimal("0.01"), Decimal("1"),
        (CorporateAction(
            CorporateActionKind.SPLIT, date(2026, 6, 15), "synthetic-split",
            split_ratio=Decimal("2"),
        ),),
    ),
    Instrument("XMIL:SYNIT", "XMIL", "SYNIT", None, AssetClass.EQUITY, "EUR",
               "Europe/Rome", Decimal("0.01"), Decimal("1")),
    Instrument("XETR:SYNDE", "XETR", "SYNDE", None, AssetClass.EQUITY, "EUR",
               "Europe/Berlin", Decimal("0.01"), Decimal("1")),
    Instrument("XHKG:SYNHK", "XHKG", "SYNHK", None, AssetClass.EQUITY, "HKD",
               "Asia/Hong_Kong", Decimal("0.01"), Decimal("100")),
    Instrument("XSHG:600000", "XSHG", "600000", None, AssetClass.EQUITY, "CNY",
               "Asia/Shanghai", Decimal("0.01"), Decimal("100")),
    Instrument("XSHE:000001", "XSHE", "000001", None, AssetClass.EQUITY, "CNY",
               "Asia/Shanghai", Decimal("0.01"), Decimal("100")),
)

MARKETS: Mapping[str, Market] = MappingProxyType({market.mic: market for market in _MARKET_ROWS})
INSTRUMENTS: Mapping[str, Instrument] = MappingProxyType(
    {instrument.instrument_id: instrument for instrument in _INSTRUMENT_ROWS}
)

if len(MARKETS) != len(_MARKET_ROWS) or len(INSTRUMENTS) != len(_INSTRUMENT_ROWS):
    raise ValueError("duplicate market MIC or instrument ID")
for _instrument in INSTRUMENTS.values():
    _market_record = MARKETS.get(_instrument.mic)
    if _market_record is None or _instrument.timezone != _market_record.timezone:
        raise ValueError(f"instrument {_instrument.instrument_id} has unknown/inconsistent market")


def is_market_open(mic: str, instant: datetime) -> bool:
    market = MARKETS[mic]
    local = _aware_utc(instant, "instant").astimezone(ZoneInfo(market.timezone))
    if local.weekday() not in market.weekdays:
        return False
    if local.date() in {holiday.day for holiday in market.holiday_fixtures}:
        return False
    local_time = local.timetz().replace(tzinfo=None)
    return any(segment.opens <= local_time < segment.closes for segment in market.sessions)


def is_fresh_as_of(bar: MarketBar, *, as_of: datetime, max_age: timedelta) -> bool:
    if type(bar) is not MarketBar:
        raise ValueError("bar must be a MarketBar")
    cutoff = _aware_utc(as_of, "as_of")
    if type(max_age) is not timedelta or max_age <= timedelta(0):
        raise ValueError("max_age must be an explicit positive timedelta")
    if bar.available_at > cutoff:
        return False
    # Freshness tracks the age of the observed market interval, not when it
    # happened to be imported into this process.
    return cutoff - bar.bar_end <= max_age


@dataclass(frozen=True, slots=True)
class AccessDecision:
    allowed: bool
    reasons: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class AlpacaMarketDataContract:
    # Metadata and parser compatibility only. There is deliberately no transport.
    api_version: str = "v2"
    endpoint_template: str = "/v2/stocks/{symbol}/bars"
    read_only: bool = True
    provider_status: GateState = GateState.UNKNOWN
    rights_status: GateState = GateState.UNKNOWN
    credentials_configured: bool = False
    network_enabled: bool = False
    market_coverage_known: bool = False
    request_fields: tuple[str, ...] = (
        "timeframe", "start", "end", "limit", "sort", "feed", "adjustment", "page_token"
    )
    response_fields: tuple[str, ...] = ("symbol", "t", "o", "h", "l", "c", "v", "n", "vw", "currency")
    pagination_response_field: str = "next_page_token"
    timestamp_mapping_verified: bool = False

    def authorize_read(self, mic: str) -> AccessDecision:
        reasons: list[str] = []
        if type(mic) is not str or not re.fullmatch(r"[A-Z0-9]{4}", mic):
            reasons.append("invalid_mic")
        elif mic not in MARKETS:
            reasons.append("market_unknown")
        if type(self.read_only) is not bool or self.read_only is not True:
            reasons.append("read_only_contract_required")
        if type(self.provider_status) is not GateState or self.provider_status is not GateState.APPROVED:
            reasons.append("provider_status_unknown_or_unapproved")
        if type(self.rights_status) is not GateState or self.rights_status is not GateState.APPROVED:
            reasons.append("data_rights_unknown_or_unapproved")
        if type(self.credentials_configured) is not bool or not self.credentials_configured:
            reasons.append("credentials_not_configured")
        if type(self.network_enabled) is not bool or not self.network_enabled:
            reasons.append("network_disabled")
        if type(self.market_coverage_known) is not bool or not self.market_coverage_known:
            reasons.append("market_coverage_unknown")
        if type(self.timestamp_mapping_verified) is not bool or not self.timestamp_mapping_verified:
            reasons.append("timestamp_mapping_unverified")
        return AccessDecision(allowed=not reasons, reasons=tuple(reasons))


ALPACA_MARKET_DATA = AlpacaMarketDataContract()


def normalize_alpaca_v2_payload(
    payload: Mapping[str, object],
    instrument: Instrument,
    *,
    interval: timedelta,
    available_at_by_start: Mapping[datetime, datetime],
    feed: str,
    adjustment: str,
    provenance: Provenance,
) -> tuple[tuple[MarketBar, ...], str | None]:
    """Pure parser for an already supplied payload. It performs no provider access.

    The timestamp is mapped to bar_start for fixture parsing. Provider data stays denied
    until rights, coverage, credentials, network and timestamp semantics are approved.
    """
    if not isinstance(payload, Mapping):
        raise ValueError("payload must be a mapping")
    if type(instrument) is not Instrument:
        raise ValueError("instrument must be an Instrument")
    if type(interval) is not timedelta or interval <= timedelta(0):
        raise ValueError("interval must be an explicit positive timedelta")
    if not isinstance(available_at_by_start, Mapping):
        raise ValueError("available_at_by_start must be a mapping")
    if type(feed) is not str or not feed.strip():
        raise ValueError("feed must be non-empty text")
    if type(adjustment) is not str or not adjustment.strip():
        raise ValueError("adjustment must be non-empty text")
    if type(provenance) is not Provenance:
        raise ValueError("provenance must be Provenance")

    if provenance.origin is DataOrigin.PROVIDER:
        if provenance.verification is not Verification.VERIFIED:
            raise PermissionError("provider payload provenance is unverified")
        if provenance.rights is not GateState.APPROVED:
            raise PermissionError("provider payload rights are not approved")
        decision = ALPACA_MARKET_DATA.authorize_read(instrument.mic)
        if not decision.allowed:
            raise PermissionError("provider payload denied: " + ",".join(decision.reasons))

    availability: dict[datetime, datetime] = {}
    for raw_start, raw_available_at in available_at_by_start.items():
        start_utc = _aware_utc(raw_start, "availability bar_start")
        available_utc = _aware_utc(raw_available_at, "available_at")
        if start_utc in availability:
            raise ValueError("duplicate availability bar_start after UTC normalization")
        availability[start_utc] = available_utc

    payload_symbol = payload.get("symbol")
    if type(payload_symbol) is not str or payload_symbol != instrument.symbol:
        raise ValueError("payload symbol does not match the instrument")
    payload_currency = payload.get("currency")
    if payload_currency is not None and (
        type(payload_currency) is not str or payload_currency != instrument.currency
    ):
        raise ValueError("payload currency does not match the instrument")

    raw_bars = payload.get("bars")
    token = payload.get("next_page_token")
    if type(raw_bars) is not list:
        raise ValueError("bars must be a list")
    if token is not None and (type(token) is not str or not token):
        raise ValueError("next_page_token must be non-empty text or None")

    result: list[MarketBar] = []
    for row in raw_bars:
        if not isinstance(row, Mapping):
            raise ValueError("each bar must be a mapping")
        raw_timestamp = row.get("t")
        if type(raw_timestamp) is not str:
            raise ValueError("bar t must be ISO timestamp text")
        try:
            start = _aware_utc(
                datetime.fromisoformat(raw_timestamp.replace("Z", "+00:00")), "bar_start"
            )
        except ValueError:
            raise ValueError("bar t must be an ISO timezone-aware timestamp") from None
        if start not in availability:
            raise ValueError("missing explicit point-in-time availability for bar")
        end = start + interval
        available_at = availability[start]
        if available_at < end:
            raise ValueError("available_at cannot precede bar_end")

        open_ = _decimal(row.get("o"), "open")
        high = _decimal(row.get("h"), "high")
        low = _decimal(row.get("l"), "low")
        close = _decimal(row.get("c"), "close")
        raw_volume = row.get("v")
        if type(raw_volume) is not int or raw_volume < 0:
            raise ValueError("volume must be a non-negative integer")
        raw_trade_count = row.get("n")
        if type(raw_trade_count) is not int or raw_trade_count < 0:
            raise ValueError("trade count must be a non-negative integer")
        raw_vwap = row.get("vw")
        vwap = _decimal(raw_vwap, "vwap")
        if vwap <= 0:
            raise ValueError("vwap must be positive")

        result.append(MarketBar(
            symbol=instrument.symbol,
            bar_start=start,
            bar_end=end,
            available_at=available_at,
            open=open_,
            high=high,
            low=low,
            close=close,
            volume=raw_volume,
            instrument_id=instrument.instrument_id,
            mic=instrument.mic,
            interval=interval,
            provenance=provenance,
            feed=feed,
            adjustment=adjustment,
            trade_count=raw_trade_count,
            vwap=vwap,
        ))

    result.sort(key=lambda bar: bar.bar_start)
    for previous, current in zip(result, result[1:]):
        if current.bar_start < previous.bar_end:
            raise ValueError("overlapping or duplicate provider bars")
    return tuple(result), token

    

def normalize_alpaca_v2_json(
    payload_text: str,
    instrument: Instrument,
    *,
    interval: timedelta,
    available_at_by_start: Mapping[datetime, datetime],
    feed: str,
    adjustment: str,
    provenance: Provenance,
) -> tuple[tuple[MarketBar, ...], str | None]:
    """Decode JSON with exact Decimal price fields, then use the same fail-closed parser."""
    if type(payload_text) is not str:
        raise ValueError("payload_text must be a JSON string")

    def reject_constant(value: str) -> object:
        raise ValueError(f"non-finite JSON number is not allowed: {value}")

    try:
        payload = json.loads(
            payload_text,
            parse_float=Decimal,
            parse_int=int,
            parse_constant=reject_constant,
        )
    except (json.JSONDecodeError, InvalidOperation, ValueError) as exc:
        raise ValueError("invalid Alpaca-shaped JSON payload") from exc
    if not isinstance(payload, Mapping):
        raise ValueError("JSON payload must decode to an object")
    return normalize_alpaca_v2_payload(
        payload,
        instrument,
        interval=interval,
        available_at_by_start=available_at_by_start,
        feed=feed,
        adjustment=adjustment,
        provenance=provenance,
    )
