"""G04 pure v2 indicators. Independent of v1, no feed access or persistence.

Every value uses explicit, available, completed input observations supplied by
its caller. Recursive seeds and sensitivity are documented, not optimized from
future outcomes. Bar VWAP is explicitly an OHLCV typical-price approximation.
"""
from __future__ import annotations
from dataclasses import dataclass
from decimal import Decimal as D, DecimalException, localcontext
from typing import Mapping, Sequence
from datetime import datetime
import re
from app.strategy_lab.core import Bar, _decimal_context, _wilder_rsi
from app.strategy_lab.filter_pipeline import _decimal_text, _parse_decimal, _shape
from app.strategy_lab.quantitative import parkinson_variance, theil_sen_slope, l1_quote_imbalance
from app.strategy_lab.trade_evidence import TRADE_METRICS
from app.strategy_lab.depth_evidence import DEPTH_METRIC,MAX_LEVELS

FORMULA='advanced-indicators-v1'
P_MIN=2; P_MAX=200

@dataclass(frozen=True,slots=True)
class Definition:
    unit:str; formula:str; fields:tuple[str,...]; period_min:int=2;period_max:int=200;recursive:bool=False
    extra:tuple[str,...]=()

# Structure events use a bounded reference set, never future candles.
STRUCTURE={
 'hh':('high','new confirmed high > previous confirmed high'),
 'lh':('high','new confirmed high < previous confirmed high'),
 'hl':('low','new confirmed low > previous confirmed low'),
 'll':('low','new confirmed low < previous confirmed low'),
 'bos_up':('high','prior close <= high and close > high'),
 'bos_down':('low','prior close >= low and close < low'),
 'sweep_high':('high','prior close <= level, high > level and close < level'),
 'sweep_low':('low','prior close >= level, low < level and close > level'),
}
DEF:Mapping[str,Definition]={
 **{key:Definition('flag',rule+'; strict N/N pivots, latest confirmed in 6N+4 bars ending before event',
                  (side,'close'),1,20) for key,(side,rule) in STRUCTURE.items()},
 'confirmed_swing_high':Definition('flag','1 iff high N bars ago strictly above N highs on both sides, known at right edge',('high',),1,50),
 'rma':Definition('price','Wilder smoothing of closes, SMA seed N, alpha=1/N',('close',),recursive=True),
 'high':Definition('price','High of the closed bar',('high',),1,1),
 'low':Definition('price','Low of the closed bar',('low',),1,1),
 'confirmed_swing_low':Definition('flag','1 iff low N bars ago strictly below all N lows on either side, available at right edge',('low',),1,50),
 'close':Definition('price','Last closed bar close',('close',),1,1),
 'sma':Definition('price','Arithmetic mean of last N closes',('close',)),
 'ema':Definition('price','SMA seed N; alpha=2/(N+1)',('close',),recursive=True),
 'close_vs_ema_pct':Definition('percent','100*(close/EMA(N)-1)',('close',),recursive=True),
 'wma':Definition('price','Linear weights 1..N oldest to newest',('close',)),
 'rsi_wilder':Definition('oscillator_points','Wilder gain/loss seed; flat=50',('close',),recursive=True),
 'roc_pct':Definition('percent','100*(close/close[N previous]-1)',('close',)),
 'macd_line':Definition('price','EMA(fast)-EMA(slow), each SMA seeded',('close',),period_max=199,recursive=True,extra=('slow_period',)),
 'macd_signal':Definition('price','EMA(signal) of MACD line',('close',),period_max=199,recursive=True,extra=('slow_period','signal_period')),
 'macd_histogram':Definition('price','MACD line less its signal EMA',('close',),period_max=199,recursive=True,extra=('slow_period','signal_period')),
 'adx_wilder':Definition('oscillator_points','Wilder directional movements/TR then DX SMA seed and Wilder smoothing',('high','low','close'),recursive=True),
 'stochastic_k':Definition('oscillator_points','100*(close-min low)/(max high-min low) last N; flat unavailable',('high','low','close')),
 'atr':Definition('price','Wilder mean of true range (prior close required)',('high','low','close'),recursive=True),
 'atr_pct':Definition('percent','100*ATR/current close',('high','low','close'),recursive=True),
 'bollinger_upper':Definition('price','SMA + multiplier * population standard deviation',('close',),extra=('multiplier',)),
 'bollinger_lower':Definition('price','SMA - multiplier * population standard deviation',('close',),extra=('multiplier',)),
 'donchian_prior_high':Definition('price','Highest high of N previous closed bars, excludes current',('high',)),
 'donchian_prior_low':Definition('price','Lowest low of N previous closed bars, excludes current',('low',)),
 'close_vs_prior_max_close_pct':Definition('percent','100*(close/max prior N closes-1), not high',('close',)),
 'volume':Definition('volume','Last closed bar volume, no substitution for missing',('volume',),1,1),
 'relative_volume':Definition('ratio','Current volume / SMA of N previous volumes; zero denominator unavailable',('volume',)),
 'session_bar_vwap_proxy':Definition('price','Session anchored typical-price (H+L+C)/3 weighted by bar volumes; proxy, not trade VWAP',('high','low','close','volume'),1,1),
 'parkinson_volatility_pct':Definition('percent','100*sqrt(mean ln(H/L)^2/(4 ln 2)); not annualized',('high','low')),
 'theil_sen_time_slope':Definition('price_per_second','Median pairwise time slope of N contiguous closes',('close',),2,128),
 'l1_size_imbalance':Definition('ratio','(bid size-ask size)/(bid size+ask size); requires uncrossed two-sided quote with both sizes>0',('bid','ask','bid_size','ask_size'),1,1,extra=('max_age_seconds',)),
 DEPTH_METRIC:Definition('ratio','(sum bid quantity - sum ask quantity)/(sum both) at first N complete declared L2 levels per side; matching same-event BBO and max age required',('depth_snapshot','depth_levels','depth_tick','bid','ask','bid_size','ask_size'),1,MAX_LEVELS,extra=('max_age_seconds',)),
 'trade_poc_price':Definition('price','Price with greatest declared transaction quantity at exact tick; ties choose lower price; last N complete closed intervals',('trade_price','trade_quantity','tick','complete_intervals'),1,64),
 'trade_vwap_price':Definition('price','Sum trade price × quantity / quantity, last N declared complete closed intervals; no bar proxy',('trade_price','trade_quantity','complete_intervals'),1,64),
 'roll_trade_spread':Definition('price','Roll spread estimate from ordered trade prices over N closed intervals; negative covariance only',('trade_price','complete_intervals'),1,64),
 'theil_sen_benchmark_beta':Definition('ratio','Theil–Sen slope of N prior paired close returns, excludes current return; same exact closed grid',('close','benchmark_close'),3,64,extra=('benchmark_stream',)),
 'benchmark_residual_zscore':Definition('ratio','Current paired return residual z-score against N prior residuals, fit only prior returns',('close','benchmark_close'),3,64,extra=('benchmark_stream',)),
 'quote_spread_bps':Definition('bps','10000*(ask-bid)/mid; uncrossed two-sided quote, no inferred sizes',('bid','ask'),1,1,extra=('max_age_seconds',)),
}
RESEARCH_GATES={
 'footprint_l2_l3':{'available':False,'reason':'aggressor_and_order_level_event_evidence_required_no_synthetic_footprint'},
 'platt_probability':{'available':False,'engine':'quant-research-v1','reason':'strictly_prior_completed_labels_and_calibration_required'},
 'expected_value_net':{'available':False,'engine':'quant-research-v1','reason':'calibrated_probability_realistic_costs_and_prior_outcomes_required'},
 'adaptive_threshold':{'available':False,'engine':'quant-research-v1','reason':'versioned_prior_acceptance_history_required'},
 'half_kelly':{'available':False,'engine':'quant-research-v1','reason':'calibrated_outcomes_and_exposure_policy_required'},
 'expected_shortfall_975':{'available':False,'engine':'quant-research-v1','reason':'sufficient_prior_completed_loss_scenarios_required'},
}

