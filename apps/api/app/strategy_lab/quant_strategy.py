from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, DecimalException, localcontext
from enum import StrEnum
from hashlib import sha256
import json
from typing import Sequence

from app.strategy_lab.quantitative import (
    MetricResult, _context, _decimal, adaptive_threshold, expected_shortfall,
    expected_value, half_kelly, half_kelly_moments, l1_quote_imbalance,
    parkinson_variance, residual_zscore, roll_spread, theil_sen_regression,
)

D=Decimal
NS=1_000_000_000
DAY=86_400*NS
MAX_EVENTS=5_000
MAX_LABELS=1_000
MAX_BARS=500

class EvidenceMode(StrEnum):
    AS_OBSERVED='as_observed'
    RETROSPECTIVE='retrospective_assumption'

class Timeframe(StrEnum):
    SEC20='20s'
    MIN1='1m'
    MIN5='5m'
    MIN15='15m'
    HOUR1='1h'
    HOUR4='4h'
    DAY1='1D'

FRAME_NS={Timeframe.SEC20:20*NS,Timeframe.MIN1:60*NS,Timeframe.MIN5:300*NS,
          Timeframe.MIN15:900*NS,Timeframe.HOUR1:3600*NS,Timeframe.HOUR4:14400*NS,
          Timeframe.DAY1:DAY}

def _text(value: object, field: str) -> str:
    if type(value) is not str or not value.strip() or len(value)>256:
        raise ValueError(field+' must be bounded nonempty text')
    return value

def _ns(value: object, field: str) -> int:
    if type(value) is not int or not 0<=value<=10**20:
        raise ValueError(field+' must be bounded nonnegative epoch nanoseconds')
    return value

def _bounded(items: Sequence, cls: type, limit: int) -> tuple:
    if isinstance(items,(str,bytes)) or not isinstance(items,Sequence) or len(items)>limit or any(type(x) is not cls for x in items):
        raise ValueError('invalid or oversized '+cls.__name__+' observations')
    return tuple(items)

def _num(value: object, field: str) -> Decimal:
    result=_decimal(value,field)
    if abs(result.as_tuple().exponent)>64: raise ValueError(field+' exponent exceeds bound')
    return result

def _digest(fields: object) -> str:
    return sha256(json.dumps(fields,sort_keys=True,separators=(',',':'),ensure_ascii=True).encode()).hexdigest()

def _metric(value: Decimal, count: int=0, **kwargs) -> MetricResult:
    return MetricResult(value,count,**kwargs)

def _missing(reason: str,count: int=0) -> MetricResult:
    return MetricResult(None,count,reason)

@dataclass(frozen=True,slots=True)
class StrategyConfig:
    version_id: str
    asset_symbol: str
    benchmark_symbol: str
    timeframe: Timeframe
    lookback: int
    horizon_seconds: int
    mode: EvidenceMode
    confirmation_timeframe: Timeframe|None=None
    max_quote_age_seconds: int=10
    queue_weight: Decimal=D('1')
    residual_weight: Decimal=D('1')
    probability_threshold: Decimal=D('0.60')
    target_acceptance: Decimal=D('0.25')
    threshold_learning_rate: Decimal=D('0.05')
    threshold_min: Decimal=D('0.50')
    threshold_max: Decimal=D('0.90')
    extra_roundtrip_bps: Decimal=D('5')
    risk_cap: Decimal=D('0.02')
    min_calibration_labels: int=20

    def __post_init__(self):
        for name in ('version_id','asset_symbol','benchmark_symbol'): _text(getattr(self,name),name)
        if self.asset_symbol==self.benchmark_symbol: raise ValueError('benchmark must be distinct')
        if type(self.timeframe) is not Timeframe or type(self.mode) is not EvidenceMode: raise ValueError('explicit timeframe and mode required')
        if self.confirmation_timeframe is not None and (type(self.confirmation_timeframe) is not Timeframe or FRAME_NS[self.confirmation_timeframe]<=FRAME_NS[self.timeframe]): raise ValueError('higher confirmation timeframe required')
        if type(self.lookback) is not int or not 20<=self.lookback<=128: raise ValueError('lookback must be 20..128 prior returns')
        if type(self.horizon_seconds) is not int or not 20<=self.horizon_seconds<=604800: raise ValueError('horizon must be 20s..7d, distinct from lookback')
        if type(self.max_quote_age_seconds) is not int or not 1<=self.max_quote_age_seconds<=300: raise ValueError('quote age outside bounds')
        if type(self.min_calibration_labels) is not int or not 20<=self.min_calibration_labels<=MAX_LABELS: raise ValueError('calibration label minimum invalid')
        for name in ('queue_weight','residual_weight','probability_threshold','target_acceptance','threshold_learning_rate','threshold_min','threshold_max','extra_roundtrip_bps','risk_cap'):
            object.__setattr__(self,name,_num(getattr(self,name),name))
        if any(abs(x)>5 for x in (self.queue_weight,self.residual_weight)): raise ValueError('research score weights outside bounds')
        if not D('0')<=self.threshold_min<=self.probability_threshold<=self.threshold_max<=D('1') or not D('0')<=self.target_acceptance<=D('1') or not D('0')<=self.threshold_learning_rate<=D('.25'):
            raise ValueError('adaptive threshold parameters invalid')
        if not D('0')<=self.extra_roundtrip_bps<=D('500') or not D('0')<=self.risk_cap<=D('.02'): raise ValueError('cost/risk parameter invalid')

    @property
    def fingerprint(self) -> str:
        return _digest({name:str(getattr(self,name)) for name in self.__dataclass_fields__})

