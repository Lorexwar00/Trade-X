"""Internal F2 input boundary. Resolve ownership and immutable pins before evaluation.
No persistence, scheduler, alert dispatch, network access or execution.
"""
from dataclasses import dataclass
from datetime import datetime,timedelta
from decimal import Decimal
from typing import Literal
from app.strategy_lab.core import _utc

def _key(value):
    if type(value) is not str or not value.strip() or len(value)>128:
        raise ValueError('bounded nonempty snapshot identity required')

@dataclass(frozen=True,slots=True)
class ExternalSnapshot:
    source:str
    revision:str
    reference_at:datetime
    available_at:datetime
    quality:Literal['accepted','unverified','rejected']
    value:Decimal|None

    def __post_init__(self):
        _key(self.source)
        _key(self.revision)
        for field in ('reference_at','available_at'):
            object.__setattr__(self,field,_utc(getattr(self,field)))
        if self.reference_at>self.available_at or self.quality not in ('accepted','unverified','rejected'):
            raise ValueError('invalid historical availability or quality')
        if self.value is not None and (type(self.value) is not Decimal or not self.value.is_finite()):
            raise ValueError('finite decimal snapshot required')

@dataclass(frozen=True,slots=True)
class SnapshotRequirement:
    stage_index:int
    source:str
    revision:str
    max_age_seconds:int
    snapshot:ExternalSnapshot|None=None

    def __post_init__(self):
        _key(self.source)
        _key(self.revision)
        if type(self.stage_index) is not int or self.stage_index<0:
            raise ValueError('zero-based stage index required')
        if type(self.max_age_seconds) is not int or not 1<=self.max_age_seconds<=366*86400:
            raise ValueError('explicit bounded freshness required')
        if self.snapshot is not None and type(self.snapshot) is not ExternalSnapshot:
            raise ValueError('typed snapshot required')

    def blocked_reason(self,cutoff:datetime)->str|None:
        item=self.snapshot
        cutoff=_utc(cutoff)
        if item is None:return 'snapshot_missing'
        if (item.source,item.revision)!=(self.source,self.revision):return 'snapshot_revision_mismatch'
        if item.available_at>cutoff:return 'snapshot_not_available'
        if item.quality!='accepted' or item.value is None:return 'snapshot_unusable'
        if cutoff-item.reference_at>timedelta(seconds=self.max_age_seconds):return 'snapshot_stale'
        return None