@dataclass(frozen=True,slots=True)
class Indicator:
    metric:str; period:int
    slow_period:int|None=None;signal_period:int|None=None;multiplier:D|None=None;max_age_seconds:int|None=None;benchmark_stream:str|None=None
    def __post_init__(self):
        d=DEF.get(self.metric) if type(self.metric) is str else None
        if d is None or type(self.period) is not int or not d.period_min<=self.period<=d.period_max:raise ValueError('unsupported metric or period')
        extra={k for k in ('slow_period','signal_period','multiplier','max_age_seconds','benchmark_stream') if getattr(self,k) is not None}
        if extra!=set(d.extra):raise ValueError('exact indicator parameters required')
        if 'slow_period' in extra and (type(self.slow_period) is not int or not self.period<self.slow_period<=P_MAX):raise ValueError('MACD period order/limits')
        if 'signal_period' in extra and (type(self.signal_period) is not int or not 2<=self.signal_period<=P_MAX):raise ValueError('MACD signal period limits')
        if 'multiplier' in extra and (type(self.multiplier) is not D or not self.multiplier.is_finite() or not D('0.1')<=self.multiplier<=D('10') or self.multiplier.as_tuple().exponent < -12):raise ValueError('Bollinger multiplier bounds')
        if 'max_age_seconds' in extra and (type(self.max_age_seconds) is not int or not 1<=self.max_age_seconds<=300):raise ValueError('quote age bound')
        if 'benchmark_stream' in extra and (type(self.benchmark_stream) is not str or not re.fullmatch(r'[a-z][a-z0-9_]{0,15}',self.benchmark_stream)):raise ValueError('benchmark stream identity required')
    @property
    def unit(self):return DEF[self.metric].unit
    @property
    def minimum_bars(self):
        k,p=self.metric,self.period
        if k in STRUCTURE:return 6*p+5
        if k in ('confirmed_swing_low','confirmed_swing_high'):return 2*p+1
        if k.startswith('macd_'):return self.slow_period if k=='macd_line' else self.slow_period+self.signal_period-1
        if k=='adx_wilder':return 2*p
        if k in ('rsi_wilder','roc_pct','atr','atr_pct','donchian_prior_high','donchian_prior_low','close_vs_prior_max_close_pct','relative_volume'):return p+1
        return p
    @property
    def required_history(self):
        # Bounded deterministic recursive seed: use latest at most four times
        # the minimum, compare with a truncated suffix. V1 retains its old rule.
        return self.minimum_bars*4 if DEF[self.metric].recursive else self.minimum_bars
    def document(self):
        doc={'metric':self.metric,'period':self.period}
        for k in DEF[self.metric].extra:
            x=getattr(self,k);doc[k]=_decimal_text(x) if type(x) is D else x
        return doc