@dataclass(frozen=True,slots=True)
class EvidenceStamp:
    event_ns: int
    available_ns: int
    retrieved_ns: int
    mode: EvidenceMode
    source_id: str
    capture_or_assumption_id: str
    delay_assumption_ns: int|None=None

    def __post_init__(self):
        for name in ('event_ns','available_ns','retrieved_ns'): _ns(getattr(self,name),name)
        _text(self.source_id,'source_id');_text(self.capture_or_assumption_id,'capture_or_assumption_id')
        if type(self.mode) is not EvidenceMode or not self.event_ns<=self.available_ns<=self.retrieved_ns: raise ValueError('event/availability/retrieval ordering invalid')
        if self.mode is EvidenceMode.AS_OBSERVED:
            if self.delay_assumption_ns is not None: raise ValueError('observed evidence must not use assumed availability')
        else:
            delay=_ns(self.delay_assumption_ns,'delay_assumption_ns')
            if delay>DAY or self.available_ns!=self.event_ns+delay: raise ValueError('retrospective timestamp requires explicit consistent assumed delay')

    def eligible(self,decision_ns:int,mode:EvidenceMode)->bool:
        if self.mode is not mode: raise ValueError('mixed evidence modes')
        return self.event_ns<=decision_ns and self.available_ns<=decision_ns

@dataclass(frozen=True,slots=True)
class SessionEvidence:
    opens_ns: int
    closes_ns: int
    source_id: str

    def __post_init__(self):
        _ns(self.opens_ns,'opens_ns');_ns(self.closes_ns,'closes_ns');_text(self.source_id,'calendar/source evidence')
        if not 0<self.closes_ns-self.opens_ns<=DAY: raise ValueError('session bounds invalid')

@dataclass(frozen=True,slots=True)
class QuoteTick:
    symbol: str
    stamp: EvidenceStamp
    bid: Decimal
    bid_size: Decimal
    ask: Decimal
    ask_size: Decimal
    def __post_init__(self):
        _text(self.symbol,'symbol')
        if type(self.stamp) is not EvidenceStamp: raise ValueError('quote requires evidence stamp')
        for name in ('bid','bid_size','ask','ask_size'):
            value=_num(getattr(self,name),name)
            if value<0: raise ValueError('negative quote value')
            object.__setattr__(self,name,value)

@dataclass(frozen=True,slots=True)
class TradeTick:
    symbol: str
    stamp: EvidenceStamp
    price: Decimal
    size: Decimal
    trade_id: str|None=None
    def __post_init__(self):
        _text(self.symbol,'symbol')
        if type(self.stamp) is not EvidenceStamp: raise ValueError('trade requires evidence stamp')
        for name in ('price','size'):
            value=_num(getattr(self,name),name)
            if value<=0: raise ValueError('trade price/size invalid')
            object.__setattr__(self,name,value)
        if self.trade_id is not None:_text(self.trade_id,'trade_id')

@dataclass(frozen=True,slots=True)
class FeatureBar:
    symbol: str
    timeframe: Timeframe
    start_ns: int
    stamp: EvidenceStamp # event_ns is bar close
    session: SessionEvidence
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal|None=None
    def __post_init__(self):
        _text(self.symbol,'symbol');_ns(self.start_ns,'bar start')
        if type(self.timeframe) is not Timeframe or type(self.stamp) is not EvidenceStamp or type(self.session) is not SessionEvidence: raise ValueError('bar requires frame, stamp, session evidence')
        end=self.stamp.event_ns
        if not self.session.opens_ns<=self.start_ns<end<=self.session.closes_ns: raise ValueError('bar outside session')
        if self.timeframe is Timeframe.DAY1:
            if self.start_ns!=self.session.opens_ns or end!=self.session.closes_ns: raise ValueError('daily bar requires actual session close, not 24h assumption')
        elif end-self.start_ns!=FRAME_NS[self.timeframe] or (self.start_ns-self.session.opens_ns)%FRAME_NS[self.timeframe]:
            raise ValueError('bar off session timeframe grid')
        for name in ('open','high','low','close'):
            v=_num(getattr(self,name),name)
            if v<=0: raise ValueError('bar prices must be positive')
            object.__setattr__(self,name,v)
        if self.low>min(self.open,self.close) or self.high<max(self.open,self.close) or self.low>self.high: raise ValueError('inconsistent OHLC')
        if self.volume is not None:
            v=_num(self.volume,'volume')
            if v<0: raise ValueError('negative volume')
            object.__setattr__(self,'volume',v)

    @property
    def end_ns(self)->int:return self.stamp.event_ns

