"""G06 point-in-time caller universe and analytical scanner.

Membership is a declared, revisioned observation log, not a global exchange
registry. A selected immutable version is a hypothetical retrospective test,
not a claim that it had already been promoted at the historical instant.
All strategy conditions use their existing engine; no execution/order/risk
eligibility, provider access, persistence or inferred missing data.
"""
from __future__ import annotations
from dataclasses import dataclass,replace
from datetime import datetime,timedelta
from decimal import Decimal as D, localcontext
import re
from typing import Sequence
from zoneinfo import ZoneInfo
from app.strategy_lab.core import Bar,Rule,StrategyVersion,_utc,_decimal_context,evaluate as evaluate_legacy
from app.strategy_lab.advanced_pipeline import Stream,Session,StreamEvidence,Evidence,AdvancedSpec,Ref,Condition,Group,Stage,_spans,effective_evidence,evaluate as evaluate_advanced
from app.strategy_lab.advanced_indicators import Indicator
from app.strategy_lab.advanced_contract import parse_version_parameters as advanced_parameters,parse_preview_dataset,_evidence_document,_payload,synthetic_inputs,_timestamp
from app.strategy_lab.filter_pipeline import _shape,_parse_decimal,_decimal_text,Verdict,evaluate_pipeline
from app.strategy_lab.filter_pipeline_version import parse_version_parameters as v1_parameters
from app.strategy_lab.scanner import _typed_parameters,_required_bars
from app.strategy_lab.markets import INSTRUMENTS,MARKETS
from app.strategy_lab.persistence import content_digest,result_payload,canonical_json

SCHEMA='screening-preview-v1'
MAX_MEMBERS=32;MAX_REVISIONS=256;MAX_VERSIONS=8;MAX_DATASETS=64;MAX_ROWS=5000;MAX_WORK=1_000_000;MAX_RESULT=1_500_000
ASSET_CLASSES=('equity','etf','crypto','forex','commodity','index','future','other')
_TOKEN=re.compile(r'[A-Za-z0-9][A-Za-z0-9._:/-]{0,95}')
_MARKET=re.compile(r'[A-Z0-9][A-Z0-9._:-]{0,31}')
_SYMBOL=re.compile(r'[A-Z0-9][A-Z0-9._:/-]{0,31}')
def token(v):
    if type(v) is not str or not _TOKEN.fullmatch(v):raise ValueError('bounded identity required')
    return v
def string(v,n):
    if type(v) is not str or not 1<=len(v.strip())<=n or len(v)>n or any(ord(x)<32 for x in v):raise ValueError('bounded text required')
    return v.strip()
def integer(v,a,b):
    if type(v) is not int or not a<=v<=b:raise ValueError('bounded integer required')
    return v
def tokens(v,allowed=None,limit=32):
    if type(v) is not list or len(v)>limit or any(type(x) is not str for x in v) or len(set(v))!=len(v):raise ValueError('bounded unique list required')
    if any((x not in allowed) if allowed is not None else not _TOKEN.fullmatch(x) for x in v):raise ValueError('invalid filter values')
    return tuple(sorted(v))
def optional_decimal(v):
    if v is None:return None
    d=_parse_decimal(v)
    if d<0:raise ValueError('negative filter')
    return d

@dataclass(frozen=True,slots=True)
class Membership:
    instrument_id:str;mic:str;symbol:str;currency:str;country:str;asset_class:str;timezone:str
    revision:int;effective_at:datetime;available_at:datetime;listed_at:datetime
    status:str;watchlisted:bool;blacklisted:bool;reason:str
    def __post_init__(self):
        token(self.instrument_id)
        if type(self.mic) is not str or not _MARKET.fullmatch(self.mic) or type(self.symbol) is not str or not _SYMBOL.fullmatch(self.symbol) or type(self.currency) is not str or not re.fullmatch(r'[A-Z]{3}',self.currency) or type(self.country) is not str or not re.fullmatch(r'[A-Z]{2}',self.country) or self.asset_class not in ASSET_CLASSES:raise ValueError('explicit instrument identity/class required')
        if type(self.timezone) is not str or len(self.timezone)>64:raise ValueError('timezone required')
        try:ZoneInfo(self.timezone)
        except Exception as e:raise ValueError('invalid IANA timezone') from e
        integer(self.revision,1,1_000_000)
        for k in ('effective_at','available_at','listed_at'):object.__setattr__(self,k,_utc(getattr(self,k)))
        if self.listed_at>self.effective_at or self.status not in ('active','suspended','delisted','not_member') or type(self.watchlisted) is not bool or type(self.blacklisted) is not bool:raise ValueError('explicit listing lifecycle required')
        string(self.reason,240)
        # Availability may precede an announced FUTURE effective membership.
        # Both timestamps must be <= cutoff before the state becomes visible.

