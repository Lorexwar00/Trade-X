from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
import os
import re
import subprocess
import sys
import threading
import time
from typing import Mapping

from app.strategy_lab.alpaca_readonly import (
    AlpacaReadError, ReadAccessProof, HistoricalBar, HistoricalQuote, HistoricalTrade,
    credentials_from_env, fetch_stock_bars, fetch_crypto_quotes, fetch_crypto_trades,
    _timestamp_ns, _symbols,
)
from app.strategy_lab.quant_strategy import StrategyConfig

KINDS=frozenset({'stock_bars','crypto_quotes','crypto_trades'})
MAX_PREVIEW_WINDOW=timedelta(hours=24)
MAX_PREVIEW_BYTES=1_000_000
MAX_WORKER_SECONDS=18
_GATE=threading.BoundedSemaphore(1)
_LAST_REQUEST=0.0


class ProviderPreviewError(RuntimeError):
    def __init__(self,code:str):self.code=code;super().__init__(code)


def _flag(env:Mapping[str,str],key:str)->bool:return env.get(key)=='true'


def provider_status(environ:Mapping[str,str]|None=None)->dict:
    env=os.environ if environ is None else environ
    creds=bool(env.get('TX_ALPACA_KEY_ID') and env.get('TX_ALPACA_SECRET_KEY'))
    network=_flag(env,'TX_ALPACA_MARKET_DATA_ENABLED')
    rights=_flag(env,'TX_ALPACA_DATA_RIGHTS_VERIFIED')
    timestamp=_flag(env,'TX_ALPACA_TIMESTAMP_MAPPING_VERIFIED')
    provider=_flag(env,'TX_ALPACA_PROVIDER_APPROVED')
    iex=_flag(env,'TX_ALPACA_IEX_ENTITLEMENT_VERIFIED');crypto=_flag(env,'TX_ALPACA_CRYPTO_US_ENTITLEMENT_VERIFIED')
    common=creds and network and rights and timestamp and provider
    enabled=[kind for kind in sorted(KINDS) if common and (iex if kind=='stock_bars' else crypto)]
    return {'credentials_configured':creds,'live_read_enabled':bool(enabled),'data_rights_verified':rights,
            'timestamp_mapping_approved':timestamp,'market_coverage_verified':False,
            'approved_entitlement_kinds':enabled,'provider_status':'approved_historical_preview_only' if enabled else 'disabled_pending_server_approval',
            'adapter_scope':['US IEX stock 1m retrospective','US crypto historical BBO and trades'],
            'source_claim':'retrospective provider preview only, not as-observed or persisted research evidence',
            'storage_rights_verified':False, 'crypto_research_import_enabled':False,
            'legacy_storage_flag':_flag(env,'TX_ALPACA_STORAGE_RIGHTS_VERIFIED'),
            'storage_block_reason':'provider_retention_not_enforced',
            'continuous_forward':False}


def require_crypto_storage_rights(environ:Mapping[str,str]|None=None)->None:
    from app.strategy_lab.source_rights import require_provider_durable_research
    require_provider_durable_research()


def _require_legacy_bundle_parse_flags(environ:Mapping[str,str]|None=None)->None:
    # Pure parser compatibility for already provided bundles/mock fixtures.
    # This is not permission to fetch, persist, export or retain provider data.
    env=os.environ if environ is None else environ
    state=provider_status(env)
    if not _flag(env,'TX_ALPACA_STORAGE_RIGHTS_VERIFIED') or not {'crypto_trades','crypto_quotes'}.issubset(state['approved_entitlement_kinds']):
        raise ProviderPreviewError('provider_storage_not_approved')


def compatible_preview_kinds(config:StrategyConfig,status:Mapping[str,object])->list[str]:
    anchor=datetime(2026,1,1,tzinfo=timezone.utc)
    result=[]
    for kind in sorted(KINDS):
        if kind not in status.get('approved_entitlement_kinds',[]):continue
        try:pinned_query(config,kind,'asset_and_benchmark' if kind=='stock_bars' else 'asset',anchor,anchor+timedelta(minutes=1))
        except ValueError:continue
        result.append(kind)
    return result


def _access(kind:str,env:Mapping[str,str])->ReadAccessProof:
    state=provider_status(env)
    if kind not in state['approved_entitlement_kinds']:raise ProviderPreviewError('provider_not_approved')
    return ReadAccessProof(provider_approved=True,rights_approved=True,network_approved=True,
                           coverage_approved=True,event_timestamp_mapping_verified=True)


