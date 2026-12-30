"""Non-persisting, owner-requested retrospective candle import wizard.

CSV/shared decimal and timestamp parsing is reused from the ledger preview.
No broker access, auto calendar approval, fills or historical source storage.
"""
from __future__ import annotations
import csv,io,re
from datetime import datetime,timedelta,timezone
from decimal import Decimal
from zoneinfo import ZoneInfo,ZoneInfoNotFoundError
from dataclasses import dataclass
from uuid import UUID

from app.csv_preview import _decimal_text,_timestamp
from app.strategy_lab.timestamp_input import parse_timestamp
from app.strategy_lab.core import Bar,Rule,StrategyVersion
from app.strategy_lab.evaluation import dataset_snapshot_hash
from app.strategy_lab.filter_pipeline_version import parse_version_parameters,MAX_RUN_BARS,MAX_RUN_DECISIONS,MAX_RUN_WORK,manual_source
from app.strategy_lab.filter_pipeline import Operator
from app.strategy_lab.persistence import content_digest,canonical_json,_check_json_input_size
from app.strategy_lab.resource_budget import WorkBudget
from app.strategy_lab.source_rights import utc
from app.strategy_lab.dataset_coverage import make_calendar,calendar_topology,coverage_proof,MARKER

MAX_BYTES=1_000_000
MAX_SESSION_ROWS=128
MAX_GRID=8192
_REQUIRED_FIELDS={'symbol','start','open','high','low','close'}
_FIELDS=_REQUIRED_FIELDS|{'volume','end'}
_KEYS={'format','rows','mapping','source_timezone','decimal_separator','delimiter','source_kind','source_description','rights_to_use_and_store_results',
       'calendar_source','sessions','availability_delay_seconds','retrieved_at','evaluation_start','evaluation_end'}


class DryRunError(ValueError):
    def __init__(self,field:str,code:str,row:int|None=None):
        self.field=field;self.code=code;self.row=row
        super().__init__(code)
    def document(self):return {'field':self.field,'code':self.code,'row':self.row}


@dataclass(frozen=True,slots=True)
class DatasetManifest:
    owner_id:UUID
    version_hash:str
    source_kind:str
    source_description:str
    source_digest:str
    normalized_digest:str
    calendar_digest:str
    symbol:str
    market:str
    interval_seconds:int
    bar_count:int
    missing_expected_bars:int
    present_decisions:int
    rights_asserted:bool
    as_of:datetime
    coverage:dict
    out_of_order_rows:int=0
    def document(self)->dict:
        # The owner is bound into the digest but not echoed to clients.
        doc={'schema':'dataset-manifest-v1','version_hash':self.version_hash,'source_kind':self.source_kind,
            'source_description':self.source_description,'source_digest':self.source_digest,'normalized_digest':self.normalized_digest,
            'calendar_digest':self.calendar_digest,'symbol':self.symbol,'market':self.market,'interval_seconds':self.interval_seconds,
            'bar_count':self.bar_count,'missing_expected_bars':self.missing_expected_bars,'present_decisions':self.present_decisions,'available_decisions':self.coverage['available_decisions'],
            'rights_scope':'caller_assertion_not_provider_license','rights_to_use_and_store_results_asserted':self.rights_asserted,
            'as_of':utc(self.as_of).isoformat(),'dataset_coverage':self.coverage,'out_of_order_rows':self.out_of_order_rows,'calendar_verified':False,'provider_verified':False,
            'as_observed':False,'raw_persisted':False,'forward_checkpoint':False}
        return {**doc,'manifest_digest':content_digest({**doc,'owner_id':str(self.owner_id)})}


def _safe_text(value,field,limit=160):
    if type(value) is not str or not 1<=len(value.strip())<=limit or len(value)>limit or any(ord(c)<32 for c in value):
        raise DryRunError(field,'invalid_text')
    return value.strip()


def _instant(value,zone:ZoneInfo|None,field,row=None):
    if type(value) is not str or not re.fullmatch(r'\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})?',value):
        raise DryRunError(field,'invalid_timestamp',row)
    try:
        if value.endswith('Z') or re.search(r'[+-][0-9]{2}:[0-9]{2}$',value):
            return parse_timestamp(value.replace(' ','T',1))
        return datetime.fromisoformat(_timestamp(value,zone).replace('Z','+00:00'))
    except (ValueError,OverflowError) as exc:
        code=str(exc);raise DryRunError(field,code if code.startswith('timestamp_') or code=='timezone_data_unavailable' else 'invalid_timestamp',row) from None