@dataclass(frozen=True,slots=True)
class Universe:
    id:str;mode:str;source_kind:str;source_description:str;rights_asserted:bool;observations:tuple[Membership,...]
    def __post_init__(self):
        token(self.id);string(self.source_description,256)
        if self.mode not in ('static','dynamic') or self.source_kind not in ('synthetic','caller_declared_retrospective') or self.rights_asserted is not True or type(self.observations) is not tuple or not 1<=len(self.observations)<=MAX_REVISIONS or any(type(x) is not Membership for x in self.observations):raise ValueError('explicit bounded universe source required')
        if len({x.instrument_id for x in self.observations})>MAX_MEMBERS:raise ValueError('membership universe cap')

def parse_universe(raw)->Universe:
    d=_shape(raw,{'id','mode','source_kind','source_description','rights_asserted','observations'},'universe')
    if d['source_kind']!='caller_declared_retrospective' or d['rights_asserted'] is not True:raise ValueError('caller-owned universe rights required; no provider')
    if type(d['observations']) is not list or not 1<=len(d['observations'])<=MAX_REVISIONS:raise ValueError('bounded membership revisions required')
    result=[]
    for raw_row in d['observations']:
        row=_shape(raw_row,set(Membership.__dataclass_fields__),'membership revision');row=dict(row)
        for key in ('effective_at','available_at','listed_at'):row[key]=_timestamp(row[key])
        result.append(Membership(**row))
    return Universe(d['id'],d['mode'],d['source_kind'],string(d['source_description'],256),True,tuple(result))

def resolve_universe(u:Universe,as_of:datetime):
    cut=_utc(as_of);by={};bad={}
    for m in u.observations:
        if m.effective_at<=cut and m.available_at<=cut:by.setdefault(m.instrument_id,[]).append(m)
    selected={}
    for identity,rows in sorted(by.items()):
        unique=set(rows)
        if u.mode=='static' and len(unique)>1:bad[identity]='static_list_has_multiple_visible_revisions';continue
        revisions={}
        for row in unique:revisions.setdefault(row.revision,[]).append(row)
        if any(len(x)>1 for x in revisions.values()):bad[identity]='conflicting_visible_membership_revision';continue
        if len({(x.mic,x.currency,x.country,x.asset_class,x.timezone,x.listed_at) for x in unique})!=1:bad[identity]='instrument_identity_changed';continue
        selected[identity]=max(unique,key=lambda x:(x.effective_at,x.revision,x.available_at))
    # Prevent a reused ticker from binding two current instruments by accident.
    lookup={}
    for identity,m in selected.items():
        if m.status=='active':lookup.setdefault((m.mic,m.symbol,m.currency),[]).append(identity)
    for ids in lookup.values():
        if len(ids)>1:
            for identity in ids:bad[identity]='ambiguous_active_ticker';selected.pop(identity,None)
    doc={'schema':SCHEMA,'universe_id':u.id,'mode':u.mode,'source_kind':u.source_kind,'source_description':u.source_description,'as_of':cut,'members':tuple(selected.values()),'unknown':bad,'source_verified':False}
    return selected,bad,content_digest(doc)

@dataclass(frozen=True,slots=True)
class ScreenFilters:
    mics:tuple[str,...];asset_classes:tuple[str,...];countries:tuple[str,...];search:str;watchlisted_only:bool
    min_listing_days:int;price_currency:str|None;min_price:D|None;max_price:D|None;min_volume:D|None;min_notional:D|None;max_age_minutes:int
