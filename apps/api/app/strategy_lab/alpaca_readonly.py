from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from math import isfinite
import json
import os
import re
import time
import threading
from email.utils import parsedate_to_datetime
from typing import Callable, Generic, Mapping, Protocol, Sequence, TypeVar
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


HOST = "https://data.alpaca.markets"
STOCK_BARS_PATH = "/v2/stocks/bars"
CRYPTO_QUOTES_PATH = "/v1beta3/crypto/us/quotes"
CRYPTO_TRADES_PATH = "/v1beta3/crypto/us/trades"
AVAILABILITY_BASIS = "historical_retrieval_not_as_observed"
MAX_SYMBOLS = 5
MAX_PAGE_SIZE = 1_000  # lower than Alpaca's maximum; keeps each result bounded
MAX_PAGES = 5
MAX_RESPONSE_BYTES = 2_000_000
MAX_WINDOW = timedelta(days=31)
MAX_TIMEOUT_SECONDS = 10.0
MAX_RETRIES = 2
ALLOWED_PATHS=frozenset({STOCK_BARS_PATH,CRYPTO_QUOTES_PATH,CRYPTO_TRADES_PATH})
MAX_TOTAL_SECONDS=15.0
MAX_TOTAL_RESPONSE_BYTES=5_000_000
MAX_TOTAL_RECORDS=5_000
MAX_JSON_DEPTH=32
MAX_SESSION_WINDOWS=128
MAX_SESSION_DURATION=timedelta(days=1)
MAX_AGGREGATION_BUCKETS=50_000
MAX_NUMERIC_CHARS=64
_FETCH_GATE=threading.BoundedSemaphore(1)


