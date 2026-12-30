"""Canonical manual workflow candidate, synthetic isolated evaluation only.
This schema is deliberately not a registered/persistable strategy version.
No authoritative registry evidence or commit-visibility proof is accepted.
"""
from dataclasses import dataclass,replace
from datetime import datetime
from decimal import Decimal as D
import re
from uuid import UUID
from app.strategy_lab.advanced_contract import canonical_parameters,parse_version_parameters,_evidence_document
from app.strategy_lab.advanced_pipeline import Evidence,evaluate,MAX_STAGES,MAX_FILTERS
from app.strategy_lab.core import _utc
from app.strategy_lab.filter_pipeline import _shape,_decimal_text
from app.strategy_lab.manual_filter import ManualField,ManualCondition,ManualObservation,ManualInputs,MAX_MANUAL_ROWS
from app.strategy_lab.persistence import content_digest,_check_json_input_size

SCHEMA='manual-workflow-isolated-v1'
VISIBILITY='synthetic_explicit_not_commit'
DECIMAL=re.compile(r'-?(0|[1-9][0-9]{0,18})(\.[0-9]{1,12})?',re.ASCII)
KEY=re.compile(r'[a-z][a-z0-9_]{0,31}',re.ASCII)
HEX=re.compile(r'[0-9a-f]{64}',re.ASCII)

def _uuid(value)->UUID:
    if type(value) is not str:raise ValueError('canonical UUID required')
    parsed=UUID(value)
    if str(parsed)!=value:raise ValueError('canonical UUID required')
    return parsed

def _field_check(field:ManualField):
    if type(field) is not ManualField or field.source!='manual' or field.schema!='manual-fields-v1' or field.field_type!='decimal' or not KEY.fullmatch(field.field) or not 1<=len(field.unit)<=24 or field.unit!=field.unit.strip() or not field.unit.isprintable():
        raise ValueError('canonical manual registry field identity required')
    _uuid(field.instrument)

def _field_doc(f:ManualField)->dict:
    return {'source':f.source,'instrument':f.instrument,'schema':f.schema,'field':f.field,'field_type':f.field_type,'unit':f.unit}

def _condition_doc(c:ManualCondition)->dict:
    return {'stage_index':c.stage_index,'field':_field_doc(c.field),'selector':c.selector,'operator':c.operator,'threshold':_decimal_text(c.threshold),'max_age_seconds':c.max_age_seconds}

def _parse_condition(value)->ManualCondition:
    x=_shape(value,{'stage_index','field','selector','operator','threshold','max_age_seconds'},'manual condition')
    f=_shape(x['field'],{'source','instrument','schema','field','field_type','unit'},'manual field')
    if type(x['threshold']) is not str or not DECIMAL.fullmatch(x['threshold']):raise ValueError('bounded decimal threshold required')
    field=ManualField(**f);_field_check(field)
    return ManualCondition(x['stage_index'],field,x['selector'],x['operator'],D(x['threshold']),x['max_age_seconds'])

@dataclass(frozen=True,slots=True)
class ManualWorkflowCandidate:
    owner:UUID
    strategy_id:UUID
    version_id:UUID
    technical_parameters:tuple[tuple[str,str],...]
    conditions:tuple[ManualCondition,...]
    def __post_init__(self):
        if any(type(x) is not UUID for x in (self.owner,self.strategy_id,self.version_id)) or type(self.technical_parameters) is not tuple or len(self.technical_parameters)!=2 or any(type(x) is not tuple or len(x)!=2 or any(type(y) is not str for y in x) for x in self.technical_parameters):
            raise ValueError('typed immutable version scope required')
        params=dict(self.technical_parameters)
        if self.technical_parameters!=tuple(sorted(canonical_parameters(params).items())):raise ValueError('technical parameters not canonical')
        spec,_=parse_version_parameters(params)
        if spec.mode!='workflow_v1' or type(self.conditions) is not tuple or not 1<=len(self.conditions)<=MAX_STAGES*MAX_FILTERS or any(type(c) is not ManualCondition or c.stage_index>=len(spec.stages) for c in self.conditions):
            raise ValueError('manual gates require bounded sequential workflow')
        if len(set(self.conditions))!=len(self.conditions) or any(sum(c.stage_index==i for c in self.conditions)>MAX_FILTERS for i in range(len(spec.stages))):raise ValueError('duplicate or excessive manual gates')
        for c in self.conditions:_field_check(c.field)
        object.__setattr__(self,'conditions',tuple(replace(c,threshold=D(_decimal_text(c.threshold))) for c in self.conditions))
    def document(self)->dict:
        return {'schema':SCHEMA,'owner_id':str(self.owner),'strategy_id':str(self.strategy_id),'version_id':str(self.version_id),'technical_parameters':dict(self.technical_parameters),'manual_conditions':[_condition_doc(c) for c in self.conditions]}
    @property
    def version_digest(self)->str:return content_digest(self.document())