def parse_filters(raw):
    d=_shape(raw,set(ScreenFilters.__dataclass_fields__),'screen filters')
    if type(d['search']) is not str or len(d['search'])>64 or any(ord(x)<32 for x in d['search']) or type(d['watchlisted_only']) is not bool:raise ValueError('invalid search/watchlist filter')
    mic=tokens(d['mics']);assets=tokens(d['asset_classes'],ASSET_CLASSES);countries=tokens(d['countries'])
    if any(not _MARKET.fullmatch(x) for x in mic) or any(not re.fullmatch(r'[A-Z]{2}',x) for x in countries):raise ValueError('invalid market-country filters')
    curr=d['price_currency'];lo,hi,vol,no=(optional_decimal(d[k]) for k in ('min_price','max_price','min_volume','min_notional'))
    if curr is not None and (type(curr) is not str or not re.fullmatch(r'[A-Z]{3}',curr)) or (lo is not None or hi is not None or no is not None) and curr is None or lo is not None and hi is not None and lo>hi:raise ValueError('same-currency price/notional filters required')
    return ScreenFilters(mic,assets,countries,d['search'].strip().casefold(),d['watchlisted_only'],integer(d['min_listing_days'],0,36500),curr,lo,hi,vol,no,integer(d['max_age_minutes'],1,10080))

def membership_filter(m,f,cut):
    if m.status!='active':return 'excluded','membership_'+m.status
    if m.blacklisted:return 'excluded','blacklisted'
    if f.mics and m.mic not in f.mics or f.asset_classes and m.asset_class not in f.asset_classes or f.countries and m.country not in f.countries:return 'excluded','universe_scope_filter'
    if f.watchlisted_only and not m.watchlisted:return 'excluded','not_watchlisted'
    if f.search and f.search not in (m.symbol+' '+m.instrument_id+' '+m.mic).casefold():return 'excluded','search_filter'
    if cut-m.listed_at<timedelta(days=f.min_listing_days):return 'excluded','listing_age_filter'
    if f.price_currency is not None and m.currency!=f.price_currency:return 'excluded','price_currency_mismatch_no_fx'
    return None

@dataclass(frozen=True,slots=True)
class ScreenData:
    instrument_id:str;version_id:str;primary_id:str;evidence:Evidence;requested_start:datetime;requested_end:datetime;description:str;volume_unit:str
    def __post_init__(self):
        token(self.instrument_id);token(self.version_id);token(self.primary_id);string(self.description,256)
        if type(self.evidence) is not Evidence or not _utc(self.requested_start)<_utc(self.requested_end) or self.volume_unit not in ('quantity','unknown_or_ticks'):raise ValueError('declared scope/window/volume unit required')

def _primary_spec(scope):
    return AdvancedSpec(scope.id,(scope,),'same_close',(Stage(Group('all',(Condition(Ref(scope.id,Indicator('close',1)),'gt','threshold',D(0)),))),))

def _scope_rule(version,member):
    if version.rule is Rule.FILTER_PIPELINE_V2:
        sp,_=advanced_parameters(dict(version.parameters));s=next(x for x in sp.streams if x.id==sp.primary)
        return (s.symbol,s.mic,s.currency)==(member.symbol,member.mic,member.currency)
    if version.rule is Rule.FILTER_PIPELINE_V1:
        sp,sim=v1_parameters(dict(version.parameters));return (sp.symbol,sim.market)==(member.symbol,member.mic)
    return version.rule not in (Rule.QUANT_L1_RESIDUAL,Rule.SESSION_ORB)

def parse_screen_data(raw,version,member):
    d=_shape(raw,{'instrument_id','version_id','volume_unit','dataset'},'screen dataset')
    if d['instrument_id']!=member.instrument_id or d['version_id']!=version.version_id or not _scope_rule(version,member):raise ValueError('dataset instrument/version scope mismatch')
    if version.rule is Rule.FILTER_PIPELINE_V2:spec,_=advanced_parameters(dict(version.parameters))
    else:
        raw_streams=d['dataset'].get('streams') if type(d['dataset']) is dict else None
        if type(raw_streams) is not list or len(raw_streams)!=1 or type(raw_streams[0]) is not dict:raise ValueError('one explicit primary stream required')
        stream=Stream(**_shape(raw_streams[0]['stream'],{'id','symbol','mic','feed','currency','interval_seconds','bar_mode'},'stream scope'))
        if (stream.symbol,stream.mic,stream.currency)!=(member.symbol,member.mic,member.currency) or stream.bar_mode!='fixed':raise ValueError('declared primary stream identity mismatch')
        if version.rule is Rule.FILTER_PIPELINE_V1 and stream.interval_seconds!=v1_parameters(dict(version.parameters))[0].interval_seconds:raise ValueError('pinned interval mismatch')
        spec=_primary_spec(stream)
    e,start,end,description=parse_preview_dataset(spec,d['dataset'])
    return ScreenData(member.instrument_id,version.version_id,spec.primary,e,start,end,description,d['volume_unit'])