def parse_indicator(raw:object)->Indicator:
    if type(raw) is not dict or type(raw.get('metric')) is not str or raw['metric'] not in DEF:raise ValueError('unsupported indicator')
    keys={'metric','period'}|set(DEF[raw['metric']].extra)
    f=_shape(raw,keys,'indicator'); kw={k:_parse_decimal(f[k]) if k=='multiplier' else f[k] for k in keys-{'metric','period'}}
    return Indicator(f['metric'],f['period'],**kw)


# Registry opt-in. The stage owns the clock, never an individual indicator.
WORKFLOW_KEYS=frozenset((*STRUCTURE,'confirmed_swing_high','rma','ema','rsi_wilder','atr','macd_line','macd_signal','macd_histogram','close','high','low','confirmed_swing_low','sma','donchian_prior_high','donchian_prior_low'))

def catalog()->dict:
    metrics={}
    for key,d in DEF.items():
        defaults={'metric':key,'period':min(20,d.period_max)}
        if key in STRUCTURE or key=='confirmed_swing_high':defaults['period']=1
        if 'slow_period' in d.extra:defaults.update(period=12,slow_period=26)
        if 'signal_period' in d.extra:defaults['signal_period']=9
        if 'multiplier' in d.extra:defaults['multiplier']='2'
        if 'max_age_seconds' in d.extra:defaults['max_age_seconds']=10
        if key==DEPTH_METRIC:defaults['period']=5
        if 'benchmark_stream' in d.extra:defaults['benchmark_stream']='benchmark'
        metrics[key]={'workflow_v1':key in WORKFLOW_KEYS,'validity':'closed_at_cutoff_full_history' if key in WORKFLOW_KEYS else None,'unit':d.unit,'formula':d.formula,'formula_version':FORMULA,'input_fields':list(d.fields),'period_min':d.period_min,'period_max':d.period_max,'recursive':d.recursive,'parameters':list(d.extra),'defaults':defaults,'available_without_feed':not key.startswith('quote_') and not key.startswith('l1_') and key not in TRADE_METRICS and key!=DEPTH_METRIC and 'benchmark_stream' not in d.extra}
    return {'metrics':metrics,'gated_research':{k:dict(v) for k,v in RESEARCH_GATES.items()},'recursive_history':'up_to_4x_minimum; SMA/Wilder seeds; sensitivity at 2x minimum; no automatic performance claim'}

