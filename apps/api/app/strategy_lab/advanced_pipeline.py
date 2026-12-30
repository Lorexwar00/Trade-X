"""Versioned causal advanced signal evaluator (v2, not the v1 simulator).

No network, broker, persistence, observed capture or execution. Inputs are
synthetic or explicitly caller-declared retrospective; their calendar and
source truth are not certified by structural validation. A closed grid is
built from the declared sessions, never from whichever rows happen to exist.
"""
from __future__ import annotations
from dataclasses import dataclass,replace
from datetime import datetime,timedelta,date
from decimal import Decimal as D
from bisect import bisect_right,bisect_left
import json,re
from typing import Sequence
from app.strategy_lab.core import Bar,_utc
from app.strategy_lab.snapshot_input import SnapshotRequirement
from app.strategy_lab.manual_filter import ManualCondition,ManualInputs,ManualTrace
from app.strategy_lab.filter_pipeline import Verdict,_shape,_array,_parse_decimal,_decimal_text,_unique_pairs,_bad_constant
from app.strategy_lab.advanced_indicators import STRUCTURE,WORKFLOW_KEYS,Indicator,Reading,parse_indicator,read_bars,read_quote,catalog as indicator_catalog
from app.strategy_lab.trade_evidence import Tape,TRADE_METRICS,metric as tape_metric
from app.strategy_lab.depth_evidence import Depth,DEPTH_METRIC,metric as depth_metric
from app.strategy_lab.quantitative import theil_sen_regression,residual_zscore
from decimal import localcontext,DecimalException
from app.strategy_lab.core import _decimal_context

SCHEMA='filter-pipeline-v2';ENGINE='filter-pipeline-v2';RULE='filter_pipeline_v2'
INTERVALS=(60,300,900,1800,3600,14400,86400)
MAX_STREAMS=8;MAX_STAGES=6;MAX_FILTERS=4;MAX_SPEC_BYTES=32768
MAX_SESSIONS=128;MAX_GRID=20000;MAX_INPUT_ROWS=5000;MAX_DECISIONS=64;MAX_WORK=500000
MAX_REPEAT=16;MAX_WINDOW=32
_ID=re.compile(r'[a-z][a-z0-9_]{0,15}');_SYMBOL=re.compile(r'[A-Z0-9][A-Z0-9._:/-]{0,31}');_TOKEN=re.compile(r'[A-Za-z0-9][A-Za-z0-9._:-]{0,31}');_CURRENCY=re.compile(r'[A-Z]{3}')
OPS=('gt','ge','lt','le','eq','between','cross_up','cross_down')
CROSS=('cross_up','cross_down')
DELTA=('delta_gt','delta_lt')
EVENT_VALUES={'eq':[0,1],'gt':[0],'ge':[1],'lt':[1],'le':[0]}

def workflow_policy(key):
    if key not in WORKFLOW_KEYS:raise ValueError('metric not enabled in workflow')
    if key in STRUCTURE or key.startswith('confirmed_swing_'):
        return {'family':'event','threshold':list(EVENT_VALUES),'values':EVENT_VALUES,
                'series':[],'previous_event':[]}
    family=('macd' if key.startswith('macd_') else 'range' if key=='atr' else
            'oscillator' if key=='rsi_wilder' else 'level')
    return {'family':family,'threshold':list(OPS+DELTA),
            'series':[op for op in OPS if op!='between'],
            'previous_event':[op for op in OPS if op!='between' and op not in CROSS]}

def _validate_workflow_condition(f):
    policy=workflow_policy(f.left.indicator.metric)
    family=policy['family']
    if f.operator not in policy[f.right_kind]:
        raise ValueError('operator unavailable for workflow output')
    if f.right:
        if workflow_policy(f.right.indicator.metric)['family']!=family:
            raise ValueError('different comparison families')
        if f.right_kind=='series' and f.left==f.right:
            raise ValueError('identical operands at same cutoff')
    elif family=='event':
        if f.threshold not in EVENT_VALUES[f.operator]:
            raise ValueError('binary event requires meaningful zero or one comparison')
    elif f.operator in DELTA:
        if family=='oscillator' and not -100<=f.threshold<=100:
            raise ValueError('oscillator delta outside bounds')
    elif family in ('level','range') and f.threshold<0:
        raise ValueError('negative price level or range')


@dataclass(frozen=True,slots=True)
class Stream:
    id:str;symbol:str;mic:str;feed:str;currency:str;interval_seconds:int;bar_mode:str="fixed"
    def __post_init__(self):
        for v,p in ((self.id,_ID),(self.symbol,_SYMBOL),(self.mic,_TOKEN),(self.feed,_TOKEN),(self.currency,_CURRENCY)):
            if type(v) is not str or p.fullmatch(v) is None:raise ValueError('invalid explicit stream identity')
        if type(self.interval_seconds) is not int or self.interval_seconds not in INTERVALS or self.bar_mode not in ('fixed','session_day') or self.bar_mode=='session_day' and self.interval_seconds!=86400:raise ValueError('unsupported closed interval/bar mode')
    def document(self):return {k:getattr(self,k) for k in ('id','symbol','mic','feed','currency','interval_seconds','bar_mode')}

@dataclass(frozen=True,slots=True)
class Ref:
    stream:str;indicator:Indicator
    def __post_init__(self):
        if type(self.stream) is not str or not _ID.fullmatch(self.stream) or type(self.indicator) is not Indicator:raise ValueError('typed indicator stream required')
    def document(self):return {'stream':self.stream,'indicator':self.indicator.document()}

@dataclass(frozen=True,slots=True)
class Condition:
    left:Ref;operator:str;right_kind:str;threshold:D|None=None;upper:D|None=None;right:Ref|None=None;negate:bool=False
    def __post_init__(self):
        if type(self.left) is not Ref or type(self.operator) is not str or self.operator not in OPS+DELTA or type(self.negate) is not bool:raise ValueError('typed comparison required')
        if self.right_kind=='threshold':
            if self.right is not None or not _bounded_decimal(self.threshold):raise ValueError('bounded threshold required')
            if self.operator not in DELTA and self.left.indicator.unit=='oscillator_points' and not D(0)<=self.threshold<=D(100):raise ValueError('oscillator threshold out of range')
            if self.operator=='between':
                if not _bounded_decimal(self.upper) or self.upper<=self.threshold or self.left.indicator.unit=='oscillator_points' and self.upper>D(100):raise ValueError('invalid range')
            elif self.upper is not None:raise ValueError('upper only with between')
        elif self.right_kind in ('series','previous_event'):
            if type(self.right) is not Ref or self.threshold is not None or self.upper is not None or self.operator=='between':raise ValueError('invalid series comparison')
            if self.right.indicator.unit!=self.left.indicator.unit:raise ValueError('incompatible indicator units')
            if self.right_kind=='previous_event' and self.operator in CROSS:raise ValueError('cross against previous match is not supported')
        else:raise ValueError('unsupported right operand')
    def document(self):
        r={'kind':self.right_kind}
        if self.right_kind=='threshold':
            r['value']=_decimal_text(self.threshold)
            if self.upper is not None:r['upper']=_decimal_text(self.upper)
        else:r['ref']=self.right.document()
        return {'left':self.left.document(),'operator':self.operator,'right':r,'negate':self.negate}


