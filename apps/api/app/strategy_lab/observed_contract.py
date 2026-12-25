"""Dormant capture metadata contract, not a collector or a provider grant.
No runtime code can construct trusted authority from an owner/client POST.
Fixture exercises never become observed evidence or authorize a worker.
"""
from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime,timedelta
from uuid import UUID
import re
from app.strategy_lab.source_rights import utc,token
from app.strategy_lab.persistence import content_digest,result_payload

SCHEMA='observed-capture-metadata-v1';MAX_RECORDS=4096

def _hash(s):
    if type(s) is not str or re.fullmatch(r'[0-9a-f]{64}',s) is None:raise ValueError('canonical content digest required')
    return s

@dataclass(frozen=True,slots=True)
class CaptureScope:
    owner_id:UUID;strategy_id:UUID;version_id:UUID;version_hash:str;source_id:str;feed_id:str;instrument_id:str;market:str;session_key:str;event_kind:str
    def __post_init__(self):
        if any(type(x) is not UUID for x in (self.owner_id,self.strategy_id,self.version_id)):raise ValueError('trusted scoped identity required')
        _hash(self.version_hash)
        for k in ('source_id','feed_id','instrument_id','market','session_key'):token(getattr(self,k),160)
        if self.event_kind not in ('bar','trade','quote'):raise ValueError('explicit normalized event kind required')

@dataclass(frozen=True,slots=True)
class CaptureGrant:
    scope:CaptureScope;rights_reference:str;capture_reference:str;clock_reference:str;calendar_reference:str;rights_valid_from:datetime;rights_until:datetime;storage_until:datetime;consented_at:datetime;consent_until:datetime
    enabled:bool;compute_verified:bool;raw_verified:bool;permanent_derived_verified:bool;backup_policy_verified:bool;max_receive_seconds:int
    def __post_init__(self):
        if type(self.scope) is not CaptureScope:raise ValueError('explicit capture scope required')
        for k in ('rights_reference','capture_reference','clock_reference','calendar_reference'):token(getattr(self,k),160)
        for k in ('rights_valid_from','rights_until','storage_until','consented_at','consent_until'):object.__setattr__(self,k,utc(getattr(self,k)))
        if not self.rights_valid_from<min(self.rights_until,self.storage_until) or not self.consented_at<self.consent_until<=self.consented_at+timedelta(days=30):raise ValueError('bounded grant/consent validity required')
        if any(type(getattr(self,k)) is not bool for k in ('enabled','compute_verified','raw_verified','permanent_derived_verified','backup_policy_verified')):raise ValueError('explicit trusted grant rights required')
        if type(self.max_receive_seconds) is not int or not 1<=self.max_receive_seconds<=300:raise ValueError('bounded receive lag required')

@dataclass(frozen=True,slots=True)
class CaptureEvent:
    sequence:int;event_at:datetime;received_at:datetime;available_at:datetime;normalized_digest:str
    def __post_init__(self):
        if type(self.sequence) is not int or not 1<=self.sequence<=2**63-1:raise ValueError('positive monotonic sequence required')
        _hash(self.normalized_digest)
        for k in ('event_at','received_at','available_at'):object.__setattr__(self,k,utc(getattr(self,k)))

@dataclass(frozen=True,slots=True)
class CaptureEnvelope:
    scope:CaptureScope;mode:str;window_start:datetime;window_end:datetime;observed_through:datetime;captured_at:datetime;retention_until:datetime
    first_sequence:int;watermark_sequence:int;records:tuple[CaptureEvent,...];snapshot_digest:str
    def __post_init__(self):
        if type(self.scope) is not CaptureScope or self.mode not in ('synthetic_contract_fixture','as_observed_metadata') or type(self.records) is not tuple or not 1<=len(self.records)<=MAX_RECORDS or any(type(e) is not CaptureEvent for e in self.records):raise ValueError('bounded capture metadata envelope required')
        if any(type(x) is not int or x<1 or x>2**63-1 for x in (self.first_sequence,self.watermark_sequence)):raise ValueError('explicit sequence and watermark required')
        for k in ('window_start','window_end','observed_through','captured_at','retention_until'):object.__setattr__(self,k,utc(getattr(self,k)))
        _hash(self.snapshot_digest)
    def document(self):
        return {'schema':SCHEMA,'scope':{k:str(getattr(self.scope,k)) if type(getattr(self.scope,k)) is UUID else getattr(self.scope,k) for k in self.scope.__dataclass_fields__},'mode':self.mode,'window_start':self.window_start,'window_end':self.window_end,'observed_through':self.observed_through,'captured_at':self.captured_at,'retention_until':self.retention_until,'first_sequence':self.first_sequence,'watermark_sequence':self.watermark_sequence,'records':self.records}


