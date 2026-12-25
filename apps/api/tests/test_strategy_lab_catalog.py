"""Contract tests for owner-scoped catalog and non-persisting structural lint."""
from copy import deepcopy
import json
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid5

from app.main import app
from app.strategy_lab.core import Rule
from app.strategy_lab.persistence import build_version,version_spec,version_from_record
from asgi_harness import request,response_json
from test_strategy_lab_filter_pipeline_bridge import PRINCIPAL,PATH,version_input,trusted_write,STRATEGY,T0,post


def validate(payload,principal=PRINCIPAL,handler=trusted_write):
    return request(handler,'POST',PATH+'/validate',principal=principal,
                   headers={'content-type':'application/json'},body=json.dumps(payload).encode())


class CatalogTests(TestCase):
    def test_owner_catalog_exact_supported_families_and_units(self):
        self.assertEqual(request(app,'GET',PATH+'/catalog')[0],401)
        status,headers,raw=request(app,'GET',PATH+'/catalog',principal=PRINCIPAL)
        self.assertEqual(status,200,raw);self.assertEqual(headers['cache-control'],'no-store')
        doc=response_json(raw);self.assertEqual(doc['catalog_schema'],'strategy-catalog-v1')
        self.assertTrue(doc['simulation_only']);self.assertFalse(doc['order_execution'])
        families={x['rule']:x for x in doc['families']}
        self.assertEqual(set(families),{x.value for x in Rule})
        self.assertTrue(all(not x['engine_field_editable'] for x in families.values()))
        self.assertEqual(families['quant_l1_residual_v1']['test_kind'],'quantitative_research')
        pipeline=families['filter_pipeline_v1']['pipeline_catalog'];self.assertEqual(pipeline['execution_mode'],'same_closed_decision')
        self.assertTrue(pipeline['unknown_is_not_false'])
        self.assertEqual(set(pipeline['metrics']),{'close_vs_sma_pct','close_vs_prior_max_close_pct','rsi_wilder','relative_volume'})
        for name,metric in pipeline['metrics'].items():
            self.assertEqual(metric['formula_version'],'filter-pipeline-v1')
            self.assertTrue(metric['cross_requires_previous_cutoff'])
            self.assertEqual(metric['minimum_closed_bars'],'period' if name=='close_vs_sma_pct' else 'period+1')
            self.assertEqual(metric['input_fields'],['volume'] if name=='relative_volume' else ['close'])
        self.assertEqual(pipeline['metrics']['close_vs_prior_max_close_pct']['unit'],pipeline['metrics']['close_vs_sma_pct']['unit'])

    def test_lint_uses_same_canonical_contract_and_never_saves(self):
        payload=version_input()
        self.assertEqual(validate(payload,principal=None)[0],401)
        self.assertEqual(validate(payload,handler=app)[0],503)
        with patch('app.main.save_strategy') as save,patch('app.main.save_strategy_run') as run:
            status,headers,raw=validate(payload)
            self.assertEqual(status,200,raw);self.assertEqual(headers['cache-control'],'no-store')
            doc=response_json(raw);self.assertTrue(doc['valid']);self.assertEqual(doc['errors'],[])
            self.assertEqual(doc['data_readiness'],'not_evaluated')
            self.assertEqual(doc['normalized_parameters'],dict(build_version(str(STRATEGY),1,payload).parameters))
            save.assert_not_called();run.assert_not_called()
        classic={'rule':'breakout_20_closes','parameters':{'lookback':'20'},'engine_version':'engine-v1'}
        status,_,raw=validate(classic);self.assertEqual(status,200)
        self.assertTrue(response_json(raw)['valid']);self.assertEqual(response_json(raw)['engine_version'],'engine-v1')
        classic['engine_version']='historical-test-engine'
        status,_,raw=validate(classic);self.assertEqual(status,200)
        self.assertFalse(response_json(raw)['valid']);self.assertEqual(response_json(raw)['errors'][0]['path'],'engine_version')

    def test_lint_fail_closed_and_separates_errors_from_readiness(self):
        bad=deepcopy(version_input());bad['engine_version']='wrong';bad['parameters']={'pipeline':'{}','simulation':'{}'}
        status,_,raw=validate(bad);self.assertEqual(status,200,raw)
        doc=response_json(raw);self.assertFalse(doc['valid']);self.assertNotIn('normalized_parameters',doc)
        self.assertEqual({e['path'] for e in doc['errors']},{'engine_version','parameters.pipeline','parameters.simulation'})
        self.assertEqual(doc['data_readiness'],'not_evaluated')
        bad['rule']='not_a_rule';self.assertEqual(response_json(validate(bad)[2])['errors'][0]['path'],'rule')
        bad={'rule':'quant_l1_residual_v1','parameters':{},'engine_version':'engine-v1'}
        self.assertFalse(response_json(validate(bad)[2])['valid'])


