"""Durable owner-scoped manual reminder policy revisions; no delivery or execution."""
from datetime import date,time
from typing import Annotated,Any
from uuid import UUID
from zoneinfo import ZoneInfo
from pydantic import Field,StrictBool,StrictInt,model_validator
from app.auth_boundary import AuthenticatedPrincipal
from app.database import StoreUnavailable
from app.strategy_lab.manual_registry import RegistryInput,_call
from app.strategy_lab.manual_alert_preview import ManualAlertPreviewInput,_wall_utc
from app.strategy_lab.timestamp_input import parse_timestamp

MAX_POLICIES=32
ROW_KEYS={'policy_id','operation_id','instrument_id','revision','enabled','anchor_date','cadence_unit','cadence_every','timezone','wall_time','recorded_at'}

def _schedule_fields(schedule:ManualAlertPreviewInput,enabled:bool):
    d=schedule.draft
    try:
        anchor=date.fromisoformat(schedule.anchor_date)
        if (d.cadence_unit=='week' and anchor.isoweekday()!=d.local_weekday or d.cadence_unit in ('month','year') and anchor.day!=d.local_day or d.cadence_unit=='year' and anchor.month!=d.local_month):raise ValueError('recurrence anchor mismatch')
        if enabled:_wall_utc(anchor,time.fromisoformat(d.wall_time),ZoneInfo(d.timezone))
        return anchor,d.cadence_unit,d.cadence_every,d.timezone,d.wall_time
    except (ValueError,OverflowError) as exc:raise ValueError('invalid reminder anchor or wall time') from exc

class ManualAlertPolicyInput(RegistryInput):
    policy_id:UUID
    operation_id:UUID
    expected_revision:Annotated[StrictInt,Field(ge=0,le=64)]
    enabled:StrictBool
    schedule:ManualAlertPreviewInput
    @model_validator(mode='after')
    def validate_anchor(self)->'ManualAlertPolicyInput':
        _schedule_fields(self.schedule,self.enabled)
        return self

def _canonical_uuid(value)->UUID:
    if type(value) is not str:raise ValueError('canonical UUID required')
    x=UUID(value)
    if str(x)!=value:raise ValueError('canonical UUID required')
    return x

def _checked(row:object)->dict:
    try:
        if type(row) is not dict or set(row)!=ROW_KEYS or type(row['revision']) is not int or not 1<=row['revision']<=65 or type(row['enabled']) is not bool or row['revision']==65 and row['enabled']:
            raise ValueError('invalid policy row')
        policy=_canonical_uuid(row['policy_id']);operation=_canonical_uuid(row['operation_id']);instrument=_canonical_uuid(row['instrument_id'])
        if type(row['anchor_date']) is not str:raise ValueError('invalid anchor')
        anchor=date.fromisoformat(row['anchor_date']);unit=row['cadence_unit']
        draft={'target_kind':'manual_instrument','target_id':instrument,'cadence_unit':unit,'cadence_every':row['cadence_every'],'timezone':row['timezone'],'wall_time':row['wall_time'],'local_weekday':anchor.isoweekday() if unit=='week' else None,'local_day':anchor.day if unit in ('month','year') else None,'local_month':anchor.month if unit=='year' else None}
        ManualAlertPolicyInput.model_validate({'policy_id':policy,'operation_id':operation,'expected_revision':row['revision']-1,'enabled':row['enabled'],'schedule':{'draft':draft,'anchor_date':row['anchor_date']}})
        parse_timestamp(row['recorded_at'])
        return row
    except (ValueError,TypeError,KeyError,AttributeError,OverflowError) as exc:raise StoreUnavailable from exc

def save_policy(principal:AuthenticatedPrincipal,payload:dict[str,Any])->dict:
    p=ManualAlertPolicyInput.model_validate(payload);d=p.schedule.draft
    anchor,unit,every,zone,wall=_schedule_fields(p.schedule,p.enabled)
    result=_call(principal,'SELECT trade_x.save_my_manual_alert_policy(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) AS doc',p.policy_id,p.operation_id,d.target_id,p.expected_revision,p.enabled,anchor,unit,every,zone,wall)
    row=_checked(result)
    expected=(str(p.policy_id),str(p.operation_id),str(d.target_id),p.expected_revision+1,p.enabled,anchor.isoformat(),unit,every,zone,wall)
    actual=tuple(row[k] for k in ('policy_id','operation_id','instrument_id','revision','enabled','anchor_date','cadence_unit','cadence_every','timezone','wall_time'))
    if actual!=expected:raise StoreUnavailable
    return row

def list_policies(principal:AuthenticatedPrincipal)->list[dict]:
    result=_call(principal,'SELECT trade_x.list_my_manual_alert_policies(%s,%s) AS doc')
    if type(result) is not list or len(result)>MAX_POLICIES:raise StoreUnavailable
    rows=[_checked(r) for r in result]
    if len({r['policy_id'] for r in rows})!=len(rows) or len({r['operation_id'] for r in rows})!=len(rows):raise StoreUnavailable
    return rows

def policy_flags()->dict:
    return {'policy_storage_enabled':True,'scheduler_enabled':False,'occurrences_enabled':False,'acknowledgements_enabled':False,'dispatch_enabled':False,'actual_alerts_enabled':False}
