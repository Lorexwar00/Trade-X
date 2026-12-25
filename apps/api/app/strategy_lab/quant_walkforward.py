from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, localcontext
from enum import StrEnum
import json
import re
from typing import Sequence
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app import database
from app.strategy_lab.forward import (
    ForwardWork, ForwardPlan, ForwardExecutionResult, ForwardCheckpointPort,
    CheckpointResult, CommitState, PlanState, plan_forward_work,
)
from app.strategy_lab.forward_runner import ForwardBatchItem, BatchState, _failure
from app.strategy_lab.persistence import canonical_json, content_digest
from app.strategy_lab.quantitative import _context
from app.strategy_lab.quant_strategy import (
    NS, MAX_BARS, MAX_EVENTS, EvidenceMode, StrategyConfig, CloseSchedule,
    FeatureBar, QuoteTick, TradeTick, FeatureSnapshot, LabeledSample, ResearchDecision, SessionEvidence, AcceptanceObservation,
    _bounded, _ns, _num, _text, _latest_quote, extract_features, evaluate_research_signal,
)

D=Decimal
MAX_OPPORTUNITIES=256
MAX_SCORED_OPPORTUNITIES=32
MAX_WARMUP=224


def _datetime_ns(value:datetime)->int:
    if type(value) is not datetime or value.tzinfo is None or value.utcoffset() is None:raise ValueError('aware timestamp required')
    delta=value.astimezone(timezone.utc)-datetime(1970,1,1,tzinfo=timezone.utc)
    return ((delta.days*86400+delta.seconds)*1_000_000+delta.microseconds)*1_000


