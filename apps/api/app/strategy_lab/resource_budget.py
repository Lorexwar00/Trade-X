"""Bounded request-local work/cache; nothing retained cross request or owner."""
from __future__ import annotations
from dataclasses import dataclass,field
from collections import OrderedDict
from datetime import datetime
import time
from typing import Callable
from uuid import UUID


@dataclass(slots=True)
class WorkBudget:
    max_operations:int
    max_bytes:int
    max_seconds:float
    clock:Callable[[],float]=time.monotonic
    cancelled:Callable[[],bool]=lambda:False
    operations:int=0
    used_bytes:int=0
    _deadline:float=field(init=False)
    def __post_init__(self):
        if type(self.max_operations) is not int or not 1<=self.max_operations<=500_000 or type(self.max_bytes) is not int or not 1<=self.max_bytes<=2_000_000 or not 0<self.max_seconds<=30:
            raise ValueError('invalid work budget')
        self._deadline=self.clock()+self.max_seconds
    def charge(self,operations:int=1,bytes_:int=0):
        if type(operations) is not int or type(bytes_) is not int or operations<0 or bytes_<0:raise ValueError('invalid budget charge')
        if self.cancelled():raise ValueError('work_cancelled')
        if self.clock()>=self._deadline:raise ValueError('work_deadline_exceeded')
        if self.operations+operations>self.max_operations or self.used_bytes+bytes_>self.max_bytes:raise ValueError('work_budget_exceeded')
        self.operations+=operations;self.used_bytes+=bytes_


@dataclass(frozen=True,slots=True)
class CacheScope:
    owner:UUID
    source:str
    source_revision:str
    grant_ref:str
    formula:str
    symbol:str
    interval:int
    def __post_init__(self):
        if type(self.owner) is not UUID or type(self.interval) is not int or self.interval<=0 or any(type(x) is not str or not x or len(x)>256 for x in (self.source,self.source_revision,self.grant_ref,self.formula,self.symbol)):
            raise ValueError('invalid cache scope')


@dataclass(frozen=True,slots=True)
class MetricKey:
    metric:str
    period:int
    as_of:datetime
    expected_end:datetime
    def __post_init__(self):
        if type(self.metric) is not str or not 1<=len(self.metric)<=64 or type(self.period) is not int or not 1<=self.period<=200:
            raise ValueError('invalid metric cache key')
        if any(type(x) is not datetime or x.tzinfo is None or x.utcoffset() is None for x in (self.as_of,self.expected_end)) or self.expected_end>self.as_of:
            raise ValueError('invalid cache cutoff')


class ScopedMetricCache:
    """Only Decimal/None+reason results, bounded TTL and entry count, no raw bars."""
    def __init__(self,scope:CacheScope,*,max_entries:int=96,ttl_seconds:float=5,clock:Callable[[],float]=time.monotonic):
        if type(scope) is not CacheScope or not 1<=max_entries<=256 or not 0<ttl_seconds<=30:raise ValueError('cache bounds')
        self.scope=scope;self.max_entries=max_entries;self.ttl=ttl_seconds;self.clock=clock;self.items=OrderedDict()
    def get_or_compute(self,scope:CacheScope,key:MetricKey,fn):
        if scope!=self.scope or type(key) is not MetricKey:raise ValueError('cache scope or key mismatch')
        now=self.clock()
        cached=self.items.get(key)
        if cached is not None and now<cached[0]:
            self.items.move_to_end(key);return cached[1]
        if cached is not None:del self.items[key]
        value=fn()
        from decimal import Decimal
        if type(value) is not tuple or len(value)!=2 or (value[0] is not None and (type(value[0]) is not Decimal or not value[0].is_finite() or len(value[0].as_tuple().digits)>128 or abs(value[0].as_tuple().exponent)>128)) or (value[1] is not None and (type(value[1]) is not str or len(value[1])>128)):
            raise ValueError('cache raw or unbounded values forbidden')
        self.items[key]=(now+self.ttl,value)
        if len(self.items)>self.max_entries:self.items.popitem(last=False)
        return value
    def clear(self):self.items.clear()
