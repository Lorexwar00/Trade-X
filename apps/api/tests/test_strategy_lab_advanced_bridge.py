"""G04B server-entry contract; synthetic/manual, owner-scoped, no persisted runs."""
from copy import deepcopy
from datetime import datetime,timedelta,timezone
import json
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from app.main import app
from app.strategy_lab.core import Rule
from app.strategy_lab.strategy_catalog import catalog_document,lint_version_document
from app.strategy_lab.builder_preview import preview_document
from app.strategy_lab.advanced_contract import preview_manual
from app.strategy_lab.persistence import build_version,version_spec,version_from_record,evaluate_backtest
from asgi_harness import response_json
from test_strategy_lab_filter_pipeline_bridge import post,PATH,PRINCIPAL,STRATEGY,T0,body_for,version as legacy_version


def advanced_template(index=0):
    cat=next(x['advanced_catalog'] for x in catalog_document()['families'] if x['rule']=='filter_pipeline_v2')
    return {'rule':'filter_pipeline_v2','engine_version':'filter-pipeline-v2','parameters':{'pipeline':json.dumps(cat['templates'][index]['pipeline']),'simulation':json.dumps(cat['simulation_defaults'])}}


def simple_spec():
    x=advanced_template();p=json.loads(x['parameters']['pipeline']);p['streams']=[{**p['streams'][0],'interval_seconds':60}];p['stages']=[{'group':{'mode':'all','filters':[{'left':{'stream':'asset','indicator':{'metric':'close','period':1}},'operator':'ge','right':{'kind':'threshold','value':'100'},'negate':False}]},'transition':'start','repeat':1,'window_bars':1,'kind':'positive','max_elapsed_minutes':None}];x['parameters']['pipeline']=json.dumps(p);return x


def manual_dataset(spec=None):
    spec=spec or simple_spec();p=json.loads(spec['parameters']['pipeline']);scope=p['streams'][0];start=datetime(2026,1,1,tzinfo=timezone.utc);rows=[];step=timedelta(seconds=scope['interval_seconds'])
    for i in range(3):
        a=start+i*step;b=a+step;rows.append({'bar_start':a.isoformat(),'bar_end':b.isoformat(),'available_at':(b+(step if i==1 else timedelta())).isoformat(),'open':str(100+i),'high':str(101+i),'low':str(99+i),'close':str(100+i),'volume':100})
    return {'source_kind':'caller_declared_retrospective','source_description':'synthetic fixture declared by tester','rights_asserted':True,'requested_start':(start+step).isoformat(),'requested_end':(start+4*step).isoformat(),'streams':[{'stream':scope,'sessions':[{'open':start.isoformat(),'close':(start+3*step).isoformat()}],'bars':rows,'quotes':[]}]}