def _price(value,separator,field,row):
    if type(value) is not str:raise DryRunError(field,'decimal_text_required',row)
    try:
        # Reuse the shared decimal parser and enforce the backtest decimal bounds.
        text=_decimal_text(value,separator,None);number=Decimal(text)
        if len(number.as_tuple().digits)>38 or number.as_tuple().exponent< -18 or number.adjusted()>18 or number<=0:raise ValueError()
        return number
    except (ValueError,ArithmeticError):raise DryRunError(field,'invalid_price',row) from None


def _volume(value,row):
    if value in ('',None):return None
    if type(value) is int:n=value
    elif type(value) is str and re.fullmatch(r'[0-9]{1,19}',value):n=int(value)
    else:raise DryRunError('volume','integer_or_missing_required',row)
    if not 0<=n<=10**18:raise DryRunError('volume','volume_limit',row)
    return n


def _rows(payload,budget):
    fmt=payload['format'];raw=payload['rows']
    if fmt=='csv':
        if type(raw) is not str:raise DryRunError('rows','csv_text_required')
        delim=payload['delimiter']
        if delim not in (',',';','\t') or delim==payload['decimal_separator']:raise DryRunError('delimiter','invalid_delimiter')
        try:
            reader=csv.reader(io.StringIO(raw,newline=''),delimiter=delim,strict=True)
            headers=next(reader,None)
            if not headers or len(headers)>64 or len(set(headers))!=len(headers) or any(not h or len(h)>128 for h in headers):raise DryRunError('rows','invalid_headers')
            results=[]
            for i,line in enumerate(reader,2):
                budget.charge(len(headers))
                if len(results)>=MAX_RUN_BARS:raise DryRunError('rows','row_limit',i)
                if len(line)!=len(headers) or any(len(c)>4096 for c in line):raise DryRunError('rows','row_shape',i)
                results.append(dict(zip(headers,line)))
            return results,headers,2
        except csv.Error:raise DryRunError('rows','invalid_csv') from None
    if fmt=='mt5_normalized_bars':
        # Only the already normalized manual MT5 export's bars section is
        # accepted. Never parse native sealed export ticks as observed evidence.
        if type(raw) is not dict or set(raw)!={'bars'}:raise DryRunError('rows','mt5_normalized_bars_object_required')
        raw=raw['bars']
    elif fmt!='json':raise DryRunError('format','unsupported_format')
    if type(raw) is not list or not 1<=len(raw)<=MAX_RUN_BARS or any(type(x) is not dict or not 1<=len(x)<=64 for x in raw):raise DryRunError('rows','row_limit_or_shape')
    headers=list(raw[0])
    if any(type(h) is not str or not 1<=len(h)<=128 for h in headers):raise DryRunError('rows','invalid_headers')
    for i,r in enumerate(raw,1):
        budget.charge(len(r))
        if set(r)!=set(headers):raise DryRunError('rows','row_shape',i)
    return raw,headers,1