class AlpacaReadError(RuntimeError):
    """Safe, non-provider-body error; never contains credentials or raw response text."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True, slots=True)
class ReadAccessProof:
    """Explicit, fail-closed approval supplied by the caller; all default false."""

    provider_approved: bool = False
    rights_approved: bool = False
    network_approved: bool = False
    coverage_approved: bool = False
    event_timestamp_mapping_verified: bool = False

    def require(self) -> None:
        fields = (
            self.provider_approved, self.rights_approved, self.network_approved,
            self.coverage_approved, self.event_timestamp_mapping_verified,
        )
        if any(type(value) is not bool or not value for value in fields):
            raise AlpacaReadError("market_data_access_not_approved")


@dataclass(frozen=True, slots=True, repr=False)
class AlpacaCredentials:
    key_id: str = field(repr=False)
    secret_key: str = field(repr=False)

    def __post_init__(self) -> None:
        for value in (self.key_id, self.secret_key):
            if type(value) is not str or not value or len(value) > 512:
                raise AlpacaReadError("credentials_invalid")
            if not value.isascii() or any(ord(char) < 33 or ord(char) > 126 for char in value):
                raise AlpacaReadError("credentials_invalid")

    def _headers(self) -> dict[str, str]:
        return {
            "accept": "application/json",
            "APCA-API-KEY-ID": self.key_id,
            "APCA-API-SECRET-KEY": self.secret_key,
        }


def credentials_from_env(environ: Mapping[str, str] | None = None) -> AlpacaCredentials:
    source = os.environ if environ is None else environ
    key_id = source.get("TX_ALPACA_KEY_ID")
    secret_key = source.get("TX_ALPACA_SECRET_KEY")
    if not key_id or not secret_key:
        raise AlpacaReadError("credentials_missing")
    return AlpacaCredentials(key_id, secret_key)


@dataclass(frozen=True, slots=True)
class HttpResponse:
    status: int
    headers: Mapping[str, str]
    body: bytes


class Transport(Protocol):
    def get(self, url: str, headers: Mapping[str, str], timeout: float) -> HttpResponse: ...


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        return None


def _validate_provider_url(url: str) -> None:
    if type(url) is not str: raise AlpacaReadError("provider_url_rejected")
    try:
        parts=urlsplit(url)
    except (ValueError,TypeError):
        raise AlpacaReadError("provider_url_rejected") from None
    if parts.scheme != "https" or parts.netloc != "data.alpaca.markets" or parts.username is not None or parts.password is not None or parts.port is not None or parts.fragment or parts.path not in ALLOWED_PATHS:
        raise AlpacaReadError("provider_url_rejected")


class UrllibTransport:
    """HTTPS GET-only transport pinned to exact Alpaca data host and endpoints."""
    def get(self,url: str,headers: Mapping[str,str],timeout: float) -> HttpResponse:
        _validate_provider_url(url)
        request=Request(url,headers=dict(headers),method="GET")
        opener=build_opener(ProxyHandler({}),_NoRedirect())  # ignore ambient HTTP(S)_PROXY
        try:
            with opener.open(request,timeout=timeout) as response:
                length=response.headers.get("Content-Length")
                if length is not None and (not length.isdecimal() or int(length)>MAX_RESPONSE_BYTES):
                    raise AlpacaReadError("provider_response_too_large")
                body=response.read(MAX_RESPONSE_BYTES+1)
                if len(body)>MAX_RESPONSE_BYTES: raise AlpacaReadError("provider_response_too_large")
                return HttpResponse(int(response.status),dict(response.headers.items()),body)
        except HTTPError as exc:
            # Never read provider error body; no redirect is followed.
            try:
                return HttpResponse(int(exc.code),dict(exc.headers.items()) if exc.headers else {},b"")
            finally:
                exc.close()
        except (URLError,TimeoutError,OSError):
            raise AlpacaReadError("provider_transport_error") from None


@dataclass(frozen=True, slots=True)
class HistoricalBar:
    symbol: str
    bar_start: datetime
    bar_end: datetime
    source_timestamp: str
    source_interval: timedelta
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: int | None
    trade_count: int | None
    vwap: Decimal | None
    feed: str
    adjustment: str
    retrieved_at: datetime
    availability_basis: str = AVAILABILITY_BASIS

    def __post_init__(self) -> None:
        _aware_utc(self.bar_start, "bar_start")
        _aware_utc(self.bar_end, "bar_end")
        _aware_utc(self.retrieved_at, "retrieved_at")
        if self.bar_end <= self.bar_start or self.bar_end - self.bar_start != self.source_interval:
            raise AlpacaReadError("bar_interval_invalid")
        if self.availability_basis != AVAILABILITY_BASIS:
            raise AlpacaReadError("availability_basis_invalid")
        if self.low > min(self.open, self.close) or self.high < max(self.open, self.close) or self.low > self.high:
            raise AlpacaReadError("bar_ohlc_invalid")
        if self.volume is not None and (type(self.volume) is not int or self.volume < 0):
            raise AlpacaReadError("bar_volume_invalid")


@dataclass(frozen=True, slots=True)
class HistoricalQuote:
    symbol: str
    event_time: datetime
    source_timestamp: str
    bid_price: Decimal
    bid_size: Decimal
    ask_price: Decimal
    ask_size: Decimal
    retrieved_at: datetime
    location: str = "us"
    availability_basis: str = AVAILABILITY_BASIS

    def __post_init__(self) -> None:
        _aware_utc(self.event_time, "event_time")
        _aware_utc(self.retrieved_at, "retrieved_at")
        if min(self.bid_price, self.ask_price, self.bid_size, self.ask_size) < 0:
            raise AlpacaReadError("quote_value_invalid")
        if self.bid_size > 0 and self.bid_price <= 0 or self.ask_size > 0 and self.ask_price <= 0:
            raise AlpacaReadError("quote_price_invalid")
        if self.availability_basis != AVAILABILITY_BASIS:
            raise AlpacaReadError("availability_basis_invalid")


    @property
    def l1_feature_usable(self) -> bool:
        return self.bid_price > 0 and self.ask_price > 0 and self.bid_size > 0 and self.ask_size > 0 and self.bid_price <= self.ask_price


@dataclass(frozen=True, slots=True)
class HistoricalTrade:
    symbol: str
    event_time: datetime
    source_timestamp: str
    price: Decimal
    size: Decimal
    retrieved_at: datetime
    trade_id: int | None = None
    taker_side: str | None = None
    location: str = "us"
    availability_basis: str = AVAILABILITY_BASIS

    def __post_init__(self) -> None:
        _aware_utc(self.event_time, "event_time")
        _aware_utc(self.retrieved_at, "retrieved_at")
        if self.trade_id is not None and (type(self.trade_id) is not int or self.trade_id < 0):
            raise AlpacaReadError("trade_id_invalid")
        if self.taker_side is not None and self.taker_side not in {"B", "S"}:
            raise AlpacaReadError("trade_side_invalid")
        if self.price <= 0 or self.size <= 0:
            raise AlpacaReadError("trade_value_invalid")
        if self.availability_basis != AVAILABILITY_BASIS:
            raise AlpacaReadError("availability_basis_invalid")


T = TypeVar("T")


@dataclass(frozen=True, slots=True)
class HistoricalResult(Generic[T]):
    requested_symbols: tuple[str, ...]
    records: tuple[T, ...]
    requested_start: datetime
    requested_end: datetime
    retrieved_at: datetime
    complete: bool  # only says provider pagination ended; never implies market coverage completeness
    pages_fetched: int
    missing_symbols: tuple[str, ...]  # no returned records only; coverage unknown
    next_page_token: str | None
    source: str
    feed: str
    availability_basis: str = AVAILABILITY_BASIS
    coverage_note: str = "Only records returned by this query are represented; no listing, entitlement, or full-market coverage is claimed."

    def __post_init__(self) -> None:
        _aware_utc(self.requested_start, "requested_start")
        _aware_utc(self.requested_end, "requested_end")
        _aware_utc(self.retrieved_at, "retrieved_at")
        if self.requested_start >= self.requested_end or self.pages_fetched < 1:
            raise AlpacaReadError("result_bounds_invalid")
        if type(self.complete) is not bool or self.availability_basis != AVAILABILITY_BASIS:
            raise AlpacaReadError("result_metadata_invalid")
        if self.complete and self.next_page_token is not None:
            raise AlpacaReadError("result_pagination_invalid")


@dataclass(frozen=True, slots=True)
class SessionWindow:
    """Verified venue-local session bounds converted to aware UTC by the caller."""

    opens_at: datetime
    closes_at: datetime

    def __post_init__(self) -> None:
        _aware_utc(self.opens_at, "session open")
        _aware_utc(self.closes_at, "session close")
        if self.opens_at >= self.closes_at:
            raise AlpacaReadError("session_window_invalid")


@dataclass(frozen=True, slots=True)
class AggregatedBar:
    symbol: str
    bar_start: datetime
    bar_end: datetime
    target_interval: timedelta
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: int | None
    source_interval: timedelta
    child_count: int
    feed: str
    adjustment: str
    retrieved_at: datetime
    availability_basis: str = AVAILABILITY_BASIS


@dataclass(frozen=True, slots=True)
class AggregationResult:
    bars: tuple[AggregatedBar, ...]
    dropped_incomplete_buckets: int
    source_pages_complete: bool
    note: str = "Only fully populated, contiguous intraday buckets are emitted; this is retrospective provider data, not point-in-time evidence."


def aggregate_contiguous_bars(result: HistoricalResult[HistoricalBar], *, target_interval: timedelta,
                              sessions: Sequence[SessionWindow]) -> AggregationResult:
    if type(result) is not HistoricalResult or type(result.records) is not tuple or len(result.records)>MAX_TOTAL_RECORDS or any(type(x) is not HistoricalBar for x in result.records):
        raise AlpacaReadError("aggregation_source_invalid")
    if type(result.requested_symbols) is not tuple or not 1<=len(result.requested_symbols)<=MAX_SYMBOLS or any(type(x) is not str for x in result.requested_symbols) or len(set(result.requested_symbols))!=len(result.requested_symbols):
        raise AlpacaReadError("aggregation_source_invalid")
    _bounds(result.requested_start,result.requested_end)
    if not result.complete: raise AlpacaReadError("aggregation_source_incomplete")
    if type(target_interval) is not timedelta or target_interval<=timedelta(0) or target_interval>=timedelta(days=1):
        raise AlpacaReadError("higher_interval_requires_verified_daily_close")
    if isinstance(sessions,(str,bytes)) or not isinstance(sessions,Sequence) or not 1<=len(sessions)<=MAX_SESSION_WINDOWS or any(type(x) is not SessionWindow for x in sessions):
        raise AlpacaReadError("session_window_invalid")
    if any(s.closes_at-s.opens_at>MAX_SESSION_DURATION or _datetime_ns(s.opens_at)%60_000_000_000 or _datetime_ns(s.closes_at)%60_000_000_000 for s in sessions):
        raise AlpacaReadError("session_window_invalid")
    ss=tuple(sorted(sessions,key=lambda x:_datetime_ns(x.opens_at)))
    if any(a.closes_at>b.opens_at for a,b in zip(ss,ss[1:])): raise AlpacaReadError("session_windows_overlap")
    if not result.records:
        return AggregationResult((),0,result.complete,"No source bars returned; session coverage is unknown and no bars were synthesized.")
    source_intervals={x.source_interval for x in result.records}
    if len(source_intervals)!=1: raise AlpacaReadError("mixed_source_intervals")
    source_interval=next(iter(source_intervals))
    if source_interval!=timedelta(minutes=1): raise AlpacaReadError("source_interval_not_verified")
    if target_interval<=source_interval or target_interval%source_interval: raise AlpacaReadError("target_interval_not_multiple")
    req_start,req_end=_datetime_ns(result.requested_start),_datetime_ns(result.requested_end)
    retrieved=_datetime_ns(result.retrieved_at)
    cutoff=min(req_end,retrieved)
    expected_children=target_interval//source_interval
    expected_keys:set[tuple[str,int]]=set(); partial_tail_keys:set[tuple[str,int]]=set()
    for session in ss:
        open_ns,close_ns=_datetime_ns(session.opens_at),_datetime_ns(session.closes_at)
        duration_ns=close_ns-open_ns; bucket_ns=_duration_ns(target_interval)
        count=duration_ns//bucket_ns; remainder=duration_ns%bucket_ns
        # Select only whole buckets intersecting verified requested/observed time.
        first=max(0,(req_start-open_ns+bucket_ns-1)//bucket_ns)
        last=min(count,(cutoff-open_ns)//bucket_ns)
        n=max(0,last-first)*len(result.requested_symbols)
        if len(expected_keys)+len(partial_tail_keys)+n>MAX_AGGREGATION_BUCKETS:
            raise AlpacaReadError("aggregation_bucket_budget_exceeded")
        for i in range(first,last):
            bstart=open_ns+i*bucket_ns
            for symbol in result.requested_symbols: expected_keys.add((symbol,bstart))
        if remainder:
            bstart=open_ns+count*bucket_ns
            if req_start<=bstart and close_ns<=cutoff:
                if len(expected_keys)+len(partial_tail_keys)+len(result.requested_symbols)>MAX_AGGREGATION_BUCKETS:
                    raise AlpacaReadError("aggregation_bucket_budget_exceeded")
                for symbol in result.requested_symbols: partial_tail_keys.add((symbol,bstart))
    ordered=sorted(result.records,key=lambda x:(x.symbol,_timestamp_ns(x.source_timestamp)))
    prev_end:dict[str,int]={}; groups:dict[tuple[str,int],list[HistoricalBar]]={}
    for bar in ordered:
        if bar.symbol not in result.requested_symbols: raise AlpacaReadError("aggregation_source_invalid")
        start_ns=_timestamp_ns(bar.source_timestamp); end_ns=start_ns+_duration_ns(bar.source_interval)
        if start_ns!=_datetime_ns(bar.bar_start): raise AlpacaReadError("source_bar_submicro_precision_not_supported")
        if start_ns<req_start or end_ns>req_end or end_ns>retrieved or end_ns>_datetime_ns(bar.retrieved_at):
            raise AlpacaReadError("source_bar_not_complete_inside_retrieved_window")
        if bar.symbol in prev_end and start_ns<prev_end[bar.symbol]: raise AlpacaReadError("source_bars_overlap")
        prev_end[bar.symbol]=end_ns
        matching=[s for s in ss if _datetime_ns(s.opens_at)<=start_ns and end_ns<=_datetime_ns(s.closes_at)]
        if len(matching)!=1: raise AlpacaReadError("bar_outside_verified_session")
        session=matching[0]; open_ns=_datetime_ns(session.opens_at); bucket_ns=_duration_ns(target_interval)
        idx=(start_ns-open_ns)//bucket_ns; bstart=open_ns+idx*bucket_ns; bend=bstart+bucket_ns
        if bend>_datetime_ns(session.closes_at): continue  # counted once as a partial tail below
        if start_ns<bstart or start_ns+_duration_ns(source_interval)>bend or (start_ns-bstart)%_duration_ns(source_interval):
            raise AlpacaReadError("source_bar_off_bucket_grid")
        if (bar.symbol,bstart) in expected_keys: groups.setdefault((bar.symbol,bstart),[]).append(bar)
    output=[]; dropped=len(partial_tail_keys)
    for symbol,start_ns in sorted(expected_keys):
        children=groups.get((symbol,start_ns),[])
        children.sort(key=lambda x:_timestamp_ns(x.source_timestamp))
        if len(children)!=expected_children or any(_timestamp_ns(x.source_timestamp)!=start_ns+i*_duration_ns(source_interval) for i,x in enumerate(children)):
            dropped+=1; continue
        if len({(x.feed,x.adjustment) for x in children})!=1: raise AlpacaReadError("mixed_source_metadata")
        volume=None if any(x.volume is None for x in children) else sum(x.volume for x in children if x.volume is not None)
        start=datetime.fromtimestamp(start_ns//1_000_000_000,tz=timezone.utc)
        output.append(AggregatedBar(symbol,start,start+target_interval,target_interval,children[0].open,
            max(x.high for x in children),min(x.low for x in children),children[-1].close,volume,
            source_interval,expected_children,children[0].feed,children[0].adjustment,
            max(x.retrieved_at for x in children)))
    return AggregationResult(tuple(output),dropped,result.complete,
        "Only full, contiguous session-anchored buckets with returned source bars are emitted; omissions are not imputed. Raw historical retrieval is not as-observed evidence.")


def _aware_utc(value: object, field_name: str) -> datetime:
    if type(value) is not datetime or value.tzinfo is None or value.utcoffset() is None:
        raise AlpacaReadError("timestamp_invalid")
    return value.astimezone(timezone.utc)


_TS_RE=re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.(\d{1,9}))?(Z|[+-]\d{2}:\d{2})$")
def _duration_ns(value: timedelta) -> int:
    if type(value) is not timedelta: raise AlpacaReadError("duration_invalid")
    return ((value.days*86400+value.seconds)*1_000_000+value.microseconds)*1_000
def _datetime_ns(value: datetime) -> int:
    dt=_aware_utc(value,"timestamp"); delta=dt-datetime(1970,1,1,tzinfo=timezone.utc)
    return ((delta.days*86400+delta.seconds)*1_000_000+delta.microseconds)*1_000
def _timestamp_ns(value: object) -> int:
    if type(value) is not str or len(value)>64: raise AlpacaReadError("provider_timestamp_invalid")
    m=_TS_RE.fullmatch(value)
    if not m: raise AlpacaReadError("provider_timestamp_invalid")
    offset=m.group(3)
    if offset!="Z" and (int(offset[1:3])>23 or int(offset[4:6])>59): raise AlpacaReadError("provider_timestamp_invalid")
    try: base=datetime.fromisoformat(m.group(1)+("+00:00" if offset=="Z" else offset)).astimezone(timezone.utc)
    except (ValueError,OverflowError): raise AlpacaReadError("provider_timestamp_invalid") from None
    delta=base-datetime(1970,1,1,tzinfo=timezone.utc)
    fractional=int((m.group(2) or "").ljust(9,"0"))
    return (delta.days*86400+delta.seconds)*1_000_000_000+fractional
def _timestamp(value: object) -> tuple[datetime,str]:
    ns=_timestamp_ns(value)
    return datetime.fromtimestamp(ns//1_000_000_000,tz=timezone.utc).replace(microsecond=(ns%1_000_000_000)//1_000),value


def _decimal(value: object) -> Decimal:
    if type(value) is Decimal: result=value
    elif type(value) is int and len(str(abs(value)))<=MAX_NUMERIC_CHARS: result=Decimal(value)
    elif type(value) is str and len(value)<=MAX_NUMERIC_CHARS:
        try: result=Decimal(value)
        except InvalidOperation: raise AlpacaReadError("provider_number_invalid") from None
    else: raise AlpacaReadError("provider_number_invalid")
    if not result.is_finite() or len(result.as_tuple().digits)>50 or abs(result.as_tuple().exponent)>64 or (result and (result.adjusted()>30 or result.adjusted() < -30)):
        raise AlpacaReadError("provider_number_invalid")
    return result

def _json_object(body: bytes) -> Mapping[str,object]:
    if type(body) is not bytes or len(body)>MAX_RESPONSE_BYTES: raise AlpacaReadError("provider_response_too_large")
    def reject_constant(_value: str) -> object: raise ValueError
    def parse_int(raw: str) -> int:
        if len(raw)>MAX_NUMERIC_CHARS: raise ValueError
        n=int(raw)
        if abs(n)>10**30: raise ValueError
        return n
    def parse_float(raw: str) -> Decimal:
        if len(raw)>MAX_NUMERIC_CHARS: raise ValueError
        value=Decimal(raw)
        if not value.is_finite() or len(value.as_tuple().digits)>50 or abs(value.as_tuple().exponent)>64 or (value and (value.adjusted()>30 or value.adjusted() < -30)): raise ValueError
        return value
    def unique(pairs: list[tuple[str,object]]) -> dict[str,object]:
        out={}
        for k,v in pairs:
            if k in out: raise ValueError
            out[k]=v
        return out
    try: text=body.decode("utf-8")
    except UnicodeDecodeError: raise AlpacaReadError("provider_response_invalid") from None
    depth=0; in_string=False; escaped=False
    for ch in text:
        if in_string:
            if escaped: escaped=False
            elif ch=="\\": escaped=True
            elif ch=='"': in_string=False
        elif ch=='"': in_string=True
        elif ch in "[{":
            depth+=1
            if depth>MAX_JSON_DEPTH: raise AlpacaReadError("provider_response_invalid")
        elif ch in "]}":
            depth-=1
            if depth<0: raise AlpacaReadError("provider_response_invalid")
    try: value=json.loads(text,parse_float=parse_float,parse_int=parse_int,parse_constant=reject_constant,object_pairs_hook=unique)
    except (json.JSONDecodeError,ValueError,InvalidOperation,RecursionError): raise AlpacaReadError("provider_response_invalid") from None
    if not isinstance(value,Mapping): raise AlpacaReadError("provider_response_invalid")
    return value


def _bounds(start: datetime, end: datetime) -> tuple[datetime, datetime]:
    start_utc, end_utc = _aware_utc(start, "start"), _aware_utc(end, "end")
    if start_utc >= end_utc or end_utc - start_utc > MAX_WINDOW:
        raise AlpacaReadError("request_window_invalid")
    return start_utc, end_utc


def _symbols(values: Sequence[str], *, crypto: bool) -> tuple[str, ...]:
    if isinstance(values, (str, bytes)) or not isinstance(values, Sequence) or not 1 <= len(values) <= MAX_SYMBOLS:
        raise AlpacaReadError("symbols_invalid")
    pattern = re.compile(r"[A-Z0-9]{2,12}/[A-Z0-9]{2,12}" if crypto else r"[A-Z][A-Z0-9.\-]{0,14}")
    normalized: list[str] = []
    for item in values:
        if type(item) is not str or not pattern.fullmatch(item):
            raise AlpacaReadError("symbols_invalid")
        normalized.append(item)
    if len(set(normalized)) != len(normalized):
        raise AlpacaReadError("symbols_duplicate")
    return tuple(normalized)


def _controls(page_size: int, max_pages: int, timeout: float, retries: int) -> None:
    if type(page_size) is not int or not 1 <= page_size <= MAX_PAGE_SIZE:
        raise AlpacaReadError("page_size_invalid")
    if type(max_pages) is not int or not 1 <= max_pages <= MAX_PAGES:
        raise AlpacaReadError("page_limit_invalid")
    if type(timeout) not in (int, float) or not isfinite(float(timeout)) or not 0 < timeout <= MAX_TIMEOUT_SECONDS:
        raise AlpacaReadError("timeout_invalid")
    if type(retries) is not int or not 0 <= retries <= MAX_RETRIES:
        raise AlpacaReadError("retry_limit_invalid")


def _time_text(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


@dataclass(slots=True)
class _RequestBudget:
    deadline: float
    bytes_left: int = MAX_TOTAL_RESPONSE_BYTES
    rows_left: int = MAX_TOTAL_RECORDS
    def remaining_seconds(self) -> float:
        return self.deadline-time.monotonic()
    def consume_bytes(self,n:int) -> None:
        if type(n) is not int or n<0 or n>self.bytes_left: raise AlpacaReadError("provider_total_budget_exceeded")
        self.bytes_left-=n
    def consume_rows(self,n:int) -> None:
        if type(n) is not int or n<0 or n>self.rows_left: raise AlpacaReadError("provider_total_budget_exceeded")
        self.rows_left-=n

def _retry_delay(headers: Mapping[str,str]) -> float:
    raw=next((v.strip() for k,v in headers.items() if k.lower()=="retry-after"),"")
    if not raw: return 0.25
    try:
        delay=float(raw)
        return max(0.0,delay) if isfinite(delay) else MAX_TOTAL_SECONDS
    except (TypeError,ValueError):
        try:
            instant=parsedate_to_datetime(raw)
            if instant.tzinfo is None: return MAX_TOTAL_SECONDS
            return max(0.0,(instant.astimezone(timezone.utc)-datetime.now(timezone.utc)).total_seconds())
        except (TypeError,ValueError,OverflowError): return MAX_TOTAL_SECONDS

def _get_json(transport: Transport,url: str,credentials: AlpacaCredentials,*,timeout: float,retries: int,
              sleep: Callable[[float],None],budget: _RequestBudget | None = None) -> Mapping[str,object]:
    _validate_provider_url(url)
    budget=budget or _RequestBudget(time.monotonic()+MAX_TOTAL_SECONDS)
    for attempt in range(retries+1):
        remaining=budget.remaining_seconds()
        if remaining<=0: raise AlpacaReadError("provider_deadline_exceeded")
        response=transport.get(url,credentials._headers(),min(float(timeout),remaining))
        if budget.remaining_seconds()<=0: raise AlpacaReadError("provider_deadline_exceeded")
        if type(response) is not HttpResponse: raise AlpacaReadError("provider_response_invalid")
        budget.consume_bytes(len(response.body))
        if response.status==200: return _json_object(response.body)
        if response.status in (429,500,502,503,504) and attempt<retries:
            delay=_retry_delay(response.headers)
            remaining=budget.remaining_seconds()
            if delay>remaining: raise AlpacaReadError("provider_rate_limited")  # defer; never retry before server allows
            sleep(delay)
            if budget.remaining_seconds()<=0: raise AlpacaReadError("provider_deadline_exceeded")
            continue
        if response.status in (301,302,303,307,308): raise AlpacaReadError("provider_redirect_rejected")
        if response.status==401: raise AlpacaReadError("provider_auth_rejected")
        if response.status==403: raise AlpacaReadError("provider_access_or_entitlement_denied")
        if response.status==429: raise AlpacaReadError("provider_rate_limited")
        if 500<=response.status<=599: raise AlpacaReadError("provider_temporarily_unavailable")
        raise AlpacaReadError("provider_request_rejected")
    raise AlpacaReadError("provider_temporarily_unavailable")


def _parse_payload_rows(payload: Mapping[str, object], key: str, requested: tuple[str, ...], page_size: int):
    grouped = payload.get(key)
    token = payload.get("next_page_token")
    if not isinstance(grouped, Mapping):
        raise AlpacaReadError("provider_result_shape_invalid")
    if token is not None and (type(token) is not str or not token or len(token) > 512):
        raise AlpacaReadError("provider_page_token_invalid")
    count = 0
    for symbol, rows in grouped.items():
        if type(symbol) is not str or symbol not in requested or type(rows) is not list:
            raise AlpacaReadError("provider_result_shape_invalid")
        count += len(rows)
        if count > page_size:
            raise AlpacaReadError("provider_page_oversized")
    return grouped, token


def _fetch_impl(*, path: str,key: str,symbols: tuple[str,...],start: datetime,end: datetime,
    base_params: Mapping[str,str],record_parser: Callable[[str,Mapping[str,object],datetime],T],
    source: str,feed: str,access: ReadAccessProof,credentials: AlpacaCredentials,
    transport: Transport|None,page_size: int,max_pages: int,timeout: float,retries: int,
    clock: Callable[[],datetime],sleep: Callable[[float],None],budget: _RequestBudget) -> HistoricalResult[T]:
    access.require(); _controls(page_size,max_pages,timeout,retries)
    start_utc,end_utc=_bounds(start,end); start_ns,end_ns=_datetime_ns(start_utc),_datetime_ns(end_utc)
    client=UrllibTransport() if transport is None else transport
    records:list[T]=[]; seen_tokens:set[str]=set(); seen_trade_ids:dict[tuple[str,int],tuple[object,...]]={}; seen_bars:set[tuple[str,int]]=set()
    page_token=None; complete=False; pages_fetched=0; last_retrieved=_aware_utc(clock(),"clock")
    for _ in range(max_pages):
        if budget.remaining_seconds()<=0: raise AlpacaReadError("provider_deadline_exceeded")
        params=dict(base_params); params.update({"symbols":",".join(symbols),"start":_time_text(start_utc),"end":_time_text(end_utc),"limit":str(page_size),"sort":"asc"})
        if page_token is not None: params["page_token"]=page_token
        url=HOST+path+"?"+urlencode(params); _validate_provider_url(url)
        payload=_get_json(client,url,credentials,timeout=timeout,retries=retries,sleep=sleep,budget=budget)
        grouped,next_token=_parse_payload_rows(payload,key,symbols,page_size)
        pages_fetched+=1; retrieved_now=_aware_utc(clock(),"clock")
        if retrieved_now<last_retrieved: raise AlpacaReadError("provider_clock_regressed")
        last_retrieved=retrieved_now; retrieved_ns=_datetime_ns(last_retrieved)
        budget.consume_rows(sum(len(rows) for rows in grouped.values()))
        for symbol,rows in grouped.items():
            for row in rows:
                if not isinstance(row,Mapping): raise AlpacaReadError("provider_record_invalid")
                record=record_parser(symbol,row,last_retrieved)
                instant_ns=_timestamp_ns(record.source_timestamp)  # preserves all 9 source fractional digits
                if instant_ns>retrieved_ns: raise AlpacaReadError("provider_event_after_retrieval")
                if isinstance(record,HistoricalBar):
                    end_bar_ns=instant_ns+_duration_ns(record.source_interval)
                    if instant_ns<start_ns: raise AlpacaReadError("provider_record_before_requested_start")
                    if instant_ns>=end_ns: continue  # query end is inclusive; Trade-X interval is half-open
                    if end_bar_ns>end_ns or end_bar_ns>retrieved_ns:
                        raise AlpacaReadError("bar_not_complete_as_of_retrieval")
                    identity=(symbol,instant_ns)
                    if identity in seen_bars: raise AlpacaReadError("provider_duplicate_bar")
                    seen_bars.add(identity)
                else:
                    if instant_ns<start_ns: raise AlpacaReadError("provider_record_before_requested_start")
                    if instant_ns>=end_ns: continue
                if isinstance(record,HistoricalTrade) and record.trade_id is not None:
                    key_id=(symbol,record.trade_id)
                    content=(instant_ns,record.price,record.size,record.taker_side,record.location)
                    prior=seen_trade_ids.get(key_id)
                    if prior is not None:
                        if prior!=content: raise AlpacaReadError("provider_trade_id_conflict")
                        continue
                    seen_trade_ids[key_id]=content
                records.append(record)
        if next_token is None: complete=True; page_token=None; break
        if next_token in seen_tokens: raise AlpacaReadError("provider_pagination_cycle")
        seen_tokens.add(next_token); page_token=next_token
    records.sort(key=lambda x:(x.symbol,_timestamp_ns(x.source_timestamp),
        getattr(x,"trade_id",None) if getattr(x,"trade_id",None) is not None else -1))
    returned={x.symbol for x in records}
    return HistoricalResult(requested_symbols=symbols,records=tuple(records),requested_start=start_utc,
        requested_end=end_utc,retrieved_at=last_retrieved,complete=complete,pages_fetched=pages_fetched,
        missing_symbols=tuple(s for s in symbols if s not in returned),next_page_token=page_token,source=source,feed=feed)

def _fetch(**kwargs):
    if not _FETCH_GATE.acquire(blocking=False): raise AlpacaReadError("provider_busy")
    try:
        budget=_RequestBudget(time.monotonic()+MAX_TOTAL_SECONDS)
        return _fetch_impl(**kwargs,budget=budget)
    finally: _FETCH_GATE.release()


def fetch_stock_bars(
    symbols: Sequence[str], start: datetime, end: datetime, *, timeframe: str,
    access: ReadAccessProof, credentials: AlpacaCredentials,
    transport: Transport | None = None, page_size: int = 1_000, max_pages: int = 5,
    timeout: float = 5.0, retries: int = 1,
    clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    sleep: Callable[[float], None] = time.sleep,
) -> HistoricalResult[HistoricalBar]:
    symbols_ = _symbols(symbols, crypto=False)
    interval=timedelta(minutes=1)
    if timeframe != "1Min": raise AlpacaReadError("timeframe_invalid")

    def parse(symbol: str, row: Mapping[str, object], retrieved: datetime) -> HistoricalBar:
        event, raw = _timestamp(row.get("t"))
        if _timestamp_ns(raw)%60_000_000_000: raise AlpacaReadError("provider_bar_off_minute_grid")
        open_, high, low, close = (_decimal(row.get(k)) for k in ("o", "h", "l", "c"))
        volume_raw = row.get("v")
        if volume_raw is not None and (type(volume_raw) is not int or volume_raw < 0):
            raise AlpacaReadError("bar_volume_invalid")
        trade_count = row.get("n")
        if trade_count is not None and (type(trade_count) is not int or trade_count < 0):
            raise AlpacaReadError("bar_trade_count_invalid")
        vwap = None if row.get("vw") is None else _decimal(row.get("vw"))
        if min(open_, high, low, close) <= 0 or (vwap is not None and vwap <= 0):
            raise AlpacaReadError("bar_price_invalid")
        return HistoricalBar(symbol, event, event + interval, raw, interval, open_, high, low, close,
                             volume_raw, trade_count, vwap, "iex", "raw", retrieved)

    return _fetch(path=STOCK_BARS_PATH, key="bars", symbols=symbols_, start=start, end=end,
                  base_params={"timeframe": timeframe, "feed": "iex", "adjustment": "raw"},
                  record_parser=parse, source="alpaca_stock_bars", feed="iex", access=access,
                  credentials=credentials, transport=transport, page_size=page_size,
                  max_pages=max_pages, timeout=timeout, retries=retries, clock=clock, sleep=sleep)


def fetch_crypto_quotes(
    symbols: Sequence[str], start: datetime, end: datetime, *,
    access: ReadAccessProof, credentials: AlpacaCredentials,
    transport: Transport | None = None, page_size: int = 1_000, max_pages: int = 5,
    timeout: float = 5.0, retries: int = 1,
    clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    sleep: Callable[[float], None] = time.sleep,
) -> HistoricalResult[HistoricalQuote]:
    symbols_ = _symbols(symbols, crypto=True)

    def parse(symbol: str, row: Mapping[str, object], retrieved: datetime) -> HistoricalQuote:
        event, raw = _timestamp(row.get("t"))
        return HistoricalQuote(symbol, event, raw, _decimal(row.get("bp")), _decimal(row.get("bs")),
                               _decimal(row.get("ap")), _decimal(row.get("as")), retrieved)

    return _fetch(path=CRYPTO_QUOTES_PATH, key="quotes", symbols=symbols_, start=start, end=end,
                  base_params={}, record_parser=parse, source="alpaca_crypto_quotes_us", feed="us",
                  access=access, credentials=credentials, transport=transport, page_size=page_size,
                  max_pages=max_pages, timeout=timeout, retries=retries, clock=clock, sleep=sleep)


def fetch_crypto_trades(
    symbols: Sequence[str], start: datetime, end: datetime, *,
    access: ReadAccessProof, credentials: AlpacaCredentials,
    transport: Transport | None = None, page_size: int = 1_000, max_pages: int = 5,
    timeout: float = 5.0, retries: int = 1,
    clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    sleep: Callable[[float], None] = time.sleep,
) -> HistoricalResult[HistoricalTrade]:
    symbols_ = _symbols(symbols, crypto=True)

    def parse(symbol: str, row: Mapping[str, object], retrieved: datetime) -> HistoricalTrade:
        event, raw = _timestamp(row.get("t"))
        raw_id=row.get("i"); raw_side=row.get("tks")
        if raw_id is not None and (type(raw_id) is not int or raw_id<0): raise AlpacaReadError("trade_id_invalid")
        if raw_side is not None and (type(raw_side) is not str or raw_side not in {"B","S"}): raise AlpacaReadError("trade_side_invalid")
        return HistoricalTrade(symbol,event,raw,_decimal(row.get("p")),_decimal(row.get("s")),retrieved,
                               trade_id=raw_id,taker_side=raw_side)

    return _fetch(path=CRYPTO_TRADES_PATH, key="trades", symbols=symbols_, start=start, end=end,
                  base_params={}, record_parser=parse, source="alpaca_crypto_trades_us", feed="us",
                  access=access, credentials=credentials, transport=transport, page_size=page_size,
                  max_pages=max_pages, timeout=timeout, retries=retries, clock=clock, sleep=sleep)
