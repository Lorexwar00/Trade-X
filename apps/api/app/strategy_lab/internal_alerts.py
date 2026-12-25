"""Deterministic internal fixture alert plan, no delivery or runtime trigger."""
from dataclasses import dataclass
from datetime import datetime,timedelta
from uuid import UUID
from app.strategy_lab.source_rights import utc,token
from app.strategy_lab.persistence import content_digest,result_payload

@dataclass(frozen=True,slots=True)
class AlertPolicy:
    owner_id:UUID;strategy_id:UUID;version_id:UUID;enabled:bool;candidate_min:int;cooldown_seconds:int;muted_until:datetime|None=None
    def __post_init__(self):
        if any(type(x) is not UUID for x in (self.owner_id,self.strategy_id,self.version_id)) or type(self.enabled) is not bool or type(self.candidate_min) is not int or not 1<=self.candidate_min<=10000 or type(self.cooldown_seconds) is not int or not 60<=self.cooldown_seconds<=86400:raise ValueError('bounded exact alert policy')
        if self.muted_until is not None:object.__setattr__(self,'muted_until',utc(self.muted_until))

@dataclass(frozen=True,slots=True)
class AlertObservation:
    owner_id:UUID;strategy_id:UUID;version_id:UUID;event_id:str;category:str;available_at:datetime;known:bool;accepted_count:int|None
    def __post_init__(self):
        if any(type(x) is not UUID for x in (self.owner_id,self.strategy_id,self.version_id)):raise ValueError('exact owner scope')
        token(self.event_id,128)
        if self.category not in ('candidate','quality_error','job_failed') or type(self.known) is not bool or (self.accepted_count is not None and (type(self.accepted_count) is not int or not 0<=self.accepted_count<=10000)) or self.category!='candidate' and self.accepted_count is not None:raise ValueError('explicit internal alert evidence')
        object.__setattr__(self,'available_at',utc(self.available_at))

def fixture_alerts(policy:AlertPolicy,events:tuple[AlertObservation,...],*,cutoff:datetime)->dict:
    if type(policy) is not AlertPolicy or type(events) is not tuple or len(events)>128 or any(type(x) is not AlertObservation for x in events):raise ValueError('bounded fixture policy/event inputs')
    cut=utc(cutoff);alerts=[];excluded=[];seen=set();latest={}
    # Only the owner's exact allowed scope contributes to the event list; no
    # leak through exclusions, cooldown/dedup or duplicate-conflict handling.
    visible=[x for x in events if (x.owner_id,x.strategy_id,x.version_id)==(policy.owner_id,policy.strategy_id,policy.version_id) and x.available_at<=cut]
    groups={}
    for e in visible:groups.setdefault((e.category,e.event_id),set()).add(e)
    for e in sorted(visible,key=lambda x:(x.available_at,x.category,x.event_id)):
        key=(e.category,e.event_id)
        if key in seen:continue
        seen.add(key)
        reason=None
        if len(groups[key])!=1:reason='conflicting_event_identity'
        elif not policy.enabled:reason='policy_disabled'
        elif policy.muted_until is not None and e.available_at<policy.muted_until:reason='muted'
        elif not e.known or e.category=='candidate' and e.accepted_count is None:reason='unknown_never_triggers'
        elif e.category=='candidate' and e.accepted_count<policy.candidate_min:reason='threshold_not_met'
        elif e.category in latest and e.available_at-latest[e.category]<timedelta(seconds=policy.cooldown_seconds):reason='cooldown'
        if reason:excluded.append({'event_id':e.event_id,'category':e.category,'reason':reason});continue
        latest[e.category]=e.available_at;alerts.append({'event_id':e.event_id,'category':e.category,'available_at':e.available_at,'alert_id':content_digest({'owner':str(policy.owner_id),'strategy':str(policy.strategy_id),'version':str(policy.version_id),'category':e.category,'event_id':e.event_id}),'mode':'synthetic_fixture','delivered_external':False})
    return result_payload({'mode':'synthetic_fixture','alerts':alerts,'excluded':excluded,'persisted':False,'provider_verified':False,'as_observed':False,'actual_alerts_enabled':False})
