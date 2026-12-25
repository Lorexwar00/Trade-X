from dataclasses import replace
from datetime import datetime,timedelta,timezone
from unittest import TestCase
from uuid import uuid4
from app.strategy_lab.observed_contract import CaptureScope,CaptureGrant,CaptureEvent,CaptureEnvelope,assess_capture
from app.strategy_lab.internal_alerts import AlertPolicy,AlertObservation,fixture_alerts
from app.strategy_lab.persistence import content_digest
T=datetime(2026,1,1,tzinfo=timezone.utc)
def dt(sec):return T+timedelta(seconds=sec)

def fixture():
    sc=CaptureScope(uuid4(),uuid4(),uuid4(),'a'*64,'fixture','feed','XNAS:TEST','XNAS','fixture-session','quote');g=CaptureGrant(sc,'rights-test','capture-test','clock-test','calendar-test',dt(-10),dt(500),dt(400),dt(-1),dt(350),True,True,True,True,True,3)
    e=CaptureEnvelope(sc,'synthetic_contract_fixture',dt(0),dt(60),dt(60),dt(62),dt(100),1,2,(CaptureEvent(1,dt(10),dt(11),dt(12),'b'*64),CaptureEvent(2,dt(20),dt(21),dt(22),'c'*64)),'0'*64);return g,replace(e,snapshot_digest=content_digest(e.document()))
def assess(e,g,**kw):return assess_capture(e,g,owner_id=kw.get('owner_id',e.scope.owner_id),active_version_id=kw.get('active_version_id',e.scope.version_id),active_version_hash=e.scope.version_hash,now=kw.get('now',dt(65)))
def sealed(e):return replace(e,snapshot_digest=content_digest(e.document()))
class ObservedTests(TestCase):
    def test_strict_metadata_never_licenses_or_observed(self):
        g,e=fixture();x=assess(e,g);self.assertTrue(x['metadata_coherent']);self.assertFalse(x['verified_observed']);self.assertFalse(x['execution_eligible']);self.assertIn('synthetic_never_observed',x['reasons']);self.assertFalse(x['raw_payload_present']);self.assertFalse(assess(sealed(replace(e,mode='as_observed_metadata')),g)['execution_eligible'])
        self.assertIn('trusted_source_grant_absent',assess(e,None)['reasons']);self.assertIn('owner_or_active_version_scope_mismatch',assess(e,g,owner_id=uuid4())['reasons']);self.assertIn('owner_or_active_version_scope_mismatch',assess(e,g,active_version_id=uuid4())['reasons'])
    def test_gaps_late_clock_and_hash_fail(self):
        g,e=fixture();bad=replace(e,records=(e.records[0],replace(e.records[1],sequence=3)));self.assertFalse(assess(sealed(bad),g)['metadata_coherent']);self.assertIn('snapshot_metadata_digest_mismatch',assess(bad,g)['reasons'])
        for field,value in [('event_at',dt(61)),('received_at',dt(19)),('available_at',dt(63))]:
            v=sealed(replace(e,records=(e.records[0],replace(e.records[1],**{field:value}))));self.assertFalse(assess(v,g)['metadata_coherent'])
        lag=sealed(replace(e,records=(e.records[0],replace(e.records[1],received_at=dt(25),available_at=dt(25)))));self.assertIn('receive_lag_outside_declared_bound',assess(lag,g)['reasons'])
        self.assertFalse(assess(sealed(replace(e,watermark_sequence=3)),g)['metadata_coherent'])
    def test_revocation_expiration_scope_backup(self):
        g,e=fixture()
        for g2 in (replace(g,enabled=False),replace(g,backup_policy_verified=False),replace(g,compute_verified=False),replace(g,permanent_derived_verified=False),replace(g,consent_until=dt(66)),replace(g,rights_until=dt(64)),replace(g,scope=replace(g.scope,feed_id='other'))):self.assertFalse(assess(e,g2)['metadata_coherent']);self.assertFalse(assess(e,g2)['execution_eligible'])
    def test_fixture_alert_owner_dedup_cooldown_mute_unknown(self):
        g,e=fixture();s=e.scope;p=AlertPolicy(s.owner_id,s.strategy_id,s.version_id,True,2,60);obs=lambda id,at,n,known=True:AlertObservation(s.owner_id,s.strategy_id,s.version_id,id,'candidate',dt(at),known,n)
        a,b,c,d=obs('a',1,3),obs('b',2,3),obs('c',63,None,False),obs('d',65,3);outside=replace(a,owner_id=uuid4());x=fixture_alerts(p,(a,a,b,c,d,outside),cutoff=dt(100));self.assertEqual([x['event_id'] for x in x['alerts']],['a','d']);self.assertEqual([e['reason'] for e in x['excluded']],['cooldown','unknown_never_triggers']);self.assertFalse(x['actual_alerts_enabled']);self.assertEqual(x,fixture_alerts(p,(d,c,b,a,a,outside),cutoff=dt(100)))
        self.assertEqual(fixture_alerts(replace(p,muted_until=dt(70)),(a,d),cutoff=dt(100))['alerts'],[]);self.assertEqual(fixture_alerts(replace(p,enabled=False),(a,d),cutoff=dt(100))['alerts'],[])