@dataclass(frozen=True,slots=True)
class Pivot:
    level:D
    at:datetime
    confirmed:datetime
    available:datetime

@dataclass(frozen=True,slots=True)
class Reading:
    value:D|None;unit:str;sample_count:int;reason:str|None=None;sensitivity:D|None=None;warning:str|None=None;pivots:tuple[Pivot,...]=()


def _mean(seq):return sum(seq,D(0))/D(len(seq))
def _ema(values:Sequence[D],p:int)->list[D|None]:
    if len(values)<p:return [None]*len(values)
    out=[None]*(p-1);v=_mean(values[:p]);out.append(v);a=D(2)/D(p+1)
    for x in values[p:]:v=v+a*(x-v);out.append(v)
    return out

def _wilder(values:Sequence[D],p:int)->list[D]:
    if len(values)<p:return []
    v=_mean(values[:p]);out=[v]
    for x in values[p:]:v=(v*D(p-1)+x)/D(p);out.append(v)
    return out

def _true_range(rows:Sequence[Bar]):return [max(r.high-r.low,abs(r.high-prev.close),abs(r.low-prev.close)) for prev,r in zip(rows,rows[1:])]

def _pivot(rows,side,n,right):
    center=right-n
    level=getattr(rows[center],side)
    for j in range(center-n,right+1):
        if j==center:continue
        value=getattr(rows[j],side)
        if (value>=level if side=='high' else value<=level):return None
    return Pivot(level,rows[center].bar_end,rows[right].bar_end,
                 max(b.available_at for b in rows[center-n:right+1]))

def _structure(i,rows):
    key,n=i.metric,i.period
    side=STRUCTURE[key][0] if key in STRUCTURE else key.split('_')[-1]
    end=len(rows)-1
    def result(hit,*anchors):
        return Reading(D(int(hit)),i.unit,len(rows),pivots=anchors)
    if key.startswith('confirmed_swing_') or len(key)==2:
        current=_pivot(rows,side,n,end)
        if current is None:return result(False)
        if key.startswith('confirmed_swing_'):return result(True,current)
    # A breakout cannot reference a level first confirmed on the breakout bar.
    for right in range(end-1,2*n-1,-1):
        prior=_pivot(rows,side,n,right)
        if prior is not None:break
    else:return Reading(None,i.unit,len(rows),'confirmed_reference_missing')
    if prior.available>rows[-1].bar_start:
        return Reading(None,i.unit,len(rows),'reference_not_known_at_open',pivots=(prior,))
    level=prior.level
    if len(key)==2:
        hit=current.level>level if key[0]=='h' else current.level<level
        return result(hit,prior,current)
    old,bar=rows[-2].close,rows[-1]
    hit={'bos_up':old<=level<bar.close,'bos_down':old>=level>bar.close,
         'sweep_high':old<=level and bar.high>level>bar.close,
         'sweep_low':old>=level and bar.low<level<bar.close}[key]
    return result(hit,prior)

