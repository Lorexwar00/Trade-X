"""Versioned recurring opening-range hypothesis; retrospective price-only simulation.
All sessions, contract and bars are caller declarations. No broker, provider,
raw persistence, fills at a signal close, implicit stop, or trading advice.
"""
from __future__ import annotations
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal as D, localcontext
import re
from typing import Mapping, Sequence
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from app.strategy_lab.core import Bar, _decimal_context, _utc

RULE='session_orb_v1'
ENGINE='session-orb-v1'
KEYS=('symbol','bar_minutes','timezone','range_start','range_end','max_entries_per_day','exit_after_bars','direction')
DEFAULTS={'symbol':'NQ','bar_minutes':'5','timezone':'America/Chicago','range_start':'08:30','range_end':'09:00','max_entries_per_day':'1','exit_after_bars':'5','direction':'long'}
BAR_MINUTES=(1,5,15,30,60)
MAX_SESSIONS=16
MAX_BARS=4096
MAX_GRID=4096
SYMBOL=re.compile(r'[A-Z0-9][A-Z0-9._:/-]{0,31}')
DECIMAL=re.compile(r'(?:0|[1-9][0-9]{0,13})(?:\.[0-9]{1,12})?')

def _shape(value, keys):
    if type(value) is not dict or set(value)!=set(keys):raise ValueError('exact recurring ORB fields required')
    return value

def _integer(s,lo,hi):
    if type(s) is not str or re.fullmatch(r'[1-9][0-9]{0,2}',s) is None or not lo<=int(s)<=hi:raise ValueError('bounded integer required')
    return int(s)

def _minute(s):
    if type(s) is not str or re.fullmatch(r'(?:[01][0-9]|2[0-3]):[0-5][0-9]',s) is None:raise ValueError('HH:MM local time required')
    h,m=map(int,s.split(':'));return h*60+m

def _zone(s):
    if type(s) is not str or not 1<=len(s)<=64 or not re.fullmatch(r'[A-Za-z0-9_+/-]+',s):raise ValueError('bounded IANA timezone required')
    try:return ZoneInfo(s)
    except (ZoneInfoNotFoundError,ValueError):raise ValueError('IANA timezone unavailable') from None

def _price(v):
    if type(v) is not str or DECIMAL.fullmatch(v) is None or D(v)<=0:raise ValueError('positive decimal text required')
    return D(v)

def _instant(v):
    if type(v) is not str or not 1<=len(v)<=40:raise ValueError('aware ISO timestamp required')
    return _utc(datetime.fromisoformat(v.replace('Z','+00:00')))

def _day(v):
    if type(v) is not str or re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}',v) is None:raise ValueError('declared local session date required')
    return date.fromisoformat(v)