class AdvancedBridgeTests(TestCase):
    def test_exact_family_and_version_roundtrip(self):
        x=advanced_template();lint=lint_version_document(x);self.assertTrue(lint['valid'],lint)
        v=build_version(str(STRATEGY),1,x,created_at=T0);self.assertIs(v.rule,Rule.FILTER_PIPELINE_V2)
        row={'version_id':v.version_id,'strategy_id':v.strategy_id,'version_number':1,'version_spec':version_spec(v),'created_at':T0};self.assertEqual(version_from_record(row),v)
        bad=deepcopy(row);bad['version_spec']['content_hash']='0'*64
        with self.assertRaises(ValueError):version_from_record(bad)
        changed=deepcopy(x);p=json.loads(changed['parameters']['pipeline']);p['stages'][0]['group']['filters'][0]['right']['value']='2';changed['parameters']['pipeline']=json.dumps(p);self.assertNotEqual(lint_version_document(changed)['semantic_hash'],lint['semantic_hash'])
        same=deepcopy(x);same['reason']='new version';self.assertEqual(lint_version_document(same)['semantic_hash'],lint['semantic_hash'])
        bad=deepcopy(x);bad['engine_version']='filter-pipeline-v1';self.assertFalse(lint_version_document(bad)['valid'])
        # A v2 version is never reinterpreted as a v1 capital simulator.
        z=body_for(legacy_version())
        with self.assertRaisesRegex(ValueError,'signal preview only'):evaluate_backtest(v,z['manifest'],z['bars'],z['cost_model'])
    def test_scanner_and_forward_capital_paths_fail_closed(self):
        from test_strategy_lab_scanner import AS_OF,MAX_AGE,make_snapshot
        from app.strategy_lab.scanner import scan_universe,ScanReason,ScanOutcome
        from app.strategy_lab.evaluation import evaluate_run
        from dataclasses import replace
        v=build_version(str(STRATEGY),1,simple_spec(),created_at=T0);instrument='XNAS:SYNUS';results=scan_universe((instrument,),(make_snapshot(instrument),),(v,),as_of=AS_OF,max_age=MAX_AGE,allow_synthetic_fixtures=True)
        self.assertEqual(len(results),1);self.assertIs(results[0].reason,ScanReason.FILTER_PIPELINE_NOT_SUPPORTED);self.assertIs(results[0].outcome,ScanOutcome.EXCLUDED)
        lv=legacy_version();body=body_for(lv);manifest,cost,_=evaluate_backtest(lv,body['manifest'],body['bars'],body['cost_model']);m=replace(manifest,strategy_version_id=v.version_id,strategy_version_hash=v.content_hash,run_kind='forward',freeze_at=T0)
        with self.assertRaisesRegex(ValueError,'signal preview only'):evaluate_run(m,v,(),cost,active_version_id=v.version_id)

    def test_actual_synthetic_advanced_route_and_template(self):
        for index in range(2):
            spec=advanced_template(index);self.assertTrue(lint_version_document(spec)['valid'])
            with patch('app.main.save_strategy') as save,patch('app.main.save_strategy_run') as run:
                self.assertEqual(post(PATH+'/builder-preview',spec,principal=None)[0],401)
                self.assertEqual(post(PATH+'/builder-preview',spec,handler=app)[0],503)
                status,headers,raw=post(PATH+'/builder-preview',spec);self.assertEqual(status,200,raw);doc=response_json(raw)
                self.assertEqual(doc,preview_document(spec));
                if index==0:self.assertEqual(doc,json.loads((Path(__file__).resolve().parents[2]/'web/tests/fixtures/advanced-fixtures.json').read_text())['synthetic'])
                self.assertTrue(doc['synthetic']);self.assertFalse(doc['persisted']);self.assertFalse(doc['capital_simulation']);self.assertFalse(doc['as_observed']);self.assertEqual(doc['test_kind'],'signal_trace_only');self.assertEqual(headers['cache-control'],'no-store');self.assertLessEqual(len(doc['decisions']),64);save.assert_not_called();run.assert_not_called()
    def test_manual_actual_route_scope_rights_no_write(self):
        spec=simple_spec();data=manual_dataset(spec);payload={'version':spec,'dataset':data};path=PATH+'/advanced-preview'
        self.assertEqual(post(path,payload,principal=None)[0],401);self.assertEqual(post(path,payload,handler=app)[0],503)
        with patch('app.main.save_strategy') as save,patch('app.main.save_strategy_run') as run:
            status,headers,raw=post(path,payload);self.assertEqual(status,200,raw);doc=response_json(raw);self.assertEqual([x['verdict'] for x in doc['decisions']],['pass','unknown','pass']);self.assertFalse(doc['synthetic']);self.assertFalse(doc['provider_verified']);self.assertFalse(doc['calendar_verified']);self.assertFalse(doc['persisted']);self.assertFalse(doc['capital_simulation']);self.assertEqual(doc['evidence_digest'],preview_manual(spec['parameters'],data)['evidence_digest']);self.assertEqual(headers['cache-control'],'no-store');self.assertEqual(doc['expected_decisions'],3);self.assertTrue(doc['window_outside_declared_calendar']);other=deepcopy(data);other['source_description']='different declared source';self.assertNotEqual(doc['evidence_digest'],preview_manual(spec['parameters'],other)['evidence_digest'])
            for change in (lambda d:d.update(rights_asserted=False),lambda d:d.update(source_kind='provider_download'),lambda d:d['streams'][0]['stream'].update(interval_seconds=60.0),lambda d:d['streams'][0]['stream'].update(currency='EUR'),lambda d:d['streams'][0]['bars'][0].update(close=100),lambda d:d['streams'][0]['bars'].append(deepcopy(d['streams'][0]['bars'][0])),lambda d:d.update(owner_id=str(PRINCIPAL.owner_id))):
                bad=deepcopy(payload);change(bad['dataset']);self.assertEqual(post(path,bad)[0],400)
            save.assert_not_called();run.assert_not_called()
    def test_advanced_manual_d1_declared_calendar(self):
        spec=simple_spec();p=json.loads(spec['parameters']['pipeline']);p['streams'][0].update(interval_seconds=86400,bar_mode='session_day');spec['parameters']['pipeline']=json.dumps(p);data=manual_dataset(spec);d=data['streams'][0];d['sessions']=[{'open':'2026-03-09T13:30:00Z','close':'2026-03-09T17:00:00Z','trading_day':'2026-03-09'},{'open':'2026-03-09T18:00:00Z','close':'2026-03-09T20:00:00Z','trading_day':'2026-03-09'}];d['bars']=[{'bar_start':'2026-03-09T13:30:00Z','bar_end':'2026-03-09T20:00:00Z','available_at':'2026-03-09T20:00:00Z','open':'100','high':'102','low':'99','close':'101','volume':100}];data['requested_start']='2026-03-09T20:00:00Z';data['requested_end']='2026-03-09T20:01:00Z';doc=preview_manual(spec['parameters'],data);self.assertEqual(doc['decisions'][0]['verdict'],'pass');self.assertEqual(len(doc['evidence_digest']),64);self.assertFalse(doc['calendar_verified'])

    def test_trace_explains_threshold_range_negation_cross_and_group(self):
        spec=simple_spec();flow=json.loads(spec['parameters']['pipeline']);g=flow['stages'][0]['group'];left=g['filters'][0]['left']
        g.update(mode='k_of_n',k=2,filters=[{'left':left,'operator':'cross_up','right':{'kind':'threshold','value':'100.5'},'negate':False},{'left':left,'operator':'between','right':{'kind':'threshold','value':'90','upper':'95'},'negate':True}])
        spec['parameters']['pipeline']=json.dumps(flow);data=manual_dataset(spec);data['streams'][0]['bars'][1]['available_at']=data['streams'][0]['bars'][1]['bar_end']
        status,_,raw=post(PATH+'/advanced-preview',{'version':spec,'dataset':data});self.assertEqual(status,200,raw);doc=response_json(raw)
        grp=doc['decisions'][1]['groups'][0];self.assertEqual((grp['mode'],grp['k'],grp['verdict']),('k_of_n',2,'pass'))
        cross,neg=grp['filters'];self.assertEqual(cross['condition'],g['filters'][0]);self.assertEqual(neg['condition'],g['filters'][1]);self.assertEqual(cross['left']['value'],'101');self.assertEqual(cross['previous_left']['value'],'100');self.assertLess(cross['previous_left']['cutoff'],cross['left']['cutoff']);self.assertIsNone(cross['right']);self.assertEqual(neg['verdict'],'pass')
        self.assertEqual(doc['decisions'][0]['groups'][0]['filters'][0]['condition'],g['filters'][0])
        self.assertEqual(doc['decisions'][2]['groups'][0]['filters'][1]['condition'],g['filters'][1]);self.assertEqual(doc['decisions'][2]['groups'][0]['filters'][1]['verdict'],'skipped')
    def test_trace_explains_cross_series_and_prior_match_reset(self):
        spec=simple_spec();flow=json.loads(spec['parameters']['pipeline']);stage=flow['stages'][0];left=stage['group']['filters'][0]['left'];basis={**flow['streams'][0],'id':'basis','symbol':'REFERENCE'};flow['streams'].append(basis)
        stage['group']['filters']=[{'left':left,'operator':'cross_up','right':{'kind':'series','ref':{**left,'stream':'basis'}},'negate':False}]
        spec['parameters']['pipeline']=json.dumps(flow);data=manual_dataset(spec);data['streams'][0]['bars'][1]['available_at']=data['streams'][0]['bars'][1]['bar_end'];reference=deepcopy(data['streams'][0]);reference['stream']=basis
        for b in reference['bars']:b.update(open='100.5',high='101',low='100',close='100.5')
        data['streams'].append(reference);status,_,raw=post(PATH+'/advanced-preview',{'version':spec,'dataset':data});self.assertEqual(status,200,raw);cross=response_json(raw)['decisions'][1]['groups'][0]['filters'][0];self.assertEqual(cross['verdict'],'pass');self.assertEqual(cross['condition']['right']['ref']['stream'],'basis');self.assertEqual(cross['right']['value'],'100.5');self.assertEqual(cross['right']['cutoff'],cross['left']['cutoff']);self.assertEqual(cross['previous_right']['value'],'100.5');self.assertEqual(cross['previous_right']['cutoff'],cross['previous_left']['cutoff'])
        flow['mode']='then';stage['group']['filters']=[{'left':left,'operator':'ge','right':{'kind':'threshold','value':'100'},'negate':False}]
        next_condition={'left':left,'operator':'gt','right':{'kind':'previous_event','ref':left},'negate':False}
        flow['stages'].append({'group':{'mode':'all','filters':[next_condition]},'transition':'strict_next','repeat':1,'window_bars':1,'kind':'positive','max_elapsed_minutes':None})
        reset_condition={'left':left,'operator':'ge','right':{'kind':'threshold','value':'102'},'negate':False};flow['reset']={'mode':'all','filters':[reset_condition]};spec['parameters']['pipeline']=json.dumps(flow)
        status,_,raw=post(PATH+'/advanced-preview',{'version':spec,'dataset':data});self.assertEqual(status,200,raw);doc=response_json(raw);self.assertTrue(doc['reset_configured']);first,match,reset=doc['decisions'];f=match['groups'][1]['filters'][0]
        self.assertEqual(match['verdict'],'pass');self.assertEqual(f['condition'],next_condition);self.assertEqual(f['right']['cutoff'],first['cutoff']);self.assertEqual(f['right']['value'],'100')
        self.assertEqual(reset['reason'],'explicit_reset');self.assertEqual(reset['reset']['verdict'],'pass');self.assertEqual(reset['reset']['mode'],'all');self.assertEqual(reset['reset']['filters'][0]['condition'],reset_condition);self.assertEqual(reset['groups'][0]['verdict'],'skipped')