@dataclass(frozen=True,slots=True)
class TradeBarResult:
    bars: tuple[FeatureBar,...]
    omitted_ambiguous_buckets: int
    note: str='Only returned, eligible trades; no empty bars imputed, capture completeness not independently proven.'
    omitted_unfinalized_buckets: int=0


def aggregate_20s_trades(trades:Sequence[TradeTick],*,symbol:str,session:SessionEvidence,decision_ns:int,
                         mode:EvidenceMode,finalization_evidence_id:str|None=None,
                         finalizations:Sequence[EvidenceStamp]=())->TradeBarResult:
    items=_bounded(trades,TradeTick,MAX_EVENTS);_ns(decision_ns,'decision_ns')
    proofs=_bounded(finalizations,EvidenceStamp,MAX_EVENTS)
    if mode is EvidenceMode.AS_OBSERVED:
        if finalization_evidence_id is not None:raise ValueError('observed aggregation requires capture stamps, not a string assertion')
    elif mode is EvidenceMode.RETROSPECTIVE:
        _text(finalization_evidence_id,'retrospective assumption identifier')
        if proofs:raise ValueError('retrospective mode cannot take observed finalization stamps')
    by_close={}
    for proof in proofs:
        if proof.mode is not EvidenceMode.AS_OBSERVED:raise ValueError('finalization must be observed evidence')
        if proof.event_ns in by_close:raise ValueError('duplicate finalization close')
        by_close[proof.event_ns]=proof
    if type(session) is not SessionEvidence or type(mode) is not EvidenceMode: raise ValueError('session and evidence mode required')
    selected=[x for x in items if x.symbol==symbol and x.stamp.eligible(decision_ns,mode) and session.opens_ns<=x.stamp.event_ns<session.closes_ns]
    if len({x.stamp.source_id for x in selected})>1: raise ValueError('mixed trade feeds')
    groups={};identities={};step=FRAME_NS[Timeframe.SEC20]
    for tick in sorted(selected,key=lambda t:t.stamp.event_ns):
        if tick.trade_id is not None:
            identity=tick.trade_id;value=(tick.stamp.event_ns,tick.price,tick.size)
            if identity in identities:
                if identities[identity]!=value:raise ValueError('conflicting trade id')
                continue
            identities[identity]=value
        start=session.opens_ns+(tick.stamp.event_ns-session.opens_ns)//step*step
        end=start+step
        if end<=min(session.closes_ns,decision_ns):groups.setdefault(start,[]).append(tick)
    bars=[];ambiguous=0;unfinalized=0
    for start,rows in sorted(groups.items()):
        ranking={}
        for row in rows:ranking.setdefault(row.stamp.event_ns,set()).add(row.price)
        if any(len(v)>1 for v in ranking.values()):ambiguous+=1;continue # no invented chronological ordering
        end=start+step;last_retrieval=max(x.stamp.retrieved_ns for x in rows)
        if mode is EvidenceMode.AS_OBSERVED:
            stamp=by_close.get(end)
            if stamp is None or stamp.source_id!=rows[0].stamp.source_id or not stamp.eligible(decision_ns,mode) or stamp.available_ns<max(x.stamp.available_ns for x in rows) or stamp.retrieved_ns<last_retrieval:
                unfinalized+=1;continue
            # Use supplied capture record literally: never synthesize availability/retrieval from decision time.
        else:
            delays={x.stamp.delay_assumption_ns for x in rows}
            if len(delays)!=1:raise ValueError('mixed retrospective latency assumptions')
            delay=next(iter(delays));assert delay is not None
            available=end+delay
            if available>decision_ns or available>last_retrieval:unfinalized+=1;continue
            stamp=EvidenceStamp(end,available,last_retrieval,mode,rows[0].stamp.source_id,finalization_evidence_id,delay)
        with localcontext(_context()):volume=sum((x.size for x in rows),D('0'))
        bars.append(FeatureBar(symbol,Timeframe.SEC20,start,stamp,session,rows[0].price,max(x.price for x in rows),min(x.price for x in rows),rows[-1].price,volume))
    return TradeBarResult(tuple(bars),ambiguous,omitted_unfinalized_buckets=unfinalized)

