"""Declared retrospective trade evidence; never a provider feed or book.

Completeness is an explicit caller assertion per exact closed bar, known at
a declared time. The engine cannot verify that all transactions were supplied.
A tape is optional; existing evidence with no tape keeps its original digest.
"""
from __future__ import annotations
from dataclasses import dataclass,replace
from datetime import datetime
from decimal import Decimal as D, localcontext
from bisect import bisect_left
from app.strategy_lab.core import _utc,_decimal_context
from app.strategy_lab.filter_pipeline import _parse_decimal,_decimal_text
from app.strategy_lab.quantitative import roll_spread

TRADE_METRICS=frozenset(('trade_poc_price','trade_vwap_price','roll_trade_spread'))
MAX_TAPE_ROWS=2000
MAX_COVERAGE_ROWS=512

def positive(x):
    return type(x) is D and x.is_finite() and x>0 and x.as_tuple().exponent>=-12 and x.adjusted()<=13 and len(x.as_tuple().digits)<=26

@dataclass(frozen=True,slots=True)
class Trade:
    event_at:datetime;available_at:datetime;sequence:int;price:D;quantity:D
    def __post_init__(self):
        a,b=_utc(self.event_at),_utc(self.available_at)
        if b<a or type(self.sequence) is not int or not 1<=self.sequence<=10**12 or not positive(self.price) or not positive(self.quantity):raise ValueError('invalid declared trade event or quantity')
        object.__setattr__(self,'event_at',a);object.__setattr__(self,'available_at',b)

@dataclass(frozen=True,slots=True)
class CompleteInterval:
    start:datetime;end:datetime;complete_at:datetime
    def __post_init__(self):
        a,b,c=map(_utc,(self.start,self.end,self.complete_at))
        if not a<b<=c:raise ValueError('invalid declared trade completeness chronology')
        object.__setattr__(self,'start',a);object.__setattr__(self,'end',b);object.__setattr__(self,'complete_at',c)

@dataclass(frozen=True,slots=True)
class Tape:
    tick:D;trades:tuple[Trade,...];complete:tuple[CompleteInterval,...];price_basis:str='same_raw_trade_ohlcv'
    def __post_init__(self):
        if self.price_basis!='same_raw_trade_ohlcv':raise ValueError('only exact same raw trade OHLCV price/quantity basis supported')
        if not positive(self.tick) or type(self.trades) is not tuple or len(self.trades)>MAX_TAPE_ROWS or any(type(t) is not Trade for t in self.trades) or type(self.complete) is not tuple or len(self.complete)>MAX_COVERAGE_ROWS or any(type(c) is not CompleteInterval for c in self.complete):raise ValueError('bounded positive-quantity trade tape required')
        with localcontext(_decimal_context()):
            if any(t.price%self.tick for t in self.trades):raise ValueError('trade price not aligned to declared tick')
        if any((a.event_at,a.sequence)>=(b.event_at,b.sequence) for a,b in zip(self.trades,self.trades[1:])) or len({t.sequence for t in self.trades})!=len(self.trades):raise ValueError('duplicate or unordered trade sequence')
        if any(a.end>b.start for a,b in zip(self.complete,self.complete[1:])):raise ValueError('overlapping or unordered tape intervals')
        events=tuple(t.event_at for t in self.trades)
        for c in self.complete:
            lo,hi=bisect_left(events,c.start),bisect_left(events,c.end)
            if any(t.available_at>c.complete_at for t in self.trades[lo:hi]):raise ValueError('trade arrived after claimed complete interval')
        # Uncovered events may be supplied, but never satisfy a metric without
        # exact completeness. Bounds and per-stream session checked by reader.
    @property
    def row_count(self):return len(self.trades)+len(self.complete)
    def clipped(self,cutoff):
        cut=_utc(cutoff)
        return replace(self,trades=tuple(t for t in self.trades if t.event_at<=cut and t.available_at<=cut),complete=tuple(c for c in self.complete if c.end<=cut and c.complete_at<=cut))
    def document(self):
        return {'tick':_decimal_text(self.tick),'quantity_unit':'quantity','price_basis':self.price_basis,'trades':[{'event_at':t.event_at.isoformat(),'available_at':t.available_at.isoformat(),'sequence':t.sequence,'price':_decimal_text(t.price),'quantity':_decimal_text(t.quantity)} for t in self.trades],'complete_intervals':[{'start':c.start.isoformat(),'end':c.end.isoformat(),'complete_at':c.complete_at.isoformat()} for c in self.complete]}