def _bounded_decimal(x):
    if type(x) is not D or not x.is_finite() or x.as_tuple().exponent < -12 or len(x.as_tuple().digits)>26 or x and x.adjusted()>13:return False
    try:return _parse_decimal(_decimal_text(x))==x and x.as_tuple().exponent>=-12
    except ValueError:return False

@dataclass(frozen=True,slots=True)
class Group:
    mode:str;filters:tuple[Condition,...];k:int|None=None
    def __post_init__(self):
        if self.mode not in ('all','any','k_of_n') or type(self.filters) is not tuple or not 1<=len(self.filters)<=MAX_FILTERS or any(type(f) is not Condition for f in self.filters):raise ValueError('invalid group')
        if self.mode=='k_of_n':
            if type(self.k) is not int or not 1<=self.k<=len(self.filters):raise ValueError('invalid K of N')
        elif self.k is not None:raise ValueError('k only with k_of_n')
    def document(self):return {'mode':self.mode,'filters':[x.document() for x in self.filters],**({'k':self.k} if self.k is not None else {})}

@dataclass(frozen=True,slots=True)
class Stage:
    group:Group;transition:str='start';repeat:int=1;window_bars:int=1;kind:str='positive';max_elapsed_minutes:int|None=None
    def __post_init__(self):
        if type(self.group) is not Group or self.transition not in ('start','strict_next','within') or self.kind not in ('positive','not_within','long_retest') or type(self.repeat) is not int or type(self.window_bars) is not int or not 1<=self.repeat<=MAX_REPEAT or not self.repeat<=self.window_bars<=MAX_WINDOW:raise ValueError('bounded pattern stage required')
        if self.transition in ('start','strict_next') and self.window_bars!=self.repeat:raise ValueError('strict stage window must equal consecutive repeat count')
        if self.max_elapsed_minutes is not None and (self.transition=='start' or type(self.max_elapsed_minutes) is not int or not 1<=self.max_elapsed_minutes<=1440):raise ValueError('elapsed-minute bound requires a subsequent stage')
        if self.kind=='not_within' and self.window_bars!=self.repeat:raise ValueError('negative absence requires every decision in whole window')
    def document(self):return {'group':self.group.document(),'transition':self.transition,'repeat':self.repeat,'window_bars':self.window_bars,'kind':self.kind,'max_elapsed_minutes':self.max_elapsed_minutes}

@dataclass(frozen=True,slots=True)
class AdvancedSpec:
    primary:str;streams:tuple[Stream,...];mode:str;stages:tuple[Stage,...];reset:Group|None=None
    def __post_init__(self):
        if type(self.primary) is not str or self.mode not in ('same_close','then','workflow_v1') or type(self.streams) is not tuple or not 1<=len(self.streams)<=MAX_STREAMS or any(type(s) is not Stream for s in self.streams) or type(self.stages) is not tuple or not 1<=len(self.stages)<=MAX_STAGES or any(type(s) is not Stage for s in self.stages):raise ValueError('bounded advanced pipeline required')
        streams={s.id:s for s in self.streams}
        if len(streams)!=len(self.streams) or self.primary not in streams:raise ValueError('duplicate or absent primary stream')
        if self.mode=='same_close' and (self.reset is not None or any(s.transition!='start' or s.repeat!=1 or s.window_bars!=1 or s.kind!='positive' or s.max_elapsed_minutes is not None for s in self.stages)):raise ValueError('same-close never has temporal state')
        if self.mode!='same_close' and (self.stages[0].transition!='start' or any(s.transition=='start' for s in self.stages[1:])):raise ValueError('THEN needs explicit transition after first stage')
        if self.reset is not None and type(self.reset) is not Group:raise ValueError('typed reset group required')
        def check(g,prior):
            for f in g.filters:
                if self.mode!='workflow_v1' and f.operator in DELTA:
                    raise ValueError('delta requires workflow')
                if f.left.stream not in streams or f.right is not None and f.right.stream not in streams:raise ValueError('unknown stream reference')
                for r in (f.left,f.right):
                    if r is not None and r.indicator.benchmark_stream is not None:
                        target=streams.get(r.indicator.benchmark_stream);left=streams[r.stream]
                        if target is None or target.id==left.id or (target.interval_seconds,target.bar_mode)!=(left.interval_seconds,left.bar_mode):raise ValueError('distinct benchmark on same declared interval and bar mode required')
                    if r is not None and r.indicator.metric in ('session_bar_vwap_proxy','roll_trade_spread') and streams[r.stream].bar_mode=='session_day':raise ValueError('VWAP proxy and Roll require fixed component intervals')
                if f.right_kind=='previous_event' and not prior:raise ValueError('previous matched event only after an earlier THEN stage')
                if f.right is not None:
                    l,r=streams[f.left.stream],streams[f.right.stream];unit=f.left.indicator.unit
                    if unit in ('price','price_per_second') and l.currency!=r.currency:raise ValueError('different price currencies; explicit conversion not supported')
                    if unit=='volume' and (l.symbol,l.mic,l.feed,l.interval_seconds,l.bar_mode)!=(r.symbol,r.mic,r.feed,r.interval_seconds,r.bar_mode):raise ValueError('absolute volume units/interval not comparable across streams')
        for idx,s in enumerate(self.stages):check(s.group,self.mode!='same_close' and idx>0)
        if self.reset is not None:check(self.reset,False)
        if self.mode!='workflow_v1' and any(x.kind=='long_retest' for x in self.stages):
            raise ValueError('retest requires workflow mode')
        if self.mode=='workflow_v1':
            base=streams[self.primary]
            if any(x.bar_mode!='fixed' or x.interval_seconds%base.interval_seconds for x in self.streams):
                raise ValueError('workflow requires fixed multiples of primary')
            if self.reset and streams[self.reset.filters[0].left.stream].interval_seconds!=base.interval_seconds:
                raise ValueError('reset uses primary timeframe')
            previous=None
            for stage in self.stages + ((Stage(self.reset),) if self.reset else ()):
                key=stage.group.filters[0].left.stream
                if stage.group.mode not in ('all','any') or stage.kind=='not_within':
                    raise ValueError('only positive AND/OR groups')
                if stage.kind=='long_retest':
                    if previous is None or key!=self.primary or not any(
                        f.right_kind=='previous_event' for f in stage.group.filters):
                        raise ValueError('long retest requires primary and previous event')
                    # A retest must actually touch the zone and reclaim its top.
                    legs={(f.left.indicator.metric,f.operator) for f in stage.group.filters
                          if not f.negate and f.left.stream==self.primary and
                          f.right_kind=='previous_event' and f.right.indicator.metric=='high'}
                    if stage.group.mode!='all' or not (('low','le') in legs or ('low','lt') in legs) or ('close','gt') not in legs:
                        raise ValueError('long retest requires AND, low <= old high and close > old high')
                    origin=streams[previous]
                    if (origin.symbol,origin.mic,origin.feed,origin.currency)!=(base.symbol,base.mic,base.feed,base.currency):
                        raise ValueError('zone requires identical instrument')
                for f in stage.group.filters:
                    _validate_workflow_condition(f)
                    if streams[f.left.stream].interval_seconds!=streams[key].interval_seconds or any(r and r.indicator.metric not in WORKFLOW_KEYS for r in (f.left,f.right)):
                        raise ValueError('one stage interval and verified bar metrics required')
                    if f.right and (f.right.stream!=previous if f.right_kind=='previous_event' else
                                    streams[f.right.stream].interval_seconds!=streams[key].interval_seconds):
                        raise ValueError('reference must use stage interval or previous snapshot')
                previous=key
    def document(self):return {'schema':SCHEMA,'primary':self.primary,'streams':[s.document() for s in self.streams],'mode':self.mode,'stages':[s.document() for s in self.stages],'reset':None if self.reset is None else self.reset.document()}
    def canonical_json(self):return json.dumps(self.document(),sort_keys=True,separators=(',',':'),ensure_ascii=True)


