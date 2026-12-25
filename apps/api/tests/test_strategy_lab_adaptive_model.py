"""G09 actual synthetic model fit, phase isolation and owner ASGI boundary."""
from copy import deepcopy
from dataclasses import replace
from decimal import Decimal as D
from unittest import TestCase
from unittest.mock import patch
from app.main import app
from app.strategy_lab.adaptive_model import offline_study,collect_phase,parse_settings,split,_source
from app.strategy_lab.quant_fixture import make_server_fixture
from app.strategy_lab.quant_spec import parse_quant_spec
from app.strategy_lab.quant_import import parse_retrospective_import
from app.strategy_lab.persistence import content_digest
from asgi_harness import request,response_json
from test_quant_fixture_routes import stored,PRINCIPAL,VERSION,PATH,trusted_write
from test_quant_import import source_fixture
import json

SETTINGS={'train_count':32,'validation_count':12,'oos_count':8,'gap_count':2,'min_validation':8,'min_oos':8,'max_score_shift':'0.2','max_class_shift':'0.25','max_calibration_bias':'0.2','context':None}

def fixture():
    v,strategy=stored();cfg,policy=parse_quant_spec(v.version_id,dict(v.parameters));f,cut=make_server_fixture(cfg,policy);return v,strategy,f,cut

def changed_last_oos(f):
    _,_,_,_,oos=split(f.opportunities,parse_settings(SETTINGS));target=oos[-1].decision_ns+f.config.horizon_seconds*10**9
    assert any(q.stamp.event_ns==target for q in f.quotes)
    q=tuple(replace(x,bid=x.bid*D('0.9'),ask=x.ask*D('0.9')) if x.stamp.event_ns==target else x for x in f.quotes)
    return replace(f,quotes=q)

def post(payload,principal=PRINCIPAL,handler=trusted_write):
 return request(handler,'POST',PATH+'/adaptive-preview',principal=principal,headers={'content-type':'application/json'},body=json.dumps(payload).encode())