@dataclass(frozen=True,slots=True)
class CloseSchedule:
    expected_ends: tuple[int,...]
    source_id: str
    current_session: SessionEvidence|None=None
    previous_session: SessionEvidence|None=None
    def __post_init__(self):
        _text(self.source_id,'schedule evidence id')
        if type(self.expected_ends) is not tuple or not 1<=len(self.expected_ends)<=130:raise ValueError('invalid close schedule')
        for value in self.expected_ends:_ns(value,'expected close')
        if any(a>=b for a,b in zip(self.expected_ends,self.expected_ends[1:])):raise ValueError('close schedule not strictly chronological')
        for session in (self.current_session,self.previous_session):
            if session is not None and (type(session) is not SessionEvidence or session.source_id!=self.source_id):raise ValueError('schedule session/calendar evidence mismatch')
        if self.previous_session is not None and (self.current_session is None or self.previous_session.closes_ns>self.current_session.opens_ns):raise ValueError('previous session proof inconsistent with current session')

@dataclass(frozen=True,slots=True)
class FeatureSnapshot:
    version_fingerprint: str
    decision_ns: int
    mode: EvidenceMode
    score: MetricResult
    imbalance: MetricResult
    residual: MetricResult
    alpha: MetricResult
    beta: MetricResult
    roll: MetricResult
    parkinson: MetricResult
    estimated_roundtrip_cost: MetricResult
    higher_confirmed: bool|None
    digest: str
    reasons: tuple[str,...]
    note: str='Internal two-feature research version (L1+residual); Roll uses unsigned trades. Server-created evidence only; no live execution or guaranteed completeness.'

    def __post_init__(self):
        for name in ('version_fingerprint','digest'):
            value=getattr(self,name)
            if type(value) is not str or len(value)!=64 or any(c not in '0123456789abcdef' for c in value):raise ValueError('invalid feature digest/fingerprint')
        _ns(self.decision_ns,'decision_ns')
        if type(self.mode) is not EvidenceMode or (self.higher_confirmed is not None and type(self.higher_confirmed) is not bool):raise ValueError('invalid feature metadata')
        for name in ('score','imbalance','residual','alpha','beta','roll','parkinson','estimated_roundtrip_cost'):
            if type(getattr(self,name)) is not MetricResult:raise ValueError('invalid feature metric type')
        if type(self.reasons) is not tuple or any(type(x) is not str or not x for x in self.reasons):raise ValueError('invalid feature reasons')


def _session_bounds(session:SessionEvidence)->tuple[int,int]:
    return session.opens_ns,session.closes_ns


def _latest_full_close(session:SessionEvidence,frame:Timeframe,as_of_ns:int)->int|None:
    cutoff=min(as_of_ns,session.closes_ns)
    if frame is Timeframe.DAY1:return session.closes_ns if cutoff>=session.closes_ns else None
    step=FRAME_NS[frame];count=(cutoff-session.opens_ns)//step
    return session.opens_ns+count*step if count>0 else None


def _required_latest_close(schedule:CloseSchedule,last:FeatureBar,frame:Timeframe,decision_ns:int)->int|None:
    # The latest bar's session can establish only within-session freshness.
    # Across sessions, the caller must supply current + previous-session proof from same calendar.
    current=schedule.current_session or last.session
    if current.source_id!=schedule.source_id or not current.opens_ns<=decision_ns<=current.closes_ns:return None
    expected=_latest_full_close(current,frame,decision_ns)
    if expected is not None:
        return expected if _session_bounds(last.session)==_session_bounds(current) else None
    previous=schedule.previous_session
    if previous is None or _session_bounds(last.session)!=_session_bounds(previous):return None
    return _latest_full_close(previous,frame,previous.closes_ns)


def _bars_at(items:Sequence[FeatureBar],*,symbol:str,frame:Timeframe,schedule:CloseSchedule,
             decision_ns:int,mode:EvidenceMode)->tuple[FeatureBar,...]|None:
    candidates=_bounded(items,FeatureBar,MAX_BARS)
    if schedule.expected_ends[-1]>decision_ns:return None
    eligible={}
    requested=set(schedule.expected_ends)
    for bar in candidates:
        if bar.symbol!=symbol or bar.timeframe is not frame:continue
        if not bar.stamp.eligible(decision_ns,mode) or bar.end_ns not in requested:continue
        if bar.end_ns in eligible:raise ValueError('ambiguous duplicate close')
        eligible[bar.end_ns]=bar
    if len(eligible)!=len(requested):return None
    ordered=tuple(eligible[e] for e in schedule.expected_ends)
    if len({x.stamp.source_id for x in ordered})!=1:raise ValueError('mixed price feeds in lookback')
    if {x.session.source_id for x in ordered}!={schedule.source_id}:return None
    for prev,cur in zip(ordered,ordered[1:]):
        if prev.end_ns>cur.start_ns:return None
        if _session_bounds(prev.session)==_session_bounds(cur.session):
            if prev.end_ns!=cur.start_ns:return None
        elif (prev.session.closes_ns>cur.session.opens_ns or prev.end_ns!=_latest_full_close(prev.session,frame,prev.session.closes_ns) or cur.start_ns!=cur.session.opens_ns):return None
    latest=_required_latest_close(schedule,ordered[-1],frame,decision_ns)
    if latest is None or latest!=ordered[-1].end_ns:return None
    return ordered


