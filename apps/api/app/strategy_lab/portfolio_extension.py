"""Optional explicit retrospective FX/maintenance simulation contract.
No broker rates, orders, financial advice or actual margin agreement.
"""
from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime,timedelta
from decimal import Decimal as D
from app.strategy_lab.core import _utc
from app.strategy_lab.filter_pipeline import _shape,_parse_decimal,_decimal_text
from app.strategy_lab.advanced_contract import _timestamp
import re
MAX_FX=128
CCY=re.compile(r'[A-Z]{3}')
TOKEN=re.compile(r'[A-Za-z0-9][A-Za-z0-9.:_/-]{0,63}')
@dataclass(frozen=True,slots=True)
class FXRate:
    base:str;quote:str;source_id:str;event_at:datetime;available_at:datetime;rate:D
    def __post_init__(self):
        if type(self.base) is not str or type(self.quote) is not str or not CCY.fullmatch(self.base) or not CCY.fullmatch(self.quote) or self.base==self.quote or type(self.source_id) is not str or not TOKEN.fullmatch(self.source_id):raise ValueError('explicit direct FX pair/source')
        a,b=_utc(self.event_at),_utc(self.available_at)
        if b<a or type(self.rate) is not D or not self.rate.is_finite() or not D('0.000000000001')<=self.rate<=D('1000000000000') or self.rate.as_tuple().exponent < -12:raise ValueError('bounded positive FX rate and availability')
        object.__setattr__(self,'event_at',a);object.__setattr__(self,'available_at',b)
    def document(self):return {'base':self.base,'quote':self.quote,'source_id':self.source_id,'event_at':self.event_at.isoformat(),'available_at':self.available_at.isoformat(),'rate':_decimal_text(self.rate)}
@dataclass(frozen=True,slots=True)
class Extension:
    source_description:str;fx_max_age_seconds:int;rates:tuple[FXRate,...];maintenance_short_pct:D|None;rights_asserted:bool
    def __post_init__(self):
        if self.rights_asserted is not True or type(self.source_description) is not str or not 1<=len(self.source_description.strip())<=256 or len(self.source_description)>256 or any(ord(x)<32 for x in self.source_description):raise ValueError('declared transient simulation evidence rights required')
        if type(self.fx_max_age_seconds) is not int or not 1<=self.fx_max_age_seconds<=604800 or type(self.rates) is not tuple or len(self.rates)>MAX_FX or any(type(x) is not FXRate for x in self.rates):raise ValueError('bounded declared FX')
        if self.maintenance_short_pct is not None and (type(self.maintenance_short_pct) is not D or not self.maintenance_short_pct.is_finite() or not D('0.01')<=self.maintenance_short_pct<=D(100) or self.maintenance_short_pct.as_tuple().exponent < -12):raise ValueError('maintenance percent bounds')
        if self.maintenance_short_pct is None and not self.rates:raise ValueError('empty portfolio extension')
        sorted_rates=tuple(sorted(self.rates,key=lambda x:(x.base,x.quote,x.event_at,x.available_at,x.source_id,x.rate)))
        if len(set(sorted_rates))!=len(sorted_rates):raise ValueError('duplicate FX row')
        object.__setattr__(self,'rates',sorted_rates)
    def read(self,base,quote,when):
        cut=_utc(when)
        if base==quote:return D(1),None,{'method':'same_currency_identity','base':base,'quote':quote,'rate':'1'}
        eligible=[x for x in self.rates if (x.base,x.quote)==(base,quote) and x.event_at<=cut and x.available_at<=cut]
        if not eligible:return None,'fx_missing_at_cutoff',None
        latest=max(x.event_at for x in eligible);matches=[x for x in eligible if x.event_at==latest]
        if len(matches)!=1:return None,'fx_conflicting_or_duplicate_event',None
        selected=matches[0]
        if cut-latest>timedelta(seconds=self.fx_max_age_seconds):return None,'fx_stale_at_cutoff',None
        return selected.rate,None,{'method':'direct_declared',**selected.document()}
    def document(self):
        return {'schema':'portfolio-research-extension-v1','source_kind':'caller_declared_retrospective','source_description':self.source_description.strip(),'rights_asserted':True,'fx_max_age_seconds':self.fx_max_age_seconds,'rates':[x.document() for x in self.rates],'maintenance_short_pct':None if self.maintenance_short_pct is None else _decimal_text(self.maintenance_short_pct)}
def parse_extension(raw):
    x=_shape(raw,{'schema','source_kind','source_description','rights_asserted','fx_max_age_seconds','rates','maintenance_short_pct'},'optional portfolio extension')
    if x['schema']!='portfolio-research-extension-v1' or x['source_kind']!='caller_declared_retrospective' or type(x['rates']) is not list or len(x['rates'])>MAX_FX:raise ValueError('exact declared extension')
    rates=[]
    for row in x['rates']:
        d=_shape(row,{'base','quote','source_id','event_at','available_at','rate'},'direct FX observation')
        rates.append(FXRate(d['base'],d['quote'],d['source_id'],_timestamp(d['event_at']),_timestamp(d['available_at']),_parse_decimal(d['rate'])))
    return Extension(x['source_description'],x['fx_max_age_seconds'],tuple(rates),None if x['maintenance_short_pct'] is None else _parse_decimal(x['maintenance_short_pct']),x['rights_asserted'])