def parse_manual_candidate(raw:object,*,expected_owner:UUID)->ManualWorkflowCandidate:
    _check_json_input_size(raw,maximum_bytes=65536)
    x=_shape(raw,{'schema','owner_id','strategy_id','version_id','technical_parameters','manual_conditions'},'isolated manual workflow')
    if x['schema']!=SCHEMA or type(expected_owner) is not UUID or _uuid(x['owner_id'])!=expected_owner:raise ValueError('isolated candidate owner or schema mismatch')
    p=_shape(x['technical_parameters'],{'pipeline','simulation'},'technical parameters')
    rows=x['manual_conditions']
    if type(rows) is not list or not 1<=len(rows)<=MAX_STAGES*MAX_FILTERS:raise ValueError('bounded manual gates required')
    return ManualWorkflowCandidate(expected_owner,_uuid(x['strategy_id']),_uuid(x['version_id']),tuple(sorted(canonical_parameters(p).items())),tuple(_parse_condition(c) for c in rows))

@dataclass(frozen=True,slots=True)
class SyntheticVisibleObservation:
    row:ManualObservation
    synthetic_visible_at:datetime
    def __post_init__(self):
        if type(self.row) is not ManualObservation:raise ValueError('typed synthetic field row required')
        _field_check(self.row.field)
        if self.row.value is not None:object.__setattr__(self,'row',replace(self.row,value=D(_decimal_text(self.row.value))))
        object.__setattr__(self,'synthetic_visible_at',_utc(self.synthetic_visible_at))
        if self.synthetic_visible_at<self.row.recorded_at:raise ValueError('synthetic visibility precedes declared receipt')
    def document(self)->dict:
        x=self.row
        return {'owner_id':str(x.owner),'field':_field_doc(x.field),'observation_id':x.observation_id,'revision':x.revision,'reference_at':x.reference_at.isoformat(),'publication_at':x.publication_at.isoformat(),'recorded_at':x.recorded_at.isoformat(),'synthetic_visible_at':self.synthetic_visible_at.isoformat(),'quality':x.quality,'value':None if x.value is None else _decimal_text(x.value)}

@dataclass(frozen=True,slots=True)
class SyntheticManualFixture:
    owner:UUID
    candidate_digest:str
    observations:tuple[SyntheticVisibleObservation,...]
    def __post_init__(self):
        if type(self.owner) is not UUID or type(self.candidate_digest) is not str or not HEX.fullmatch(self.candidate_digest) or type(self.observations) is not tuple or len(self.observations)>MAX_MANUAL_ROWS or any(type(x) is not SyntheticVisibleObservation for x in self.observations):
            raise ValueError('bounded immutable synthetic manual evidence required')
        # Enforces flattened total row cap, owner, unique field/reference/revision and IDs. No truncation.
        ManualInputs(self.owner,tuple(x.row for x in self.observations))
    def document(self)->dict:
        return {'visibility_basis':VISIBILITY,'owner_id':str(self.owner),'candidate_digest':self.candidate_digest,'observations':[x.document() for x in sorted(self.observations,key=lambda x:x.row.observation_id)]}

def evaluate_manual_candidate(candidate:ManualWorkflowCandidate,fixture:SyntheticManualFixture,evidence:Evidence,*,expected_owner:UUID,requested_start:datetime,requested_end:datetime)->dict:
    if type(candidate) is not ManualWorkflowCandidate or type(fixture) is not SyntheticManualFixture or type(expected_owner) is not UUID or candidate.owner!=expected_owner or fixture.owner!=expected_owner or fixture.candidate_digest!=candidate.version_digest:
        raise ValueError('owner or immutable version evidence mismatch')
    if type(evidence) is not Evidence or evidence.kind!='synthetic' or evidence.rights_asserted is not True:raise ValueError('isolated synthetic technical evidence only')
    allowed={c.field for c in candidate.conditions}
    if any(x.row.field not in allowed for x in fixture.observations):raise ValueError('unbound synthetic manual field')
    spec,_=parse_version_parameters(dict(candidate.technical_parameters))
    start,end=_utc(requested_start),_utc(requested_end)
    # Projection ONLY for the synthetic kernel gate: M2 recorded_at becomes
    # hypothetical known-at. Original receipt and visibility stay distinct in digest.
    inputs=ManualInputs(expected_owner,tuple(replace(x.row,recorded_at=x.synthetic_visible_at) for x in fixture.observations))
    result=evaluate(spec,evidence,requested_start=start,requested_end=end,manual_conditions=candidate.conditions,manual_inputs=inputs)
    checks=[{'cutoff':at.isoformat(),'condition':_condition_doc(t.condition),'verdict':t.verdict.value,'reason':t.reason,'observation_ids':list(t.observation_ids),'value':None if t.value is None else _decimal_text(t.value)} for at,t in result['manual_checks']]
    used={oid for check in checks for oid in check['observation_ids']}
    records=[x.document() for x in sorted(fixture.observations,key=lambda x:x.row.observation_id) if x.row.observation_id in used]
    manifest={'schema':'manual-workflow-isolated-run-v1','owner_id':str(expected_owner),'candidate_digest':candidate.version_digest,'provided_manual_digest':content_digest(fixture.document()),'consumed_manual_digest':content_digest({'checks':checks,'observations':records}),'technical_evidence_digest':content_digest(_evidence_document(evidence)),'requested_start':start.isoformat(),'requested_end':end.isoformat(),'decision_digest':content_digest(result['decisions']),'visibility_basis':VISIBILITY,'synthetic':True,'registry_bound':False,'historical_replay_verified':False,'as_observed':False,'persisted':False,'capital_simulation':False,'manual_execution_enabled':False}
    return {'manifest':manifest,'run_digest':content_digest(manifest),'trace':result,'manual_checks':checks}
