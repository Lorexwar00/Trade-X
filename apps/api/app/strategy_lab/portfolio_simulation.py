"""G05 retrospective simulation only: causal v2 signals, one shared ledger.

Uses declared closed-bar grids and explicit hypothetical open/quote assumptions.
No broker, order API, observed-forward evaluator, actual account or persistence.
Legacy evaluator and strategy version hashes stay unchanged.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal as D, ROUND_CEILING, ROUND_FLOOR, localcontext
from typing import Sequence
import re

from app.strategy_lab.core import Bar, Rule, StrategyVersion, CostModel, _decimal_context, _utc
from app.strategy_lab.advanced_contract import parse_version_parameters
from app.strategy_lab.advanced_pipeline import Evidence, StreamEvidence, Ref, _Reader, _spans, evaluate, effective_evidence
from app.strategy_lab.portfolio_extension import Extension
from app.strategy_lab.advanced_indicators import Indicator
from app.strategy_lab.filter_pipeline import Verdict

SCHEMA='portfolio-simulation-v1'
D0=D(0);D1=D(1);BPS=D(10000);HUNDRED=D(100)
MAX_LEGS=8;MAX_ROWS=5000;MAX_EVENTS=1024
_CCY=re.compile(r'[A-Z]{3}')
_TAG=re.compile(r'[A-Za-z0-9][A-Za-z0-9._:-]{0,63}')

def _dec(x,lo,hi):
    if type(x) is not D or not x.is_finite() or not D(lo)<=x<=D(hi) or x.as_tuple().exponent < -12:raise ValueError('bounded decimal policy required')
    return x

def _int(x,lo,hi):
    if type(x) is not int or not lo<=x<=hi:raise ValueError('bounded integer policy required')
    return x

def _floor(x,lot):return (x/lot).to_integral_value(rounding=ROUND_FLOOR)*lot

def _tick(x,tick,up):return (x/tick).to_integral_value(rounding=ROUND_CEILING if up else ROUND_FLOOR)*tick

@dataclass(frozen=True,slots=True)
class InstrumentTerms:
    currency:str;tick:D;lot:D;multiplier:D
    volume_unit:str;quote_size_unit:str
    def __post_init__(self):
        if type(self.currency) is not str or not _CCY.fullmatch(self.currency):raise ValueError('declared currency required')
        for x in (self.tick,self.lot,self.multiplier):_dec(x,'0.000000000001','1000000')
        if self.volume_unit not in ('quantity','unknown_or_ticks') or self.quote_size_unit not in ('quantity','unknown'):raise ValueError('volume and quote size units must be explicit')

@dataclass(frozen=True,slots=True)
class LegPolicy:
    terms:InstrumentTerms
    sizing:str;sizing_value:D
    stop_mode:str;stop_value:D;atr_period:int
    target_mode:str;target_value:D
    trailing_distance:D|None;max_holding_bars:int|None
    target_fraction:D
    fill_mode:str;quote_max_age_seconds:int
    entry_expiry_minutes:int;short_margin_rate:D
    intrabar_policy:str;cost_scenario:str;tag:str
    def __post_init__(self):
        if type(self.terms) is not InstrumentTerms or self.sizing not in ('fixed','cash_budget','equity_pct','risk_cash','risk_pct') or self.stop_mode not in ('pinned_absolute','absolute','percent','atr') or self.target_mode not in ('pinned_absolute','absolute','percent','r_multiple'):raise ValueError('invalid sizing/barrier mode')
        _dec(self.sizing_value,'0.000000000001','1000000000');_dec(self.stop_value,'0.000000000001','1000000000');_dec(self.target_value,'0.000000000001','1000000000')
        if self.sizing in ('equity_pct','risk_pct') and self.sizing_value>100 or self.stop_mode=='percent' and self.stop_value>=100 or self.target_mode=='percent' and self.target_value>=100:raise ValueError('invalid percent bound')
        _int(self.atr_period,2,200);_dec(self.target_fraction,'0.000000000001','1')
        if self.trailing_distance is not None:_dec(self.trailing_distance,'0.000000000001','1000000000')
        if self.max_holding_bars is not None:_int(self.max_holding_bars,1,64)
        if self.fill_mode not in ('ohlc_assumed','quote_at_detection') or self.intrabar_policy not in ('stop_first','target_first') or self.cost_scenario not in ('base','prudent','adverse') or type(self.tag) is not str or not _TAG.fullmatch(self.tag):raise ValueError('explicit bounded execution policy required')
        _int(self.quote_max_age_seconds,1,300);_int(self.entry_expiry_minutes,1,10080);_dec(self.short_margin_rate,'1','5')

@dataclass(frozen=True,slots=True)
class PortfolioPolicy:
    currency:str;initial_cash:D
    max_positions:int;max_gross_pct:D;max_concentration_pct:D
    max_drawdown_pct:D;max_loss_streak:int;cooldown_minutes:int
    mark_max_age_minutes:int
    max_abs_correlation:D|None;correlation_min_samples:int
    def __post_init__(self):
        if type(self.currency) is not str or not _CCY.fullmatch(self.currency):raise ValueError('portfolio currency required')
        _dec(self.initial_cash,'0.000000000001','1000000000000')
        _int(self.max_positions,1,MAX_LEGS)
        _dec(self.max_gross_pct,'0.000000000001','100');_dec(self.max_concentration_pct,'0.000000000001','100');_dec(self.max_drawdown_pct,'0.000000000001','100')
        _int(self.max_loss_streak,1,64);_int(self.cooldown_minutes,1,10080);_int(self.mark_max_age_minutes,1,10080);_int(self.correlation_min_samples,3,200)
        if self.max_abs_correlation is not None:_dec(self.max_abs_correlation,'0','1')

@dataclass(frozen=True,slots=True)
class ExecutionShock:
    """Explicit, retrospective OOS diagnostic only. Never quotes or live fills."""
    adverse_open_gap_bps:D=D0
    delay_expected_opens:int=0
    def __post_init__(self):
        _dec(self.adverse_open_gap_bps,'0','1000')
        _int(self.delay_expected_opens,0,4)
        if bool(self.adverse_open_gap_bps)==bool(self.delay_expected_opens):raise ValueError('one distinct nonzero execution shock required')

@dataclass(frozen=True,slots=True)
class Leg:
    version:StrategyVersion;evidence:Evidence;policy:LegPolicy
    def __post_init__(self):
        if type(self.version) is not StrategyVersion or self.version.rule is not Rule.FILTER_PIPELINE_V2 or type(self.evidence) is not Evidence or type(self.policy) is not LegPolicy:raise ValueError('immutable advanced version and evidence required')

@dataclass
class _Position:
    quantity:D;entry_price:D;entry_fee_remaining:D
    entry_at:datetime;signal_at:datetime;stop:D;target:D
    target_remaining:D;target_done:bool=False
    held_bars:int=0;uncertain:bool=False
    pending_reason:str|None=None;pending_quantity:D=D0
    cycle_net:D=D0
    entry_fx:D=D1;maintenance_triggered_at:datetime|None=None

@dataclass
class _Asset:
    leg:Leg;primary:StreamEvidence;simulation:object;reader:_Reader
    key:str;traces:dict;spans:tuple;bars:dict;starts:dict
    position:_Position|None=None
    mark:D|None=None;mark_at:datetime|None=None
    pending:tuple[datetime,D,D|None]|None=None
    pending_delay:int=0
    maintenance_liquidation_at:datetime|None=None
    loss_streak:int=0;cooldown_until:datetime|None=None
    consumed_quotes:dict=field(default_factory=dict)

def _cost(asset,side,reference,quantity,*,quote):
    p=asset.leg.policy;t=p.terms;sim=asset.simulation
    scale={'base':D1,'prudent':D('1.5'),'adverse':D(2)}[p.cost_scenario]
    c=sim.cost_model
    model=CostModel(c.version,c.buy_slippage_bps*scale,c.sell_slippage_bps*scale,c.commission_per_unit*scale,c.commission_bps*scale)
    sign=D1 if side=='buy' else -D1
    adjusted=reference if quote else reference*(D1+sign*sim.execution_policy.spread_bps*scale/(D(2)*BPS))
    if adjusted<=0:return None
    cost=model.apply(side,adjusted,quantity)
    if cost.status!='valid':return None
    price=_tick(cost.fill_price,t.tick,side=='buy')
    if price<=0:return None
    # Core commission is per declared unit plus bps on quantity*price.
    # A declared contract multiplier only scales the notional fee term.
    commission=cost.commission+adjusted*quantity*(t.multiplier-D1)*model.commission_bps/BPS
    return price,commission,adjusted

def _quote(asset,when,session_start,side,*,strict_after=None):
    p=asset.leg.policy
    if p.terms.quote_size_unit!='quantity':return None
    rows=[q for q in asset.primary.quotes if session_start<=q.event_at<=when and q.available_at<=when and when-q.event_at<=timedelta(seconds=p.quote_max_age_seconds) and (strict_after is None or q.event_at>strict_after and q.available_at>strict_after)]
    if not rows:return None
    q=rows[-1];size=q.ask_size if side=='buy' else q.bid_size
    if size is None:return None
    size-=asset.consumed_quotes.get((q.event_at,side),D0)
    if size<=0:return None
    return q.ask if side=='buy' else q.bid,size,q.event_at,q.available_at

def _barriers(asset,fill,atr):
    p=asset.leg.policy;t=p.terms;s=asset.simulation.trade_spec;long=s.direction=='long'
    distance=s.stop_distance if p.stop_mode=='pinned_absolute' else p.stop_value if p.stop_mode=='absolute' else fill*p.stop_value/HUNDRED if p.stop_mode=='percent' else None if atr is None else atr*p.stop_value
    if distance is None or distance<=0:return None
    stop=_tick(fill-distance if long else fill+distance,t.tick,not long)
    actual=abs(fill-stop)
    target_delta=s.target_distance if p.target_mode=='pinned_absolute' else p.target_value if p.target_mode=='absolute' else fill*p.target_value/HUNDRED if p.target_mode=='percent' else actual*p.target_value
    target=_tick(fill+target_delta if long else fill-target_delta,t.tick,long)
    return (stop,target,actual) if min(stop,target)>0 and actual>0 and target!=fill else None

def _correlation(a,b,when,minimum,rate_at=None):
    # Return only correlation on actual matched consecutive bars, each pair
    # complete and available by this decision. No synthetic price/FX joins.
    def returns(asset):
        out={};previous=None
        daily=asset.primary.stream.bar_mode=='session_day';grid={b:i for i,(_,b) in enumerate(_spans(asset.primary.sessions,asset.primary.stream.interval_seconds,asset.primary.stream.bar_mode))} if daily else {}
        for row in asset.primary.bars:
            if row.bar_end>when:break
            if row.available_at>row.bar_end:
                previous=None;continue
            factor=D1 if rate_at is None else rate_at(asset,row.bar_end)[0]
            if factor is None:previous=None;continue
            local=row.close*factor
            if previous is not None:
                prior,prior_price=previous
                if grid.get(row.bar_end,-2)==grid.get(prior.bar_end,-4)+1 if daily else prior.bar_end==row.bar_start:out[(prior.bar_end,row.bar_end)]=local/prior_price-D1
            previous=(row,local)
        return out
    x,y=returns(a),returns(b);keys=sorted(x.keys()&y.keys())
    if len(keys)<minimum:return None
    keys=keys[-min(200,len(keys)):];xs=[x[k] for k in keys];ys=[y[k] for k in keys];n=D(len(keys));mx=sum(xs,D0)/n;my=sum(ys,D0)/n
    vx=sum((v-mx)**2 for v in xs);vy=sum((v-my)**2 for v in ys)
    if not vx or not vy:return None
    return sum((u-mx)*(v-my) for u,v in zip(xs,ys,strict=True))/(vx*vy).sqrt()

def _trigger(bar,pos,long,policy):
    # Opening gap has priority; both-touch ordering within the bar is a
    # declared sensitivity convention, never an inferred path.
    s,t=pos.stop,pos.target
    if long:
        if bar.open<=s:return 'stop_gap',bar.open,False
        if not pos.target_done and bar.open>=t:return 'target_gap',bar.open,False
        hit_s=bar.low<=s;hit_t=not pos.target_done and bar.high>=t
    else:
        if bar.open>=s:return 'stop_gap',bar.open,False
        if not pos.target_done and bar.open<=t:return 'target_gap',bar.open,False
        hit_s=bar.high>=s;hit_t=not pos.target_done and bar.low<=t
    if hit_s and hit_t:return ('stop',s,True) if policy=='stop_first' else ('target',t,True)
    if hit_s:return 'stop',s,False
    if hit_t:return 'target',t,False
    return None

def simulate(legs:Sequence[Leg],policy:PortfolioPolicy,*,requested_start:datetime,requested_end:datetime,diagnostic_shock:ExecutionShock|None=None,extension:Extension|None=None)->dict:
    """Deterministic portfolio replay from cold start; strict exclusive end."""
    if type(legs) not in (tuple,list) or not 1<=len(legs)<=MAX_LEGS or any(type(a) is not Leg for a in legs) or type(policy) is not PortfolioPolicy:raise ValueError('bounded portfolio inputs required')
    if extension is not None and type(extension) is not Extension:raise ValueError('typed optional declared FX/maintenance extension required')
    if diagnostic_shock is not None and (type(diagnostic_shock) is not ExecutionShock or len(legs)!=1 or diagnostic_shock.adverse_open_gap_bps and any(l.policy.fill_mode!='ohlc_assumed' for l in legs)):raise ValueError('one-leg diagnostic; price-gap proxy requires OHLC assumption')
    if len({a.version.strategy_id for a in legs})!=len(legs):raise ValueError('one selected immutable version per strategy')
    start,end=_utc(requested_start),_utc(requested_end)
    if start>=end:raise ValueError('positive retrospective window required')
    if sum(s.row_count for l in legs for s in l.evidence.streams)+(0 if extension is None else len(extension.rates))>MAX_ROWS:raise ValueError('aggregate portfolio data budget')
    with localcontext(_decimal_context()):
        return _simulate(legs,policy,start,end,diagnostic_shock,extension)

def _simulate(legs,policy,start,end,shock=None,extension=None):
    assets={};events={}
    for leg in legs:
        spec,sim=parse_version_parameters(dict(leg.version.parameters));terms=leg.policy.terms;effective=effective_evidence(leg.evidence,volume_unit=terms.volume_unit,quote_size_unit=terms.quote_size_unit);primary=next((x for x in effective.streams if x.stream.id==spec.primary),None)
        if primary is None:raise ValueError('primary execution evidence required')
        scope=primary.stream;terms=leg.policy.terms;key=scope.mic+':'+scope.symbol
        if terms.currency!=scope.currency or scope.currency!=policy.currency and extension is None:raise ValueError('FX unavailable: all traded scopes and ledger must share declared currency or explicit direct FX')
        if key in assets:raise ValueError('one selected immutable version per traded instrument')
        if scope.bar_mode=='fixed' and any((session.closes-session.opens)%timedelta(seconds=scope.interval_seconds) for session in primary.sessions):raise ValueError('execution calendar has an incomplete bar tail')
        lp=leg.policy
        if lp.sizing=='fixed' and lp.sizing_value!=sim.trade_spec.quantity or lp.stop_mode=='pinned_absolute' and lp.stop_value!=sim.trade_spec.stop_distance or lp.target_mode=='pinned_absolute' and lp.target_value!=sim.trade_spec.target_distance:raise ValueError('fixed/pinned values differ from immutable strategy version')
        result=evaluate(spec,effective,requested_start=start,requested_end=end)
        spans=_spans(primary.sessions,scope.interval_seconds,scope.bar_mode);bars={b.bar_end:b for b in primary.bars}
        relevant=tuple((a,b) for a,b in spans if start<=b<end or start<=a<end)
        if not relevant:raise ValueError('empty primary execution grid')
        bounded={b:a for a,b in relevant};traces={t.cutoff:t for t in result['decisions']}
        assets[key]=_Asset(leg,primary,sim,_Reader(spec,effective),key,traces,relevant,bars,bounded)
        for a,b in relevant:
            if start<=b<end:events.setdefault(b,{'close':[],'open':[]})['close'].append((key,a,b))
            if start<=a<end:events.setdefault(a,{'close':[],'open':[]})['open'].append((key,a,b))
    if extension is not None:
        currencies={a.leg.policy.terms.currency for a in assets.values()}
        if any(x.base not in currencies or x.quote!=policy.currency for x in extension.rates):raise ValueError('FX must bind exact traded currency and portfolio reference')
        for x in extension.rates:
            if start<=x.available_at<end:events.setdefault(x.available_at,{'close':[],'open':[]})
    if sum(len(x['close'])+len(x['open'])+int(not x['close'] and not x['open']) for x in events.values())>MAX_EVENTS:raise ValueError('portfolio event budget')
    # Canonical ordering for every aggregate and output, not merely fills.
    assets=dict(sorted(assets.items()))
    cash=policy.initial_cash;realized=D0;fees=D0;peak=cash;loss_streak=0;cooldown_until=None;fills=[];ledger=[];signals=[];marks=[];ambiguous=0
    def rate_at(a,when):
        base=a.leg.policy.terms.currency
        if extension is None:return D1,None,None
        # Evaluation end is exclusive; no receipt at exactly end may affect
        # last value. All fills/other marks are strictly before end.
        return extension.read(base,policy.currency,when-timedelta(microseconds=1) if when==end else when)
    def reserve():
        return sum((a.position.quantity*a.position.entry_price*a.position.entry_fx*a.leg.policy.terms.multiplier*(D1+a.leg.policy.short_margin_rate) for a in assets.values() if a.position is not None and a.simulation.trade_spec.direction=='short'),D0)
    def value(when):
        signed=gross=D0;per={}
        for k,a in assets.items():
            pos=a.position
            if pos is None:continue
            if pos.uncertain or a.mark is None or a.mark_at is None or when>a.primary.sessions[-1].closes+timedelta(microseconds=1) or when-a.mark_at>timedelta(minutes=policy.mark_max_age_minutes):return None,None,{}
            fx,_,_=rate_at(a,when)
            if fx is None:return None,None,{}
            v=pos.quantity*a.mark*a.leg.policy.terms.multiplier*fx;gross+=v;per[k]=v;signed+=v if a.simulation.trade_spec.direction=='long' else -v
        return cash+signed,gross,per
    def note(a,when,action,reason,**extra):signals.append({'instrument':a.key,'version_id':a.leg.version.version_id,'version_hash':a.leg.version.content_hash,'at':when,'action':action,'reason':reason,'tag':a.leg.policy.tag,**extra})
    def book(a,when,phase,side,qty,price,commission,ref,adjusted,reason,quote,signal_at,amb=False,fx=D1,fx_proof=None):
        nonlocal cash,fees
        local_fee=commission;commission=local_fee*fx;movement=qty*price*a.leg.policy.terms.multiplier*fx*(D1 if side=='sell' else -D1)-commission;cash+=movement;fees+=commission
        record={'sequence':len(fills)+1,'instrument':a.key,'version_id':a.leg.version.version_id,'version_hash':a.leg.version.content_hash,'at':when,'signal_at':signal_at,'phase':phase,'side':side,'quantity':qty,'price':price,'reference_price':ref,'cost_adjusted_reference':adjusted,'fee':commission,'currency':policy.currency,'multiplier':a.leg.policy.terms.multiplier,'reason':reason,'ambiguous_intrabar':amb,'quote_event_at':None if quote is None else quote[2],'quote_available_at':None if quote is None else quote[3],'tag':a.leg.policy.tag,'simulated':True}
        if extension is not None:record.update(price_currency=a.leg.policy.terms.currency,fee_local=local_fee,fx_rate=fx,fx_observation=fx_proof,base_notional=qty*price*a.leg.policy.terms.multiplier*fx)
        if quote is not None:
            quote_key=(quote[2],side);a.consumed_quotes[quote_key]=a.consumed_quotes.get(quote_key,D0)+qty
        fills.append(record);ledger.append({'sequence':record['sequence'],'at':when,'instrument':a.key,'cash_delta':movement,'cash_after':cash,'fees_cumulative':fees,'realized_net_cumulative':realized,'short_collateral':reserve(),'available_cash':cash-reserve(),'position_quantity':D0 if a.position is None else a.position.quantity})
    def entry(a,bar,at):
        nonlocal peak
        signal_at,signal_price,atr=a.pending;a.pending=None;p=a.leg.policy;s=a.simulation.trade_spec;t=p.terms;long=s.direction=='long';side='buy' if long else 'sell'
        if at-signal_at>timedelta(minutes=p.entry_expiry_minutes):note(a,at,'no_fill','candidate_expired',signal_at=signal_at);return
        if a.position is not None:note(a,at,'no_fill','position_already_open');return
        # OHLC opening is an explicit retrospective proxy from the fixed
        # input snapshot; its full-bar availability is NOT an opening receipt.
        # Quote entry does not depend on a future OHLC row at all.
        if p.fill_mode=='ohlc_assumed' and bar is None:note(a,at,'no_fill','expected_open_missing_or_not_in_snapshot');return
        fx,fx_reason,fx_proof=rate_at(a,at)
        if fx is None:note(a,at,'risk_veto',fx_reason or 'fx_unavailable');return
        if extension is not None and extension.maintenance_short_pct is not None and any(x.position is not None and x.position.maintenance_triggered_at is not None for x in assets.values()):note(a,at,'risk_veto','maintenance_liquidation_pending');return
        e,gross,per=value(at)
        if e is None or e<=0:note(a,at,'risk_veto','equity_unavailable_or_nonpositive');return
        peak=max(peak,e)
        if (peak-e)*HUNDRED/peak>=policy.max_drawdown_pct:note(a,at,'risk_veto','drawdown_limit');return
        if cooldown_until is not None and at<cooldown_until or a.cooldown_until is not None and at<a.cooldown_until:note(a,at,'risk_veto','loss_streak_cooldown');return
        if sum(x.position is not None for x in assets.values())>=policy.max_positions:note(a,at,'risk_veto','position_limit');return
        if policy.max_abs_correlation is not None:
            for other in assets.values():
                if other.position is None:continue
                corr=_correlation(a,other,at,policy.correlation_min_samples,rate_at if extension is not None else None)
                if corr is None or abs(corr)>policy.max_abs_correlation:note(a,at,'risk_veto','correlation_unavailable_or_limit',correlation=corr);return
        session=next((x for x in a.primary.sessions if x.opens<=at<x.closes),None)
        quote=_quote(a,at,session.opens,side) if p.fill_mode=='quote_at_detection' and session is not None else None
        if p.fill_mode=='quote_at_detection' and quote is None:note(a,at,'no_fill','eligible_quote_or_size_unavailable');return
        actual_ref=quote[0] if quote else bar.open
        ref=actual_ref
        if shock is not None and shock.adverse_open_gap_bps:
            # Price shock is an explicit counterfactual opening execution
            # reference only; original bar/quote and marking are unchanged.
            ref=actual_ref*(D1+(D1 if long else -D1)*shock.adverse_open_gap_bps/BPS)
            note(a,at,'diagnostic','hypothetical_adverse_open_gap',original_open=actual_ref,shocked_reference=ref,signal_at=signal_at,bps=shock.adverse_open_gap_bps)
        if abs(ref-signal_price)*BPS/signal_price>a.simulation.execution_policy.max_entry_gap_bps:note(a,at,'no_fill','entry_gap_limit');return
        one=_cost(a,side,ref,D1,quote=quote is not None)
        if one is None:note(a,at,'no_fill','cost_unavailable');return
        price,unit_fee,_=one;unit_fee*=fx;barriers=_barriers(a,price,atr)
        if barriers is None:note(a,at,'no_fill','stop_target_or_atr_unavailable');return
        stop,target,distance=barriers;notional=price*t.multiplier*fx
        stop_cost=_cost(a,'sell' if long else 'buy',stop,D1,quote=False)
        if stop_cost is None:note(a,at,'no_fill','stop_cost_unavailable');return
        estimated_loss=abs(price-stop_cost[0])*t.multiplier*fx+unit_fee+stop_cost[1]*fx
        if estimated_loss<=0:note(a,at,'risk_veto','nonpositive_risk');return
        desired=s.quantity if p.sizing=='fixed' else p.sizing_value/(notional+unit_fee) if p.sizing=='cash_budget' else e*p.sizing_value/HUNDRED/(notional+unit_fee) if p.sizing=='equity_pct' else p.sizing_value/estimated_loss if p.sizing=='risk_cash' else e*p.sizing_value/HUNDRED/estimated_loss
        # Fixed quantity is preserved as the request; any risk cap reduction
        # is reported explicitly, never hidden. All arithmetic in ledger units.
        collateral_unit=notional*(D1 if long else p.short_margin_rate)+unit_fee
        mark_notional=actual_ref*t.multiplier*fx;mark_loss=max(D0,(price-actual_ref if long else actual_ref-price)*t.multiplier*fx+unit_fee)
        gross_frac=policy.max_gross_pct/HUNDRED;concentration_frac=policy.max_concentration_pct/HUNDRED
        cap_cash=max(D0,cash-reserve())/collateral_unit;cap_gross=max(D0,e*gross_frac-gross)/(mark_notional+mark_loss*gross_frac);cap_concentration=max(D0,e*concentration_frac-per.get(a.key,D0))/(mark_notional+mark_loss*concentration_frac)
        request=_floor(desired,t.lot);qty=_floor(min(request,cap_cash,cap_gross,cap_concentration,quote[1] if quote else request),t.lot)
        if qty<=0:note(a,at,'risk_veto','cash_exposure_lot_or_liquidity_limit',requested=request);return
        fill=_cost(a,side,ref,qty,quote=quote is not None)
        if fill is None:note(a,at,'no_fill','cost_unavailable');return
        price,commission,adj=fill
        if (notional*(D1 if long else p.short_margin_rate)*qty+commission*fx)>cash-reserve():note(a,at,'risk_veto','cash_or_margin_limit');return
        predicted_equity=e+(actual_ref-price if long else price-actual_ref)*qty*t.multiplier*fx-commission*fx
        predicted_exposure=actual_ref*qty*t.multiplier*fx
        if predicted_equity<=0 or gross+predicted_exposure>predicted_equity*gross_frac or per.get(a.key,D0)+predicted_exposure>predicted_equity*concentration_frac:note(a,at,'risk_veto','post_cost_exposure_limit');return
        target_qty=_floor(qty*p.target_fraction,t.lot)
        if target_qty<=0:note(a,at,'risk_veto','partial_target_below_lot');return
        a.position=_Position(qty,price,commission*fx,at,signal_at,stop,target,target_qty,entry_fx=fx)
        a.mark=actual_ref;a.mark_at=at
        book(a,at,'entry',side,qty,price,commission,ref,adj,'hypothetical_quote' if quote else 'diagnostic_adverse_open_reference' if shock is not None and shock.adverse_open_gap_bps else 'hypothetical_next_open_full_liquidity_assumption',quote,signal_at,fx=fx,fx_proof=fx_proof)
        note(a,at,'partial_fill' if qty<request else 'filled','entry_simulated',requested=request,filled=qty,estimated_stop_loss=estimated_loss*qty,stop=stop,target=target,remaining_not_filled=request-qty)
    def exit_leg(a,bar,at):
        nonlocal realized,loss_streak,cooldown_until,ambiguous
        pos=a.position;p=a.leg.policy;t=p.terms;long=a.simulation.trade_spec.direction=='long'
        if pos is None or pos.uncertain:return
        pos.held_bars+=1
        maintenance_at=pos.maintenance_triggered_at
        if maintenance_at is not None:
            # A trigger from an intrabar FX receipt must not retroactively
            # consume a pre-trigger quote, OHLC opening/extrema or whole-bar
            # volume. Force the remaining quantity on later eligible evidence.
            if at<=maintenance_at or p.fill_mode=='ohlc_assumed' and bar.bar_start<maintenance_at:
                pos.pending_reason='maintenance_margin';pos.pending_quantity=pos.quantity;note(a,at,'no_fill','maintenance_full_posttrigger_bar_required',triggered_at=maintenance_at);return
            reason,ref,amb,requested='maintenance_margin',bar.close,False,pos.quantity
        else:
            pending=pos.pending_reason is not None
            hit=_trigger(bar,pos,long,p.intrabar_policy)
            # Risk stop overrides any pending target, including after a partial fill.
            if pending and (hit is None or not hit[0].startswith('stop')):reason,ref,amb=pos.pending_reason,bar.close,False;requested=min(pos.quantity,pos.pending_quantity)
            elif hit is not None:
                reason,ref,amb=hit;requested=min(pos.quantity,pos.target_remaining) if reason.startswith('target') else pos.quantity
            elif p.max_holding_bars is not None and pos.held_bars>=p.max_holding_bars:reason,ref,amb,requested='time_exit',bar.close,False,pos.quantity
            else:
                if p.trailing_distance is not None:
                    # The closed high/low may update only the next bar's barrier.
                    next_stop=_tick(bar.high-p.trailing_distance if long else bar.low+p.trailing_distance,t.tick,not long)
                    if next_stop>0:pos.stop=max(pos.stop,next_stop) if long else min(pos.stop,next_stop)
                return
        if amb:ambiguous+=1
        fx,fx_reason,fx_proof=rate_at(a,at)
        if fx is None:pos.pending_reason=reason;pos.pending_quantity=requested;note(a,at,'no_fill',fx_reason or 'fx_unavailable',trigger=reason,requested=requested);return
        side='sell' if long else 'buy';quote=_quote(a,at,bar.bar_start,side,strict_after=maintenance_at) if p.fill_mode=='quote_at_detection' else None
        capacity=quote[1] if quote else D0 if p.fill_mode=='quote_at_detection' or t.volume_unit!='quantity' or bar.volume is None else D(bar.volume)*a.simulation.execution_policy.max_volume_participation
        qty=_floor(min(requested,capacity),t.lot)
        if qty<=0:
            pos.pending_reason=reason;pos.pending_quantity=requested;note(a,at,'no_fill','maintenance_posttrigger_quote_unavailable' if maintenance_at is not None and p.fill_mode=='quote_at_detection' and quote is None else 'exit_liquidity_unavailable',trigger=reason,requested=requested,ambiguous_intrabar=amb);return
        if quote:ref=quote[0]
        fill=_cost(a,side,ref,qty,quote=quote is not None)
        if fill is None:
            pos.pending_reason=reason;pos.pending_quantity=requested;note(a,at,'no_fill','exit_cost_unavailable',trigger=reason);return
        price,commission,adj=fill;entry_fee=pos.entry_fee_remaining*qty/pos.quantity;gross=(price*fx-pos.entry_price*pos.entry_fx)*qty*t.multiplier*(D1 if long else -D1);net=gross-entry_fee-commission*fx
        realized+=net;pos.cycle_net+=net;pos.entry_fee_remaining-=entry_fee;pos.quantity-=qty
        if reason.startswith('target'):
            pos.target_remaining=max(D0,pos.target_remaining-qty);pos.target_done=pos.target_remaining==0
        pos.pending_quantity=requested-qty;pos.pending_reason=reason if pos.pending_quantity>0 else None
        signal_at=pos.signal_at;closed=pos.quantity==0
        if maintenance_at is not None:
            a.maintenance_liquidation_at=at
            until=at+timedelta(minutes=policy.cooldown_minutes)
            cooldown_until=max(cooldown_until or until,until);a.cooldown_until=max(a.cooldown_until or until,until)
            note(a,at,'risk_cooldown','maintenance_liquidation_cooldown',until=until)
        if closed:
            if pos.cycle_net<0:
                loss_streak+=1;a.loss_streak+=1
                if loss_streak>=policy.max_loss_streak:cooldown_until=at+timedelta(minutes=policy.cooldown_minutes);loss_streak=0
                if a.loss_streak>=policy.max_loss_streak:a.cooldown_until=at+timedelta(minutes=policy.cooldown_minutes);a.loss_streak=0
            else:loss_streak=0;a.loss_streak=0
            a.position=None
        book(a,at,'exit',side,qty,price,commission,ref,adj,reason,quote,signal_at,amb,fx,fx_proof)
        note(a,at,'closed' if closed else 'partial_exit','exit_simulated',trigger=reason,filled=qty,remaining=D0 if closed else pos.quantity,net_pnl=net,ambiguous_intrabar=amb)
    maintenance_events=[]
    def maintenance(at):
        if extension is None or extension.maintenance_short_pct is None:return
        shorts=[a for a in assets.values() if a.position is not None and a.simulation.trade_spec.direction=='short']
        if not shorts:return
        eq,_,per=value(at)
        if eq is None:
            if not maintenance_events or (maintenance_events[-1]['at'],maintenance_events[-1]['state'])!=(at,'unknown'):maintenance_events.append({'at':at,'state':'unknown','equity':None,'required':None,'reason':'mark_or_fx_unavailable'})
            return
        required=sum((per[a.key] for a in shorts),D0)*extension.maintenance_short_pct/HUNDRED
        if eq>=required:return
        fresh=[]
        for a in shorts:
            pos=a.position
            if pos.maintenance_triggered_at is not None:continue
            pos.maintenance_triggered_at=at;pos.pending_reason='maintenance_margin';pos.pending_quantity=pos.quantity;fresh.append(a.key)
            note(a,at,'risk_trigger','hypothetical_maintenance_shortfall',equity=eq,required=required,remaining=pos.quantity)
        if fresh:maintenance_events.append({'at':at,'state':'triggered','equity':eq,'required':required,'instruments':fresh,'reason':'short_maintenance_shortfall_no_same_event_fill'})
    for at,kind in sorted(events.items()):
        # Close/exit/mark all instruments, then evaluate candidates, then
        # process hypothetical opens in deterministic instrument order.
        for key,a0,b0 in sorted(kind['close']):
            a=assets[key];bar=a.bars.get(b0)
            if bar is None or bar.available_at!=b0:
                if a.position is not None:a.position.uncertain=True;note(a,at,'unresolved','missing_or_late_exit_bar')
                a.mark=None;a.mark_at=None;continue
            a.mark=bar.close;a.mark_at=at;exit_leg(a,bar,at)
        eq,exposure,_=value(at)
        if eq is not None:peak=max(peak,eq)
        maintenance(at)
        for key,a0,b0 in sorted(kind['close']):
            a=assets[key];trace=a.traces.get(b0)
            if trace is None or trace.verdict is not Verdict.PASS:continue
            if any(x.maintenance_liquidation_at==at for x in assets.values()):note(a,at,'candidate_skipped','maintenance_same_event_reentry_blocked');continue
            bar=a.bars.get(b0)
            if a.position is not None:note(a,at,'candidate_skipped','position_open_or_unresolved');continue
            if shock is not None and shock.delay_expected_opens and a.pending is not None:note(a,at,'candidate_skipped','original_delayed_candidate_pending');continue
            if bar is None or bar.available_at!=b0:note(a,at,'no_fill','decision_evidence_unavailable');continue
            future=[(x,y) for x,y in a.spans if x>=at]
            if not future:note(a,at,'no_fill','next_expected_open_outside_window');continue
            next_at,_=future[0];atr=None
            if a.leg.policy.stop_mode=='atr':atr=a.reader.read(Ref(a.primary.stream.id,Indicator('atr',a.leg.policy.atr_period)),at).reading.value
            a.pending=(at,bar.close,atr);a.pending_delay=0 if shock is None else shock.delay_expected_opens;note(a,at,'candidate','pending_next_expected_open',expected_open=next_at)
        for key,a0,b0 in sorted(kind['open']):
            a=assets[key]
            if a.pending is not None:
                if a.pending_delay:
                    signal_at=a.pending[0]
                    if at-signal_at>timedelta(minutes=a.leg.policy.entry_expiry_minutes):
                        a.pending=None;a.pending_delay=0;note(a,at,'no_fill','candidate_expired',signal_at=signal_at)
                    else:
                        a.pending_delay-=1;note(a,at,'diagnostic','expected_open_delayed',remaining_opens=a.pending_delay,signal_at=signal_at)
                else:entry(a,a.bars.get(b0),at)
        eq,exposure,_=value(at)
        if eq is not None:peak=max(peak,eq)
        maintenance(at)
        mark={'at':at,'cash':cash,'equity':eq,'gross_exposure':exposure,'short_collateral':reserve(),'drawdown_pct':None if eq is None else max(D0,(peak-eq)*HUNDRED/peak)}
        if extension is not None:
            mark['fx_marks']={k:{'rate':rate,'reason':reason,'observation':proof} for k,a in assets.items() if a.position is not None for rate,reason,proof in (rate_at(a,at),)}
        marks.append(mark)
    # A missing future bar cannot silently close or mark an unresolved position.
    open_positions=[{'instrument':a.key,'version_id':a.leg.version.version_id,'direction':a.simulation.trade_spec.direction,'quantity':a.position.quantity,'entry_price':a.position.entry_price,'remaining_entry_fee':a.position.entry_fee_remaining,'stop':a.position.stop,'target':a.position.target,'entry_at':a.position.entry_at,'pending_exit':a.position.pending_reason,'unresolved':a.position.uncertain,'last_known_mark':a.mark,'mark_at':a.mark_at} for a in assets.values() if a.position is not None]
    if extension is not None:
        for record in open_positions:
            a=assets[record['instrument']];pos=a.position
            rate,reason,proof=rate_at(a,end);record.update(price_currency=a.leg.policy.terms.currency,entry_fx=pos.entry_fx,final_fx=rate,fx_reason=reason,maintenance_triggered_at=pos.maintenance_triggered_at,unresolved=pos.uncertain or rate is None or pos.maintenance_triggered_at is not None)
    eq,gross,_=value(end)
    if cash!=policy.initial_cash+sum((x['cash_delta'] for x in ledger),D0):raise AssertionError('cash reconciliation failed')
    if fees!=sum((f['fee'] for f in fills),D0):raise AssertionError('fee reconciliation failed')
    out={'schema':SCHEMA,'simulation_only':True,'as_observed':False,'provider_verified':False,'calendar_verified':False,'currency':policy.currency,'requested_start':start,'requested_end':end,'initial_cash':policy.initial_cash,'final_cash':cash,'final_equity':eq,'final_gross_exposure':gross,'realized_net_pnl':realized,'fees':fees,'short_collateral':reserve(),'open_positions':open_positions,'fills':fills,'ledger':ledger,'signals':signals,'equity_series':marks,'ambiguous_intrabar_count':ambiguous,'declared_calendar_bounds':{k:{'first_open':a.primary.sessions[0].opens,'last_close':a.primary.sessions[-1].closes,'window_outside_declared_bounds':start<a.primary.sessions[0].opens or end>a.primary.sessions[-1].closes+timedelta(microseconds=1)} for k,a in sorted(assets.items())},'decision_trace':{k:[{'cutoff':t.cutoff,'verdict':t.verdict.value,'state':t.state,'reason':t.reason,'stage_verdicts':[g.verdict.value for g in t.groups],'reset_verdict':None if t.reset is None else t.reset.verdict.value} for t in a.traces.values()] for k,a in sorted(assets.items())},'signal_counts':{k:{v:sum(t.verdict.value==v for t in a.traces.values()) for v in ('pass','fail','unknown')} for k,a in sorted(assets.items())},'assumptions':['retrospective caller-declared data; not source or calendar verification','OHLC next-open is an explicit hypothetical open price from the fixed retrospective snapshot; full-bar receipt does not establish opening availability. Extending cutoff with unchanged snapshot cannot change that assumed fill; no future bar volume used at entry. BBO entry does not require the future candle.','OHLC barrier/gap reference is hypothetical; cash recognized at known close. Ordering uses explicit stop-first or target-first, no actual tick execution or guarantee of price','quote fills use declared eligible side and size; no depth or queue inference','entry bar can trigger after hypothetical open at its known close; trailing updates next bar only','partial exit may remain pending; missing/late exit evidence freezes affected position and equity','single declared currency; no FX conversions or leveraged positions; short collateral is synthetic','last-known marks labeled with bounded age; unavailable equity is null; stop risk is not a guaranteed maximum loss']}
    daily_scopes=[a.key for a in assets.values() if a.primary.stream.bar_mode=='session_day']
    if daily_scopes:
        out['session_day_execution_scopes']=daily_scopes
        out['assumptions'].append('session-day bar follows declared first open/final close of trading day; next entry at next declared session open, expiry in elapsed minutes, no fabricated overnight/holiday bars; intraday path unresolved by OHLC and no actual daily execution claim')
    if shock is not None:
        out['execution_shock']={'adverse_open_gap_bps':shock.adverse_open_gap_bps,'delay_expected_opens':shock.delay_expected_opens,'unexecuted_pending_count':sum(a.pending is not None for a in assets.values()),'simulated_counterfactual_only':True}
    if extension is not None:
        out['portfolio_extension']='portfolio-research-extension-v1';out['maintenance_short_pct']=extension.maintenance_short_pct;out['maintenance_events']=maintenance_events
        out['assumptions']=[x if not x.startswith('single declared currency') else 'direct declared FX converts each hypothetical cashflow and mark into portfolio reference currency; entry collateral locked in base currency, local prices remain local. Missing/stale/conflicting FX blocks fills and valuation. Declared scalar conversion rate is an explicit effective-rate assumption; no additional FX spread, conversion fee, interest or real brokerage.' for x in out['assumptions']]
        if extension.maintenance_short_pct is not None:out['assumptions'].append('short maintenance check at declared close/open/FX-receipt events; shortfall triggers subsequent simulated exit only: strictly post-trigger available quote or a full OHLC bar starting at/after trigger (close/volume), never pre-trigger OHLC/quote. Partial/missing remains pending/unresolved; portfolio cooldown blocks same-event reentry for declared cooldown minutes. No actual margin call.')
    return out