def parse_spec(raw:object)->AdvancedSpec:
    f=_shape(raw,{'schema','primary','streams','mode','stages','reset'},'advanced pipeline')
    if f['schema']!=SCHEMA:raise ValueError('wrong advanced schema')
    streams=tuple(Stream(**_shape(s,{'id','symbol','mic','feed','currency','interval_seconds','bar_mode'},'stream')) for s in _array(f['streams'],MAX_STREAMS,'stream'))
    def ref(row):
        d=_shape(row,{'stream','indicator'},'operand');return Ref(d['stream'],parse_indicator(d['indicator']))
    def group(row):
        if type(row) is not dict:raise ValueError('invalid group')
        d=_shape(row,{'mode','filters'}|({'k'} if row.get('mode')=='k_of_n' else set()),'group');filters=[]
        for raw_filter in _array(d['filters'],MAX_FILTERS,'filter'):
            c=_shape(raw_filter,{'left','operator','right','negate'},'condition');r=c['right']
            if type(r) is not dict:raise ValueError('invalid right operand')
            kind=r.get('kind')
            if kind=='threshold':
                r=_shape(r,{'kind','value'}|({'upper'} if c['operator']=='between' else set()),'threshold');filters.append(Condition(ref(c['left']),c['operator'],kind,_parse_decimal(r['value']),_parse_decimal(r['upper']) if 'upper' in r else None,negate=c['negate']))
            else:
                r=_shape(r,{'kind','ref'},'series operand');filters.append(Condition(ref(c['left']),c['operator'],kind,right=ref(r['ref']),negate=c['negate']))
        return Group(d['mode'],tuple(filters),d.get('k'))
    stages=[]
    for row in _array(f['stages'],MAX_STAGES,'stage'):
        d=_shape(row,{'group','transition','repeat','window_bars','kind','max_elapsed_minutes'},'stage');stages.append(Stage(group(d['group']),d['transition'],d['repeat'],d['window_bars'],d['kind'],d['max_elapsed_minutes']))
    return AdvancedSpec(f['primary'],streams,f['mode'],tuple(stages),None if f['reset'] is None else group(f['reset']))


def parse_json(value:str)->AdvancedSpec:
    if type(value) is not str or len(value.encode('utf-8'))>MAX_SPEC_BYTES:raise ValueError('bounded advanced spec required')
    try:return parse_spec(json.loads(value,object_pairs_hook=_unique_pairs,parse_constant=_bad_constant))
    except (RecursionError,UnicodeError) as e:raise ValueError('invalid advanced JSON') from e


@dataclass(frozen=True,slots=True)
class Session:
    opens:datetime;closes:datetime;trading_day:date|None=None
    def __post_init__(self):
        a,b=_utc(self.opens),_utc(self.closes)
        if not a<b or b-a>timedelta(hours=26) or self.trading_day is not None and type(self.trading_day) is not date:raise ValueError('bounded explicit UTC session and optional trading-day identity')
        object.__setattr__(self,'opens',a);object.__setattr__(self,'closes',b)

@dataclass(frozen=True,slots=True)
class Quote:
    event_at:datetime;available_at:datetime;bid:D;ask:D;bid_size:D|None=None;ask_size:D|None=None
    def __post_init__(self):
        a,b=_utc(self.event_at),_utc(self.available_at)
        if b<a:raise ValueError('quote availability before event')
        if any(not _bounded_decimal(x) or x<=0 for x in (self.bid,self.ask)) or self.bid>self.ask:raise ValueError('invalid/crossed quote')
        for x in (self.bid_size,self.ask_size):
            if x is not None and (not _bounded_decimal(x) or x<0):raise ValueError('invalid quote size')
        object.__setattr__(self,'event_at',a);object.__setattr__(self,'available_at',b)

