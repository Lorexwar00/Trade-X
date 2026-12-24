from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal as D, localcontext
from bisect import bisect_right

from app.strategy_lab.quantitative import _context
from app.strategy_lab.quant_strategy import (
    NS, DAY, FRAME_NS, Timeframe, EvidenceMode, StrategyConfig, EvidenceStamp,
    SessionEvidence, FeatureBar, QuoteTick, TradeTick, CloseSchedule, aggregate_20s_trades,
)
from app.strategy_lab.quant_walkforward import (
    SimulationPolicy, QuantFixture, Opportunity, DecisionContext,
    run_quant_walk_forward, research_spec_hash,
)

FIXTURE_START_NS=1_704_067_200*NS # synthetic UTC 2024-01-01
FIXTURE_BASE_BARS=480
MAX_FIXTURE_PAIR_EVALUATIONS=500_000
FIXTURE_ID='trade-x:fixture:quant-l1-residual-v1'
CALENDAR='synthetic-utc-24h-v1-not-exchange-calendar'
ASSUMPTION='synthetic-zero-availability-delay-v1-not-provider-observation'


def _session(instant:int)->SessionEvidence:
    start=instant//DAY*DAY
    return SessionEvidence(start,start+DAY,CALENDAR)


def _stamp(event:int,source:str,retrieved:int)->EvidenceStamp:
    return EvidenceStamp(event,event,retrieved,EvidenceMode.RETROSPECTIVE,source,ASSUMPTION,0)


def _synthetic_bars(config:StrategyConfig)->tuple[tuple[FeatureBar,...],tuple[FeatureBar,...],tuple[TradeTick,...]]:
    frame=FRAME_NS[config.timeframe];retrieved=FIXTURE_START_NS+FIXTURE_BASE_BARS*frame
    symbols=(config.asset_symbol,config.benchmark_symbol);all_rows=[];asset_ticks=()
    with localcontext(_context()):
        prices=[D('100'),D('100')];ticks=[[],[]];bar_lists=[[],[]]
        for i in range(FIXTURE_BASE_BARS):
            start=FIXTURE_START_NS+i*frame;end=start+frame;session=_session(start)
            b=[D('.001'),D('-.0012'),D('.002'),D('-.0017'),D('.0005')][i%5]
            noise=[D('.003'),D('-.001'),D('.0018'),D('-.0025'),D('.0003'),D('-.0018'),D('.0022')][i%7]
            returns=(b*D('1.1')+noise,b)
            for j,symbol in enumerate(symbols):
                prev=prices[j];close=prev*(D('1')+returns[j]);prices[j]=close
                high=max(prev,close)*D('1.0004');low=min(prev,close)*D('.9996')
                if config.timeframe is Timeframe.SEC20:
                    for k,(offset,price) in enumerate(((1,prev),(2,high),(3,low),(frame-1,close))):
                        event=start+offset
                        ticks[j].append(TradeTick(symbol,_stamp(event,'synthetic-trades:'+symbol,retrieved),price,D('25'),f'{i}:{k}'))
                else:
                    bar_lists[j].append(FeatureBar(symbol,config.timeframe,start,_stamp(end,'synthetic-bars:'+symbol,retrieved),session,prev,high,low,close,D('100')))
        if config.timeframe is Timeframe.SEC20:
            # Current 480×20s fixture fits one synthetic session. No candle-to-tick conversion of real data.
            session=_session(FIXTURE_START_NS)
            for j,symbol in enumerate(symbols):
                bar_lists[j]=list(aggregate_20s_trades(tuple(ticks[j]),symbol=symbol,session=session,
                    decision_ns=retrieved,mode=EvidenceMode.RETROSPECTIVE,finalization_evidence_id=ASSUMPTION).bars)
            asset_ticks=tuple(ticks[0])
    return tuple(bar_lists[0]),tuple(bar_lists[1]),asset_ticks