def _utc(value:datetime)->datetime:
    if type(value) is not datetime or value.tzinfo is None or value.utcoffset() is None:raise ValueError('aware timestamp required')
    return value.astimezone(timezone.utc)


@dataclass(frozen=True,slots=True)
class PreviewQuery:
    kind:str
    symbols:tuple[str,...]
    start:datetime
    end:datetime
    def __post_init__(self):
        if type(self.kind) is not str or self.kind not in KINDS:raise ValueError('unsupported preview kind')
        if type(self.symbols) is not tuple or not 1<=len(self.symbols)<=2:raise ValueError('one or two pinned symbols required')
        try:_symbols(self.symbols,crypto=self.kind!='stock_bars')
        except AlpacaReadError:raise ValueError('symbol incompatible with selected provider endpoint') from None
        start,end=_utc(self.start),_utc(self.end)
        object.__setattr__(self,'start',start);object.__setattr__(self,'end',end)
        if not start<end or end-start>MAX_PREVIEW_WINDOW:raise ValueError('preview window must be positive and at most 24h')
        if self.kind=='stock_bars' and any(x.second or x.microsecond for x in (start,end)):raise ValueError('stock preview bounds must be exact UTC minute boundaries')


def pinned_query(config:StrategyConfig,kind:str,scope:str,start:datetime,end:datetime)->PreviewQuery:
    if type(config) is not StrategyConfig or scope not in ('asset','asset_and_benchmark'):raise ValueError('pinned quantitative config/scope required')
    symbols=(config.asset_symbol,) if scope=='asset' else (config.asset_symbol,config.benchmark_symbol)
    return PreviewQuery(kind,symbols,start,end)


def _decimal_text(value):
    text=format(value,'f')
    return text.rstrip('0').rstrip('.') if '.' in text else text


def _record(row)->dict:
    outcome={'symbol':row.symbol,'source_timestamp':row.source_timestamp,'source_timestamp_ns':str(_timestamp_ns(row.source_timestamp)),
             'retrieved_at':row.retrieved_at.isoformat(),'availability_basis':row.availability_basis}
    if type(row) is HistoricalBar:
        outcome.update({'kind':'bar','bar_start':row.bar_start.isoformat(),'bar_end':row.bar_end.isoformat(),
                        'interval':'1m','open':_decimal_text(row.open),'high':_decimal_text(row.high),'low':_decimal_text(row.low),'close':_decimal_text(row.close),
                        'volume':None if row.volume is None else str(row.volume),'trade_count':None if row.trade_count is None else str(row.trade_count),'vwap':None if row.vwap is None else _decimal_text(row.vwap),'feed':row.feed,'adjustment':row.adjustment})
    elif type(row) is HistoricalQuote:
        outcome.update({'kind':'quote','bid':_decimal_text(row.bid_price),'bid_size':_decimal_text(row.bid_size),'ask':_decimal_text(row.ask_price),'ask_size':_decimal_text(row.ask_size),'l1_usable':row.l1_feature_usable,'location':row.location})
    elif type(row) is HistoricalTrade:
        outcome.update({'kind':'trade','price':_decimal_text(row.price),'size':_decimal_text(row.size),'trade_id':None if row.trade_id is None else str(row.trade_id),'taker_side':row.taker_side,'location':row.location})
    else:raise ProviderPreviewError('provider_response_invalid')
    return outcome