def _latest_quote(items:Sequence[QuoteTick],config:StrategyConfig,decision_ns:int)->tuple[QuoteTick|None,str|None,tuple[QuoteTick,...]]:
    candidates=tuple(sorted((x for x in _bounded(items,QuoteTick,MAX_EVENTS) if x.symbol==config.asset_symbol and x.stamp.eligible(decision_ns,config.mode)),key=lambda x:(x.stamp.event_ns,x.stamp.available_ns,str(x))))
    if not candidates:return None,'quote_unavailable_as_of_decision',()
    if len({x.stamp.source_id for x in candidates})!=1:return None,'mixed_quote_feeds',candidates
    last_ns=max(x.stamp.event_ns for x in candidates)
    latest=tuple(x for x in candidates if x.stamp.event_ns==last_ns)
    if len({(x.bid,x.bid_size,x.ask,x.ask_size) for x in latest})>1:return None,'ambiguous_same_ns_quote',latest
    quote=latest[0]
    if decision_ns-last_ns>config.max_quote_age_seconds*NS:return None,'stale_quote',latest
    return quote,None,latest


def _trade_prices(items:Sequence[TradeTick],config:StrategyConfig,decision_ns:int,start_ns:int)->tuple[tuple[Decimal,...],str|None,tuple[TradeTick,...]]:
    selected=tuple(sorted((x for x in _bounded(items,TradeTick,MAX_EVENTS) if x.symbol==config.asset_symbol and x.stamp.eligible(decision_ns,config.mode) and x.stamp.event_ns>=start_ns),key=lambda t:(t.stamp.event_ns,t.stamp.available_ns,str(t))))
    if len({x.stamp.source_id for x in selected})>1:return (),'mixed_trade_feeds',selected
    values={};identities={};ordered=[]
    for x in selected:
        values.setdefault(x.stamp.event_ns,set()).add(x.price)
        if x.trade_id is not None:
            record=(x.stamp.event_ns,x.price,x.size)
            if x.trade_id in identities:
                if identities[x.trade_id]!=record:return (),'conflicting_trade_id',selected
                continue
            identities[x.trade_id]=record
        ordered.append(x.price)
    if any(len(x)>1 for x in values.values()):return (),'ambiguous_trade_order_same_ns',selected
    return tuple(ordered[-2000:]),None,selected