def _higher(asset:tuple[FeatureBar,...],config:StrategyConfig)->tuple[FeatureBar,...]:
    frame=config.confirmation_timeframe
    if frame is None:return ()
    step=FRAME_NS[frame];child_step=FRAME_NS[config.timeframe]
    if step%child_step:return ()
    groups={}
    for bar in asset:
        start=bar.session.opens_ns+(bar.start_ns-bar.session.opens_ns)//step*step
        groups.setdefault((bar.session.opens_ns,start),[]).append(bar)
    rows=[]
    with localcontext(_context()):
        for key,children in sorted(groups.items()):
            start=key[1];end=start+step;session=children[0].session
            if end>session.closes_ns or len(children)!=step//child_step or any(x.start_ns!=start+i*child_step for i,x in enumerate(children)):continue
            source='synthetic-aggregate:'+config.asset_symbol
            volume=sum((x.volume for x in children if x.volume is not None),D('0')) if all(x.volume is not None for x in children) else None
            rows.append(FeatureBar(config.asset_symbol,frame,start,_stamp(end,source,max(x.stamp.retrieved_ns for x in children)),session,
                children[0].open,max(x.high for x in children),min(x.low for x in children),children[-1].close,volume))
    return tuple(rows)


def make_server_fixture(config:StrategyConfig,policy:SimulationPolicy)->tuple[QuantFixture,int]:
    if type(config) is not StrategyConfig or config.mode is not EvidenceMode.RETROSPECTIVE:raise ValueError('server fixture requires retrospective synthetic configuration')
    asset,bench,trades=_synthetic_bars(config);higher=_higher(asset,config)
    if not asset or len(asset)!=len(bench):raise ValueError('fixture data not available')
    frame=FRAME_NS[config.timeframe];horizon=config.horizon_seconds*NS;retrieved=asset[-1].end_ns
    stride=max(1,(horizon+frame-1)//frame)
    ends=tuple(x.end_ns for x in asset);higher_ends=tuple(x.end_ns for x in higher)
    opportunities=[];quote_times=set()
    pair_count=config.lookback*(config.lookback-1)//2; opportunity_cap=min(203,max(3,MAX_FIXTURE_PAIR_EVALUATIONS//max(1,pair_count)))
    for i in range(config.lookback+1,len(asset),stride):
        bar=asset[i];decision=bar.end_ns
        current=bar.session;previous=None
        # When a synthetic session closes, make a decision in the next explicit synthetic session.
        if decision==current.closes_ns:
            previous=current;current=_session(decision);decision+=1
        if decision+horizon>retrieved:break
        if opportunities and opportunities[-1].decision_ns+horizon>decision:continue
        base_schedule=CloseSchedule(ends[i-config.lookback-1:i+1],CALENDAR,current_session=current,previous_session=previous)
        hcount=bisect_right(higher_ends,decision);higher_schedule=None
        if hcount>=2:
            prev_h=_session(current.opens_ns-1) if current.opens_ns>FIXTURE_START_NS else None
            higher_schedule=CloseSchedule(higher_ends[hcount-2:hcount],CALENDAR,current_session=current,previous_session=prev_h)
        context=DecisionContext('SYNTH','UTC','synthetic_24h','synthetic_unclassified',decision,'fixture_context_only')
        opportunities.append(Opportunity(decision,base_schedule,context,higher_schedule))
        quote_times.update((decision,decision+policy.latency_ns,decision+horizon))
        if len(opportunities)>=opportunity_cap:break
    if not opportunities:raise ValueError('bounded synthetic fixture cannot cover this frame/lookback/horizon combination')
    quotes=[]
    with localcontext(_context()):
        for instant in sorted(quote_times):
            previous_index=bisect_right(ends,instant)-1
            if previous_index<0:continue
            prev=asset[previous_index];mid=prev.close
            if previous_index+1<len(asset):
                next_bar=asset[previous_index+1]
                fraction=D(instant-prev.end_ns)/D(frame)
                if D('0')<=fraction<=D('1'):mid=prev.close+(next_bar.close-prev.close)*fraction
            spread=mid*D('.0002');up=prev.close>=prev.open
            quotes.append(QuoteTick(config.asset_symbol,_stamp(instant,'synthetic-bbo:'+config.asset_symbol,retrieved),mid-spread/D('2'),D('80') if up else D('20'),mid+spread/D('2'),D('20') if up else D('80')))
    scored=min(3,len(opportunities));warmup=len(opportunities)-scored
    fixture=QuantFixture(FIXTURE_ID,config,policy,tuple(opportunities),asset,bench,tuple(quotes),trades,higher,warmup)
    return fixture,retrieved