def parse_tape(raw,timestamp):
    from app.strategy_lab.filter_pipeline import _shape
    d=_shape(raw,{'tick','quantity_unit','price_basis','trades','complete_intervals'},'declared trade tape')
    if d['quantity_unit']!='quantity' or type(d['trades']) is not list or type(d['complete_intervals']) is not list or len(d['trades'])>MAX_TAPE_ROWS or len(d['complete_intervals'])>MAX_COVERAGE_ROWS:raise ValueError('explicit bounded trade quantities and intervals required')
    rows=[];coverage=[]
    for row in d['trades']:
        x=_shape(row,{'event_at','available_at','sequence','price','quantity'},'trade');rows.append(Trade(timestamp(x['event_at']),timestamp(x['available_at']),x['sequence'],_parse_decimal(x['price']),_parse_decimal(x['quantity'])))
    for row in d['complete_intervals']:
        x=_shape(row,{'start','end','complete_at'},'trade completeness interval');coverage.append(CompleteInterval(timestamp(x['start']),timestamp(x['end']),timestamp(x['complete_at'])))
    return Tape(_parse_decimal(d['tick']),tuple(rows),tuple(coverage),d['price_basis'])

def metric(tape:Tape,spans,cutoff,key,raw_bars):
    """Return value, sample count, reason, latest event, knowledge time, work."""
    cut=_utc(cutoff)
    if type(tape) is not Tape or key not in TRADE_METRICS or not spans:return None,0,'trade_tape_unavailable',None,None,1
    if key=='roll_trade_spread' and any(a[1]!=b[0] for a,b in zip(spans,spans[1:])):return None,0,'roll_noncontiguous_trade_window',None,None,len(spans)
    coverage={(c.start,c.end):c for c in tape.complete if c.complete_at<=cut}
    if any((a,b) not in coverage or b>cut for a,b in spans):return None,0,'declared_trade_coverage_missing_or_late',None,None,len(tape.complete)+1
    events=tuple(t.event_at for t in tape.trades)
    rows=[];bars=tuple(raw_bars)
    if len(bars)!=len(spans):return None,0,'trade_raw_basis_missing_or_late',None,None,len(spans)
    for (a,b),bar in zip(spans,bars):
        # Do not inspect price/quantity fields of a missing or future-available
        # bar. Completeness and agreement are checked at the decision cutoff.
        if bar is None or bar.bar_start!=a or bar.bar_end!=b or bar.available_at>cut:return None,0,'trade_raw_basis_missing_or_late',None,None,len(spans)
        group=tape.trades[bisect_left(events,a):bisect_left(events,b)]
        if not group:return None,0,'trade_raw_ohlcv_contradiction_or_empty',None,None,len(spans)
        with localcontext(_decimal_context()):
            if (group[0].price,max(t.price for t in group),min(t.price for t in group),group[-1].price)!=(bar.open,bar.high,bar.low,bar.close) or bar.volume is not None and sum((t.quantity for t in group),D(0))!=D(bar.volume):return None,0,'trade_raw_ohlcv_contradiction_or_empty',None,None,len(spans)+len(group)
        rows.extend(group)
    work=len(tape.complete)+len(tape.trades)+len(rows)+len(spans)
    if not rows:return None,0,'trade_quantity_zero_or_empty',None,None,work
    known=max([coverage[x].complete_at for x in spans]+[t.available_at for t in rows]+[b.available_at for b in bars])
    if known>cut:return None,0,'trade_evidence_late',None,None,work
    with localcontext(_decimal_context()):
        if key=='roll_trade_spread':
            m=roll_spread([t.price for t in rows]);value,reason=m.value,m.unavailable_reason
        else:
            profile={}
            for t in rows:profile[t.price]=profile.get(t.price,D(0))+t.quantity
            value=min(profile,key=lambda p:(-profile[p],p)) if key=='trade_poc_price' else sum((p*q for p,q in profile.items()),D(0))/sum(profile.values(),D(0))
            reason=None
    return value,len(rows),reason,rows[-1].event_at,known,work