def assess_capture(envelope:CaptureEnvelope,grant:CaptureGrant|None,*,owner_id:UUID,active_version_id:UUID,active_version_hash:str,now:datetime)->dict:
    """Strict metadata coherence, not verification of provenance or market payload.
    Raw event payload digests are references only; no payload capture, no live
    call, no grant provisioning, no executable observed family registration.
    """
    if type(envelope) is not CaptureEnvelope or type(owner_id) is not UUID or type(active_version_id) is not UUID:raise ValueError('typed metadata/owner/version required')
    _hash(active_version_hash);cut=utc(now);e=envelope;reasons=[]
    if (e.scope.owner_id,e.scope.version_id,e.scope.version_hash)!=(owner_id,active_version_id,active_version_hash):reasons.append('owner_or_active_version_scope_mismatch')
    if not e.window_start<e.window_end<=e.observed_through<=e.captured_at<=cut<e.retention_until:reasons.append('window_watermark_capture_or_retention_invalid')
    if e.snapshot_digest!=content_digest(e.document()):reasons.append('snapshot_metadata_digest_mismatch')
    expected=e.first_sequence
    for r in e.records:
        in_window=e.window_start<r.event_at<=e.window_end if e.scope.event_kind=='bar' else e.window_start<=r.event_at<e.window_end
        if r.sequence!=expected or not in_window or not r.event_at<=r.received_at<=r.available_at<=e.captured_at:
            reasons.append('sequence_gap_duplicate_late_or_future');break
        expected+=1
    if e.watermark_sequence!=expected-1:reasons.append('watermark_sequence_mismatch')
    if any(a.event_at>b.event_at or a.received_at>b.received_at or a.available_at>b.available_at for a,b in zip(e.records,e.records[1:])):reasons.append('receipt_or_availability_regression')
    if type(grant) is not CaptureGrant:reasons.append('trusted_source_grant_absent')
    else:
        if grant.scope!=e.scope:reasons.append('exact_grant_scope_mismatch')
        if not (grant.enabled and grant.compute_verified and grant.raw_verified and grant.permanent_derived_verified and grant.backup_policy_verified):reasons.append('verified_compute_storage_derived_or_backup_missing')
        if e.window_start<max(grant.rights_valid_from,grant.consented_at) or not cut<min(grant.rights_until,grant.storage_until,grant.consent_until) or e.retention_until>min(grant.rights_until,grant.storage_until,grant.consent_until):reasons.append('grant_expired_or_retention_exceeds_rights')
        if any(r.received_at-r.event_at>timedelta(seconds=grant.max_receive_seconds) for r in e.records):reasons.append('receive_lag_outside_declared_bound')
    if e.mode=='synthetic_contract_fixture':reasons.append('synthetic_never_observed')
    valid=not any(r not in ('synthetic_never_observed','trusted_source_grant_absent') for r in reasons)
    # Even coherent as-observed metadata must be linked to actual normalized
    # payload, independently verified collector and evaluator before scheduling.
    return result_payload({'schema':SCHEMA,'metadata_coherent':valid,'mode':e.mode,'execution_eligible':False,'verified_observed':False,'persisted':False,'provider_verified':False,'reasons':reasons+['trusted_collector_and_observed_evaluator_not_installed'],'record_count':len(e.records),'window_start':e.window_start,'window_end':e.window_end,'watermark_at':e.observed_through,'latest_available_at':max(r.available_at for r in e.records),'metadata_digest':e.snapshot_digest,'raw_payload_present':False})
