"""Owner-scoped point-in-time manual instrument inputs; internal engine only."""
from dataclasses import dataclass
from datetime import datetime,timedelta
from decimal import Decimal,localcontext
from uuid import UUID
from app.strategy_lab.core import _utc,_decimal_context
from app.strategy_lab.filter_pipeline import Verdict

MAX_MANUAL_ROWS=1024
MAX_AGE=366*86400
def _key(v):
    if type(v) is not str or not 1<=len(v)<=128 or not v.strip() or any(ord(c)<32 for c in v):
        raise ValueError('invalid manual field identity')

def _number(v):
    if type(v) is not Decimal or not v.is_finite() or v.adjusted()>18 or v.as_tuple().exponent< -12 or len(v.as_tuple().digits)>31:
        raise ValueError('bounded manual decimal required')

@dataclass(frozen=True,slots=True)
class ManualField:
    source:str
    instrument:str
    schema:str
    field:str
    field_type:str
    unit:str
    def __post_init__(self):
        for v in (self.source,self.instrument,self.schema,self.field,self.unit):_key(v)
        if self.field_type!='decimal':raise ValueError('only decimal manual fields enabled')

@dataclass(frozen=True,slots=True)
class ManualObservation:
    owner:UUID
    field:ManualField
    revision:int
    observation_id:str
    reference_at:datetime
    publication_at:datetime
    recorded_at:datetime
    quality:str
    value:Decimal|None
    def __post_init__(self):
        if type(self.owner) is not UUID or type(self.field) is not ManualField or type(self.revision) is not int or not 1<=self.revision<=10**9:
            raise ValueError('typed manual observation required')
        _key(self.observation_id)
        for k in ('reference_at','publication_at','recorded_at'):object.__setattr__(self,k,_utc(getattr(self,k)))
        if not self.reference_at<=self.publication_at<=self.recorded_at:raise ValueError('invalid manual chronology')
        if self.quality not in ('accepted','unverified','rejected'):raise ValueError('invalid manual quality')
        if self.value is not None:_number(self.value)

@dataclass(frozen=True,slots=True)
class ManualCondition:
    stage_index:int
    field:ManualField
    selector:str
    operator:str
    threshold:Decimal
    max_age_seconds:int
    def __post_init__(self):
        if type(self.stage_index) is not int or not 0<=self.stage_index<6 or type(self.field) is not ManualField:
            raise ValueError('typed manual stage condition required')
        if self.selector not in ('current','previous','delta') or self.operator not in ('gt','ge','lt','le','eq','ne'):
            raise ValueError('unsupported manual comparison')
        if type(self.max_age_seconds) is not int or not 1<=self.max_age_seconds<=MAX_AGE:
            raise ValueError('bounded manual freshness required')
        _number(self.threshold)

@dataclass(frozen=True,slots=True)
class ManualTrace:
    condition:ManualCondition
    verdict:Verdict
    reason:str
    observation_ids:tuple[str,...]=()
    value:Decimal|None=None

@dataclass(frozen=True,slots=True)
class ManualInputs:
    owner:UUID
    observations:tuple[ManualObservation,...]
    def __post_init__(self):
        if type(self.owner) is not UUID or type(self.observations) is not tuple or len(self.observations)>MAX_MANUAL_ROWS:
            raise ValueError('bounded immutable manual evidence required')
        seen=set();ids=set()
        for x in self.observations:
            if type(x) is not ManualObservation:raise ValueError('typed manual observation required')
            if x.owner!=self.owner:raise ValueError('manual evidence owner mismatch')
            key=(x.field,x.reference_at,x.revision)
            if key in seen or x.observation_id in ids:raise ValueError('ambiguous manual revision')
            seen.add(key);ids.add(x.observation_id)

    def evaluate(self,condition:ManualCondition,cutoff:datetime)->ManualTrace:
        cutoff=_utc(cutoff)
        known={}
        for x in self.observations:
            if x.field!=condition.field or x.publication_at>cutoff or x.recorded_at>cutoff:continue
            old=known.get(x.reference_at)
            if old is None or x.revision>old.revision:known[x.reference_at]=x
        selected=sorted(known.values(),key=lambda x:x.reference_at,reverse=True)[:2]
        ids=tuple(x.observation_id for x in selected)
        def unknown(reason):return ManualTrace(condition,Verdict.UNKNOWN,reason,ids)
        if not selected:return unknown('manual_missing')
        needed=1 if condition.selector=='current' else 2
        if len(selected)<needed:return unknown('manual_history_insufficient')
        # Never skip the current revision, even for previous/delta selectors.
        for x in selected[:needed]:
            if x.quality!='accepted' or x.value is None:return unknown('manual_unusable')
            if cutoff-x.reference_at>timedelta(seconds=condition.max_age_seconds):return unknown('manual_stale')
        with localcontext(_decimal_context()):
            value=selected[0].value if condition.selector=='current' else selected[1].value if condition.selector=='previous' else selected[0].value-selected[1].value
            threshold=condition.threshold
            matched={'gt':value>threshold,'ge':value>=threshold,'lt':value<threshold,'le':value<=threshold,'eq':value==threshold,'ne':value!=threshold}[condition.operator]
        return ManualTrace(condition,Verdict.PASS if matched else Verdict.FAIL,'manual_matched' if matched else 'manual_condition_failed',ids[:needed],value)