def _local(day,minute,zone):
    naive=datetime.combine(day,time(minute//60,minute%60));valid=set()
    for fold in (0,1):
        instant=naive.replace(tzinfo=zone,fold=fold).astimezone(timezone.utc)
        if instant.astimezone(zone).replace(tzinfo=None)==naive:valid.add(instant)
    if len(valid)!=1:raise ValueError('ambiguous or nonexistent local boundary')
    return valid.pop()

@dataclass(frozen=True,slots=True)
class SessionOrb:
    symbol:str;bar_minutes:int;timezone:str;range_start:int;range_end:int;max_entries_per_day:int;exit_after_bars:int;direction:str
    def document(self):
        hhmm=lambda x:f'{x//60:02d}:{x%60:02d}'
        return {'symbol':self.symbol,'bar_minutes':str(self.bar_minutes),'timezone':self.timezone,'range_start':hhmm(self.range_start),'range_end':hhmm(self.range_end),'max_entries_per_day':str(self.max_entries_per_day),'exit_after_bars':str(self.exit_after_bars),'direction':self.direction}
    def bounds(self,day):
        zone=_zone(self.timezone);a=_local(day,self.range_start,zone);b=_local(day,self.range_end,zone)
        if b-a!=timedelta(minutes=self.range_end-self.range_start):raise ValueError('DST transition inside opening range')
        return a,b

def parse_parameters(parameters:Mapping[str,str])->SessionOrb:
    if not isinstance(parameters,Mapping) or set(parameters)!=set(KEYS) or any(type(v) is not str for v in parameters.values()):raise ValueError('exact recurring ORB parameters required')
    p=parameters
    if SYMBOL.fullmatch(p['symbol']) is None or p['direction']!='long':raise ValueError('symbol and long-only direction required')
    m=_integer(p['bar_minutes'],1,60);a,b=_minute(p['range_start']),_minute(p['range_end']);_zone(p['timezone'])
    if m not in BAR_MINUTES or not 0<b-a<=480 or (b-a)%m or a%m or b%m:raise ValueError('positive local range aligned to timeframe required')
    return SessionOrb(p['symbol'],m,p['timezone'],a,b,_integer(p['max_entries_per_day'],1,4),_integer(p['exit_after_bars'],1,64),'long')

def canonical_parameters(parameters):return parse_parameters(parameters).document()

@dataclass(frozen=True,slots=True)
class DeclaredSession:
    trading_date:date;opens:datetime;closes:datetime
    def __post_init__(self):
        if type(self.trading_date) is not date or not timedelta(0)<_utc(self.closes)-_utc(self.opens)<=timedelta(hours=36):raise ValueError('bounded declared session required')

@dataclass(frozen=True,slots=True)
class DeclaredContract:
    root_symbol:str;contract_symbol:str;currency:str;tick_size:D;quantity:int;point_value:D;rollover:str
    def document(self):return {'root_symbol':self.root_symbol,'contract_symbol':self.contract_symbol,'currency':self.currency,'tick_size':str(self.tick_size),'quantity':str(self.quantity),'point_value':str(self.point_value),'rollover':self.rollover}

def _contract(raw,spec):
    d=_shape(raw,('root_symbol','contract_symbol','currency','tick_size','quantity','point_value','rollover'))
    if d['root_symbol']!=spec.symbol or type(d['contract_symbol']) is not str or SYMBOL.fullmatch(d['contract_symbol']) is None or d['contract_symbol']==spec.symbol or type(d['currency']) is not str or re.fullmatch(r'[A-Z]{3}',d['currency']) is None or d['rollover']!='single_contract_no_roll':raise ValueError('declare one specific futures contract, currency and no rollover')
    return DeclaredContract(spec.symbol,d['contract_symbol'],d['currency'],_price(d['tick_size']),_integer(d['quantity'],1,999),_price(d['point_value']),d['rollover'])

def parse_dataset(spec,raw):
    d=_shape(raw,('source_kind','source_description','rights_asserted','as_of','instrument','sessions','bars'))
    if d['source_kind']!='caller_declared_retrospective' or d['rights_asserted'] is not True or type(d['source_description']) is not str or not 1<=len(d['source_description'].strip())<=256 or len(d['source_description'])>256 or any(ord(x)<32 for x in d['source_description']):raise ValueError('caller-owned source and rights required')
    contract=_contract(d['instrument'],spec);cut=_instant(d['as_of'])
    if type(d['sessions']) is not list or not 1<=len(d['sessions'])<=MAX_SESSIONS or type(d['bars']) is not list or len(d['bars'])>MAX_BARS:raise ValueError('bounded sessions and bars required')
    sessions=[];bars=[]
    for x in d['sessions']:
        x=_shape(x,('trading_date','open','close'));sessions.append(DeclaredSession(_day(x['trading_date']),_instant(x['open']),_instant(x['close'])))
    for x in d['bars']:
        x=_shape(x,('symbol','start','end','available_at','open','high','low','close'))
        if x['symbol']!=contract.contract_symbol:raise ValueError('contract symbol mismatch')
        bars.append(Bar(x['symbol'],_instant(x['start']),_instant(x['end']),_instant(x['available_at']),*(_price(x[k]) for k in ('open','high','low','close')),None))
    return contract,sessions,bars,cut,d['source_description']

def evaluate(spec:SessionOrb,contract:DeclaredContract,sessions:Sequence[DeclaredSession],bars:Sequence[Bar],*,as_of:datetime):
    """Strict complete-grid simulation. Signals use closed available bars; entry
    and time exit are distinct hypothetical next opens, never a signal close.
    Any missing/late earlier bar makes the first-trigger claim unresolved.
    """
    cut=_utc(as_of);step=timedelta(minutes=spec.bar_minutes)
    sessions=sorted(sessions,key=lambda x:x.opens)
    if not 1<=len(sessions)<=MAX_SESSIONS or len(bars)>MAX_BARS or len({s.trading_date for s in sessions})!=len(sessions) or any(a.closes>b.opens for a,b in zip(sessions,sessions[1:])) or sum((s.closes-s.opens)//step for s in sessions)>MAX_GRID:raise ValueError('duplicate/overlapping or oversized session evidence')
    if contract.root_symbol!=spec.symbol:raise ValueError('contract root differs from strategy')
    by_start={}
    for b in bars:
        if b.symbol!=contract.contract_symbol or b.bar_end-b.bar_start!=step or b.bar_start in by_start:raise ValueError('duplicate, wrong-symbol or wrong-timeframe bar')
        s=next((x for x in sessions if x.opens<=b.bar_start and b.bar_end<=x.closes),None)
        if s is None or (b.bar_start-s.opens)%step:raise ValueError('bar outside declared session grid')
        with localcontext(_decimal_context()):
            if any(p%contract.tick_size for p in (b.open,b.high,b.low,b.close)):raise ValueError('price not aligned to declared tick')
        by_start[b.bar_start]=b
    def seen(t,at):
        b=by_start.get(t);return b if b is not None and b.available_at<=at and b.available_at<=cut else None
    outcomes=[]
    for s in sessions:
        out={'trading_date':s.trading_date.isoformat(),'status':'unknown','reason':None,'range_start':None,'range_end':None,'range_high':None,'range_low':None,'trades':[],'entries':0}
        outcomes.append(out)
        try:a,z=spec.bounds(s.trading_date)
        except ValueError:out['reason']='local_range_ambiguous';continue
        out.update(range_start=a.isoformat(),range_end=z.isoformat())
        if not s.opens<=a<z<s.closes or (a-s.opens)%step:out['reason']='range_outside_declared_session';continue
        if cut<z:out['reason']='range_not_closed_as_of';continue
        opening=[seen(a+i*step,z) for i in range((z-a)//step)]
        if any(b is None for b in opening):out['reason']='range_bar_missing_or_late';continue
        high=max(b.high for b in opening);low=min(b.low for b in opening)
        out.update(range_high=str(high),range_low=str(low))
        t=z;status='complete';reason='no_trigger'
        while t+step<=s.closes and out['entries']<spec.max_entries_per_day:
            if t+step>cut:status='unknown';reason='session_not_complete_as_of';break
            b=seen(t,t+step)
            if b is None:status='unknown';reason='decision_bar_missing_or_late';break
            if b.close<=high:t+=step;continue
            event={'signal_close_at':b.bar_end.isoformat(),'signal_available_at':b.available_at.isoformat(),'signal_close':str(b.close),'entry':None,'exit':None,'held_complete_bars':0,'status':'unresolved','reason':None}
            out['trades'].append(event)
            entry_start=b.bar_end
            if entry_start+step>s.closes:event['reason']='entry_outside_declared_session';status='unknown';reason=event['reason'];break
            # Open is observed retrospectively when its complete raw bar is available.
            # Signal was already available at or before this distinct next opening.
            entry=seen(entry_start,cut)
            if entry is None:event['reason']='next_entry_open_missing_or_unavailable';status='unknown';reason=event['reason'];break
            event['entry']={'at':entry.bar_start.isoformat(),'price':str(entry.open),'evidence_available_at':entry.available_at.isoformat(),'timing':'hypothetical_next_open'};out['entries']+=1
            for i in range(spec.exit_after_bars):
                slot=entry_start+i*step
                if slot+step>s.closes:event['reason']='holding_crosses_declared_session_end';break
                held=seen(slot,slot+step)
                if held is None:event['reason']='holding_bar_missing_or_late';break
                event['held_complete_bars']+=1
            if event['held_complete_bars']!=spec.exit_after_bars:status='unknown';reason=event['reason'];break
            decision=entry_start+spec.exit_after_bars*step;event['exit_decision_at']=decision.isoformat()
            if decision+step>s.closes:event['reason']='timed_exit_next_open_outside_session';status='unknown';reason=event['reason'];break
            exit_bar=seen(decision,cut)
            if exit_bar is None:event['reason']='timed_exit_next_open_missing_or_unavailable';status='unknown';reason=event['reason'];break
            event['exit']={'at':exit_bar.bar_start.isoformat(),'price':str(exit_bar.open),'evidence_available_at':exit_bar.available_at.isoformat(),'timing':'hypothetical_next_open'}
            with localcontext(_decimal_context()):event['gross_price_points']=str(exit_bar.open-entry.open)
            event.update(status='closed',reason='timed_exit');reason='timed_exit'
            # No re-entry from the same bar in which the exit open was used.
            t=exit_bar.bar_end
        if status=='complete' and out['entries']<spec.max_entries_per_day and t<s.closes and t+step>s.closes:status='unknown';reason='partial_final_session_bar'
        if status=='complete' and out['entries']>=spec.max_entries_per_day:reason='daily_entry_limit_reached'
        out.update(status=status,reason=reason)
    return {'sessions':outcomes,'simulation_only':True,'order_execution':False,'persisted':False,'provider_verified':False,'calendar_verified':False,'costs_modeled':False,'stop_targets_modeled':False,'net_pnl_available':False,'rollover_performed':False,'entry_timing':'next_observable_open_after_closed_signal','exit_timing':'next_observable_open_after_N_consecutive_complete_bars','contract':contract.document(),'as_of':cut.isoformat()}

def preview_manual(parameters,raw):
    spec=parse_parameters(parameters);contract,sessions,bars,cut,description=parse_dataset(spec,raw)
    return {**evaluate(spec,contract,sessions,bars,as_of=cut),'valid':True,'synthetic':False,'data_readiness':'retrospective_caller_declared_not_verified','source_description':description,'rights_asserted':True}

def preview_synthetic(parameters):
    spec=parse_parameters(parameters);step=timedelta(minutes=spec.bar_minutes);contract=DeclaredContract(spec.symbol,'DEMO-ONLY','USD',D('0.25'),1,D(1),'single_contract_no_roll')
    # Choose only a deterministic local date with unambiguous exact-duration
    # bounds; never normalize a DST gap/fold into a fictitious session.
    for day in (date(2026,3,10),date(2026,1,6),date(2026,7,6)):
        try:a,z=spec.bounds(day);break
        except ValueError:continue
    else:raise ValueError('no unambiguous synthetic local boundary')
    # Deliberately made-up data and bounded synthetic session; never exchange
    # hours. If hold exceeds the declared session, report unresolved normally.
    count=min((z-a)//step+1+spec.exit_after_bars+2,timedelta(hours=36)//step);end=a+count*step;session=DeclaredSession(day,a,end);bars=[]
    for i in range(count):
        t=a+i*step;op=D(100) if t<z else D(102);high=op+D('0.25');low=op-D('0.25');bars.append(Bar(contract.contract_symbol,t,t+step,t+step,op,high,low,op,None))
    return {**evaluate(spec,contract,[session],bars,as_of=end),'valid':True,'synthetic':True,'data_readiness':'synthetic_only','source_description':'Fixture esplicitamente inventata, non dati NQ/CME.'}