def dry_run(owner:UUID,version:StrategyVersion,payload:dict,*,now:datetime|None=None,budget:WorkBudget|None=None)->dict:
    from app.strategy_lab.legacy_import import LEGACY_RULES,parse_scope,check_session,SCHEMA as LEGACY_SCHEMA
    from app.strategy_lab.filter_pipeline_version import parse_simulation
    if type(owner) is not UUID or type(version) is not StrategyVersion or version.rule not in (LEGACY_RULES|{Rule.FILTER_PIPELINE_V1}):raise DryRunError('version','candle_version_required')
    legacy=version.rule in LEGACY_RULES
    if type(payload) is not dict or set(payload)!=(_KEYS|({'legacy_scope','simulation'} if legacy else set())):raise DryRunError('input','unsupported_or_missing_fields')
    try:_check_json_input_size(payload,maximum_bytes=MAX_BYTES)
    except ValueError:raise DryRunError('rows','input_too_large') from None
    budget=budget or WorkBudget(150_000,MAX_BYTES,5)
    budget.charge(0,len(canonical_json(payload).encode('utf-8')))
    if payload['rights_to_use_and_store_results'] is not True:raise DryRunError('rights','explicit_rights_assertion_required')
    if payload['source_kind'] not in ('caller_supplied_retrospective','caller_supplied_synthetic'):raise DryRunError('source_kind','caller_supplied_only')
    description=_safe_text(payload['source_description'],'source_description',256)
    calendar_source=_safe_text(payload['calendar_source'],'calendar_source')
    try:zone=ZoneInfo(_safe_text(payload['source_timezone'],'source_timezone',64))
    except (ZoneInfoNotFoundError,ValueError):raise DryRunError('source_timezone','invalid_iana_timezone') from None
    if payload['decimal_separator'] not in ('.',','):raise DryRunError('decimal_separator','invalid_decimal_separator')
    if legacy:
        try:pipeline=parse_scope(version,payload['legacy_scope']);simulation=parse_simulation(payload['simulation'])
        except (ValueError,TypeError,KeyError):raise DryRunError('legacy_scope','invalid_instrument_timeframe_volume_or_simulation') from None
    else:pipeline,simulation=parse_version_parameters(dict(version.parameters))
    step=timedelta(seconds=pipeline.interval_seconds)
    delay=payload['availability_delay_seconds']
    if type(delay) is not int or not 0<=delay<pipeline.interval_seconds:raise DryRunError('availability_delay_seconds','outside_timeframe')
    retrieved=_instant(payload['retrieved_at'],None,'retrieved_at')
    clocknow=utc(now or datetime.now(timezone.utc))
    es,ee=(_instant(payload[k],None,k) for k in ('evaluation_start','evaluation_end'))
    if not es<ee<=retrieved<=clocknow:raise DryRunError('evaluation_end','invalid_historical_window')
    sessions=payload['sessions']
    if type(sessions) is not list or not 1<=len(sessions)<=MAX_SESSION_ROWS:raise DryRunError('sessions','session_limit')
    intervals=[]
    for i,x in enumerate(sessions,1):
        if type(x) is not dict or set(x)!={'open','close'}:raise DryRunError('sessions','session_shape',i)
        a,b=_instant(x['open'],None,'session_open',i),_instant(x['close'],None,'session_close',i)
        if not timedelta(0)<b-a<=timedelta(hours=25) or (b-a)%step:raise DryRunError('sessions','session_bounds_or_grid',i)
        intervals.append((a,b))
    intervals.sort()
    if any(a[1]>b[0] for a,b in zip(intervals,intervals[1:])) or intervals[-1][1]-intervals[0][0]>timedelta(days=366):
        raise DryRunError('sessions','overlapping_or_excessive_range')
    if legacy:
        try:check_session(version,intervals,es,ee)
        except ValueError:raise DryRunError('sessions','legacy_orb_pinned_session') from None
    try:calendar=make_calendar(calendar_source,zone.key,intervals,pipeline.interval_seconds)
    except ValueError:raise DryRunError('sessions','calendar_grid_limit_or_invalid') from None
    grid=calendar.grid;budget.charge(len(grid));grid_set=set(grid)
    raw,headers,start_row=_rows(payload,budget)
    mapping=payload['mapping']
    if type(mapping) is not dict or not _REQUIRED_FIELDS<=set(mapping)<=_FIELDS or any(type(v) is not str for v in mapping.values()) or len(set(mapping.values()))!=len(mapping) or any(v not in headers for v in mapping.values()):
        raise DryRunError('mapping','invalid_column_mapping')
    bars=[];seen=set();latest_start=None;out_of_order_rows=0
    for i,source in enumerate(raw,start_row):
        budget.charge(len(mapping))
        row={k:source[v] for k,v in mapping.items()}
        if row['symbol']!=pipeline.symbol:raise DryRunError('symbol','pinned_symbol_mismatch',i)
        a=_instant(row['start'],zone,'start',i)
        try:b=a+step;available=b+timedelta(seconds=delay)
        except OverflowError:raise DryRunError('start','timestamp_out_of_range',i) from None
        if 'end' in row and _instant(row['end'],zone,'end',i)!=b:raise DryRunError('end','pinned_interval_mismatch',i)
        if a not in grid_set:raise DryRunError('start','not_in_declared_session_grid',i)
        if a in seen:raise DryRunError('start','duplicate_bar',i)
        if latest_start is not None and a<latest_start:out_of_order_rows+=1
        latest_start=a if latest_start is None else max(a,latest_start)
        seen.add(a)
        if available>retrieved:raise DryRunError('start','bar_not_available_at_retrieval',i)
        try:
            bars.append(Bar(pipeline.symbol,a,b,available,*(_price(row[k],payload['decimal_separator'],k,i) for k in ('open','high','low','close')),None if legacy and pipeline.volume_unit!='quantity' else _volume(row.get('volume'),i)))
        except DryRunError:raise
        except ValueError:raise DryRunError('rows','inconsistent_ohlc',i) from None
    bars.sort(key=lambda x:x.bar_start)
    if not bars:raise DryRunError('rows','no_rows')
    decisions=sum(es<=b.bar_end<ee for b in bars)
    expected_decisions=sum(es<=a+step<ee for a in grid)
    per=pipeline.work_per if legacy else sum(2 if f.operator in (Operator.CROSS_UP,Operator.CROSS_DOWN) else 1 for stage in pipeline.stages for f in stage.filters)
    if not 1<=decisions<=expected_decisions<=MAX_RUN_DECISIONS or len(bars)*expected_decisions*per>MAX_RUN_WORK:raise DryRunError('evaluation_end','decision_work_limit')
    budget.charge(len(bars)*expected_decisions*per)
    gaps,next_opens=calendar_topology(calendar,bars,pipeline.symbol)
    cal=calendar.digest
    source=content_digest({'format':payload['format'],'rows':payload['rows'],'mapping':mapping,'timezone':zone.key,'decimal_separator':payload['decimal_separator'],'delimiter':payload['delimiter']})
    normalized=list({'symbol':x.symbol,'bar_start':x.bar_start.isoformat(),'bar_end':x.bar_end.isoformat(),'available_at':x.available_at.isoformat(),
                      'open':str(x.open),'high':str(x.high),'low':str(x.low),'close':str(x.close),'volume':x.volume} for x in bars)
    snap=dataset_snapshot_hash(bars,as_of=retrieved,expected_interval=step)
    coverage=coverage_proof(calendar,pipeline,bars,evaluation_start=es,evaluation_end=ee,as_of=retrieved,
                            delay_seconds=delay,source_digest=source,normalized_digest=snap,version_hash=version.content_hash,warmup_required=pipeline.warmup if legacy else None,work_per_decision=pipeline.work_per if legacy else None)
    missing=coverage['missing_decisions']
    sim=simulation.document()
    manifest={'requested_start':es.isoformat(),'requested_end':ee.isoformat(),'as_of':retrieved.isoformat(),'expected_interval_seconds':pipeline.interval_seconds,
        'dataset_snapshot_hash':snap,'calendar_version':'caller-declared:'+cal,'calendar_gaps':gaps,'expected_next_opens':next_opens,
        'dataset_revisions':[['caller_input',source],list(MARKER)],'dataset_coverage':coverage,'trade_spec':sim['trade_spec'],'execution_policy':sim['execution_policy'],
        'market':simulation.market,'source_kind':payload['source_kind'],'source_description':description,'rights_to_use_and_store_results':True}
    manual_source(manifest,simulation)
    if legacy:manifest.update(legacy_import_schema=LEGACY_SCHEMA,legacy_scope=pipeline.document())
    dataset=DatasetManifest(owner,version.content_hash,payload['source_kind'],description,source,snap,cal,pipeline.symbol,simulation.market,pipeline.interval_seconds,len(bars),missing,decisions,True,retrieved,coverage,out_of_order_rows)
    budget.charge(0) # check deadline before returning
    warnings=['calendar_and_availability_caller_declared']
    if out_of_order_rows:warnings.append('out_of_order_rows_sorted')
    if legacy and pipeline.volume_unit!='quantity':warnings.append('unknown_volume_masked_not_trade_quantity')
    for key in ('leading_missing_decisions','trailing_missing_decisions','internal_missing_decisions','late_decisions'):
        if coverage[key]:warnings.append(key)
    if missing:warnings.append('missing_bars_not_filled')
    warm=coverage['minimum_warmup']
    if warm['missing_prior_bars'] or warm['late_prior_bars'] or warm['not_declared_prior_bars']:warnings.append('minimum_warmup_coverage_incomplete')
    exits=coverage['entry_exit']
    if exits['missing_next_bars'] or exits['not_declared_next_opens'] or exits['next_bars_after_retrieval'] or exits['missing_exit_tail_bars'] or not exits['declared_exit_tail_bars']:
        warnings.append('entry_exit_coverage_incomplete_or_not_guaranteed')
    return {'valid':True,'dataset_manifest':dataset.document(),'backtest_input':{'manifest':manifest,'bars':normalized,'cost_model':sim['cost_model']},
            'warnings':warnings,'persisted':False,'simulation_only':True,'work_operations':budget.operations}