def _local_month(ns:int,zone:str)->str:
    return datetime.fromtimestamp(ns//NS,tz=timezone.utc).astimezone(ZoneInfo(zone)).strftime('%Y-%m')


@dataclass(frozen=True,slots=True)
class SimulationPolicy:
    latency_ns: int
    quantity: Decimal
    fee_bps_per_side: Decimal
    slippage_bps_per_side: Decimal
    def __post_init__(self):
        if type(self.latency_ns) is not int or not 0<=self.latency_ns<=60*NS:raise ValueError('simulated fixed latency must be 0..60s')
        for name in ('quantity','fee_bps_per_side','slippage_bps_per_side'):object.__setattr__(self,name,_num(getattr(self,name),name))
        if not D('0')<self.quantity<=D('1000000') or not D('0')<=self.fee_bps_per_side<=D('100') or not D('0')<=self.slippage_bps_per_side<=D('100'):raise ValueError('simulation quantity/cost outside bounds')
    @property
    def fingerprint(self)->str:return content_digest(self)


@dataclass(frozen=True,slots=True)
class DecisionContext:
    market: str
    timezone_name: str
    session_key: str
    regime: str
    available_ns: int
    evidence_id: str
    def __post_init__(self):
        if type(self.market) is not str or not re.fullmatch(r'[A-Z0-9][A-Z0-9._-]{0,31}',self.market):raise ValueError('canonical market key required')
        _text(self.session_key,'session_key');_text(self.regime,'regime');_text(self.evidence_id,'context evidence_id');_ns(self.available_ns,'context availability')
        if type(self.timezone_name) is not str or len(self.timezone_name)>64:raise ValueError('timezone required')
        try:ZoneInfo(self.timezone_name)
        except (ZoneInfoNotFoundError,ValueError):raise ValueError('IANA timezone required') from None


@dataclass(frozen=True,slots=True)
class Opportunity:
    decision_ns: int
    base_schedule: CloseSchedule
    context: DecisionContext
    higher_schedule: CloseSchedule|None=None
    def __post_init__(self):
        _ns(self.decision_ns,'decision_ns')
        if type(self.base_schedule) is not CloseSchedule or type(self.context) is not DecisionContext or (self.higher_schedule is not None and type(self.higher_schedule) is not CloseSchedule):raise ValueError('typed opportunity schedules/context required')
        if self.context.available_ns>self.decision_ns:raise ValueError('context cannot be assigned from future information')


@dataclass(frozen=True,slots=True)
class QuantFixture:
    """Local synthetic fixture only; never inferred from live Alpaca retrieval."""
    fixture_id: str
    config: StrategyConfig
    policy: SimulationPolicy
    opportunities: tuple[Opportunity,...]
    asset_bars: tuple[FeatureBar,...]
    benchmark_bars: tuple[FeatureBar,...]
    quotes: tuple[QuoteTick,...]
    trades: tuple[TradeTick,...]=()
    higher_bars: tuple[FeatureBar,...]=()
    warmup_count: int=200

    def __post_init__(self):
        if type(self.fixture_id) is not str or not re.fullmatch(r'trade-x:fixture:[A-Za-z0-9._:-]{1,100}',self.fixture_id):raise ValueError('local synthetic fixture identifier required')
        self._validate_rows()

    def _validate_rows(self):
        if type(self.config) is not StrategyConfig or type(self.policy) is not SimulationPolicy:raise ValueError('immutable strategy configuration and execution policy required')
        if self.config.horizon_seconds*NS<=self.policy.latency_ns:raise ValueError('simulated arrival must precede forecast horizon')
        with localcontext(_context()):
            assumed_extra=D('2')*(self.policy.fee_bps_per_side+self.policy.slippage_bps_per_side)
        if assumed_extra!=self.config.extra_roundtrip_bps:raise ValueError('strategy assumed extra bps differ from pinned execution policy')
        if type(self.warmup_count) is not int or not 0<=self.warmup_count<=MAX_WARMUP:raise ValueError('warmup count outside bounds')
        if any(type(x) is not tuple for x in (self.opportunities,self.asset_bars,self.benchmark_bars,self.quotes,self.trades,self.higher_bars)):raise ValueError('fixture observations must be immutable tuples')
        _bounded(self.opportunities,Opportunity,MAX_OPPORTUNITIES)
        if not self.warmup_count<len(self.opportunities)<=self.warmup_count+MAX_SCORED_OPPORTUNITIES:raise ValueError('require 1..32 scored opportunities after warmup')
        for items,cls,limit,column in ((self.asset_bars,FeatureBar,MAX_BARS,'asset'),(self.benchmark_bars,FeatureBar,MAX_BARS,'benchmark'),(self.higher_bars,FeatureBar,MAX_BARS,'higher'),(self.quotes,QuoteTick,MAX_EVENTS,'quote'),(self.trades,TradeTick,MAX_EVENTS,'trade')):
            _bounded(items,cls,limit)
            if any(x.stamp.mode is not self.config.mode for x in items):raise ValueError('fixture cannot mix observation modes: '+column)
        horizon=self.config.horizon_seconds*NS
        if any(a.decision_ns+horizon>b.decision_ns for a,b in zip(self.opportunities,self.opportunities[1:])):raise ValueError('opportunities must be chronological with nonoverlapping forecast horizons')

    @property
    def snapshot_hash(self)->str:return content_digest(self)


@dataclass(frozen=True,slots=True)
class RetrospectiveDataset(QuantFixture):
    """Retrospective import, distinct exact type from synthetic fixture; cannot use fixture-forward writes."""
    source_kind: str='caller_supplied_retrospective'
    source_description: str=''
    rights_to_store_asserted: bool=False
    calendar_source_id: str=''
    availability_delay_ns: int=0
    retrieved_ns: int=0

    def __post_init__(self):
        if type(self.fixture_id) is not str or not re.fullmatch(r'trade-x:import:[0-9a-f]{64}',self.fixture_id):raise ValueError('normalized retrospective import identity required')
        if self.source_kind not in ('caller_supplied_retrospective','provider_download_retrospective') or self.rights_to_store_asserted is not True:raise ValueError('retrospective source and asserted storage right required')
        _text(self.source_description,'source_description');_text(self.calendar_source_id,'calendar_source_id')
        _ns(self.availability_delay_ns,'availability_delay_ns');_ns(self.retrieved_ns,'retrieved_ns')
        if self.availability_delay_ns>86_400*NS or self.config.mode is not EvidenceMode.RETROSPECTIVE:raise ValueError('explicit bounded retrospective assumptions required')
        self._validate_rows()
        for rows in (self.asset_bars,self.benchmark_bars,self.higher_bars,self.quotes,self.trades):
            if any(x.stamp.delay_assumption_ns!=self.availability_delay_ns or x.stamp.retrieved_ns!=self.retrieved_ns for x in rows):raise ValueError('inconsistent imported retrieval/availability assumption')


class FillState(StrEnum):
    FILLED='filled_hypothetical'
    NO_ENTRY='no_entry_fill'
    NO_EXIT='entry_only_unresolved'
    PENDING='horizon_not_finalized'
    NO_FEATURE='feature_unavailable'


@dataclass(frozen=True,slots=True)
class SimulatedQuoteFill:
    target_ns: int
    side: str
    price: Decimal
    quantity: Decimal
    fee_per_unit: Decimal
    midpoint: Decimal
    quote: QuoteTick


@dataclass(frozen=True,slots=True)
class SimulatedOutcome:
    state: FillState
    reason: str|None
    entry: SimulatedQuoteFill|None=None
    exit: SimulatedQuoteFill|None=None
    gross_return: Decimal|None=None
    net_return: Decimal|None=None
    roundtrip_cost: Decimal|None=None
    outcome_digest: str|None=None
    note: str='Hypothetical marketable fills against eligible BBO under declared observation/availability assumptions and latency/size/cost; no executable order or fill guarantee.'


def _simulated_fill(config:StrategyConfig,policy:SimulationPolicy,quotes:Sequence[QuoteTick],target_ns:int,side:str,*,min_event_ns:int)->tuple[SimulatedQuoteFill|None,str|None]:
    quote,reason,_=_latest_quote(quotes,config,target_ns)
    if quote is None:return None,reason or 'quote_unavailable'
    if quote.stamp.event_ns<min_event_ns:return None,'no_new_eligible_quote'
    if quote.bid<=0 or quote.ask<=0 or quote.bid_size<=0 or quote.ask_size<=0 or quote.bid>quote.ask:return None,'invalid_two_sided_quote'
    if side=='buy':size=quote.ask_size
    elif side=='sell':size=quote.bid_size
    else:raise ValueError('unsupported hypothetical fill side')
    if size<policy.quantity:return None,'displayed_size_insufficient'
    with localcontext(_context()):
        slip=policy.slippage_bps_per_side/D('10000');fee=policy.fee_bps_per_side/D('10000')
        price=quote.ask*(D('1')+slip) if side=='buy' else quote.bid*(D('1')-slip)
        return SimulatedQuoteFill(target_ns,side,price,policy.quantity,price*fee,(quote.bid+quote.ask)/D('2'),quote),None


def simulate_horizon(config:StrategyConfig,policy:SimulationPolicy,quotes:Sequence[QuoteTick],*,decision_ns:int,as_of_ns:int,session:SessionEvidence|None=None)->SimulatedOutcome:
    _ns(decision_ns,'decision_ns');_ns(as_of_ns,'as_of_ns')
    if type(config) is not StrategyConfig or type(policy) is not SimulationPolicy or decision_ns>as_of_ns:raise ValueError('invalid simulation cutoff/configuration')
    arrival=decision_ns+policy.latency_ns;horizon=decision_ns+config.horizon_seconds*NS
    if arrival>=horizon:raise ValueError('arrival after horizon')
    if horizon>as_of_ns:return SimulatedOutcome(FillState.PENDING,'horizon_not_finalized')
    if type(session) is not SessionEvidence or not session.opens_ns<=decision_ns<=arrival<session.closes_ns:
        return SimulatedOutcome(FillState.NO_ENTRY,'eligible_entry_session_evidence_unavailable')
    entry,reason=_simulated_fill(config,policy,quotes,arrival,'buy',min_event_ns=decision_ns)
    if entry is None:return SimulatedOutcome(FillState.NO_ENTRY,reason)
    if horizon>=session.closes_ns:return SimulatedOutcome(FillState.NO_EXIT,'exit_at_or_after_unverified_session_close',entry=entry)
    # Exit requires a new quote after entry, not simply a lingering pre-signal BBO.
    exit,reason=_simulated_fill(config,policy,quotes,horizon,'sell',min_event_ns=max(arrival,entry.quote.stamp.event_ns+1))
    if exit is None:return SimulatedOutcome(FillState.NO_EXIT,reason,entry=entry)
    with localcontext(_context()):
        gross=(exit.midpoint-entry.midpoint)/entry.midpoint
        net=(exit.price-entry.price-entry.fee_per_unit-exit.fee_per_unit)/entry.midpoint
        cost=gross-net
    if not D('-1')<=gross<=D('10') or not D('0')<=cost<=D('1'):
        return SimulatedOutcome(FillState.NO_EXIT,'simulated_return_outside_supported_bounds',entry=entry)
    digest=content_digest({'config':config.fingerprint,'policy':policy.fingerprint,'decision_ns':decision_ns,'horizon_ns':horizon,'entry':entry,'exit':exit,'gross':gross,'net':net,'cost':cost})
    return SimulatedOutcome(FillState.FILLED,None,entry,exit,gross,net,cost,digest)


@dataclass(frozen=True,slots=True)
class OpportunityResult:
    decision_ns: int
    month: str
    context: DecisionContext
    warmup: bool
    feature_digest: str
    feature_reasons: tuple[str,...]
    research: ResearchDecision|None
    hypothetical: SimulatedOutcome
    training_label: LabeledSample|None

    @property
    def signaled(self)->bool:return self.research is not None and self.research.signal


@dataclass(frozen=True,slots=True)
class ContextMetrics:
    month: str
    market: str
    session: str
    regime: str
    scored_opportunities: int
    signal_count: int
    closed_count: int
    no_entry_count: int
    unresolved_exit_count: int
    pending_count: int
    mean_simulated_net_return: Decimal|None
    standard_error: Decimal|None
    limited_sample: bool


@dataclass(frozen=True,slots=True)
class WalkForwardResult:
    version_id: str
    config_fingerprint: str
    execution_policy_fingerprint: str
    snapshot_hash: str
    mode: EvidenceMode
    as_of_ns: int
    seeded_count: int
    scored_count: int
    completed_label_count: int
    opportunities: tuple[OpportunityResult,...]
    contextual: tuple[ContextMetrics,...]
    note: str='Fixture-only walk-forward. Warmup contributes completed hypothetical labels, not performance or scored acceptance. Later scores use only earlier completed label horizons and separate prior scored acceptance (including no-fill/no-signal). Simulated target-time availability is computable as-of, not a claim of actual processing at that historical time. No-fill/unresolved outcomes are excluded from realized estimates with counts retained. No order execution.'
    source_kind: str='local_synthetic_fixture'
    synthetic: bool=True


def _contextual(rows:Sequence[OpportunityResult])->tuple[ContextMetrics,...]:
    groups={}
    for row in rows:
        if row.warmup:continue
        key=(row.month,row.context.market,row.context.session_key,row.context.regime)
        groups.setdefault(key,[]).append(row)
    results=[]
    for key,items in sorted(groups.items()):
        signaled=[r for r in items if r.signaled]
        filled=[r.hypothetical.net_return for r in signaled if r.hypothetical.state is FillState.FILLED and r.hypothetical.net_return is not None]
        n=len(filled);mean=stderr=None
        with localcontext(_context()):
            if n:mean=sum(filled,D('0'))/D(n)
            if n>=2:
                assert mean is not None
                variance=sum(((x-mean)**2 for x in filled),D('0'))/D(n-1)
                stderr=variance.sqrt()/D(n).sqrt()
        results.append(ContextMetrics(*key,len(items),len(signaled),n,
            sum(r.hypothetical.state is FillState.NO_ENTRY for r in signaled),
            sum(r.hypothetical.state is FillState.NO_EXIT for r in signaled),
            sum(r.hypothetical.state is FillState.PENDING for r in signaled),mean,stderr,n<20))
    return tuple(results)


def _decision_session(fixture:QuantFixture,opportunity:Opportunity)->SessionEvidence|None:
    schedule=opportunity.base_schedule
    current=schedule.current_session
    if current is None:
        candidates=tuple(x for x in fixture.asset_bars if x.symbol==fixture.config.asset_symbol and x.timeframe is fixture.config.timeframe and x.end_ns==schedule.expected_ends[-1] and x.stamp.eligible(opportunity.decision_ns,fixture.config.mode))
        if len(candidates)!=1:return None
        current=candidates[0].session
    if current.source_id!=schedule.source_id or not current.opens_ns<=opportunity.decision_ns<current.closes_ns:return None
    return current


def run_quant_walk_forward(fixture:QuantFixture,*,as_of_ns:int)->WalkForwardResult:
    if type(fixture) not in (QuantFixture,RetrospectiveDataset):raise ValueError('typed synthetic or retrospective research dataset required')
    _ns(as_of_ns,'as_of_ns');config=fixture.config;policy=fixture.policy
    if fixture.opportunities[-1].decision_ns>as_of_ns:raise ValueError('future decision in requested walk-forward window')
    history:list[LabeledSample]=[];acceptance_history:list[AcceptanceObservation]=[];results=[]
    for i,opportunity in enumerate(fixture.opportunities):
        decision_ns=opportunity.decision_ns;warmup=i<fixture.warmup_count
        feature=extract_features(config,decision_ns=decision_ns,base_schedule=opportunity.base_schedule,
            asset_bars=fixture.asset_bars,benchmark_bars=fixture.benchmark_bars,quotes=fixture.quotes,
            trades=fixture.trades,higher_schedule=opportunity.higher_schedule,higher_bars=fixture.higher_bars)
        research=None if warmup else evaluate_research_signal(config,feature,tuple(history),acceptance_history=tuple(acceptance_history))
        if research is not None:
            acceptance_history.append(AcceptanceObservation(config.fingerprint,config.mode,decision_ns,decision_ns,research.signal))
        # Hypothetical labels are generated for eligible opportunities whether or not a signal is accepted.
        # This avoids training only on previously accepted signals, subject to observable quote/fill coverage.
        outcome=SimulatedOutcome(FillState.NO_FEATURE,'feature_score_unavailable') if feature.score.value is None else simulate_horizon(config,policy,fixture.quotes,decision_ns=decision_ns,as_of_ns=as_of_ns,session=_decision_session(fixture,opportunity))
        label=None
        if outcome.state is FillState.FILLED:
            assert outcome.gross_return is not None and outcome.roundtrip_cost is not None and outcome.outcome_digest is not None and feature.score.value is not None
            horizon=decision_ns+config.horizon_seconds*NS
            # Both target-time BBO snapshots are eligible no later than their respective instants.
            # This label is computable as of the simulated horizon; actual capture IDs remain in outcome digest.
            label=LabeledSample(config.fingerprint,config.mode,decision_ns,decision_ns,horizon,horizon,
                feature.digest,outcome.outcome_digest,feature.score.value,outcome.gross_return,outcome.roundtrip_cost,
                research is not None and research.signal)
            history.append(label)
        results.append(OpportunityResult(decision_ns,_local_month(decision_ns,opportunity.context.timezone_name),opportunity.context,
            warmup,feature.digest,feature.reasons,research,outcome,label))
    summary=WalkForwardResult(config.version_id,config.fingerprint,policy.fingerprint,fixture.snapshot_hash,config.mode,
        as_of_ns,fixture.warmup_count,len(results)-fixture.warmup_count,len(history),tuple(results),_contextual(results))
    if type(fixture) is RetrospectiveDataset:
        return WalkForwardResult(summary.version_id,summary.config_fingerprint,summary.execution_policy_fingerprint,summary.snapshot_hash,summary.mode,
            summary.as_of_ns,summary.seeded_count,summary.scored_count,summary.completed_label_count,summary.opportunities,summary.contextual,
            note='Retrospective caller/provider dataset simulation; actual source completeness and as-observed availability are not proven. Warmup labels only; prior scored acceptance separate. No-fill/unresolved kept separate, no execution or guarantee.',
            source_kind=fixture.source_kind,synthetic=False)
    return summary


def research_spec_hash(config:StrategyConfig,policy:SimulationPolicy)->str:
    if type(config) is not StrategyConfig or type(policy) is not SimulationPolicy:raise ValueError('typed research spec required')
    return content_digest({'family':'quant_l1_residual_v1','config':config,'execution_policy':policy})


def _validate_fixture_for_work(fixture:QuantFixture,work:ForwardWork,approved_research_spec_hash:str)->None:
    if type(fixture) is not QuantFixture or type(work) is not ForwardWork:raise ValueError('typed forward fixture/work required')
    if type(approved_research_spec_hash) is not str or approved_research_spec_hash!=research_spec_hash(fixture.config,fixture.policy):raise ValueError('research spec does not match server-pinned immutable version')
    if str(UUID(fixture.config.version_id))!=fixture.config.version_id or fixture.config.version_id!=work.version_id:raise ValueError('research version does not match selected work')
    if work.snapshot_hash!=fixture.snapshot_hash or work.captured_at is None or work.latest_available_at is None:raise ValueError('fixture snapshot differs from frozen work')
    window_start,window_end,as_of,captured=(_datetime_ns(work.window_start),_datetime_ns(work.window_end),_datetime_ns(work.as_of),_datetime_ns(work.captured_at))
    horizon=fixture.config.horizon_seconds*NS
    for i,opportunity in enumerate(fixture.opportunities):
        if opportunity.context.market!=work.market:raise ValueError('fixture crosses market work scope')
        if i<fixture.warmup_count:
            if opportunity.decision_ns+horizon>window_start:raise ValueError('warmup horizon overlaps forward work window')
        elif not window_start<=opportunity.decision_ns<window_end or opportunity.decision_ns+horizon>window_end or opportunity.context.session_key!=work.session_key:
            raise ValueError('scored opportunity outside forward work window/session')
    stamps=tuple(x.stamp for rows in (fixture.asset_bars,fixture.benchmark_bars,fixture.higher_bars,fixture.quotes,fixture.trades) for x in rows)
    if not stamps:raise ValueError('ready fixture must contain source evidence')
    if any(x.event_ns>window_end or x.available_ns>as_of or x.retrieved_ns>captured or x.available_ns>captured for x in stamps):raise ValueError('fixture contains future/unfrozen evidence')
    latest=max([x.available_ns for x in stamps]+[x.context.available_ns for x in fixture.opportunities])
    latest_ceiling=((latest+999)//1000)*1000 # SQL timestamps are us: conservative ceiling, exact ns retained in fixture/results
    if latest_ceiling!=_datetime_ns(work.latest_available_at) or latest>captured or latest>as_of:raise ValueError('latest availability differs from frozen work')


def run_quant_fixture_forward_once(work:ForwardWork,fixture:QuantFixture,*,store:ForwardCheckpointPort,
                                    observed_at:datetime,approved_research_spec_hash:str)->ForwardBatchItem:
    """One explicit local-fixture checkpoint using existing scoped atomic store; not a scheduler/provider route."""
    if type(work) is not ForwardWork:raise ValueError('typed work required')
    if work.tenant_id!=store.tenant_id:raise database.StoreUnauthenticated
    if _datetime_ns(work.evaluated_at)>_datetime_ns(observed_at):return ForwardBatchItem(work.work_key,BatchState.INVALID_INPUT,failure_stage='clock')
    try:active=store.active_version_id(work.strategy_id)
    except Exception as exc:return _failure(work,'selection',exc)
    if active!=work.version_id:return ForwardBatchItem(work.work_key,BatchState.NOT_SELECTED)
    try:plan=plan_forward_work(work)
    except (ValueError,TypeError) as exc:return _failure(work,'planning',exc)
    result=None
    if plan.state is PlanState.READY:
        try:_validate_fixture_for_work(fixture,work,approved_research_spec_hash)
        except (ValueError,TypeError) as exc:return _failure(work,'fixture',exc)
        try:
            evaluation=run_quant_walk_forward(fixture,as_of_ns=_datetime_ns(work.as_of))
            payload=json.loads(canonical_json({'family':'quant_l1_residual_v1','simulation_only':True,'synthetic':True,
                'fixture_id':fixture.fixture_id,'research_spec_hash':approved_research_spec_hash,'evaluation':evaluation}))
            result=ForwardExecutionResult.from_plan(plan,payload)
        except Exception as exc:return _failure(work,'execution',exc)
    try:
        outcome=store.commit_forward(work,plan,result)
        if type(outcome) is not CheckpointResult or outcome.work_key!=work.work_key or type(outcome.state) is not CommitState or (outcome.state in (CommitState.CREATED,CommitState.REPLAYED) and (plan.state is not PlanState.READY or outcome.run_id!=work.deterministic_run_id)):
            raise database.StoreUnavailable
        return ForwardBatchItem(work.work_key,BatchState.CHECKPOINT,outcome)
    except Exception as exc:return _failure(work,'commit',exc)
