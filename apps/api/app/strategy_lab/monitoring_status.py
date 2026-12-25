"""Truthful dormant readiness/status. No provider/readiness flag becomes consent."""
from datetime import datetime,timedelta,timezone
from uuid import UUID
from app.strategy_lab.provider_preview import provider_status
from app.strategy_lab.source_rights import source_policy_status
from app.strategy_lab.dormant_scheduler import scheduler_readiness,OBSERVED_EVALUATORS
from app.strategy_lab.observed_contract import CaptureScope,CaptureEvent,CaptureEnvelope,assess_capture
from app.strategy_lab.internal_alerts import AlertPolicy,AlertObservation,fixture_alerts
from app.strategy_lab.persistence import content_digest,result_payload
from dataclasses import replace

def status_document(dashboard:dict|None,environ=None)->dict:
    p=provider_status(environ);readiness=scheduler_readiness(environ,observed_evaluator_installed=bool(OBSERVED_EVALUATORS))
    # Status does not start a worker and no runtime evaluator is registered.
    return {'schema':'forward-monitoring-v1','provider':p,'source_policy':source_policy_status(p),'worker_readiness':{'ready':False,'reasons':list(readiness.reasons)+['no_active_verified_capture_or_scheduler_authorization'],'actual_worker_activity_verified':False},'capture_contract_available':True,'observed_evaluator_installed':False,'live_capture_enabled':False,'continuous_forward_enabled':False,'provider_storage_enabled':False,'external_alert_delivery_enabled':False,'dashboard':dashboard,'draft_installed':dashboard is not None,'reason':'dormant_migration_not_applied' if dashboard is None else 'metadata_only_no_live_activation','retention':{'raw_capture_allowed':False,'raw_backup_allowed':False,'derived_retention_allowed':False,'logical_purge_contract_draft':True,'physical_backup_wal_policy_verified':False},'watchlist_metadata_available':True}

def monitoring_fixture():
    t=datetime(2026,1,1,tzinfo=timezone.utc);at=lambda s:t+timedelta(seconds=s);own=UUID('11111111-1111-4111-8111-111111111111');sid=UUID('22222222-2222-4222-8222-222222222222');vid=UUID('33333333-3333-4333-8333-333333333333');scope=CaptureScope(own,sid,vid,'a'*64,'synthetic-contract','fixture-feed','TEST:FIXTURE','TEST','fixture','quote')
    e=CaptureEnvelope(scope,'synthetic_contract_fixture',at(0),at(60),at(60),at(62),at(100),1,2,(CaptureEvent(1,at(10),at(11),at(12),'b'*64),CaptureEvent(2,at(20),at(21),at(22),'c'*64)),'0'*64);e=replace(e,snapshot_digest=content_digest(e.document()));assessment=assess_capture(e,None,owner_id=own,active_version_id=vid,active_version_hash='a'*64,now=at(65))
    policy=AlertPolicy(own,sid,vid,True,2,60);events=(AlertObservation(own,sid,vid,'fixture-candidate','candidate',at(10),True,2),AlertObservation(own,sid,vid,'fixture-candidate','candidate',at(10),True,2),AlertObservation(own,sid,vid,'fixture-unknown','candidate',at(11),False,None),AlertObservation(own,sid,vid,'fixture-cooldown','candidate',at(12),True,2),AlertObservation(own,sid,vid,'fixture-job','job_failed',at(13),True,None))
    return {'schema':'monitoring-fixture-v1','synthetic':True,'as_observed':False,'persisted':False,'provider_verified':False,'actual_alerts_enabled':False,'assessment':assessment,'alert_plan':fixture_alerts(policy,events,cutoff=at(65))}
