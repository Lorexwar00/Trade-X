"""Calendar and point-in-time instrument contracts extending existing fixtures.

Only synthetic or caller-declared calendars are produced; neither permits an
as-observed decision. No provider lookup, holiday claim or fabricated FX.
"""
from __future__ import annotations
from dataclasses import dataclass
from datetime import date,datetime,time,timedelta,timezone
from decimal import Decimal as D
from zoneinfo import ZoneInfo
from typing import Iterable
from app.strategy_lab.markets import MARKETS,INSTRUMENTS,Market,CorporateAction,CorporateActionKind
from app.strategy_lab.source_rights import utc,token
from app.strategy_lab.persistence import content_digest


@dataclass(frozen=True,slots=True)
class WallSession:
    opens:time
    closes:time
    next_day:bool=False
    def __post_init__(self):
        if type(self.opens) is not time or type(self.closes) is not time or self.opens.tzinfo or self.closes.tzinfo or type(self.next_day) is not bool:
            raise ValueError('local wall-clock bounds required')
        if not self.next_day and self.opens>=self.closes or self.next_day and self.closes>self.opens:
            raise ValueError('session must have positive duration at most 24 local hours')


@dataclass(frozen=True,slots=True)
class SessionWindow:
    day:date
    opens:datetime
    closes:datetime
    def __post_init__(self):
        if type(self.day) is not date or not utc(self.opens)<utc(self.closes):raise ValueError('invalid session interval')


def local_utc(day:date,value:time,zone:ZoneInfo)->datetime:
    naive=datetime.combine(day,value)
    a=naive.replace(tzinfo=zone,fold=0);b=naive.replace(tzinfo=zone,fold=1)
    if a.astimezone(timezone.utc).astimezone(zone).replace(tzinfo=None)!=naive:raise ValueError('nonexistent local boundary')
    if a.utcoffset()!=b.utcoffset():raise ValueError('ambiguous local boundary')
    return a.astimezone(timezone.utc)


def fixture_calendar(mic:str,first:date,last:date,*,overrides:dict[date,tuple[WallSession,...]]|None=None)->dict:
    """Generate bounded synthetic windows from the current market registry."""
    market=MARKETS.get(mic)
    if market is None or type(first) is not date or type(last) is not date or not 0<=(last-first).days<=366:
        raise ValueError('unknown fixture or invalid date range')
    special={} if overrides is None else overrides
    if type(special) is not dict or len(special)>366 or any(type(d) is not date or not first<=d<=last or type(x) is not tuple or len(x)>8 or any(type(s) is not WallSession for s in x) for d,x in special.items()):
        raise ValueError('invalid calendar overrides')
    zone=ZoneInfo(market.timezone);days=[];windows=[]
    holiday={x.day for x in market.holiday_fixtures}
    base=tuple(WallSession(x.opens,x.closes) for x in market.sessions)
    for i in range((last-first).days+1):
        day=first+timedelta(days=i)
        sessions=special.get(day,base if day.weekday() in market.weekdays and day not in holiday else ())
        reason='caller_fixture_override' if day in special else 'fixture_regular' if sessions else 'fixture_closed'
        days.append({'day':day.isoformat(),'status':reason})
        for row in sessions:
            start=local_utc(day,row.opens,zone);end=local_utc(day+timedelta(days=int(row.next_day)),row.closes,zone)
            windows.append(SessionWindow(day,start,end))
    windows.sort(key=lambda x:x.opens)
    if any(a.closes>b.opens for a,b in zip(windows,windows[1:])):raise ValueError('overlapping calendar windows')
    if len(windows)>1024:raise ValueError('fixture window limit exceeded')
    doc={'schema':'market-calendar-v2','market':mic,'timezone':market.timezone,'source_id':market.provenance.source_id,
         'synthetic':True,'calendar_verified':False,'as_observed_eligible':False,'days':days,
         'sessions':[{'day':x.day.isoformat(),'open':x.opens.isoformat(),'close':x.closes.isoformat()} for x in windows]}
    return {**doc,'calendar_hash':content_digest(doc)}