def _selected_primary(data,member,cut,f):
    s=next((x for x in data.evidence.streams if x.stream.id==data.primary_id),None)
    if s is None:return None,None,'primary_stream_missing'
    scope=s.stream
    if (scope.symbol,scope.mic,scope.currency)!=(member.symbol,member.mic,member.currency):return s,None,'stream_identity_mismatch'
    if not data.requested_start<=cut<data.requested_end:return s,None,'cutoff_outside_declared_evaluation_window'
    # At exact session close this is still the declared close observation.
    active=next((x for x in s.sessions if x.opens<cut<=x.closes),None)
    if active is None:return s,None,'outside_declared_session'
    spans=_spans(s.sessions,scope.interval_seconds,scope.bar_mode)
    # A new fixed-bar session has no closed bar until its own first close.
    # D1 session-day follows the existing G04 last completed declared day
    # policy during an active session; it is not a fixed 24h carry.
    ends=[end for _,end in spans if data.requested_start<=end<=cut and (scope.bar_mode=='session_day' or end>active.opens)]
    if not ends:return s,None,'no_completed_decision_bar'
    expected=ends[-1]
    if cut-expected>timedelta(minutes=f.max_age_minutes):return s,None,'decision_bar_stale'
    bar=next((b for b in s.bars if b.bar_end==expected and b.available_at<=expected),None)
    if bar is None:return s,None,'expected_closed_bar_missing_or_late'
    return s,bar,None

def _liquidity_filter(f,bar,data):
    if f.min_price is not None and bar.close<f.min_price or f.max_price is not None and bar.close>f.max_price:return 'excluded','price_filter'
    if f.min_volume is not None or f.min_notional is not None:
        if data.volume_unit!='quantity' or bar.volume is None:return 'unknown','volume_unit_or_value_unavailable'
        if f.min_volume is not None and D(bar.volume)<f.min_volume:return 'excluded','bar_quantity_filter'
        if f.min_notional is not None and bar.close*D(bar.volume)<f.min_notional:return 'excluded','bar_close_times_quantity_proxy_filter'
    return None

def _gap(s):
    spans=_spans(s.sessions,s.stream.interval_seconds,s.stream.bar_mode);allowed={(a[1],b[0]) for a,b in zip(spans,spans[1:]) if a[1]<b[0]}
    return lambda left,right:(left,right) in allowed

