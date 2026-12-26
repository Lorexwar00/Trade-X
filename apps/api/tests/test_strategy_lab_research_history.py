"""Pure derived report and pre-OOS registration checks."""
from unittest import TestCase
from unittest.mock import patch
from app.strategy_lab.research_history import summarize,ns
from app.strategy_lab.adaptive_model import offline_study
from app.strategy_lab.research_study import research_study
from app.strategy_lab.persistence import content_digest,result_payload,canonical_json
from test_strategy_lab_research_study import study_input,grid,run
from test_strategy_lab_portfolio_simulation import policy
from test_strategy_lab_adaptive_model import fixture,SETTINGS

class DerivedResearchTests(TestCase):
 def test_study_registers_seal_before_oos_and_preserves_transient_bytes(self):
    a,raw,c=study_input(optimizer=grid());baseline=run(a,raw,c);seen=[]
    def register(d,start,end):seen.append((d,ns(start),ns(end)))
    got=research_study([a.version],raw,result_payload(a.policy),result_payload(policy()),c,register_holdout=register)
    self.assertEqual(got,baseline);self.assertEqual(len(seen),1);self.assertEqual(seen[0][0],got['selection_digest']);self.assertLess(seen[0][1],seen[0][2])
    doc=summarize(a.version,'chronological_study','caller_declared_retrospective',got);self.assertTrue(doc['oos_opened']);self.assertEqual(doc['original_report_digest'],got['result_hash']);self.assertEqual(len(doc['context_rows']),len(got['context_development_matrix']));self.assertTrue(all(x['validation_window'] and x['candidate_hash'] for x in doc['context_rows']));self.assertEqual(doc['lifetime_holdout_freshness'],'not_verified');self.assertFalse(doc['raw_retained']);self.assertNotIn('oos_ledger',doc);self.assertNotIn('equity_series',canonical_json(doc));self.assertNotIn('"fills":',canonical_json(doc));self.assertNotIn('"bars":',canonical_json(doc));self.assertNotIn('"trades":',canonical_json(doc));self.assertNotIn('"quotes":',canonical_json(doc));self.assertEqual(content_digest(doc),content_digest(summarize(a.version,'chronological_study','caller_declared_retrospective',got)))
    with self.assertRaises(ValueError):summarize(a.version,'chronological_study','synthetic',got)
    c['split']['min_closed_trades']=30;seen.clear();got=research_study([a.version],raw,result_payload(a.policy),result_payload(policy()),c,register_holdout=register);self.assertEqual(seen,[]);self.assertFalse(summarize(a.version,'chronological_study','caller_declared_retrospective',got)['oos_opened'])
 def test_reservation_failure_stops_oos_no_lookahead(self):
    a,raw,c=study_input();from app.strategy_lab import research_study as mod
    def fail(*_):raise RuntimeError('fixture registration failure')
    with patch.object(mod,'simulate',wraps=mod.simulate) as sim:
        with self.assertRaises(RuntimeError):research_study([a.version],raw,result_payload(a.policy),result_payload(policy()),c,register_holdout=fail)
        self.assertEqual(sim.call_count,4)
 def test_model_projection_exact_hash_and_no_samples(self):
    v,_,f,cut=fixture();base=offline_study(v,f,cut,SETTINGS);seen=[];got=offline_study(v,f,cut,SETTINGS,register_holdout=lambda *x:seen.append(x));self.assertEqual(got,base);self.assertEqual(len(seen),1);self.assertEqual(seen[0][0],got['selection_digest']);doc=summarize(v,'offline_model','synthetic',got);m=doc['model'];self.assertEqual(m['model_digest'],content_digest({k:z for k,z in m.items() if k!='model_digest'}));self.assertEqual(doc['original_report_digest'],got['report_digest']);self.assertNotIn('missing',doc['train_metrics']);self.assertNotIn('contexts',doc['train_metrics']);self.assertFalse(doc['as_observed']);self.assertFalse(doc['promotion_performed']);self.assertFalse(doc['provider_verified'])
 def test_actual_save_route_requires_authority_registers_and_projects_server_only(self):
    from app.main import app
    from test_strategy_lab_capital_bridge import detail,summary
    from test_strategy_lab_filter_pipeline_bridge import post,PATH,PRINCIPAL
    from asgi_harness import response_json
    a,raw,c=study_input();path=PATH+'/'+a.version.strategy_id+'/research-history';payload={'kind':'chronological_study','expected_revision':1,'rights_to_store_derived':True,'input':{'version_ids':[a.version.version_id],'dataset':raw,'leg_policy':result_payload(a.policy),'portfolio_policy':result_payload(policy()),'config':c}}
    seen=[]
    def reserve(*args):seen.append('registered');return {'finalized':False}
    def record(*args):
        seen.append('recorded');digest,doc=args[-2:];self.assertEqual(digest,content_digest(doc));self.assertNotIn('oos_ledger',doc);self.assertEqual(doc['source_kind'],'caller_declared_retrospective');return {'id':str(args[4]),'strategy_id':doc['strategy_id'],'version_id':doc['version_id'],'version_hash':doc['version_hash'],'kind':doc['kind'],'source_kind':doc['source_kind'],'summary_digest':digest,'summary':doc}
    with patch('app.main.get_derived_research_record',return_value=None) as get,patch('app.main.load_strategy_detail',return_value={**summary(a.version),'revision':1}),patch('app.main.load_strategy_version_detail',return_value=detail(a.version)),patch('app.main.reserve_research_holdout',side_effect=reserve) as reserve_call,patch('app.main.record_derived_research',side_effect=record) as record_call:
        self.assertEqual(post(path,payload,principal=None)[0],401);self.assertEqual(post(path,payload,handler=app)[0],503);self.assertEqual(post(path,{**payload,'rights_to_store_derived':False})[0],400);get.assert_not_called();reserve_call.assert_not_called();record_call.assert_not_called()
        self.assertEqual(post(path,{**payload,'result':{'fake':True}})[0],400)
        self.assertEqual(post(path,{**payload,'expected_revision':2})[0],412);reserve_call.assert_not_called();record_call.assert_not_called()
        code,h,body=post(path,payload);self.assertEqual(code,201,body);self.assertEqual(h['cache-control'],'no-store');self.assertEqual(seen,['registered','recorded']);self.assertTrue(response_json(body)['record']['summary']['oos_opened'])
 
 def test_retained_metrics_nested_shape_and_read_tamper(self):
    from copy import deepcopy
    from pathlib import Path
    from app.strategy_lab.research_history import SHAPES,validate_shape
    from app.main import _verified_research_record
    from app.database import StoreUnavailable
    from uuid import uuid4
    a,raw,c=study_input(optimizer=grid());c['diagnostics']={'periods_per_year':525600,'adverse_open_gap_bps':'50','delay_expected_opens':1};r=run(a,raw,c);doc=summarize(a.version,'chronological_study','caller_declared_retrospective',r)
    o=doc['oos_metrics'];self.assertEqual(o['return_pct'],'1.0800');self.assertEqual(o['win_rate_pct'],'100');self.assertEqual(o['expectancy_cash'],r['oos']['expectancy_cash']);self.assertEqual(o['currency'],'USD');self.assertEqual(o['reasons'],r['oos']['reasons']);self.assertEqual(o['flat_cycles'],r['oos']['flat_cycles']);self.assertEqual(doc['diagnostics_oos']['metrics'],r['diagnostics_oos']['metrics']);self.assertNotIn('signal_trace',canonical_json(doc))
    self.assertTrue(validate_shape(doc,SHAPES['chronological_study']))
    for change in (lambda x:x['scope'].update(bars=[1]),lambda x:x['context_rows'][0].update(net_cash=[1]),lambda x:x.update(calendar_verified=True),lambda x:x.update(lifetime_holdout_freshness='verified'),lambda x:x['oos_metrics'].update(win_rate_pct=True),lambda x:x['selected_candidate_spec'].update(parameters={'raw':[1]})):
        y=deepcopy(doc);change(y);self.assertFalse(validate_shape(y,SHAPES['chronological_study']))
    identifier=uuid4();record={'id':str(identifier),'strategy_id':a.version.strategy_id,'version_id':a.version.version_id,'version_hash':a.version.content_hash,'kind':doc['kind'],'source_kind':doc['source_kind'],'summary_digest':content_digest(doc),'summary':doc}
    self.assertEqual(_verified_research_record(record,a.version.strategy_id,identifier),record)
    bad=deepcopy(record);bad['summary']['oos_metrics']['return_pct']='9';self.assertRaises(StoreUnavailable,_verified_research_record,bad,a.version.strategy_id,identifier)
    self.assertEqual(doc['scope_digest'],content_digest(doc['scope']))
    bad=deepcopy(record);bad['summary']['scope']['leg_policy_digest']='0'*64;bad['summary_digest']=content_digest(bad['summary']);self.assertTrue(validate_shape(bad['summary'],SHAPES['chronological_study']));self.assertRaises(StoreUnavailable,_verified_research_record,bad,a.version.strategy_id,identifier)
    v,_,f,cut=fixture();model=summarize(v,'offline_model','synthetic',offline_study(v,f,cut,SETTINGS));self.assertEqual(model['scope_digest'],content_digest(model['scope']));self.assertEqual(model['scope']['settings_digest'],content_digest(model['selection_settings']))
    rid=uuid4();model_record={'id':str(rid),'strategy_id':v.strategy_id,'version_id':v.version_id,'version_hash':v.content_hash,'kind':model['kind'],'source_kind':model['source_kind'],'summary_digest':content_digest(model),'summary':model};self.assertEqual(_verified_research_record(model_record,v.strategy_id,rid),model_record)
    model_record['summary']['selection_settings']['max_score_shift']='0.3';model_record['summary_digest']=content_digest(model_record['summary']);self.assertRaises(StoreUnavailable,_verified_research_record,model_record,v.strategy_id,rid)

    # Exact same nested schema in migration and app, not divergent allowlists.
    sql=(Path(__file__).resolve().parents[1]/'migrations/0015_derived_research_history.sql').read_text()
    for name,tag in (('chronological_study','chron'),('offline_model','model')):self.assertIn('$'+tag+'$'+canonical_json(SHAPES[name])+'$'+tag+'$',sql)