def download_preview(query:PreviewQuery,*,environ:Mapping[str,str]|None=None,transport=None,clock=lambda:datetime.now(timezone.utc),sleep=time.sleep)->dict:
    """GET-only adapter call. Injectable transport for tests; live caller must use bounded worker."""
    if type(query) is not PreviewQuery:raise ValueError('typed preview query required')
    env=os.environ if environ is None else environ
    access=_access(query.kind,env);now=_utc(clock())
    if query.end>now:raise ProviderPreviewError('future_requested_window')
    try:
        credentials=credentials_from_env(env)
        kwargs=dict(access=access,credentials=credentials,transport=transport,page_size=250,max_pages=2,timeout=4.0,retries=1,clock=clock,sleep=sleep)
        if query.kind=='stock_bars':value=fetch_stock_bars(query.symbols,query.start,query.end,timeframe='1Min',**kwargs)
        elif query.kind=='crypto_quotes':value=fetch_crypto_quotes(query.symbols,query.start,query.end,**kwargs)
        else:value=fetch_crypto_trades(query.symbols,query.start,query.end,**kwargs)
    except AlpacaReadError as exc:raise ProviderPreviewError(exc.code) from None
    result={'kind':query.kind,'source':value.source,'feed':value.feed,'requested_symbols':list(value.requested_symbols),
            'requested_start':value.requested_start.isoformat(),'requested_end':value.requested_end.isoformat(),
            'retrieved_at':value.retrieved_at.isoformat(),'pagination_complete':value.complete,'pages_fetched':value.pages_fetched,
            'record_count':len(value.records),'symbols_without_returned_records':list(value.missing_symbols),
            'availability_basis':value.availability_basis,'coverage_note':value.coverage_note,
            'as_observed':False,'persisted':False,'usable_as_live_forward_evidence':False,
            'records':[_record(row) for row in value.records]}
    if len(json.dumps(result,separators=(',',':')).encode('utf-8'))>MAX_PREVIEW_BYTES:raise ProviderPreviewError('provider_response_too_large')
    return result


def _bounded_worker(payload:bytes)->dict:
    global _LAST_REQUEST
    if not _GATE.acquire(blocking=False):raise ProviderPreviewError('provider_busy')
    try:
        now=time.monotonic()
        if _LAST_REQUEST and now-_LAST_REQUEST<10:raise ProviderPreviewError('provider_rate_limited')
        _LAST_REQUEST=now
        try:
            child=subprocess.Popen([sys.executable,'-m','app.strategy_lab.provider_preview_worker'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,shell=False)
        except OSError:raise ProviderPreviewError('provider_worker_unavailable') from None
        try:out,_=child.communicate(payload,timeout=MAX_WORKER_SECONDS)
        except subprocess.TimeoutExpired:
            child.kill();child.communicate();raise ProviderPreviewError('provider_deadline_exceeded') from None
        if child.returncode!=0 or len(out)>MAX_PREVIEW_BYTES+2048:raise ProviderPreviewError('provider_worker_unavailable')
        try:value=json.loads(out)
        except (ValueError,TypeError):raise ProviderPreviewError('provider_worker_unavailable') from None
        if type(value) is not dict:raise ProviderPreviewError('provider_worker_unavailable')
        if type(value.get('error')) is str and re.fullmatch(r'[a-z0-9_]{1,80}',value['error']):raise ProviderPreviewError(value['error'])
        return value
    finally:_GATE.release()


def _query_payload(query:PreviewQuery)->dict:
    return {'kind':query.kind,'symbols':query.symbols,'start':query.start.isoformat(),'end':query.end.isoformat()}


def bounded_provider_preview(query:PreviewQuery)->dict:
    if type(query) is not PreviewQuery:raise ValueError('typed preview query required')
    _access(query.kind,os.environ)
    value=_bounded_worker(json.dumps(_query_payload(query),separators=(',',':')).encode('utf-8'))
    result=value.get('preview')
    if type(result) is not dict or result.get('as_observed') is not False or result.get('persisted') is not False or result.get('kind')!=query.kind:raise ProviderPreviewError('provider_worker_unavailable')
    return result


def bounded_crypto_research_bundle(config:StrategyConfig,start:datetime,end:datetime)->tuple[dict,dict]:
    from app.strategy_lab.quant_strategy import Timeframe
    if type(config) is not StrategyConfig or config.timeframe is not Timeframe.SEC20:raise ValueError('provider-backed research currently requires pinned 20s crypto family')
    require_crypto_storage_rights()
    queries=(pinned_query(config,'crypto_trades','asset_and_benchmark',start,end),pinned_query(config,'crypto_quotes','asset',start,end))
    result=_bounded_worker(json.dumps({'queries':[_query_payload(q) for q in queries]},separators=(',',':')).encode('utf-8')).get('previews')
    if type(result) is not list or len(result)!=2:raise ProviderPreviewError('provider_worker_unavailable')
    for value,query in zip(result,queries):
        if type(value) is not dict or value.get('kind')!=query.kind or value.get('requested_symbols')!=list(query.symbols) or value.get('as_observed') is not False or value.get('persisted') is not False or value.get('requested_start')!=query.start.isoformat() or value.get('requested_end')!=query.end.isoformat():raise ProviderPreviewError('provider_response_invalid')
        if value.get('pagination_complete') is not True:raise ProviderPreviewError('provider_partial_snapshot')
    return result[0],result[1]