def _evaluate(v,data,s,bar,work_left):
    cutoff=bar.bar_end
    if v.rule is Rule.FILTER_PIPELINE_V2:
        spec,_=advanced_parameters(dict(v.parameters));out=evaluate_advanced(spec,data.evidence,requested_start=data.requested_start,requested_end=cutoff+timedelta(microseconds=1));work=out['work']
        if work>work_left:raise ValueError('aggregate scanner work budget exceeded')
        d=out['decisions'][-1]
        if d.cutoff!=cutoff:raise ValueError('unexpected final decision cutoff')
        trace=_payload(out,spec)['decisions'][-1]
        return d.verdict.value,d.reason,trace,work
    if v.rule is Rule.FILTER_PIPELINE_V1:
        spec,_=v1_parameters(dict(v.parameters));visible=tuple(b for b in s.bars if b.bar_end<=cutoff and b.available_at<=cutoff);work=len(visible)*sum(2 if f.operator.value.startswith('cross') else 1 for stage in spec.stages for f in stage.filters)
        if s.stream.bar_mode!='fixed' or s.stream.interval_seconds!=spec.interval_seconds:raise ValueError('pinned scanner interval mismatch')
        if work>work_left:raise ValueError('aggregate scanner work budget exceeded')
        trace=evaluate_pipeline(spec,visible,as_of=cutoff,expected_bar_end=cutoff,scheduled_gap=_gap(s))
        return trace.verdict.value,'typed_pipeline',result_payload(trace),work
    if v.rule is Rule.SESSION_ORB:return 'unknown','dedicated_session_orb_preview_not_scanner',None,0
    if v.rule is Rule.QUANT_L1_RESIDUAL:return 'unknown','dedicated_quant_research_not_scanner',None,0
    if s.stream.bar_mode!='fixed':return 'unknown','legacy_requires_fixed_bar_interval',None,0
    params=_typed_parameters(v);required=_required_bars(v,params);visible=tuple(b for b in s.bars if b.bar_end<=cutoff and b.available_at<=cutoff);work=len(visible)
    if work>work_left:raise ValueError('aggregate scanner work budget exceeded')
    spans=_spans(s.sessions,s.stream.interval_seconds);grid=[x for _,x in spans if x<=cutoff];actual={b.bar_end:b for b in s.bars if b.bar_end<=cutoff and b.available_at<=cutoff}
    if required is None:
        session=next((x for x in s.sessions if x.opens<cutoff<=x.closes),None)
        if session is None or params.get('session_open')!=session.opens or params.get('session_end')!=session.closes:return 'unknown','legacy_orb_session_pin_mismatch',None,work
        needed=[x for x in grid if x>session.opens]
    else:
        needed=grid[-required:]
        if len(needed)<required:return 'unknown','insufficient_warmup',None,work
    if not needed or any(x not in actual for x in needed):return 'unknown','expected_legacy_bar_missing',None,work
    if v.rule in (Rule.ORB,Rule.BULL_FLAG):
        volume_needed=needed if v.rule is Rule.BULL_FLAG else [x for x in needed if x<=params['session_open']+timedelta(minutes=params['range_minutes']) or x==cutoff]
        if data.volume_unit!='quantity' or any(actual[x].volume is None for x in volume_needed):return 'unknown','legacy_volume_unavailable',None,work
    signal=evaluate_legacy(v.rule,visible,symbol=s.stream.symbol,as_of=cutoff,expected_bar_end=cutoff,expected_interval=timedelta(seconds=s.stream.interval_seconds),params=params,scheduled_gap=_gap(s))
    return ('pass','legacy_trigger',result_payload(signal),work) if signal is not None else ('fail','legacy_no_trigger',None,work)