class NewEnginePolicyTests(TestCase):
    def classic(self,engine='engine-v1'):
        return {'rule':'breakout_20_closes','parameters':{'lookback':'20'},'engine_version':engine}

    def entry(self,v,name='Historical',key=None,revision=None):
        return {'id':v.version_id,'version_number':v.version_number,'strategy_name':name,
                'content_hash':v.content_hash,'spec':version_spec(v),'created_at':T0,
                'request_idempotency_key':key,'request_expected_revision':revision}

    def test_create_new_canonical_engine_only_and_exact_historical_replay(self):
        key='engine-policy-create-0001';sid=uuid5(PRINCIPAL.owner_id,f'strategy:{key}');vid=uuid5(sid,'version:1')
        payload={'name':'Historical','version':self.classic('historical-engine')}
        v=build_version(str(sid),1,payload['version'],version_id=str(vid),created_at=T0)
        existing={'id':sid,'versions':[self.entry(v)]}
        with patch('app.main._load_strategy',return_value=None),patch('app.main.save_strategy') as save:
            self.assertEqual(post(PATH,payload,key=key)[0],400);save.assert_not_called()
        with patch('app.main._load_strategy',return_value=existing),patch('app.main.save_strategy') as save:
            status,_,raw=post(PATH,payload,key=key);self.assertEqual(status,200,raw)
            self.assertEqual(response_json(raw)['strategy']['versions'][0]['content_hash'],v.content_hash)
            self.assertEqual(response_json(raw)['strategy']['versions'][0]['spec']['engine_version'],'historical-engine')
            wrong=deepcopy(payload);wrong['version']['engine_version']='engine-v1'
            self.assertEqual(post(PATH,wrong,key=key)[0],412);save.assert_not_called()
        # Real new canonical input reaches the store boundary; same historical reader preserves hash.
        canonical={'name':'Historical','version':self.classic()}
        new=build_version(str(sid),1,canonical['version'],version_id=str(vid),created_at=T0)
        loaded={'id':sid,'versions':[self.entry(new)]}
        with patch('app.main._load_strategy',side_effect=[None,loaded]),patch('app.main.save_strategy',return_value={'replayed':False}) as save:
            self.assertEqual(post(PATH,canonical,key=key)[0],201)
            self.assertEqual(save.call_args.args[5]['engine_version'],'engine-v1')
        record={'version_id':v.version_id,'strategy_id':v.strategy_id,'version_number':1,'version_spec':version_spec(v),'created_at':T0}
        self.assertEqual(version_from_record(record).content_hash,v.content_hash)
        self.assertEqual(version_from_record(record).engine_version,'historical-engine')

    def test_append_historical_replay_as_saved_canonical_new_only(self):
        path=f'{PATH}/{STRATEGY}/versions';key='engine-policy-append-0001'
        base=build_version(str(STRATEGY),1,self.classic('old-engine'),created_at=T0)
        structure={'id':STRATEGY,'revision':1,'versions':[self.entry(base)]}
        invalid={'name':'Historical','expected_revision':1,'version':self.classic('historical-engine')}
        with patch('app.main._load_strategy',return_value=structure),patch('app.main.save_strategy_version') as save:
            self.assertEqual(post(path,invalid,key=key)[0],400);save.assert_not_called()
        version_id=uuid5(STRATEGY,f'version:{key}')
        old_second=build_version(str(STRATEGY),2,invalid['version'],version_id=str(version_id),created_at=T0)
        replayed={**structure,'revision':2,'versions':[self.entry(base),self.entry(old_second,key=key,revision=1)]}
        with patch('app.main._load_strategy',return_value=replayed),patch('app.main.save_strategy_version') as save:
            status,_,raw=post(path,invalid,key=key);self.assertEqual(status,200,raw)
            self.assertEqual(response_json(raw)['strategy']['versions'][1]['content_hash'],old_second.content_hash)
            wrong=deepcopy(invalid);wrong['version']['engine_version']='engine-v1'
            self.assertEqual(post(path,wrong,key=key)[0],412);save.assert_not_called()
        canonical=deepcopy(invalid);canonical['version']['engine_version']='engine-v1'
        new_second=build_version(str(STRATEGY),2,canonical['version'],version_id=str(version_id),created_at=T0)
        updated={**structure,'revision':2,'versions':[self.entry(base),self.entry(new_second,key=key,revision=1)]}
        with patch('app.main._load_strategy',side_effect=[structure,updated]),patch('app.main.save_strategy_version',return_value={'replayed':False}) as save:
            status,_,raw=post(path,canonical,key=key);self.assertEqual(status,201,raw)
            self.assertEqual(save.call_args.args[7]['engine_version'],'engine-v1')
            self.assertEqual(response_json(raw)['strategy']['versions'][0]['spec']['engine_version'],'old-engine')