def _compute(i:Indicator,rows:Sequence[Bar])->tuple[D|None,str|None]:
    k,p=i.metric,i.period;cl=[r.close for r in rows];c=cl[-1]
    if k in ('high','low'):return getattr(rows[-1],k),None
    if k=='rma':return _wilder(cl,p)[-1],None
    if k=='close':return c,None
    if k=='sma':return _mean(cl[-p:]),None
    if k in ('ema','close_vs_ema_pct'):
        v=_ema(cl,p)[-1];return (v if k=='ema' else D(100)*(c/v-D(1))),None
    if k=='wma':return sum((D(n)*v for n,v in enumerate(cl[-p:],1)),D(0))/D(p*(p+1)//2),None
    if k=='rsi_wilder':return _wilder_rsi(cl,p)[-1],None
    if k=='roc_pct':return D(100)*(c/cl[-p-1]-D(1)),None
    if k.startswith('macd_'):
        fast=_ema(cl,p);slow=_ema(cl,i.slow_period);line=[a-b for a,b in zip(fast,slow) if a is not None and b is not None]
        if k=='macd_line':return line[-1],None
        signal=_ema(line,i.signal_period)[-1];return (signal if k=='macd_signal' else line[-1]-signal),None
    if k in ('atr','atr_pct'):
        v=_wilder(_true_range(rows),p)[-1];return (v if k=='atr' else D(100)*v/c),None
    if k=='adx_wilder':
        plus=[];minus=[]
        for prev,r in zip(rows,rows[1:]):
            up=r.high-prev.high;down=prev.low-r.low
            plus.append(up if up>0 and up>down else D(0));minus.append(down if down>0 and down>up else D(0))
        atr=_wilder(_true_range(rows),p);pm=_wilder(plus,p);mm=_wilder(minus,p);dx=[]
        for a,b,t in zip(pm,mm,atr):
            if t==0:dx.append(D(0));continue
            if a+b==0:dx.append(D(0));continue
            dx.append(D(100)*abs(a-b)/(a+b))
        return _wilder(dx,p)[-1],None
    if k=='stochastic_k':
        hi=max(r.high for r in rows[-p:]);lo=min(r.low for r in rows[-p:]);return (None,'zero_range') if hi==lo else (D(100)*(c-lo)/(hi-lo),None)
    if k.startswith('bollinger_'):
        values=cl[-p:];mean=_mean(values);dev=_mean([(x-mean)**2 for x in values]).sqrt()*i.multiplier
        return (mean+dev if k=='bollinger_upper' else mean-dev),None
    if k=='donchian_prior_high':return max(r.high for r in rows[-p-1:-1]),None
    if k=='donchian_prior_low':return min(r.low for r in rows[-p-1:-1]),None
    if k=='close_vs_prior_max_close_pct':return D(100)*(c/max(cl[-p-1:-1])-D(1)),None
    if k=='volume':return (None,'volume_unavailable') if rows[-1].volume is None else (D(rows[-1].volume),None)
    if k=='relative_volume':
        v=rows[-p-1:]
        if any(r.volume is None for r in v):return None,'volume_unavailable'
        avg=_mean([D(r.volume) for r in v[:-1]]);return (None,'volume_reference_zero') if avg==0 else (D(v[-1].volume)/avg,None)
    if k=='session_bar_vwap_proxy':
        if any(r.volume is None for r in rows):return None,'volume_unavailable'
        total=sum(r.volume for r in rows)
        if not total:return None,'session_volume_zero'
        return sum(((r.high+r.low+r.close)/D(3)*D(r.volume) for r in rows),D(0))/D(total),None
    if k=='parkinson_volatility_pct':
        v=parkinson_variance([r.high for r in rows[-p:]],[r.low for r in rows[-p:]])
        return (None,v.unavailable_reason) if v.value is None else (D(100)*v.value.sqrt(),None)
    if k=='theil_sen_time_slope':
        subset=rows[-p:];seconds=(subset[-1].bar_end-subset[-2].bar_end).total_seconds()
        if seconds<=0 or any((b.bar_end-a.bar_end).total_seconds()!=seconds for a,b in zip(subset,subset[1:])):return None,'nonuniform_elapsed_time'
        v=theil_sen_slope([r.close for r in subset],seconds_per_step=str(seconds),min_points=p,max_points=max(3,p))
        return v.value,v.unavailable_reason
    return None,'quote_evidence_required'


def read_bars(i:Indicator,rows:Sequence[Bar],*,complete_session:bool=False)->Reading:
    if type(i) is not Indicator or not isinstance(rows,(list,tuple)) or len(rows)>5000 or any(type(r) is not Bar for r in rows):raise ValueError('bounded indicator rows required')
    if i.metric==DEPTH_METRIC:return Reading(None,i.unit,0,'explicit_depth_evidence_required')
    if i.metric in TRADE_METRICS or i.benchmark_stream is not None:return Reading(None,i.unit,0,'explicit_trade_or_paired_evidence_required')
    if i.metric.startswith('quote_') or i.metric.startswith('l1_'):return Reading(None,i.unit,0,'quote_evidence_required')
    if len(rows)<i.minimum_bars:return Reading(None,i.unit,len(rows),'insufficient_warmup')
    session=i.metric=='session_bar_vwap_proxy'
    if session and not complete_session:return Reading(None,i.unit,len(rows),'incomplete_session_from_open')
    window=tuple(rows) if session else tuple(rows[-i.required_history:]);n=len(window)
    try:
        with localcontext(_decimal_context()):
            if i.metric in STRUCTURE or i.metric.startswith('confirmed_swing_'):
                return _structure(i,window)
            v,reason=_compute(i,window)
            if v is None or not v.is_finite():return Reading(None,i.unit,n,reason or 'metric_unavailable')
            sensitivity=None;warning=None
            if DEF[i.metric].recursive:
                short=2*i.minimum_bars
                if n>short:
                    other,_=_compute(i,window[-short:])
                    if other is not None:
                        sensitivity=abs(v-other)
                        # Explicit absolute/relative threshold only for reporting;
                        # not a signal performance judgment.
                        if sensitivity>max(D('0.000001'),abs(v)*D('0.001')):warning='recursive_seed_sensitivity'
                    else:warning='recursive_sensitivity_unavailable'
                else:warning='recursive_warmup_sensitivity_not_evaluated'
            return Reading(v,i.unit,n,sensitivity=sensitivity,warning=warning)
    except (DecimalException,ValueError,IndexError,OverflowError):return Reading(None,i.unit,n,'metric_arithmetic_unavailable')


def read_quote(i:Indicator,bid:D|None,ask:D|None,bid_size:D|None,ask_size:D|None)->Reading:
    if i.metric not in ('l1_size_imbalance','quote_spread_bps'):raise ValueError('quote metric required')
    if bid is None or ask is None or bid<=0 or ask<=0 or bid>ask:return Reading(None,i.unit,0,'invalid_or_crossed_quote')
    if i.metric=='l1_size_imbalance':
        if bid_size is None or ask_size is None:return Reading(None,i.unit,1,'quote_size_unavailable')
        v=l1_quote_imbalance(bid,bid_size,ask,ask_size);return Reading(v.value,i.unit,v.sample_count,v.unavailable_reason)
    with localcontext(_decimal_context()):return Reading(D(10000)*(ask-bid)/((bid+ask)/D(2)),i.unit,1)