def screen(universe:Universe,versions:Sequence[StrategyVersion],datasets:Sequence[ScreenData],filters:ScreenFilters,*,as_of:datetime)->dict:
    cut=_utc(as_of)
    if type(universe) is not Universe or type(filters) is not ScreenFilters or type(versions) not in (tuple,list) or not 1<=len(versions)<=MAX_VERSIONS or any(type(v) is not StrategyVersion for v in versions) or len({v.strategy_id for v in versions})!=len(versions):raise ValueError('bounded one-version-per-strategy required')
    if type(datasets) not in (tuple,list) or len(datasets)>MAX_DATASETS or any(type(d) is not ScreenData for d in datasets):raise ValueError('bounded evidence array required')
    if sum(s.row_count for d in datasets for s in d.evidence.streams)>MAX_ROWS:raise ValueError('aggregate screening row budget')
    members,bad,universe_digest=resolve_universe(universe,cut)
    evidence={(d.instrument_id,d.version_id):d for d in datasets}
    if len(evidence)!=len(datasets) or any(k[0] not in members or k[1] not in {v.version_id for v in versions} for k in evidence):raise ValueError('duplicate or out-of-scope screening dataset')
    work=0;rows=[]
    with localcontext(_decimal_context()):
        for v in sorted(versions,key=lambda v:(v.strategy_id,v.version_id)):
            for identity,reason in sorted(bad.items()):
                rows.append({'instrument_id':identity,'strategy_id':v.strategy_id,'version_id':v.version_id,'version_hash':v.content_hash,'outcome':'unknown','reason':reason,'risk_eligible':False})
            for identity,m in sorted(members.items()):
                row={'instrument_id':identity,'symbol':m.symbol,'mic':m.mic,'currency':m.currency,'country':m.country,'asset_class':m.asset_class,'membership_revision':m.revision,'membership_reason':m.reason,'membership_status':m.status,'strategy_id':v.strategy_id,'version_id':v.version_id,'version_hash':v.content_hash,'version_created_at':v.created_at,'risk_eligible':False}
                def emit(outcome,reason,**kw):rows.append({**row,'outcome':outcome,'reason':reason,**kw})
                reason=membership_filter(m,filters,cut)
                if reason:emit(*reason);continue
                if v.rule is Rule.SESSION_ORB:emit('excluded','dedicated_session_orb_preview_not_scanner');continue
                if not _scope_rule(v,m):emit('excluded','immutable_strategy_scope_mismatch_or_quant_family');continue
                data=evidence.get((identity,v.version_id))
                if data is None:emit('unknown','dataset_missing');continue
                row.update(source_window_start=data.requested_start,source_window_end=data.requested_end,source_kind=data.evidence.kind,source_description=data.description)
                s,bar,why=_selected_primary(data,m,cut,filters)
                if why:emit('unknown',why);continue
                row.update(decision_cutoff=bar.bar_end,bar_close=bar.close,bar_volume=bar.volume if data.volume_unit=='quantity' else None,volume_unit=data.volume_unit,source_kind=data.evidence.kind,source_description=data.description,declared_session_status='open_or_at_close')
                visible={'streams':[{'stream':x.stream.document(),'sessions':[{'open':ss.opens,'close':ss.closes,'trading_day':ss.trading_day.isoformat() if ss.trading_day else None} for ss in x.sessions if ss.opens<=bar.bar_end],'bars':[b for b in x.bars if b.bar_end<=bar.bar_end and b.available_at<=bar.bar_end],'quotes':[q for q in x.quotes if q.event_at<=bar.bar_end and q.available_at<=bar.bar_end],**({'trade_tape':x.tape.clipped(bar.bar_end).document()} if x.tape is not None else {}),**(x.depth.visible_document(bar.bar_end) if x.depth is not None else {})} for x in data.evidence.streams],'source_description':data.description,'source_kind':data.evidence.kind,'volume_unit':data.volume_unit,'decision_cutoff':bar.bar_end,'evaluation_start':data.requested_start}
                row['evidence_digest']=content_digest(visible)
                if data.volume_unit=='quantity' and bar.volume is not None:row['bar_close_times_quantity_proxy']=bar.close*D(bar.volume)
                reason=_liquidity_filter(filters,bar,data)
                if reason:emit(*reason);continue
                # One declaration covers every stream in this dataset. Unknown/tick
                # units must not satisfy volume conditions inside any strategy.
                if data.volume_unit!='quantity':
                    masked=effective_evidence(data.evidence,volume_unit=data.volume_unit)
                    effective=replace(data,evidence=masked);s=next(x for x in masked.streams if x.stream.id==data.primary_id);bar=replace(bar,volume=None)
                    row['effective_evidence_digest']=content_digest({'streams':[{'stream':x.stream.document(),'sessions':[{'open':ss.opens,'close':ss.closes,'trading_day':ss.trading_day.isoformat() if ss.trading_day else None} for ss in x.sessions if ss.opens<=bar.bar_end],'bars':[b for b in x.bars if b.bar_end<=bar.bar_end and b.available_at<=bar.bar_end],'quotes':[q for q in x.quotes if q.event_at<=bar.bar_end and q.available_at<=bar.bar_end]} for x in masked.streams],'source_description':data.description,'source_kind':masked.kind,'volume_unit':data.volume_unit,'decision_cutoff':bar.bar_end,'evaluation_start':data.requested_start})
                    row['bar_volume']=None
                else:effective=data
                verdict,why,trace,used=_evaluate(v,effective,s,bar,MAX_WORK-work);work+=used
                emit('candidate' if verdict=='pass' else 'no_signal' if verdict=='fail' else 'unknown',why,trace=trace)
    rows.sort(key=lambda x:(x['outcome']!='candidate',x['instrument_id'],x['strategy_id'],x['version_id']))
    counts={k:sum(r['outcome']==k for r in rows) for k in ('candidate','no_signal','unknown','excluded')}
    out=result_payload({'schema':SCHEMA,'as_of':cut,'universe_digest':universe_digest,'universe_id':universe.id,'source_kind':universe.source_kind,'source_description':universe.source_description,'source_verified':False,'calendar_verified':False,'provider_verified':False,'persisted':False,'as_observed':False,'simulation_only':True,'version_selection_basis':'explicit immutable historical research; not active-as-of','ranking':'eligible candidates first, then stable IDs; no profitability ranking','risk_eligible':False,'membership_visible':len(members)+len(bad),'counts':counts,'rows':rows,'work':work})
    if len(canonical_json(out).encode('utf-8'))>MAX_RESULT:raise ValueError('scanner result budget exceeded; partition universe')
    return out

