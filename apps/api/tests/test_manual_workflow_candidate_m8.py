from copy import deepcopy
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal as D
from uuid import UUID
from unittest import TestCase
from app.strategy_lab.advanced_pipeline import Stage,Verdict
from app.strategy_lab.manual_filter import ManualField,MAX_MANUAL_ROWS
from app.strategy_lab.manual_workflow_candidate import (SCHEMA,VISIBILITY,parse_manual_candidate,SyntheticVisibleObservation,SyntheticManualFixture,evaluate_manual_candidate)
from test_manual_filter_m2 import fixture,obs,O,OWNER
from test_strategy_lab_filter_pipeline_bridge import parameters

FIELD=ManualField('manual',str(UUID(int=3)),'manual-fields-v1','net_position','decimal','contracts')

def candidate_doc(spec):
    return {'schema':SCHEMA,'owner_id':str(OWNER),'strategy_id':str(UUID(int=4)),'version_id':str(UUID(int=5)),
            'technical_parameters':{'pipeline':spec.canonical_json(),'simulation':parameters()['simulation']},
            'manual_conditions':[{'stage_index':0,'field':{'source':FIELD.source,'instrument':FIELD.instrument,'schema':FIELD.schema,'field':FIELD.field,'field_type':FIELD.field_type,'unit':FIELD.unit},'selector':'current','operator':'gt','threshold':'0.000','max_age_seconds':30*86400}]}

def wrap(row,visible=None):return SyntheticVisibleObservation(row,visible or row.recorded_at)

def run(c,e,rows,end=5):
    m=SyntheticManualFixture(OWNER,c.version_digest,tuple(rows))
    return evaluate_manual_candidate(c,m,e,expected_owner=OWNER,requested_start=O+timedelta(minutes=1),requested_end=O+timedelta(minutes=end))