def extract_features(config:StrategyConfig,*,decision_ns:int,base_schedule:CloseSchedule,
                     asset_bars:Sequence[FeatureBar],benchmark_bars:Sequence[FeatureBar],
                     quotes:Sequence[QuoteTick],trades:Sequence[TradeTick]=(),
                     higher_schedule:CloseSchedule|None=None,higher_bars:Sequence[FeatureBar]=())->FeatureSnapshot:
    if type(config) is not StrategyConfig or type(base_schedule) is not CloseSchedule:raise ValueError('immutable strategy and expected schedule required')
    _ns(decision_ns,'decision_ns')
    if len(base_schedule.expected_ends)!=config.lookback+2:raise ValueError('schedule requires lookback+2 exact closes')
    asset=_bars_at(asset_bars,symbol=config.asset_symbol,frame=config.timeframe,schedule=base_schedule,decision_ns=decision_ns,mode=config.mode)
    bench=_bars_at(benchmark_bars,symbol=config.benchmark_symbol,frame=config.timeframe,schedule=base_schedule,decision_ns=decision_ns,mode=config.mode)
    missing_base=_missing('paired_closed_bar_history_unavailable')
    alpha=beta=residual=parkinson=missing_base;reasons=[]
    if asset is not None and bench is not None and [(x.start_ns,x.end_ns) for x in asset]==[(x.start_ns,x.end_ns) for x in bench]:
        with localcontext(_context()):
            a_returns=tuple(y.close/x.close-D('1') for x,y in zip(asset,asset[1:]))
            b_returns=tuple(y.close/x.close-D('1') for x,y in zip(bench,bench[1:]))
        fit=theil_sen_regression(b_returns[:-1],a_returns[:-1],min_points=config.lookback)
        alpha,beta=fit.intercept,fit.slope
        if alpha.value is not None and beta.value is not None:
            residual=residual_zscore(a_returns[:-1],b_returns[:-1],a_returns[-1],b_returns[-1],alpha=alpha.value,beta=beta.value,min_history=config.lookback)
        else:residual=_missing('prior_regression_unavailable',config.lookback)
        parkinson=parkinson_variance([x.high for x in asset[-config.lookback:]],[x.low for x in asset[-config.lookback:]])
    if residual.value is None:reasons.append(residual.unavailable_reason or 'residual_unavailable')
    quote,quote_reason,quote_evidence=_latest_quote(quotes,config,decision_ns)
    imbalance=_missing(quote_reason or 'quote_unavailable') if quote is None else l1_quote_imbalance(quote.bid,quote.bid_size,quote.ask,quote.ask_size)
    if imbalance.value is None:reasons.append(imbalance.unavailable_reason or 'imbalance_unavailable')
    price_sequence,trade_reason,trade_evidence=_trade_prices(trades,config,decision_ns,asset[0].start_ns if asset else decision_ns)
    roll=_missing(trade_reason) if trade_reason else roll_spread(price_sequence)
    cost=_missing('usable_bbo_required_for_cost')
    if quote is not None and imbalance.value is not None:
        with localcontext(_context()):
            mid=(quote.bid+quote.ask)/D('2');spread=quote.ask-quote.bid
            # Roll is alternative spread estimate, not an extra cost; take conservative max.
            used_spread=max(spread,roll.value) if roll.value is not None else spread
            cost=_metric(used_spread/mid+config.extra_roundtrip_bps/D('10000'),1,unit='return_fraction',method='max(BBO,available Roll)/mid + assumed extra roundtrip fees/slippage')
    higher=None;higher_rows=None
    if config.confirmation_timeframe is None:higher=True
    elif type(higher_schedule) is CloseSchedule and len(higher_schedule.expected_ends)==2:
        higher_rows=_bars_at(higher_bars,symbol=config.asset_symbol,frame=config.confirmation_timeframe,schedule=higher_schedule,decision_ns=decision_ns,mode=config.mode)
        if higher_rows is not None:higher=higher_rows[-1].close>higher_rows[-2].close
    if higher is None:reasons.append('higher_frame_confirmation_unavailable')
    elif not higher:reasons.append('higher_frame_trend_not_positive')
    score=_missing('required_feature_unavailable')
    if imbalance.value is not None and residual.value is not None:
        with localcontext(_context()):
            raw=config.queue_weight*imbalance.value+config.residual_weight*residual.value
            score=_metric(min(D('20'),max(D('-20'),raw)),config.lookback,method='versioned research score: weighted L1 imbalance + prior-fit residual z; clipped')
    digest=_digest({'config':config.fingerprint,'decision_ns':decision_ns,'base_schedule':str(base_schedule),
                    'asset':str(asset),'benchmark':str(bench),'quote':str(quote),'quote_evidence':str(quote_evidence),'quote_reason':quote_reason,
                    'trade_evidence':str(trade_evidence),'trade_prices':str(price_sequence),'trade_reason':trade_reason,
                    'higher_schedule':str(higher_schedule),'higher':str(higher_rows),'higher_confirmed':higher,
                    'metrics':str((score,imbalance,residual,alpha,beta,roll,parkinson,cost)), 'reasons':reasons})
    return FeatureSnapshot(config.fingerprint,decision_ns,config.mode,score,imbalance,residual,alpha,beta,roll,parkinson,cost,higher,digest,tuple(reasons))


@dataclass(frozen=True,slots=True)
class LabeledSample:
    version_fingerprint: str
    mode: EvidenceMode
    decision_ns: int
    feature_available_ns: int
    label_end_ns: int
    label_available_ns: int
    feature_digest: str
    outcome_evidence_id: str
    score: Decimal
    gross_return: Decimal
    estimated_roundtrip_cost: Decimal
    accepted: bool

    def __post_init__(self):
        for name in ('version_fingerprint','feature_digest','outcome_evidence_id'):_text(getattr(self,name),name)
        if type(self.mode) is not EvidenceMode or type(self.accepted) is not bool:raise ValueError('label evidence metadata invalid')
        for name in ('decision_ns','feature_available_ns','label_end_ns','label_available_ns'):_ns(getattr(self,name),name)
        if not self.feature_available_ns<=self.decision_ns<self.label_end_ns<=self.label_available_ns:raise ValueError('label timing invalid')
        for name in ('score','gross_return','estimated_roundtrip_cost'):object.__setattr__(self,name,_num(getattr(self,name),name))
        if abs(self.score)>20 or not D('-1')<=self.gross_return<=D('10') or not D('0')<=self.estimated_roundtrip_cost<=D('1'):raise ValueError('label numeric bounds invalid')


def _prior_labels(config:StrategyConfig,samples:Sequence[LabeledSample],decision_ns:int)->tuple[LabeledSample,...]:
    result=[]
    for item in _bounded(samples,LabeledSample,MAX_LABELS):
        if item.version_fingerprint!=config.fingerprint or item.mode is not config.mode:raise ValueError('label belongs to another strategy version/evidence mode')
        if item.label_end_ns-item.decision_ns!=config.horizon_seconds*NS:raise ValueError('label forecast horizon mismatch')
        if item.label_available_ns<decision_ns:result.append(item)
    result.sort(key=lambda x:x.decision_ns)
    if any(a.label_end_ns>b.decision_ns for a,b in zip(result,result[1:])):raise ValueError('overlapping prior label horizons are not accepted as independent samples')
    return tuple(result)