@dataclass(frozen=True,slots=True)
class SymbolBinding:
    provider:str;feed:str;mic:str;source_symbol:str;instrument_id:str
    valid_from:datetime;known_at:datetime;valid_until:datetime|None=None
    def __post_init__(self):
        for k in ('provider','feed','mic','source_symbol','instrument_id'):token(getattr(self,k))
        instrument=INSTRUMENTS.get(self.instrument_id)
        if instrument is None or instrument.mic!=self.mic:raise ValueError('instrument MIC mismatch')
        start=utc(self.valid_from);utc(self.known_at)
        if self.valid_until is not None and utc(self.valid_until)<=start:raise ValueError('invalid symbology interval')


def resolve_symbol(bindings:tuple[SymbolBinding,...],provider:str,feed:str,mic:str,symbol:str,*,event:datetime,as_of:datetime):
    event,cutoff=utc(event),utc(as_of)
    if event>cutoff or len(bindings)>1024:return None
    matches=[b for b in bindings if (b.provider,b.feed,b.mic,b.source_symbol)==(provider,feed,mic,symbol)
             and utc(b.known_at)<=cutoff and utc(b.valid_from)<=event and (b.valid_until is None or event<utc(b.valid_until))]
    if len(matches)!=1:return None
    return INSTRUMENTS[matches[0].instrument_id]


@dataclass(frozen=True,slots=True)
class DatedAction:
    instrument_id:str;action:CorporateAction;known_at:datetime
    def __post_init__(self):
        if self.instrument_id not in INSTRUMENTS or type(self.action) is not CorporateAction or self.action not in INSTRUMENTS[self.instrument_id].corporate_actions:
            raise ValueError('only explicit registered fixture corporate actions allowed')
        utc(self.known_at)


def historical_split_factor(rows:tuple[DatedAction,...],instrument_id:str,bar_day:date,*,as_of:datetime)->D|None:
    """Factor for retrospective research only; unknown/late knowledge abstains."""
    if instrument_id not in INSTRUMENTS or len(rows)>128 or type(bar_day) is not date:return None
    cutoff=utc(as_of);instrument=INSTRUMENTS[instrument_id]
    as_of_day=cutoff.astimezone(ZoneInfo(instrument.timezone)).date()
    if bar_day>as_of_day:return None
    needed=[a for a in instrument.corporate_actions if a.kind is CorporateActionKind.SPLIT and bar_day<a.effective_date<=as_of_day]
    factor=D(1)
    for action in needed:
        matches=[r for r in rows if r.instrument_id==instrument_id and r.action==action and utc(r.known_at)<=cutoff]
        if len(matches)!=1:return None
        factor*=action.split_ratio
    return factor


@dataclass(frozen=True,slots=True)
class DeclaredFx:
    base:str;quote:str;rate:D;available_at:datetime;source_id:str
    def __post_init__(self):
        if any(len(x)!=3 or not x.isascii() or not x.isalpha() or x.upper()!=x for x in (self.base,self.quote)) or self.base==self.quote:raise ValueError('invalid fx pair')
        if type(self.rate) is not D or not self.rate.is_finite() or self.rate<=0:raise ValueError('invalid declared rate')
        utc(self.available_at);token(self.source_id)


def fx_rate(rows:tuple[DeclaredFx,...],base:str,quote:str,*,as_of:datetime)->D|None:
    cutoff=utc(as_of)
    if base==quote:return D(1)
    if len(rows)>1024:return None
    eligible=[r for r in rows if r.base==base and r.quote==quote and utc(r.available_at)<=cutoff]
    if not eligible:return None
    last=max(utc(x.available_at) for x in eligible)
    values={r.rate for r in eligible if utc(r.available_at)==last}
    return next(iter(values)) if len(values)==1 else None
