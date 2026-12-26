"""Bounded caller-declared L2 snapshots; no order-level/tape/execution inference."""
from __future__ import annotations
from dataclasses import dataclass,replace
from datetime import datetime,timedelta
from decimal import Decimal as D, localcontext
from bisect import bisect_left
from app.strategy_lab.core import _utc,_decimal_context
from app.strategy_lab.filter_pipeline import _shape,_parse_decimal,_decimal_text
from app.strategy_lab.trade_evidence import positive

DEPTH_METRIC='l2_depth_imbalance'
MAX_LEVELS=20
MAX_SNAPSHOTS=128
MAX_DEPTH_ROWS=2000
BASIS='same_bbo_depth'

@dataclass(frozen=True,slots=True)
class Level:
    price:D;quantity:D
    def __post_init__(self):
        if not positive(self.price) or not positive(self.quantity):raise ValueError('positive tick-aligned depth price and actual quantity required')

@dataclass(frozen=True,slots=True)
class Snapshot:
    event_at:datetime;available_at:datetime;complete:bool;bids:tuple[Level,...];asks:tuple[Level,...]
    def __post_init__(self):
        a,b=_utc(self.event_at),_utc(self.available_at)
        if b<a or type(self.complete) is not bool:raise ValueError('explicit depth availability and completeness required')
        for side in (self.bids,self.asks):
            if type(side) is not tuple or not 1<=len(side)<=MAX_LEVELS or any(type(x) is not Level for x in side):raise ValueError('bounded two-sided depth levels required')
        if any(a.price<=b.price for a,b in zip(self.bids,self.bids[1:])) or any(a.price>=b.price for a,b in zip(self.asks,self.asks[1:])) or self.bids[0].price>=self.asks[0].price:raise ValueError('depth requires unique sorted levels and strictly uncrossed book')
        object.__setattr__(self,'event_at',a);object.__setattr__(self,'available_at',b)

@dataclass(frozen=True,slots=True)
class Depth:
    tick:D;snapshots:tuple[Snapshot,...]
    def __post_init__(self):
        if not positive(self.tick) or type(self.snapshots) is not tuple or len(self.snapshots)>MAX_SNAPSHOTS or any(type(x) is not Snapshot for x in self.snapshots) or self.row_count>MAX_DEPTH_ROWS:raise ValueError('bounded declared depth required')
        if any(a.event_at>=b.event_at for a,b in zip(self.snapshots,self.snapshots[1:])):raise ValueError('depth events must be unique and ordered; revisions not accepted')
        with localcontext(_decimal_context()):
            if any(l.price%self.tick for s in self.snapshots for l in s.bids+s.asks):raise ValueError('depth level not aligned to declared tick')
    @property
    def row_count(self):return sum(1+len(s.bids)+len(s.asks) for s in self.snapshots)
    def clipped(self,cutoff):
        cut=_utc(cutoff)
        rows=tuple(s for s in self.snapshots if s.event_at<=cut and s.available_at<=cut)
        return replace(self,snapshots=rows) if rows else None
    def visible_document(self,cutoff):
        x=self.clipped(cutoff)
        return {} if x is None else {'depth_book':x.document()}
    def document(self):
        def side(rows):return [{'price':_decimal_text(x.price),'quantity':_decimal_text(x.quantity)} for x in rows]
        return {'tick':_decimal_text(self.tick),'quantity_unit':'quantity','price_basis':BASIS,'snapshots':[{'event_at':s.event_at.isoformat(),'available_at':s.available_at.isoformat(),'complete':s.complete,'bids':side(s.bids),'asks':side(s.asks)} for s in self.snapshots]}

def parse_depth(raw,timestamp):
    d=_shape(raw,{'tick','quantity_unit','price_basis','snapshots'},'declared L2 depth')
    if d['quantity_unit']!='quantity' or d['price_basis']!=BASIS or type(d['snapshots']) is not list or len(d['snapshots'])>MAX_SNAPSHOTS:raise ValueError('exact same BBO price basis and actual depth quantities required')
    def side(x):
        if type(x) is not list or not 1<=len(x)<=MAX_LEVELS:raise ValueError('bounded depth side')
        return tuple(Level(_parse_decimal(v['price']),_parse_decimal(v['quantity'])) for v in (_shape(y,{'price','quantity'},'depth level') for y in x))
    snapshots=[]
    for row in d['snapshots']:
        s=_shape(row,{'event_at','available_at','complete','bids','asks'},'depth snapshot')
        snapshots.append(Snapshot(timestamp(s['event_at']),timestamp(s['available_at']),s['complete'],side(s['bids']),side(s['asks'])))
    return Depth(_parse_decimal(d['tick']),tuple(snapshots))

def metric(snapshots,quotes,quote_events,cutoff,n,max_age):
    """Latest causally visible snapshot in the current session; no older proxy
    after incomplete/contradictory visible evidence. Require co-timestamp BBO
    from the same pinned stream and matching actual best-level quantities.
    """
    cut=_utc(cutoff)
    eligible=[s for s in snapshots if s.available_at<=cut]
    if not eligible:return None,0,'depth_unavailable',None,None
    s=eligible[-1]
    if cut-s.event_at>timedelta(seconds=max_age):return None,0,'depth_stale',s.event_at,s.available_at
    if not s.complete or min(len(s.bids),len(s.asks))<n:return None,0,'depth_top_levels_incomplete',s.event_at,s.available_at
    j=bisect_left(quote_events,s.event_at)
    if j==len(quote_events) or quote_events[j]!=s.event_at or quotes[j].available_at>cut:return None,0,'depth_comparable_bbo_unavailable',s.event_at,s.available_at
    q=quotes[j];known=max(s.available_at,q.available_at)
    if q.bid_size is None or q.ask_size is None:return None,0,'depth_comparable_bbo_quantity_unavailable',s.event_at,known
    if (q.bid,q.ask,q.bid_size,q.ask_size)!=(s.bids[0].price,s.asks[0].price,s.bids[0].quantity,s.asks[0].quantity):return None,0,'depth_comparable_bbo_contradiction',s.event_at,known
    with localcontext(_decimal_context()):
        bid=sum((l.quantity for l in s.bids[:n]),D(0));ask=sum((l.quantity for l in s.asks[:n]),D(0))
        return (bid-ask)/(bid+ask),2*n,None,s.event_at,known