@dataclass(frozen=True,slots=True)
class LogisticFit:
    slope_scaled: Decimal|None
    intercept: Decimal|None
    sample_count: int
    completed_through_ns: int|None
    iterations: int
    training_digest: str
    unavailable_reason: str|None
    method: str='L2-regularized logistic fit of gross-positive labels; score scaled /20; deterministic bounded gradient; no out-of-sample claim'


def _sigmoid(z:Decimal)->Decimal:
    if z>=0:return D('1')/(D('1')+(-z).exp())
    ez=z.exp();return ez/(D('1')+ez)


def fit_logistic(config:StrategyConfig,samples:Sequence[LabeledSample],*,decision_ns:int)->LogisticFit:
    _ns(decision_ns,'decision_ns');rows=_prior_labels(config,samples,decision_ns);n=len(rows)
    digest=_digest({'config':config.fingerprint,'training':[str(x) for x in rows]})
    completed=max((x.label_available_ns for x in rows),default=None)
    if n<config.min_calibration_labels:return LogisticFit(None,None,n,completed,0,digest,'insufficient_prior_completed_labels')
    y=[D(int(x.gross_return>0)) for x in rows]
    if len(set(y))!=2:return LogisticFit(None,None,n,completed,0,digest,'both_label_classes_required')
    with localcontext(_context()):
        xs=[x.score/D('20') for x in rows];a=b=D('0');step=D('.5');l2=D('.01');iters=64
        for _ in range(iters):
            errors=[_sigmoid(a*x+b)-target for x,target in zip(xs,y)]
            ga=sum((err*x for err,x in zip(errors,xs)),D('0'))/D(n)+l2*a
            gb=sum(errors,D('0'))/D(n)
            a=min(D('10'),max(D('-10'),a-step*ga));b=min(D('10'),max(D('-10'),b-step*gb))
    return LogisticFit(a,b,n,completed,iters,digest,None)

@dataclass(frozen=True,slots=True)
class ResearchDecision:
    version_fingerprint: str
    decision_ns: int
    mode: EvidenceMode
    signal: bool
    probability: MetricResult
    threshold: MetricResult
    ev_net: MetricResult
    binary_half_kelly: MetricResult
    moment_half_kelly: MetricResult
    expected_shortfall_975: MetricResult
    horizon_return_variance: MetricResult
    sample_count: int
    fit_digest: str
    feature_digest: str
    reasons: tuple[str,...]
    note: str='Analysis/simulation only. Prior-label estimates are not independent out-of-sample performance or a fill guarantee. ES gates evidence availability, not risk magnitude; threshold is one prior scored acceptance-rate adjustment (includes no-fill/no-signal, excludes warmup), not persisted recurrence.'


def _required_feature_errors(config:StrategyConfig,features:FeatureSnapshot)->tuple[str,...]:
    errors=[]
    for name in ('score','imbalance','residual','alpha','beta','parkinson','estimated_roundtrip_cost'):
        if getattr(features,name).value is None:errors.append('required_'+name+'_unavailable')
    q,z,score=features.imbalance.value,features.residual.value,features.score.value
    if q is not None and not D('-1')<=q<=D('1'):errors.append('imbalance_outside_bounds')
    with localcontext(_context()):
        if q is not None and z is not None and score is not None:
            expected=min(D('20'),max(D('-20'),config.queue_weight*q+config.residual_weight*z))
            if score!=expected:errors.append('snapshot_inconsistent_score')
        cost=features.estimated_roundtrip_cost
        if cost.value is not None and (cost.unit!='return_fraction' or cost.value<config.extra_roundtrip_bps/D('10000')):errors.append('snapshot_invalid_roundtrip_cost')
    for name in ('score','residual','alpha','beta','parkinson'):
        value=getattr(features,name)
        if value.value is not None and value.sample_count!=config.lookback:errors.append('snapshot_inconsistent_sample_count_'+name)
    if features.parkinson.value is not None and features.parkinson.value<0:errors.append('snapshot_invalid_parkinson_variance')
    if config.confirmation_timeframe is not None and features.higher_confirmed is not True:errors.append('required_higher_confirmation_not_met')
    return tuple(errors)


@dataclass(frozen=True,slots=True)
class AcceptanceObservation:
    version_fingerprint: str
    mode: EvidenceMode
    decision_ns: int
    available_ns: int
    accepted: bool
    def __post_init__(self):
        _text(self.version_fingerprint,'version_fingerprint');_ns(self.decision_ns,'decision_ns');_ns(self.available_ns,'available_ns')
        if type(self.mode) is not EvidenceMode or type(self.accepted) is not bool or self.available_ns<self.decision_ns:raise ValueError('invalid scored acceptance observation')


