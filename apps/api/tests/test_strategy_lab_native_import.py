"""D1 guided candle/quant historical import, no source fetch or observed claim."""
from copy import deepcopy
import json
from unittest import TestCase
from unittest.mock import patch
from app.main import app
from app.strategy_lab.persistence import build_version,version_spec,evaluate_backtest_with_source,backtest_request_hash,content_digest
from app.strategy_lab.manual_import import dry_run,DryRunError
from app.strategy_lab.quant_spec import QUANT_PARAMETERS,QUANT_RULE,QUANT_ENGINE_VERSION
from test_strategy_lab_data_contracts import payload
from test_strategy_lab_filter_pipeline_bridge import post,PATH,PRINCIPAL,STRATEGY,VERSION,T0,OWNER,stored
from test_quant_import import source_fixture
from asgi_harness import response_json


def legacy_setup():
 v=build_version(str(STRATEGY),1,{'rule':'breakout_20_closes','engine_version':'engine-v1','parameters':{'lookback':'2'}},version_id=str(VERSION),created_at=T0)
 raw=payload();raw.update(legacy_scope={'symbol':'TEST','interval_seconds':300,'volume_unit':'quantity'},simulation={'schema':'filter-simulation-v1','market':'TEST','entry_timing':'next_open','trade_spec':{'direction':'long','quantity':'1','stop_distance':'1','target_distance':'2'},'execution_policy':{'spread_bps':'0','max_volume_participation':'1','max_entry_gap_bps':'10000','open_fill_assumption':'quantity_fully_filled'},'cost_model':{'version':'manual-guided-test','buy_slippage_bps':'0','sell_slippage_bps':'0','commission_per_unit':'0','commission_bps':'0'}});return v,raw