class ManualWorkflowM8(TestCase):
 def test_canonical_owner_and_condition_binding(self):
    spec,e=fixture();doc=candidate_doc(spec);c=parse_manual_candidate(doc,expected_owner=OWNER)
    self.assertEqual(c.document()['manual_conditions'][0]['threshold'],'0')
    self.assertEqual(parse_manual_candidate(c.document(),expected_owner=OWNER).version_digest,c.version_digest)
    changed=deepcopy(doc);changed['manual_conditions'][0]['threshold']='1';other=parse_manual_candidate(changed,expected_owner=OWNER)
    self.assertNotEqual(c.version_digest,other.version_digest)
    with self.assertRaises(ValueError):parse_manual_candidate(doc,expected_owner=UUID(int=2))
    with self.assertRaises(ValueError):evaluate_manual_candidate(other,SyntheticManualFixture(OWNER,c.version_digest,()),e,expected_owner=OWNER,requested_start=O+timedelta(minutes=1),requested_end=O+timedelta(minutes=2))
    for key,value in [('instrument','COT'),('schema','v2'),('field','untyped field'),('unit','')]:
        bad=deepcopy(doc);bad['manual_conditions'][0]['field'][key]=value
        with self.subTest(key=key),self.assertRaises(ValueError):parse_manual_candidate(bad,expected_owner=OWNER)
    bad=deepcopy(doc);bad['manual_conditions']=[bad['manual_conditions'][0]|{'threshold':str(k)} for k in range(5)]
    with self.assertRaises(ValueError):parse_manual_candidate(bad,expected_owner=OWNER)
 def test_visibility_distinct_from_receipt_and_digest(self):
    spec,e=fixture();c=parse_manual_candidate(candidate_doc(spec),expected_owner=OWNER)
    x=obs(ref=0,field=FIELD);later=wrap(x,O+timedelta(minutes=2));out=run(c,e,[later],end=3)
    self.assertEqual([d.verdict for d in out['trace']['decisions']],[Verdict.UNKNOWN,Verdict.PASS]);self.assertEqual(out['manual_checks'][0]['observation_ids'],[])
    self.assertEqual(out['manifest']['visibility_basis'],VISIBILITY);self.assertFalse(out['manifest']['historical_replay_verified']);self.assertFalse(out['manifest']['manual_execution_enabled']);self.assertFalse(out['manifest']['registry_bound'])
    early=run(c,e,[wrap(x)],end=3)
    self.assertNotEqual(early['run_digest'],out['run_digest']);self.assertNotEqual(early['manifest']['provided_manual_digest'],out['manifest']['provided_manual_digest'])
    with self.assertRaises(ValueError):wrap(x,O-timedelta(seconds=1))
 def test_future_prefix_invariance_and_consumed_evidence(self):
    spec,e=fixture();c=parse_manual_candidate(candidate_doc(spec),expected_owner=OWNER)
    x=wrap(obs(ref=0,field=FIELD));y=wrap(obs(ref=0,revision=2,id='future',value=0,field=FIELD),O+timedelta(minutes=3))
    before=run(c,e,[x],end=3);with_future=run(c,e,[y,x],end=3)
    self.assertEqual(before['manifest']['decision_digest'],with_future['manifest']['decision_digest']);self.assertEqual(before['manifest']['consumed_manual_digest'],with_future['manifest']['consumed_manual_digest']);self.assertNotEqual(before['run_digest'],with_future['run_digest'])
    self.assertNotIn('future',[oid for check in with_future['manual_checks'] for oid in check['observation_ids']])
 def test_owner_field_real_data_and_cap_fail_closed(self):
    spec,e=fixture();c=parse_manual_candidate(candidate_doc(spec),expected_owner=OWNER);x=wrap(obs(field=FIELD))
    for rows in [(wrap(obs(field=FIELD,owner=UUID(int=2))),),(x,x),(x,)*(MAX_MANUAL_ROWS+1)]:
        with self.assertRaises(ValueError):SyntheticManualFixture(OWNER,c.version_digest,rows)
    with self.assertRaises(ValueError):run(c,e,[wrap(obs(field=replace(FIELD,unit='percent')))])
    with self.assertRaises(ValueError):run(c,replace(e,kind='caller_declared_retrospective'),[x])
 def test_mandatory_order_and_bias_recheck(self):
    spec,e=fixture();spec=replace(spec,stages=(spec.stages[0],Stage(spec.stages[0].group,'strict_next')))
    doc=candidate_doc(spec);c=parse_manual_candidate(doc,expected_owner=OWNER)
    x=wrap(obs(ref=0,field=FIELD));y=wrap(obs(ref=0,revision=2,id='new',value=0,field=FIELD),O+timedelta(minutes=2))
    out=run(c,e,[x,y],end=3);self.assertEqual([d.reason for d in out['trace']['decisions']],['stage_matched_next_decision_only','bias_invalidated']);self.assertEqual(out['trace']['decisions'][1].groups[1].verdict,Verdict.SKIPPED)
    doc['manual_conditions'].append(doc['manual_conditions'][0]|{'threshold':'100'});c=parse_manual_candidate(doc,expected_owner=OWNER)
    fail=run(c,e,[x],end=2);self.assertEqual(fail['trace']['decisions'][0].verdict,Verdict.FAIL);self.assertEqual(fail['trace']['decisions'][0].groups[0].filters[0].verdict,Verdict.SKIPPED)
    missing=run(c,e,[],end=2);self.assertEqual(missing['trace']['decisions'][0].verdict,Verdict.UNKNOWN)
    stale_doc=candidate_doc(spec);stale_doc['manual_conditions'][0]['max_age_seconds']=60;c=parse_manual_candidate(stale_doc,expected_owner=OWNER);stale=run(c,e,[wrap(obs(field=FIELD))],end=2);self.assertEqual(stale['manual_checks'][0]['reason'],'manual_stale')

 def test_canonical_representation_preserves_all_run_digests(self):
    spec,e=fixture();doc=candidate_doc(spec)
    raw=parse_manual_candidate(doc,expected_owner=OWNER)
    canonical=parse_manual_candidate(raw.document(),expected_owner=OWNER)
    row=obs(ref=0,field=FIELD)
    a=run(raw,e,[wrap(replace(row,value=D('10.000')))],end=3)
    b=run(canonical,e,[wrap(replace(row,value=D('10')))],end=3)
    self.assertEqual(a['manifest'],b['manifest'])
    self.assertEqual(a['run_digest'],b['run_digest'])