@dataclass(frozen=True,slots=True)
class StreamEvidence:
    stream:Stream;sessions:tuple[Session,...];bars:tuple[Bar,...];quotes:tuple[Quote,...]=();tape:Tape|None=None;depth:Depth|None=None
    def __post_init__(self):
        if type(self.stream) is not Stream or type(self.sessions) is not tuple or not 1<=len(self.sessions)<=MAX_SESSIONS or any(type(s) is not Session for s in self.sessions) or type(self.bars) is not tuple or type(self.quotes) is not tuple or len(self.bars)+len(self.quotes)>MAX_INPUT_ROWS or any(type(b) is not Bar for b in self.bars) or any(type(q) is not Quote for q in self.quotes):raise ValueError('bounded stream evidence required')
        if self.depth is not None and (type(self.depth) is not Depth or self.row_count>MAX_INPUT_ROWS):raise ValueError('invalid depth or aggregate row budget')
        if self.tape is not None and (type(self.tape) is not Tape or self.row_count>MAX_INPUT_ROWS):raise ValueError('invalid trade tape or aggregate row budget')
        if any(a.closes>b.opens for a,b in zip(self.sessions,self.sessions[1:])):raise ValueError('calendar sessions overlapping or unordered')
        spans=_spans(self.sessions,self.stream.interval_seconds,self.stream.bar_mode);starts={end:start for start,end in spans}
        if any(b.symbol!=self.stream.symbol or starts.get(b.bar_end)!=b.bar_start or any(not _bounded_decimal(getattr(b,k)) for k in ('open','high','low','close')) or b.volume is not None and b.volume>10**14 for b in self.bars):raise ValueError('bars must match declared stream, exact session grid and bounds')
        if any(a.bar_end>=b.bar_end for a,b in zip(self.bars,self.bars[1:])):raise ValueError('duplicate or unordered closed bars; revisions not accepted by v2 fixture')
        if any(a.event_at>=b.event_at for a,b in zip(self.quotes,self.quotes[1:])):raise ValueError('duplicate or unordered quote events')
        starts=[s.opens for s in self.sessions]
        for q in self.quotes:
            j=bisect_right(starts,q.event_at)-1
            if j<0 or not self.sessions[j].opens<=q.event_at<=self.sessions[j].closes:raise ValueError('quote outside explicit calendar')
        if self.depth is not None:
            for snap in self.depth.snapshots:
                j=bisect_right(starts,snap.event_at)-1
                if j<0 or not self.sessions[j].opens<=snap.event_at<=self.sessions[j].closes:raise ValueError('depth outside explicit calendar')
        if self.tape is not None:
            coverage_grid={end:start for start,end in spans}
            if any(coverage_grid.get(c.end)!=c.start for c in self.tape.complete):raise ValueError('trade coverage must match exact closed grid')
            opens=tuple(s.opens for s in self.sessions)
            for t in self.tape.trades:
                j=bisect_right(opens,t.event_at)-1
                if j<0 or not self.sessions[j].opens<=t.event_at<self.sessions[j].closes:raise ValueError('trade outside declared session')
    @property
    def row_count(self):return len(self.bars)+len(self.quotes)+(0 if self.tape is None else self.tape.row_count)+(0 if self.depth is None else self.depth.row_count)


def _session_days(sessions):
    groups=[]
    for s in sessions:
        if s.trading_day is None:raise ValueError('session-day bars require explicit trading day for every session')
        if groups and s.trading_day<groups[-1][0].trading_day:raise ValueError('trading days must be ordered')
        if groups and s.trading_day==groups[-1][0].trading_day:groups[-1].append(s)
        else:groups.append([s])
    if any(g[-1].closes-g[0].opens>timedelta(hours=26) for g in groups):raise ValueError('session-day span exceeds calendar bound')
    return tuple(tuple(g) for g in groups)

