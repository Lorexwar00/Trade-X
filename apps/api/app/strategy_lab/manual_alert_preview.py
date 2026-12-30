"""Owner-scoped manual reminder draft preview; no scheduler or dispatch."""
from datetime import date, datetime, time, timedelta, timezone
from typing import Annotated
from zoneinfo import ZoneInfo
from pydantic import StringConstraints
from app.strategy_lab.manual_registry import RegistryInput, ManualInstrumentAlertDraft
from app.strategy_lab.timestamp_input import parse_timestamp

class ManualAlertPreviewInput(RegistryInput):
    draft: ManualInstrumentAlertDraft
    anchor_date: Annotated[str, StringConstraints(pattern=r'^[0-9]{4}-[0-9]{2}-[0-9]{2}$',min_length=10,max_length=10)]

def _wall_utc(local_day:date,wall:time,zone:ZoneInfo)->datetime:
    naive=datetime.combine(local_day,wall)
    valid=set()
    for fold in (0,1):
        candidate=naive.replace(tzinfo=zone,fold=fold).astimezone(timezone.utc)
        if candidate.astimezone(zone).replace(tzinfo=None)==naive:valid.add(candidate)
    if len(valid)!=1:
        raise ValueError('ambiguous or nonexistent reminder wall time')
    return valid.pop()

def reminder_slots(model:ManualAlertPreviewInput,cutoff:datetime)->tuple[datetime|None,datetime]:
    if type(model) is not ManualAlertPreviewInput or cutoff.tzinfo is None or cutoff.utcoffset() is None:
        raise ValueError('typed reminder draft and UTC instant required')
    d=model.draft
    try:
        anchor=date.fromisoformat(model.anchor_date)
        if (d.cadence_unit=='week' and anchor.isoweekday()!=d.local_weekday or
            d.cadence_unit in ('month','year') and anchor.day!=d.local_day or
            d.cadence_unit=='year' and anchor.month!=d.local_month):
            raise ValueError('anchor date does not match recurrence fields')
        zone=ZoneInfo(d.timezone); wall=time.fromisoformat(d.wall_time)
        cut=cutoff.astimezone(timezone.utc);local=cut.astimezone(zone).date()
        every=d.cadence_every;unit=d.cadence_unit
        def occurrence(n:int)->datetime:
            if unit in ('day','week'):
                day=anchor+timedelta(days=n*every*(7 if unit=='week' else 1))
            elif unit=='month':
                months=anchor.year*12+anchor.month-1+n*every
                y,m=divmod(months,12);day=date(y,m+1,anchor.day)
            else:day=date(anchor.year+n*every,anchor.month,anchor.day)
            return _wall_utc(day,wall,zone)
        if local<anchor:return None,occurrence(0)
        if unit in ('day','week'):
            n=(local-anchor).days//(every*(7 if unit=='week' else 1))
        elif unit=='month':n=((local.year-anchor.year)*12+local.month-anchor.month)//every
        else:n=(local.year-anchor.year)//every
        at=occurrence(n)
        if at>cut:return (occurrence(n-1) if n else None),at
        return at,occurrence(n+1)
    except (ValueError,OverflowError) as exc:
        raise ValueError('invalid reminder anchor or wall time; choose a unique valid local time') from exc

def preview_manual_alert(model:ManualAlertPreviewInput,snapshot:dict)->dict:
    """Snapshot is already validated by the authenticated route, never supplied by caller."""
    if str(model.draft.target_id)!=str(snapshot['instrument']['id']):raise ValueError('target mismatch')
    cutoff=parse_timestamp(snapshot['cutoff']);previous,following=reminder_slots(model,cutoff)
    current=snapshot['current']
    # Stored receipt time is not proof of commit time, freshness, or task completion.
    status='not_due_yet' if previous is None else 'receipt_since_slot' if current is not None and parse_timestamp(current['recorded_at'])>=previous else 'pending_update'
    return {'target_kind':'manual_instrument','target_id':str(model.draft.target_id),'anchor_date':model.anchor_date,'schedule':model.draft.model_dump(mode='json'),'cutoff':cutoff.isoformat(),'previous_due_at':None if previous is None else previous.isoformat(),'next_due_at':following.isoformat(),'status':status,'persisted':False,'dispatch_enabled':False,'actual_alerts_enabled':False}