def evaluate_research_signal(config:StrategyConfig,features:FeatureSnapshot,samples:Sequence[LabeledSample],*,
                             acceptance_history:Sequence[AcceptanceObservation]=())->ResearchDecision:
    if type(config) is not StrategyConfig or type(features) is not FeatureSnapshot or features.version_fingerprint!=config.fingerprint or features.mode is not config.mode:
        raise ValueError('feature snapshot belongs to another strategy/version/mode')
    decision_ns=features.decision_ns;rows=_prior_labels(config,samples,decision_ns)
    feature_errors=_required_feature_errors(config,features)
    fit=fit_logistic(config,rows,decision_ns=decision_ns);n=len(rows)
    probability=_missing(fit.unavailable_reason or ('feature_evidence_inconsistent_or_unavailable' if feature_errors else 'feature_score_unavailable'),fit.sample_count)
    threshold=_metric(config.probability_threshold,0,method='predeclared threshold; no prior scored acceptance history')
    accepted=[];seen_acceptance=set()
    for observation in _bounded(acceptance_history,AcceptanceObservation,MAX_LABELS):
        if observation.version_fingerprint!=config.fingerprint or observation.mode is not config.mode:raise ValueError('acceptance history belongs to another strategy version/mode')
        if observation.decision_ns in seen_acceptance:raise ValueError('duplicate scored acceptance decision')
        seen_acceptance.add(observation.decision_ns)
        if observation.available_ns<decision_ns:accepted.append(observation.accepted)
    if accepted:
        with localcontext(_context()):
            rate=D(sum(accepted))/D(len(accepted))
            threshold=adaptive_threshold(config.probability_threshold,rate,config.target_acceptance,
                 config.threshold_learning_rate,minimum=config.threshold_min,maximum=config.threshold_max)
    ev=binary=moment=es=variance=_missing('insufficient_prior_completed_labels',n)
    if n:
        with localcontext(_context()):
            net_returns=tuple(x.gross_return-x.estimated_roundtrip_cost for x in rows)
            if n>1:
                average=sum(net_returns,D('0'))/D(n)
                var=sum(((x-average)**2 for x in net_returns),D('0'))/D(n-1)
                variance=_metric(var,n,unit='horizon_return_variance',method='prior label net-return sample variance; estimated costs')
            else:average=net_returns[0]
        es=expected_shortfall(net_returns)
        if variance.value is not None:moment=half_kelly_moments(average,variance.value,max_fraction=config.risk_cap)
    if not feature_errors and fit.slope_scaled is not None and fit.intercept is not None and features.score.value is not None:
        with localcontext(_context()):
            p=_sigmoid(fit.slope_scaled*features.score.value/D('20')+fit.intercept)
            probability=_metric(p,fit.sample_count,method=fit.method)
        wins=tuple(x.gross_return for x in rows if x.gross_return>0)
        losses=tuple(-x.gross_return for x in rows if x.gross_return<=0)
        if wins and losses and features.estimated_roundtrip_cost.value is not None:
            with localcontext(_context()):
                win=sum(wins,D('0'))/D(len(wins));loss=sum(losses,D('0'))/D(len(losses))
            if loss>0:
                cost=features.estimated_roundtrip_cost.value
                ev=expected_value(p,win,loss,cost)
                binary=half_kelly(p,win,loss,cost,max_fraction=config.risk_cap)
            else:ev=binary=_missing('prior_loss_magnitude_not_positive',n)
        else:ev=binary=_missing('prior_payoff_or_current_roundtrip_cost_unavailable',n)
    reasons=list(features.reasons)+list(feature_errors)
    if probability.value is None:reasons.append(probability.unavailable_reason or 'probability_unavailable')
    elif threshold.value is None or probability.value<threshold.value:reasons.append('probability_below_threshold')
    if ev.value is None:reasons.append(ev.unavailable_reason or 'ev_unavailable')
    elif ev.value<=0:reasons.append('net_ev_not_positive')
    if binary.value is None or binary.value<=0:reasons.append('binary_risk_fraction_unavailable_or_zero')
    if moment.value is None or moment.value<=0:reasons.append('moment_risk_fraction_unavailable_or_zero')
    if es.value is None:reasons.append(es.unavailable_reason or 'tail_risk_unavailable')
    if features.higher_confirmed is not True:reasons.append('required_higher_confirmation_not_met')
    reasons=tuple(dict.fromkeys(reasons))
    return ResearchDecision(config.fingerprint,decision_ns,config.mode,not reasons,probability,threshold,ev,binary,moment,es,variance,n,fit.training_digest,features.digest,reasons)