def _spans(sessions,seconds,bar_mode='fixed'):
    if bar_mode=='session_day':return tuple((g[0].opens,g[-1].closes) for g in _session_days(sessions))
    step=timedelta(seconds=seconds);n=sum((s.closes-s.opens)//step for s in sessions)
    if n>MAX_GRID:raise ValueError('calendar closed-grid budget exceeded')
    return tuple((s.opens+(i-1)*step,s.opens+i*step) for s in sessions for i in range(1,(s.closes-s.opens)//step+1))
def _grid(sessions,seconds,bar_mode='fixed'):return tuple(end for _,end in _spans(sessions,seconds,bar_mode))

@dataclass(frozen=True,slots=True)
class Evidence:
    streams:tuple[StreamEvidence,...];kind:str;rights_asserted:bool
    derivations:tuple[tuple[str,str],...]=() # target id, directly supplied lower source id
    def __post_init__(self):
        if type(self.streams) is not tuple or not 1<=len(self.streams)<=MAX_STREAMS or any(type(s) is not StreamEvidence for s in self.streams) or self.kind not in ('synthetic','caller_declared_retrospective') or self.rights_asserted is not True:raise ValueError('explicit authorized caller/synthetic evidence required; no provider grant')
        if len({s.stream.id for s in self.streams})!=len(self.streams) or sum(s.row_count for s in self.streams)>MAX_INPUT_ROWS or sum(len(_grid(s.sessions,s.stream.interval_seconds,s.stream.bar_mode)) for s in self.streams)>MAX_GRID:raise ValueError('duplicate or excessive evidence')
        if type(self.derivations) is not tuple or len(self.derivations)>MAX_STREAMS-1 or any(type(x) is not tuple or len(x)!=2 or any(type(y) is not str for y in x) for x in self.derivations):raise ValueError('invalid explicit stream derivation')
        targets={x[0] for x in self.derivations};sources={x[1] for x in self.derivations};ids={s.stream.id for s in self.streams}
        if len(targets)!=len(self.derivations) or targets&sources or not (targets|sources)<=ids:raise ValueError('no duplicate derivation targets, chains or unknown streams')




def effective_evidence(e:Evidence,*,volume_unit:str,quote_size_unit:str|None=None)->Evidence:
    """Single request-local masking boundary shared by strategy evaluation.
    A declared unknown unit never satisfies filters or synthetic capacity.
    None quote unit preserves the existing scanner contract (no size override).
    """
    if type(e) is not Evidence or volume_unit not in ('quantity','unknown_or_ticks') or quote_size_unit not in (None,'quantity','unknown'):raise ValueError('explicit effective evidence unit declarations')
    if volume_unit=='quantity' and quote_size_unit in (None,'quantity'):return e
    return replace(e,streams=tuple(replace(s,bars=s.bars if volume_unit=='quantity' else tuple(replace(b,volume=None) for b in s.bars),tape=s.tape if volume_unit=='quantity' else None,depth=s.depth if volume_unit=='quantity' and quote_size_unit in (None,'quantity') else None,quotes=s.quotes if quote_size_unit in (None,'quantity') else tuple(replace(q,bid_size=None,ask_size=None) for q in s.quotes)) for s in e.streams))

def resample_closed(source:StreamEvidence,target:Stream,*,as_of:datetime)->StreamEvidence:
    """Explicit session-anchored aggregation: only all complete lower bars.
    No extrapolation across closures or filling missing/late component bars.
    """
    cutoff=_utc(as_of);low=source.stream
    if (low.symbol,low.mic,low.feed,low.currency)!=(target.symbol,target.mic,target.feed,target.currency) or low.bar_mode!='fixed' or target.interval_seconds<=low.interval_seconds or target.bar_mode=='fixed' and target.interval_seconds%low.interval_seconds:raise ValueError('incompatible resample scope/interval')
    by_end={b.bar_end:b for b in source.bars if b.available_at<=cutoff};step=timedelta(seconds=low.interval_seconds);result=[]
    if target.bar_mode=='session_day':
        groups=_session_days(source.sessions)
        # For a daily session aggregate, every declared segment must be fully
        # covered by lower bars. Never use a partial tail or bridge lunch gaps.
        targets=[]
        for g in groups:
            if any((s.closes-s.opens)%step for s in g):continue
            ends=_grid(g,low.interval_seconds);targets.append((g[0].opens,g[-1].closes,ends))
    else:
        factor=target.interval_seconds//low.interval_seconds
        targets=[(start,end,tuple(end-(factor-1-j)*step for j in range(factor))) for start,end in _spans(source.sessions,target.interval_seconds)]
    if sum(len(ends) for _,_,ends in targets)>MAX_GRID:raise ValueError('resample work budget exceeded')
    for start,end,ends in targets:
        if end>cutoff:break
        items=[by_end.get(t) for t in ends]
        if not items or any(b is None for b in items):continue
        volume=None if any(b.volume is None for b in items) else sum(b.volume for b in items)
        result.append(Bar(target.symbol,start,end,max(b.available_at for b in items),items[0].open,max(b.high for b in items),min(b.low for b in items),items[-1].close,volume))
    return StreamEvidence(target,source.sessions,tuple(result))

@dataclass(frozen=True,slots=True)
class Observation:
    ref:Ref;cutoff:datetime;expected_end:datetime|None;reading:Reading;evidence_at:datetime|None=None;available_at:datetime|None=None

@dataclass(frozen=True,slots=True)
class FilterTrace:
    condition:Condition;verdict:Verdict;left:Observation|None=None;right:Observation|None=None;previous_left:Observation|None=None;previous_right:Observation|None=None;reason:str|None=None

@dataclass(frozen=True,slots=True)
class GroupTrace:
    verdict:Verdict;filters:tuple[FilterTrace,...];manual:tuple[ManualTrace,...]=()

@dataclass(frozen=True,slots=True)
class ZoneSnapshot:
    stream:str
    at:datetime
    known_at:datetime
    expires:datetime|None
    high:D
    low:D

@dataclass(frozen=True,slots=True)
class DecisionTrace:
    cutoff:datetime;verdict:Verdict;stage_index:int|None;groups:tuple[GroupTrace,...];state:str;reason:str;match_start:datetime|None=None;previous_event:datetime|None=None;streak:int=0;expiry_bar:int|None=None;reset:GroupTrace|None=None;zone:ZoneSnapshot|None=None

class _Reader:
    def __init__(self,spec:AdvancedSpec,evidence:Evidence):
        self.strict=spec.mode=='workflow_v1'
        self.evidence_kind=evidence.kind;allowed={s.id:s for s in spec.streams};self.data={s.stream.id:s for s in evidence.streams}
        if any(allowed.get(k)!=v.stream for k,v in self.data.items()) or spec.primary not in self.data:raise ValueError('evidence stream scope differs from immutable spec or primary calendar absent')
        self.spans={k:_spans(v.sessions,v.stream.interval_seconds,v.stream.bar_mode) for k,v in self.data.items()};self.grids={k:tuple(end for _,end in spans) for k,spans in self.spans.items()};self.rows={k:{b.bar_end:b for b in v.bars} for k,v in self.data.items()};self.starts={k:tuple(s.opens for s in v.sessions) for k,v in self.data.items()};self.quote_events={k:tuple(q.event_at for q in v.quotes) for k,v in self.data.items()};self.depth_events={k:tuple(x.event_at for x in v.depth.snapshots) if v.depth is not None else () for k,v in self.data.items()};self.cache={};self.work=0;self.cache_enabled=True
    def charge(self,n):
        self.work+=n
        if self.work>MAX_WORK:raise ValueError('advanced pipeline work budget exceeded; no partial result')
    def session(self,k,cutoff):
        data=self.data[k];idx=bisect_left(self.starts[k],cutoff)-1
        return data.sessions[idx] if idx>=0 and data.sessions[idx].opens<cutoff<=data.sessions[idx].closes else None
    def read(self,ref:Ref,cutoff:datetime)->Observation:
        key=(ref,cutoff)
        if self.cache_enabled and key in self.cache:return self.cache[key]
        k,i=ref.stream,ref.indicator
        def ret(reason,end=None,n=0):return Observation(ref,cutoff,end,Reading(None,i.unit,n,reason))
        if k not in self.data:obs=ret('stream_unavailable')
        else:
            data=self.data[k];session=self.session(k,cutoff);step=timedelta(seconds=data.stream.interval_seconds)
            if session is None:obs=ret('outside_declared_session')
            elif i.metric==DEPTH_METRIC:
                events=self.depth_events[k];lo=bisect_left(events,session.opens);hi=bisect_right(events,cutoff)
                # Only scan eligible event-time prefix and fixed bounded top N.
                self.charge(hi-lo+2*i.period+32)
                value,count,reason,event,known=depth_metric(() if data.depth is None else data.depth.snapshots[lo:hi],data.quotes,self.quote_events[k],cutoff,i.period,i.max_age_seconds)
                obs=Observation(ref,cutoff,None,Reading(value,i.unit,count,reason,warning='caller_declared_top_depth_not_verified_no_execution_inference'),event,known)
            elif i.metric in ('quote_spread_bps','l1_size_imbalance'):
                events=self.quote_events[k];lo=bisect_left(events,session.opens);hi=bisect_right(events,cutoff);self.charge(hi-lo+1);eligible=[q for q in data.quotes[lo:hi] if q.available_at<=cutoff]
                if not eligible:obs=ret('quote_unavailable')
                else:
                    q=eligible[-1]
                    if cutoff-q.event_at>timedelta(seconds=i.max_age_seconds):obs=ret('quote_stale')
                    else:obs=Observation(ref,cutoff,None,read_quote(i,q.bid,q.ask,q.bid_size,q.ask_size),q.event_at,q.available_at)
            else:
                grid=self.grids[k]
                if data.stream.bar_mode=='session_day':
                    # Session-day mode explicitly references the latest
                    # declared completed trading day during an active session.
                    # A missing/late latest day is UNKNOWN, never an older proxy.
                    idx=bisect_right(grid,cutoff)-1;n=1 if idx>=0 else 0;end=grid[idx] if idx>=0 else None
                else:
                    n=(cutoff-session.opens)//step;end=session.opens+n*step;idx=bisect_left(grid,end)
                if n<1:obs=ret('no_closed_bar_this_session')
                elif i.metric in TRADE_METRICS:
                    if data.tape is None:obs=ret('trade_tape_unavailable',end)
                    elif idx+1<i.period:obs=ret('insufficient_trade_window',end)
                    else:
                        spans=self.spans[k][idx+1-i.period:idx+1]
                        # Never infer transactions from candles or quotes. Require
                        # all N exact interval completeness assertions known by cutoff.
                        self.charge(data.tape.row_count*2+len(spans)+1)
                        value,count,reason,event,known,_=tape_metric(data.tape,spans,cutoff,i.metric,tuple(self.rows[k].get(b) for _,b in spans))
                        obs=Observation(ref,cutoff,end,Reading(value,i.unit,count,reason,warning='synthetic_trade_completeness_fixture' if self.evidence_kind=='synthetic' else 'caller_declared_trade_completeness_not_verified'),event,known)
                elif i.benchmark_stream is not None:
                    bench=i.benchmark_stream;times=grid[max(0,idx+1-(i.period+2)):idx+1]
                    self.charge(i.period*i.period+2*len(times)+1)
                    if bench not in self.data or len(times)<i.period+2:obs=ret('paired_history_unavailable',end,len(times))
                    else:
                        asset=[self.rows[k].get(t) for t in times];other=[self.rows[bench].get(t) for t in times]
                        if any(a is None or b is None or a.bar_start!=b.bar_start or a.available_at>cutoff or b.available_at>cutoff or t<end and (a.available_at>=cutoff or b.available_at>=cutoff) for a,b,t in zip(asset,other,times)):obs=ret('paired_close_missing_late_or_unaligned',end)
                        else:
                            try:
                                with localcontext(_decimal_context()):
                                    ar=[b.close/a.close-D(1) for a,b in zip(asset,asset[1:])];br=[b.close/a.close-D(1) for a,b in zip(other,other[1:])]
                                    fit=theil_sen_regression(br[:-1],ar[:-1],min_points=i.period,max_points=i.period)
                                    if fit.slope.value is None or fit.intercept.value is None:v,reason=None,fit.slope.unavailable_reason
                                    elif i.metric=='theil_sen_benchmark_beta':v,reason=fit.slope.value,None
                                    else:
                                        z=residual_zscore(ar[:-1],br[:-1],ar[-1],br[-1],alpha=fit.intercept.value,beta=fit.slope.value,min_history=i.period);v,reason=z.value,z.unavailable_reason
                                obs=Observation(ref,cutoff,end,Reading(v,i.unit,i.period,reason,warning='paired_returns_prior_fit_not_calibrated_probability'),end,max(b.available_at for b in asset+other))
                            except (ValueError,DecimalException):obs=ret('paired_arithmetic_unavailable',end)
                else:
                    limit=n if i.metric=='session_bar_vwap_proxy' else i.required_history;self.charge(min(idx+1,limit)+1)
                    rows=[];missing=None
                    for t in reversed(grid[max(0,idx+1-limit):idx+1]):
                        b=self.rows[k].get(t)
                        if b is None or b.available_at>cutoff:missing='expected_bar_missing' if b is None else 'expected_bar_late';break
                        rows.append(b)
                    rows.reverse()
                    if not rows:obs=ret(missing or 'expected_bar_unavailable',end)
                    elif (self.strict or len(rows)<i.minimum_bars) and missing:obs=ret('warmup_'+missing,end,len(rows))
                    elif i.metric=='session_bar_vwap_proxy' and len(rows)!=n:obs=ret('incomplete_session_from_open',end,len(rows))
                    else:
                        self.charge(len(rows)*(3 if i.required_history>i.minimum_bars else 1)+(i.period*i.period if i.metric=='theil_sen_time_slope' else 0))
                        if i.metric in STRUCTURE:self.charge(len(rows)*(2*i.period+1))
                        obs=Observation(ref,cutoff,end,read_bars(i,rows,complete_session=i.metric=='session_bar_vwap_proxy' and len(rows)==n),rows[-1].bar_end,max(b.available_at for b in rows))
        if self.cache_enabled and len(self.cache)<8192:self.cache[key]=obs
        return obs


def _matches(op,left,right,upper=None,prev=None,prev_right=None):
    if op=='gt':return left>right
    if op=='ge':return left>=right
    if op=='lt':return left<right
    if op=='le':return left<=right
    if op=='eq':return left==right
    if op=='between':return right<=left<=upper
    if op=='cross_up':return prev<=prev_right and left>right
    if op=='cross_down':return prev>=prev_right and left<right
    if op in DELTA:
        with localcontext(_decimal_context()):
            return left-prev>right if op=='delta_gt' else left-prev<right
    raise ValueError('unknown comparison')


def _condition(f:Condition,reader:_Reader,cutoff,prior,previous_event)->FilterTrace:
    left=reader.read(f.left,cutoff);right=None;p_left=None;p_right=None
    if left.reading.value is None:return FilterTrace(f,Verdict.UNKNOWN,left,reason=left.reading.reason)
    rv=f.threshold
    if f.right is not None:
        when=previous_event if f.right_kind=='previous_event' else cutoff
        if when is None:return FilterTrace(f,Verdict.UNKNOWN,left,reason='previous_event_unavailable')
        right=reader.read(f.right,when);rv=right.reading.value
        if rv is None:return FilterTrace(f,Verdict.UNKNOWN,left,right,reason=right.reading.reason)
    pv=pr=None
    if f.operator in CROSS+DELTA:
        if prior is None:return FilterTrace(f,Verdict.UNKNOWN,left,right,reason='previous_decision_unavailable')
        p_left=reader.read(f.left,prior);pv=p_left.reading.value;pr=f.threshold
        if f.right is not None:p_right=reader.read(f.right,prior);pr=p_right.reading.value
        if pv is None or pr is None:return FilterTrace(f,Verdict.UNKNOWN,left,right,p_left,p_right,'previous_operand_unavailable')
    matched=_matches(f.operator,left.reading.value,rv,f.upper,pv,pr)
    if f.negate:matched=not matched
    return FilterTrace(f,Verdict.PASS if matched else Verdict.FAIL,left,right,p_left,p_right)


def _group(g:Group,reader,cutoff,prior,previous_event)->GroupTrace:
    if reader.strict:
        checks=tuple(_condition(f,reader,cutoff,prior,previous_event) for f in g.filters)
        if any(t.verdict is Verdict.UNKNOWN for t in checks):
            return GroupTrace(Verdict.UNKNOWN,checks)
        ok=(all if g.mode=='all' else any)(t.verdict is Verdict.PASS for t in checks)
        return GroupTrace(Verdict.PASS if ok else Verdict.FAIL,checks)
    required=len(g.filters) if g.mode=='all' else 1 if g.mode=='any' else g.k
    passed=failed=0;traces=[];verdict=None
    for f in g.filters:
        if verdict is not None:traces.append(FilterTrace(f,Verdict.SKIPPED,reason='group_decided'));continue
        t=_condition(f,reader,cutoff,prior,previous_event);traces.append(t)
        passed+=t.verdict is Verdict.PASS;failed+=t.verdict is Verdict.FAIL
        if passed>=required:verdict=Verdict.PASS
        elif failed>len(g.filters)-required:verdict=Verdict.FAIL
    return GroupTrace(Verdict.UNKNOWN if verdict is None else verdict,tuple(traces))


def _skip(s:Stage):return GroupTrace(Verdict.SKIPPED,tuple(FilterTrace(f,Verdict.SKIPPED,reason='stage_not_reached') for f in s.group.filters))


def evaluate(spec:AdvancedSpec,evidence:Evidence,*,requested_start:datetime,requested_end:datetime,cache_enabled:bool=True,preview_replay:bool=False,
             requirements:tuple[SnapshotRequirement,...]=(),manual_conditions:tuple[ManualCondition,...]=(),manual_inputs:ManualInputs|None=None)->dict:
    if type(spec) is not AdvancedSpec or type(evidence) is not Evidence:raise ValueError('typed immutable spec/evidence required')
    start,end=_utc(requested_start),_utc(requested_end)
    if not start<end:raise ValueError('invalid decision window')
    if type(cache_enabled) is not bool:raise ValueError('explicit request-local cache option')
    reader=_Reader(spec,evidence);reader.cache_enabled=cache_enabled;grid=reader.grids[spec.primary];primary=Ref(spec.primary,Indicator('close',1));indices=tuple(k for k,t in enumerate(grid) if start<=t<end)
    # Only the F2 preview opts in. Capital and legacy requests keep their original bound.
    if type(preview_replay) is not bool:raise ValueError('explicit preview policy required')
    budget=256 if preview_replay and spec.mode=='workflow_v1' else MAX_DECISIONS
    if not 1<=len(indices)<=budget:
        raise ValueError(f'decision grid is empty or over limit ({len(indices)}/{budget}); no partial result')
    strict=reader.strict
    if type(requirements) is not tuple or len(requirements)>MAX_STAGES*MAX_FILTERS or any(
        type(pin) is not SnapshotRequirement or pin.stage_index>=len(spec.stages) for pin in requirements
    ) or (requirements and not strict):
        raise ValueError('bounded workflow snapshot requirements expected')
    if type(manual_conditions) is not tuple or len(manual_conditions)>MAX_STAGES*MAX_FILTERS or any(
        type(c) is not ManualCondition or c.stage_index>=len(spec.stages) for c in manual_conditions
    ) or any(sum(c.stage_index==i for c in manual_conditions)>MAX_FILTERS for i in range(len(spec.stages))) or (
        manual_conditions and (not strict or type(manual_inputs) is not ManualInputs)
    ) or (manual_inputs is not None and not manual_conditions):
        raise ValueError('bounded workflow manual conditions and evidence required')
    manual_checks=[]
    def check_stage(index,cutoff,prior,previous):
        group=spec.stages[index].group
        for pin in requirements:
            if pin.stage_index!=index:continue
            reason=pin.blocked_reason(cutoff)
            if reason:
                return GroupTrace(Verdict.UNKNOWN,tuple(
                    FilterTrace(f,Verdict.UNKNOWN,reason=reason) for f in group.filters))
        manual=[]
        for c in manual_conditions:
            if c.stage_index!=index:continue
            reader.charge(1+len(manual_inputs.observations)*12)
            result=manual_inputs.evaluate(c,cutoff);manual.append(result)
            manual_checks.append((cutoff,result))
            if result.verdict is not Verdict.PASS:
                return GroupTrace(result.verdict,tuple(
                    FilterTrace(f,Verdict.SKIPPED,reason=result.reason) for f in group.filters),tuple(manual))
        return replace(_group(group,reader,cutoff,prior,previous),manual=tuple(manual))
    clocks=[stage.group.filters[0].left.stream for stage in spec.stages]
    if strict and any(v.sessions!=reader.data[spec.primary].sessions for v in evidence.streams):
        raise ValueError('workflow requires identical UTC sessions')
    zone=None
    traces=[];stage_idx=0;streak=0;match_start=None;previous_event=None;deadline=None
    def reset_state():
        nonlocal zone
        zone=None
        nonlocal stage_idx,streak,match_start,previous_event,deadline
        stage_idx=streak=0;match_start=previous_event=deadline=None
    for ordinal,j in enumerate(indices):
        cutoff=grid[j];prior=grid[j-1] if j else None;pr=reader.read(primary,cutoff)
        if prior is not None and reader.read(primary,prior).reading.value is None:prior=None
        if strict and match_start and reader.session(spec.primary,cutoff)!=reader.session(spec.primary,match_start):
            traces.append(DecisionTrace(cutoff,Verdict.FAIL,stage_idx,tuple(_skip(x) for x in spec.stages),'idle','session_reset',zone=zone))
            reset_state()
            continue
        if pr.reading.value is None:
            lost=stage_idx if strict else None
            reset_state();traces.append(DecisionTrace(cutoff,Verdict.UNKNOWN,lost,tuple(_skip(s) for s in spec.stages),'idle',pr.reading.reason or 'primary_unavailable'));continue
        if spec.mode=='same_close':
            groups=[];v=Verdict.PASS
            for s in spec.stages:
                group=_group(s.group,reader,cutoff,prior,None) if v is Verdict.PASS else _skip(s);groups.append(group)
                if v is Verdict.PASS:v=group.verdict
            traces.append(DecisionTrace(cutoff,v,None,tuple(groups),'stateless','same_close'));continue
        reset_group=None
        if spec.reset is not None:
            reset_group=_group(spec.reset,reader,cutoff,prior,None)
            if reset_group.verdict is not Verdict.FAIL:
                lost=stage_idx if strict else None
                reset_state();traces.append(DecisionTrace(cutoff,Verdict.UNKNOWN if reset_group.verdict is Verdict.UNKNOWN else Verdict.FAIL,lost,tuple(_skip(s) for s in spec.stages),'idle','reset_unknown' if reset_group.verdict is Verdict.UNKNOWN else 'explicit_reset',reset=reset_group));continue
        clock=reader.grids.get(clocks[stage_idx],())
        pos=bisect_left(clock,cutoff)
        if strict and stage_idx:
            bias_grid=reader.grids[clocks[0]]
            index=bisect_right(bias_grid,cutoff)-1
            guard=check_stage(0,cutoff,bias_grid[index-1] if index>0 else None,None)
            if guard.verdict is not Verdict.PASS:
                traces.append(DecisionTrace(cutoff,guard.verdict,stage_idx,(guard,)+tuple(_skip(x) for x in spec.stages[1:]),'idle','bias_invalidated',zone=zone))
                reset_state()
                continue
        elapsed=spec.stages[stage_idx].max_elapsed_minutes
        if deadline is not None and ((pos if strict else ordinal)>deadline or elapsed is not None and previous_event is not None and cutoff>previous_event+timedelta(minutes=elapsed)):
            # No implicit restart on the expiry decision; next cutoff starts a
            # fresh non-overlapping match. Never count future or absent events.
            expired=stage_idx if strict else None
            reset_state();traces.append(DecisionTrace(cutoff,Verdict.FAIL,expired,tuple(_skip(s) for s in spec.stages),'idle','sequence_expired',reset=reset_group));continue
        if strict and spec.stages[stage_idx].kind=='long_retest' and pr.reading.value<zone.low:
            traces.append(DecisionTrace(cutoff,Verdict.FAIL,stage_idx,tuple(_skip(x) for x in spec.stages),'idle','zone_invalidated',zone=zone))
            reset_state()
            continue
        if strict and clock:
            if pos>=len(clock) or clock[pos]!=cutoff:
                traces.append(DecisionTrace(cutoff,Verdict.FAIL,stage_idx,tuple(_skip(x) for x in spec.stages),'waiting','await_stage_close',zone=zone))
                continue
            prior=clock[pos-1] if pos else None
        s=spec.stages[stage_idx];group=check_stage(stage_idx,cutoff,prior,previous_event);evaluated=stage_idx;groups=tuple(group if k==evaluated else _skip(stage) for k,stage in enumerate(spec.stages))
        if group.verdict is Verdict.UNKNOWN:
            reset_state();traces.append(DecisionTrace(cutoff,Verdict.UNKNOWN,evaluated,groups,'idle','sequence_unknown_reset',reset=reset_group));continue
        # A failed mandatory manual guard is never inverted by a negative technical stage.
        if any(m.verdict is Verdict.FAIL for m in group.manual):
            traces.append(DecisionTrace(cutoff,Verdict.FAIL,evaluated,groups,'idle','manual_guard_failed',zone=zone))
            reset_state();continue
        good=group.verdict is (Verdict.FAIL if s.kind=='not_within' else Verdict.PASS)
        if strict and deadline==pos and (not good or streak+1<s.repeat):
            traces.append(DecisionTrace(cutoff,Verdict.FAIL,evaluated,groups,'idle','sequence_expired',zone=zone))
            reset_state()
            continue
        if not good:
            if s.kind=='not_within' or s.transition=='strict_next' or stage_idx==0:reset_state()
            else:streak=0
            traces.append(DecisionTrace(cutoff,Verdict.FAIL,evaluated,groups,'waiting' if stage_idx else 'idle','condition_failed',match_start,previous_event,streak,deadline,reset_group,zone));continue
        if match_start is None:match_start=cutoff
        streak+=1
        if streak<s.repeat:
            traces.append(DecisionTrace(cutoff,Verdict.FAIL,evaluated,groups,'waiting','consecutive_observations_pending',match_start,previous_event,streak,deadline,reset_group,zone));continue
        if evaluated==len(spec.stages)-1:
            traces.append(DecisionTrace(cutoff,Verdict.PASS,evaluated,groups,'matched','sequence_complete',match_start,previous_event,streak,deadline,reset_group,zone));reset_state();continue
        if strict:
            key=clocks[evaluated]
            bar=reader.rows[key][cutoff]
            following=spec.stages[evaluated+1]
            future=reader.grids.get(clocks[evaluated+1],())
            deadline=bisect_right(future,cutoff)+following.window_bars-1
            expiry=reader.session(spec.primary,cutoff).closes
            if deadline<len(future):expiry=min(expiry,future[deadline])
            if following.max_elapsed_minutes:
                expiry=min(expiry,cutoff+timedelta(minutes=following.max_elapsed_minutes))
            zone=ZoneSnapshot(key,cutoff,bar.available_at,expiry,bar.high,bar.low)
        previous_event=cutoff;stage_idx+=1;streak=0
        if not strict:deadline=ordinal+spec.stages[stage_idx].window_bars
        traces.append(DecisionTrace(cutoff,Verdict.FAIL,evaluated,groups,'waiting','stage_matched_next_decision_only',match_start,previous_event,streak,deadline,reset_group,zone))
    return {'schema':'advanced-signal-trace-v1','mode':spec.mode,'source_kind':evidence.kind,'synthetic':evidence.kind=='synthetic','calendar_verified':False,'provider_verified':False,'as_observed':False,'persisted':False,'simulation_only':True,'coverage_basis':'declared_session_grid_only_not_verified','requested_start':start.isoformat(),'requested_end':end.isoformat(),'expected_decisions':len(indices),'window_outside_declared_calendar':start<reader.data[spec.primary].sessions[0].opens or end>reader.data[spec.primary].sessions[-1].closes+timedelta(microseconds=1),'work':reader.work,'decisions':tuple(traces),**({'manual_checks':tuple(manual_checks)} if manual_conditions else {})}


def catalog():
    doc=indicator_catalog()
    for key in sorted(WORKFLOW_KEYS):
        doc['metrics'][key]['workflow_policy']=workflow_policy(key)
    return {**doc,'schema':SCHEMA,'engine_version':ENGINE,'interval_seconds':list(INTERVALS),'bar_modes':['fixed','session_day'],'daily_policy':'session_day: one bar per declared trading_day from first open through last close; latest completed declared day during active session only; no fallback if unavailable. fixed 86400 means actual 24-hour bar','modes':['same_close','then','workflow_v1'],'operators':list(OPS),'group_modes':['all','any','k_of_n'],'right_kinds':['threshold','series','previous_event'],'transitions':['start','strict_next','within'],'stage_kinds':['positive','not_within','long_retest'],'max_streams':MAX_STREAMS,'max_stages':MAX_STAGES,'max_filters_per_stage':MAX_FILTERS,'max_repeat':MAX_REPEAT,'max_window':MAX_WINDOW,'max_elapsed_minutes':1440,'max_decisions':MAX_DECISIONS,'max_work':MAX_WORK,'overlap_policy':'one_active_nonoverlapping_no_restart_on_expiry_cutoff','unknown_is_not_false':True}