def _fixture_member(scope,cut):
    known=next((i for i in INSTRUMENTS.values() if (i.mic,i.symbol,i.currency)==(scope.mic,scope.symbol,scope.currency)),None);market=MARKETS.get(scope.mic)
    return Membership(known.instrument_id if known else scope.mic+':'+scope.symbol,scope.mic,scope.symbol,scope.currency,market.country if market else 'ZZ','equity' if known else 'other',market.timezone if market else 'UTC',1,cut-timedelta(days=365),cut-timedelta(days=365),cut-timedelta(days=365),'active',True,False,'server_generated_synthetic_fixture')

def synthetic_screen(versions,filters,*,as_of):
    cut=_utc(as_of);members={};datasets=[]
    # Static registry fixtures plus pinned primary scopes. No actual provider
    # coverage is implied; unsupported versions are reported, not rebound.
    for i in INSTRUMENTS.values():
        sc=Stream('asset',i.symbol,i.mic,'fixture',i.currency,300);m=_fixture_member(sc,cut);members[m.instrument_id]=m
    ordered=sorted(versions,key=lambda v:(v.strategy_id,v.version_id))
    for v in ordered:
        if v.rule is Rule.FILTER_PIPELINE_V2:
            spec,e,start,end,_=synthetic_inputs(dict(v.parameters));scope=next(x for x in spec.streams if x.id==spec.primary);m=_fixture_member(scope,cut);members[m.instrument_id]=m;datasets.append(ScreenData(m.instrument_id,v.version_id,spec.primary,e,start,end,'server synthetic advanced G04 fixture','quantity'))
        elif v.rule is Rule.FILTER_PIPELINE_V1:
            spec,sim=v1_parameters(dict(v.parameters));market=MARKETS.get(sim.market);scope=Stream('asset',spec.symbol,sim.market,'fixture',market.currency if market else 'USD',spec.interval_seconds);m=_fixture_member(scope,cut);members[m.instrument_id]=m
            count=max(f.period for st in spec.stages for f in st.filters)+3;step=timedelta(seconds=scope.interval_seconds);begin=cut-count*step;bars=[]
            for j in range(count):
                a=begin+j*step;b=a+step;price=D(100)+D(j)/D(10);bars.append(Bar(scope.symbol,a,b,b,price,price+D('0.2'),price-D('0.2'),price,100+j))
            e=Evidence((StreamEvidence(scope,(Session(begin,cut),),tuple(bars)),),'synthetic',True);datasets.append(ScreenData(m.instrument_id,v.version_id,scope.id,e,begin+step,cut+timedelta(microseconds=1),'server synthetic v1 fixture','quantity'))
    for v in ordered:
        if v.rule not in (Rule.FILTER_PIPELINE_V1,Rule.FILTER_PIPELINE_V2,Rule.QUANT_L1_RESIDUAL,Rule.SESSION_ORB):
            if v.rule is Rule.ORB:continue # absolute session pin cannot be fabricated
            params=_typed_parameters(v);count=max(3,(_required_bars(v,params) or 20)+2);step=timedelta(minutes=5)
            for m in sorted(members.values(),key=lambda m:m.instrument_id):
                scope=Stream('asset',m.symbol,m.mic,'fixture',m.currency,300);begin=cut-count*step;bars=[]
                for j in range(count):
                    a=begin+j*step;b=a+step;c=D(100)+D(j)/D(10);bars.append(Bar(scope.symbol,a,b,b,c,c+D('0.2'),c-D('0.2'),c,100+j))
                e=Evidence((StreamEvidence(scope,(Session(begin,cut),),tuple(bars)),),'synthetic',True);datasets.append(ScreenData(m.instrument_id,v.version_id,scope.id,e,begin+step,cut+timedelta(microseconds=1),'server synthetic legacy fixture','quantity'))
    u=Universe('server-fixture-v1','static','synthetic','explicit synthetic watchlist; not live/global coverage',True,tuple(members[k] for k in sorted(members)))
    return screen(u,versions,datasets,filters,as_of=cut)