class NativeImportTests(TestCase):
 def test_legacy_opt_in_source_binding_and_unchanged_fallback(self):
    v,p=legacy_setup();d=dry_run(OWNER,v,p);self.assertFalse(d['persisted']);self.assertEqual(d['dataset_manifest']['dataset_coverage']['minimum_warmup']['required_prior_bars'],2);x=d['backtest_input'];m,c,result,source=evaluate_backtest_with_source(v,x['manifest'],x['bars'],x['cost_model'],owner_id=OWNER)
    self.assertEqual(source['legacy_import_schema'],'legacy-guided-import-v1');self.assertEqual(source['legacy_scope']['volume_unit'],'quantity');self.assertTrue(source['rights_to_use_and_store_results_asserted']);self.assertFalse(source['provider_verified']);self.assertEqual(source['dataset_coverage'],d['dataset_manifest']['dataset_coverage']);self.assertEqual(result.closed_cycles[0].net_pnl,2)
    from app.strategy_lab.persistence import pipeline_manifest_binding
    bind=pipeline_manifest_binding(m,source,schema='legacy-guided-manifest-v1');self.assertEqual(bind['manifest_digest_schema'],'legacy-guided-manifest-v1');self.assertNotEqual(bind['manifest_hash'],m.manifest_hash)
    legacy={k:z for k,z in x['manifest'].items() if k not in ('legacy_import_schema','legacy_scope','dataset_coverage','market','source_kind','source_description','rights_to_use_and_store_results')};legacy['dataset_revisions']=[]
    ml,_,rl,oldsource=evaluate_backtest_with_source(v,legacy,x['bars'],x['cost_model'],owner_id=OWNER);self.assertIsNone(oldsource);self.assertEqual(rl.closed_cycles,result.closed_cycles)
    self.assertEqual(backtest_request_hash(v,legacy,x['bars'],x['cost_model']),content_digest({'version_hash':v.content_hash,'manifest':legacy,'bars':x['bars'],'cost_model':x['cost_model']}))
    for mutate in (lambda y:y['manifest'].update(rights_to_use_and_store_results=False),lambda y:y['manifest']['legacy_scope'].update(symbol='WRONG'),lambda y:y['manifest']['legacy_scope'].update(volume_unit='unknown_or_ticks'),lambda y:y['manifest']['dataset_coverage'].update(missing_decisions=False),lambda y:y['manifest'].pop('legacy_scope')):
        bad=deepcopy(x);mutate(bad);self.assertRaises(ValueError,evaluate_backtest_with_source,v,bad['manifest'],bad['bars'],bad['cost_model'])
    p['legacy_scope']['volume_unit']='unknown_or_ticks';z=dry_run(OWNER,v,p);self.assertTrue(all(b['volume'] is None for b in z['backtest_input']['bars']));self.assertIn('unknown_volume_masked_not_trade_quantity',z['warnings'])
 def test_legacy_actual_dry_run_and_source_bound_record(self):
    v,p=legacy_setup();path=PATH+'/'+v.strategy_id;row={'strategy_id':v.strategy_id,'version_id':v.version_id,'version_number':1,'content_hash':v.content_hash,'spec':version_spec(v),'created_at':T0};doc={'version_id':v.version_id,'dataset':p}
    with patch('app.main.load_strategy_version_detail',return_value=row),patch('app.main.save_strategy_run') as write:
        self.assertEqual(post(path+'/import-validate',doc,principal=None)[0],401);self.assertEqual(post(path+'/import-validate',doc,handler=app)[0],503)
        code,_,raw=post(path+'/import-validate',doc);self.assertEqual(code,200,raw);x=response_json(raw)['backtest_input'];write.assert_not_called()
        def save(*args):
            manifest,result,provenance=args[-3:];self.assertEqual(manifest['manifest_digest_schema'],'legacy-guided-manifest-v1');self.assertEqual(provenance['legacy_scope']['symbol'],'TEST');self.assertEqual(result['manifest_hash'],manifest['manifest_hash']);self.assertNotIn('bars',manifest);return {'run_id':args[1],'replayed':False}
        write.side_effect=save;code,_,raw=post(path+'/backtests',{'version_id':v.version_id,**x});self.assertEqual(code,201,raw);write.assert_called_once()
 def test_quant_preflight_exact_caller_snapshot_quality_no_persistence(self):
    _,_,data,_=source_fixture();v=build_version(str(STRATEGY),1,{'rule':QUANT_RULE,'engine_version':QUANT_ENGINE_VERSION,'parameters':dict(QUANT_PARAMETERS)},version_id=str(VERSION),created_at=T0);path=PATH+'/'+v.strategy_id+'/quant-import-validate';body={'version_id':v.version_id,'dataset':data,'quantity_units_asserted':True,'bar_volume_unit':'quantity'}
    with patch('app.main._load_strategy_active_only',return_value=stored(v)),patch('app.main.save_strategy_run') as save:
        self.assertEqual(post(path,body,principal=None)[0],401);self.assertEqual(post(path,body,handler=app)[0],503);self.assertEqual(post(path,{**body,'dataset':{**data,'rights_to_store':False}})[0],400);self.assertEqual(post(path,{**body,'dataset':{**data,'provider_verified':True}})[0],400)
        for invalid in ({k:v for k,v in body.items() if k!='quantity_units_asserted'},{**body,'quantity_units_asserted':False},{**body,'quantity_units_asserted':1},{**body,'bar_volume_unit':'lots'},{**body,'bar_volume_unit':'unknown_or_ticks'}):
            self.assertEqual(post(path,invalid)[0],400)
        blank=deepcopy(body);blank['bar_volume_unit']='unknown_or_ticks';blank['dataset']['bars']=[{**b,'volume':None} for b in data['bars']]
        code,_,raw=post(path,blank);self.assertEqual(code,200,raw);self.assertEqual(response_json(raw)['bar_volume_unit'],'unknown_or_ticks');self.assertEqual(response_json(raw)['source_snapshot_sha256'],content_digest(blank['dataset']));save.assert_not_called()
        code,_,raw=post(path,body);self.assertEqual(code,200,raw);out=response_json(raw);self.assertTrue(out['quantity_units_asserted']);self.assertFalse(out['quantity_units_verified']);self.assertEqual(out['bar_volume_unit'],'quantity');self.assertEqual(out['version_hash'],v.content_hash);self.assertEqual(out['source_snapshot_sha256'],content_digest(data));self.assertFalse(out['persisted']);self.assertEqual(out['retention_on_save'],'normalized_caller_snapshot_and_simulated_result');q=out['quality'];self.assertGreater(q['normalized_asset_bars'],0);self.assertEqual(q['scored_opportunities'],1);self.assertLessEqual(q['decision_close_pairs_available'],q['decision_close_pairs_expected']);self.assertFalse(q['execution_verified']);self.assertFalse(q['as_observed']);save.assert_not_called()
        noquote={**data,'quotes':[]};code,_,raw=post(path,{**body,'dataset':noquote});self.assertEqual(code,200,raw);self.assertEqual(response_json(raw)['quality']['scored_cutoffs_with_recent_quote'],0);save.assert_not_called()