class AdaptiveModelTests(TestCase):
 @classmethod
 def setUpClass(cls):cls.version,cls.strategy,cls.f,cls.cut=fixture()
 def test_model_and_pre_oos_seal_deterministic_exact(self):
    r=offline_study(self.version,self.f,self.cut,SETTINGS);self.assertEqual(r,offline_study(self.version,self.f,self.cut,SETTINGS));self.assertTrue(r['oos_opened']);self.assertEqual(r['validation']['status'],'diagnostic_pass');self.assertEqual(r['status'],'INCONCLUSIVE');self.assertIn('model_not_better_than_constant_train_prevalence',r['reasons']);self.assertFalse(r['promotion_eligible']);self.assertFalse(r['persisted']);self.assertFalse(r['real_inference_enabled']);self.assertEqual(r['selection_digest'],content_digest(r['selection_seal']));self.assertEqual(r['model']['model_digest'],content_digest({k:v for k,v in r['model'].items() if k!='model_digest'}));self.assertEqual(r['report_digest'],content_digest({k:v for k,v in r.items() if k!='report_digest'}));self.assertEqual(r['model']['version_hash'],self.version.content_hash);self.assertEqual(r['train']['labeled'],32);self.assertEqual(r['oos']['labeled'],8)
    split_times=r['manifest']['split'];self.assertLess(int(r['model']['completed_through_ns']),int(split_times['validation'][0]));self.assertLess(int(r['validation']['start_ns']),int(split_times['oos'][0]));self.assertEqual(r['model']['algorithm'],'fixed_64_step_L2_gradient_no_rng')
 def test_oos_mutation_never_refits_or_changes_seal(self):
    a=offline_study(self.version,self.f,self.cut,SETTINGS);b=offline_study(self.version,changed_last_oos(self.f),self.cut,SETTINGS)
    self.assertEqual(a['model'],b['model']);self.assertEqual(a['selection_seal'],b['selection_seal']);self.assertEqual(a['selection_digest'],b['selection_digest']);self.assertEqual(a['validation'],b['validation']);self.assertNotEqual(a['original_snapshot_hash'],b['original_snapshot_hash']);self.assertNotEqual(a['oos']['evidence_digest'],b['oos']['evidence_digest']);self.assertFalse(b['promotion_eligible'])
    target=split(self.f.opportunities,parse_settings(SETTINGS))[-1][-1].decision_ns+self.f.config.horizon_seconds*10**9;missing=replace(self.f,quotes=tuple(x for x in self.f.quotes if x.stamp.event_ns!=target));c=offline_study(self.version,missing,self.cut,SETTINGS);self.assertEqual(a['selection_seal'],c['selection_seal']);self.assertEqual(a['model'],c['model']);self.assertIsNone(c['oos']['brier'])
 def test_development_gate_does_not_open_oos_or_bind_unused_data(self):
    s={**SETTINGS,'max_score_shift':'0.000000000001'}
    with patch('app.strategy_lab.adaptive_model.collect_phase',wraps=collect_phase) as collect:
        a=offline_study(self.version,self.f,self.cut,s);self.assertFalse(a['oos_opened']);self.assertIsNone(a['oos']);self.assertIsNone(a['original_snapshot_hash']);self.assertEqual(collect.call_count,2)
    b=offline_study(self.version,changed_last_oos(self.f),self.cut,s);self.assertEqual(a,b);self.assertIn('context_drift_exceeds_limit',a['reasons'])
    target=split(self.f.opportunities,parse_settings(SETTINGS))[-1][-1].decision_ns+self.f.config.horizon_seconds*10**9;missing=replace(self.f,quotes=tuple(x for x in self.f.quotes if x.stamp.event_ns!=target));self.assertEqual(a,offline_study(self.version,missing,self.cut,s))
 def test_context_and_missing_data_fail_closed(self):
    s={**SETTINGS,'context':{'market':'OTHER','timezone':'UTC','session':'synthetic_24h','regime':'synthetic_unclassified','month':1}}
    r=offline_study(self.version,self.f,self.cut,s);self.assertFalse(r['oos_opened']);self.assertEqual(r['train']['context_matched'],0);self.assertIsNone(r['model']);self.assertIn('insufficient_training_labels',r['reasons'])
    s={**SETTINGS,'context':{'market':'SYNTH','timezone':'UTC','session':'synthetic_24h','regime':'synthetic_unclassified','month':1}}
    a=offline_study(self.version,self.f,self.cut,s);self.assertEqual(a['model']['context'],s['context']);self.assertNotEqual(a['selection_digest'],offline_study(self.version,self.f,self.cut,SETTINGS)['selection_digest'])
    r=offline_study(self.version,replace(self.f,quotes=()),self.cut,SETTINGS);self.assertIsNone(r['model']);self.assertFalse(r['oos_opened']);self.assertGreater(r['train']['missing_count'],0)
    for invalid in ({**SETTINGS,'train_count':True},{**SETTINGS,'oos_count':1},{**SETTINGS,'max_class_shift':'2'},{**SETTINGS,'context':{'market':'SYNTH'}}):
        with self.assertRaises(ValueError):parse_settings(invalid)
 def test_low_sample_diagnostic_metrics_null_and_candidate_scope(self):
    from app.strategy_lab.adaptive_model import assess_phase,_stats,_numeric_model,Phase
    from app.strategy_lab.quant_strategy import LabeledSample,EvidenceMode
    cfg=self.f.config;settings=parse_settings(SETTINGS);phase=collect_phase(self.f,self.f.opportunities[:32],self.f.opportunities[34].decision_ns,settings,_source(self.f));baseline=offline_study(self.version,self.f,self.cut,SETTINGS);model=_numeric_model(baseline['model']);stats=_stats(phase.labels)
    insufficient=replace(phase,labels=phase.labels[:2],matched=2,expected=2,missing=())
    report=assess_phase(insufficient,model,stats,8,settings);self.assertEqual(report['status'],'INCONCLUSIVE');self.assertIsNone(report['brier']);self.assertIsNone(report['threshold_diagnostics'])
    # Explicit idealized balanced labels verify positive diagnostic path; no
    # empirical return claim, no live inference and no autonomous promotion.
    rows=tuple(replace(x,score=D('20') if i%2 else D('-20'),gross_return=D('.01') if i%2 else D('-.01')) for i,x in enumerate(phase.labels[:8]))
    good=replace(phase,expected=8,matched=8,labels=rows,missing=());model={**model,'slope_scaled':D('4'),'intercept':D('0')};stats=_stats(rows);report=assess_phase(good,model,stats,8,settings);self.assertEqual(report['status'],'diagnostic_pass');self.assertLess(D(str(report['brier'])),D(str(report['benchmark_brier'])))

 def test_manual_parser_source_is_not_whole_package_identity_in_phase(self):
    cfg,policy,data,as_of=source_fixture();parsed=parse_retrospective_import(data,cfg,policy,now_ns=as_of)
    # Changing a later quote changes raw import ID, not normalized eligible
    # prefix evidence (the legacy parser binds whole package SHA in stamps).
    data2=deepcopy(data);data2['quotes'][-1]['bid']=str(D(data2['quotes'][-1]['bid'])*D('0.99'));parsed2=parse_retrospective_import(data2,cfg,policy,now_ns=as_of)
    self.assertNotEqual(parsed.fixture_id,parsed2.fixture_id);self.assertEqual(_source(parsed),_source(parsed2));ops=parsed.opportunities[:1];cutoff=ops[0].decision_ns+cfg.horizon_seconds*10**9+1
    p1=collect_phase(parsed,ops,cutoff,parse_settings(SETTINGS),_source(parsed));p2=collect_phase(parsed2,ops,cutoff,parse_settings(SETTINGS),_source(parsed2));self.assertEqual(p1,p2)
    with self.assertRaisesRegex(ValueError,'no provider'): _source(replace(parsed,source_kind='provider_download_retrospective'))
 def test_actual_asgi_no_save_scope_rights_and_exact_input(self):
    body={'version_id':str(VERSION),'dataset':None,'settings':SETTINGS};self.assertEqual(post(body,None)[0],401);self.assertEqual(post(body,handler=app)[0],503)
    with patch('app.main._load_strategy_active_only',return_value=self.strategy) as lookup,patch('app.main.save_strategy_run') as save,patch('app.main.save_strategy') as save_version:
        code,h,raw=post(body);self.assertEqual(code,200,raw);doc=response_json(raw);self.assertEqual(doc['manifest']['version_id'],str(VERSION));self.assertFalse(doc['persisted']);self.assertTrue(doc['synthetic']);self.assertFalse(doc['promotion_performed']);self.assertEqual(h['cache-control'],'no-store');lookup.assert_called_with(PRINCIPAL,self.version_id())
        self.assertEqual(post({**body,'labels':[]})[0],400);self.assertEqual(post({**body,'version_id':'44444444-4444-4444-8444-444444444444'})[0],409)
        _,_,data,_=source_fixture();code,h,raw=post({**body,'dataset':data});self.assertEqual(code,200,raw);doc=response_json(raw);self.assertFalse(doc['synthetic']);self.assertFalse(doc['provider_verified']);self.assertFalse(doc['persisted']);self.assertFalse(doc['promotion_eligible'])
        self.assertEqual(post({**body,'dataset':{**data,'rights_to_store':False}})[0],400);self.assertEqual(post({**body,'dataset':{**data,'labels':[]}})[0],400)
        lookup.return_value={**self.strategy,'archived_at':'fixture'};self.assertEqual(post(body)[0],409);lookup.return_value=None;self.assertEqual(post(body)[0],404);save.assert_not_called();save_version.assert_not_called()
 @staticmethod
 def version_id():
    from test_quant_fixture_routes import STRATEGY
    return STRATEGY
