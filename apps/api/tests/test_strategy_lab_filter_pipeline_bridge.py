"""Synthetic integration tests: no network, real broker, or persistent DB."""
from copy import deepcopy
from dataclasses import replace
from datetime import datetime,timedelta,timezone
from decimal import Decimal as D
import json
from unittest import TestCase
from unittest.mock import patch
from uuid import UUID

from app.auth_boundary import AuthenticatedPrincipal
from app.main import app
from app.strategy_lab.core import Bar,Rule
from app.strategy_lab.evaluation import dataset_snapshot_hash,evaluate_run,PipelineEvaluationResult
from app.strategy_lab.filter_pipeline import SCHEMA,Verdict
from app.strategy_lab.filter_pipeline_version import RULE,ENGINE,SIMULATION_SCHEMA,parse_version_parameters,manual_source
from app.strategy_lab.persistence import build_version,version_spec,version_from_record,evaluate_backtest,result_payload,backtest_request_hash,pipeline_manifest_binding,content_digest
from asgi_harness import request,response_json

OWNER=UUID('11111111-1111-4111-8111-111111111111')
OTHER=UUID('11111111-1111-4111-8111-111111111112')
STRATEGY=UUID('22222222-2222-4222-8222-222222222222')
VERSION=UUID('33333333-3333-4333-8333-333333333333')
T0=datetime(2026,1,5,14,30,tzinfo=timezone.utc)
STEP=timedelta(minutes=5)
PRINCIPAL=AuthenticatedPrincipal(OWNER,b'x'*32)
PATH='/api/v1/me/strategies'
HEADERS={'content-type':'application/json','idempotency-key':'filter-pipeline-test-0001'}


def parameters():
    pipeline={'schema':SCHEMA,'symbol':'TEST','interval_seconds':300,'stages':[
        {'mode':'all','filters':[{'metric':'close_vs_prior_max_close_pct','period':2,'operator':'gt','threshold':'0.00'}]},
        {'mode':'all','filters':[{'metric':'close_vs_sma_pct','period':2,'operator':'gt','threshold':'0'}]}]}
    simulation={'schema':SIMULATION_SCHEMA,'market':'TEST','entry_timing':'next_open',
        'trade_spec':{'direction':'long','quantity':'1','stop_distance':'1','target_distance':'2'},
        'execution_policy':{'spread_bps':'0','max_volume_participation':'1','max_entry_gap_bps':'10000','open_fill_assumption':'quantity_fully_filled'},
        'cost_model':{'version':'fixture-cost-v1','buy_slippage_bps':'0','sell_slippage_bps':'0','commission_per_unit':'0','commission_bps':'0'}}
    return {'pipeline':json.dumps(pipeline),'simulation':json.dumps(simulation)}


def version_input(params=None,engine=ENGINE):
    return {'rule':RULE,'parameters':parameters() if params is None else params,'engine_version':engine}


def version(params=None):
    return build_version(str(STRATEGY),1,version_input(params),version_id=str(VERSION),created_at=T0)


def bars_fixture():
    rows=[]
    for i,(open_,close,high,low) in enumerate((('100','100','100','100'),('100','100','100','100'),
        ('100','110','110','100'),('110','110','110','110'),('110','112','113','110'),('112','112','112','112'))):
        start=T0+i*STEP; end=start+STEP
        rows.append(Bar('TEST',start,end,end,D(open_),D(high),D(low),D(close),100))
    return rows


def body_for(v):
    _,sim=parse_version_parameters(dict(v.parameters)); simdoc=sim.document(); bars=bars_fixture()
    end=bars[-1].bar_end
    manifest={'requested_start':bars[0].bar_end.isoformat(),'requested_end':end.isoformat(),'as_of':end.isoformat(),
       'expected_interval_seconds':300,'dataset_snapshot_hash':dataset_snapshot_hash(bars,as_of=end,expected_interval=STEP),
       'calendar_version':'synthetic-test-calendar','expected_next_opens':[[bar.symbol,bar.bar_end.isoformat(),bars[i+1].bar_start.isoformat()] for i,bar in enumerate(bars[:-1])],
       'calendar_gaps':[],'dataset_revisions':[], 'trade_spec':simdoc['trade_spec'],'execution_policy':simdoc['execution_policy'],
       'market':'TEST','source_kind':'caller_supplied_synthetic','source_description':'synthetic test only','rights_to_use_and_store_results':True}
    payload=[{'symbol':b.symbol,'bar_start':b.bar_start.isoformat(),'bar_end':b.bar_end.isoformat(),'available_at':b.available_at.isoformat(),
              'open':str(b.open),'high':str(b.high),'low':str(b.low),'close':str(b.close),'volume':b.volume} for b in bars]
    return {'version_id':v.version_id,'manifest':manifest,'bars':payload,'cost_model':simdoc['cost_model']}


def stored(v=None):
    v=v or version()
    return {'id':UUID(v.strategy_id),'name':'Synthetic pipeline','revision':1,'active_version_id':UUID(v.version_id),'versions':[
        {'id':UUID(v.version_id),'version_number':v.version_number,'strategy_name':'Synthetic pipeline','content_hash':v.content_hash,
         'spec':version_spec(v),'created_at':T0}]}


async def trusted_write(scope,receive,send):
    scope.setdefault('state',{})['tx_csrf_verified']=True
    await app(scope,receive,send)


def post(path,payload,*,principal=PRINCIPAL,key=HEADERS['idempotency-key'],handler=trusted_write):
    return request(handler,'POST',path,principal=principal,headers={**HEADERS,'idempotency-key':key},body=json.dumps(payload).encode())


class VersionContractTests(TestCase):
    def test_roundtrip_canonical_hash_and_legacy_family_unmodified(self):
        v=version();self.assertIs(v.rule,Rule.FILTER_PIPELINE_V1)
        retry=parameters();retry['pipeline']=json.dumps(json.loads(retry['pipeline']),sort_keys=True,separators=(',',':')).replace('0.00','-0')
        self.assertEqual(v.content_hash,version(retry).content_hash)
        rd=version_from_record({'version_id':v.version_id,'strategy_id':v.strategy_id,'version_number':1,
                                'version_spec':version_spec(v),'created_at':T0})
        self.assertEqual(rd,v);self.assertEqual(rd.content_hash,v.content_hash)
        altered=parameters();risk=json.loads(altered['simulation']);risk['trade_spec']['stop_distance']='1.5';altered['simulation']=json.dumps(risk)
        self.assertNotEqual(v.content_hash,version(altered).content_hash)
        with self.assertRaises(ValueError):
            build_version(str(STRATEGY),1,version_input(engine='quant-research-v1'))

    def test_stored_noncanonical_hash_or_identity_mismatch_rejected(self):
        v=version(); record={'version_id':v.version_id,'strategy_id':v.strategy_id,'version_number':1,
                             'version_spec':version_spec(v),'created_at':T0}
        for mutate in (lambda r:r['version_spec'].update(content_hash='f'*64),
                       lambda r:r['version_spec']['parameters'].update(pipeline=parameters()['pipeline']),
                       lambda r:r['version_spec'].update(version_id=str(OTHER))):
            bad=deepcopy(record);mutate(bad)
            with self.assertRaisesRegex(ValueError,'non-canonical or inconsistent'):version_from_record(bad)

    def test_invalid_simulation_missing_cost_or_unsafe_or_unknown(self):
        for path,key,value in ((('trade_spec',),'quantity','0'),(('cost_model',),'commission_bps',None),
                               (('execution_policy',),'open_fill_assumption','actual'),(('execution_policy',),'max_volume_participation','1.1'),
                               (('trade_spec',),'stop_distance','-1'),((), 'entry_timing','market'),((),'market','test'),
                               (('trade_spec',),'live','true')):
            params=parameters();sim=json.loads(params['simulation']);target=sim
            for keypart in path: target=target[keypart]
            target[key]=value;params['simulation']=json.dumps(sim)
            with self.subTest(path=path,key=key),self.assertRaises(ValueError):version(params)

    def test_evaluate_manual_pipeline_trace_fills_and_source_declaration(self):
        v=version();body=body_for(v)
        manifest,cost,result=evaluate_backtest(v,body['manifest'],body['bars'],body['cost_model'])
        self.assertIsInstance(result,PipelineEvaluationResult)
        self.assertEqual([x.verdict for x in result.filter_traces[:3]],[Verdict.UNKNOWN,Verdict.UNKNOWN,Verdict.PASS])
        self.assertEqual(result.filter_traces[0].stages[1].verdict,Verdict.SKIPPED)
        self.assertEqual(result.filter_traces[2].stages[1].verdict,Verdict.PASS)
        self.assertEqual(len(result.closed_cycles),1)
        cycle=result.closed_cycles[0];self.assertEqual(cycle.entry.fill_time,bars_fixture()[3].bar_start)
        self.assertEqual(cycle.net_pnl,D('2'));self.assertEqual(cycle.exit_reason,'target')
        self.assertEqual(result_payload(result)['filter_traces'][2]['stages'][1]['verdict'],'pass')
        self.assertTrue(result.simulated_ledger_only)
        with self.assertRaisesRegex(ValueError,'only supports'):
            evaluate_run(replace(manifest,run_kind='forward',freeze_at=T0),v,bars_fixture(),cost,active_version_id=v.version_id)

    def test_manual_manifest_scope_cost_risk_source_and_limits(self):
        v=version();good=body_for(v)
        changes=[lambda b:b['manifest'].update(market='OTHER'),lambda b:b['manifest'].update(source_kind='as_observed'),
                 lambda b:b['manifest'].update(rights_to_use_and_store_results=False),lambda b:b['manifest'].update(source_description=''),lambda b:b['manifest'].update(source_description='source\x00'),
                 lambda b:b['manifest']['trade_spec'].update(quantity=1),
                 lambda b:b['manifest']['trade_spec'].update(quantity='2'),lambda b:b['manifest']['execution_policy'].update(spread_bps='1'),
                 lambda b:b['cost_model'].update(commission_bps='1'),lambda b:b['manifest'].update(expected_interval_seconds=60),
                 lambda b:b['bars'][0].update(symbol='OTHER'),lambda b:b['manifest'].update(fake=True),
                 lambda b:b['manifest']['expected_next_opens'][0].__setitem__(0,'OTHER'),
                 lambda b:b.update(bars=b['bars']*100)]
        for change in changes:
            bad=deepcopy(good);change(bad)
            with self.subTest(change=change),self.assertRaises(ValueError):
                evaluate_backtest(v,bad['manifest'],bad['bars'],bad['cost_model'])

    def test_request_hash_binds_caller_source_and_version(self):
        v=version();b=body_for(v)
        original=backtest_request_hash(v,b['manifest'],b['bars'],b['cost_model'])
        self.assertEqual(original,backtest_request_hash(v,b['manifest'],b['bars'],b['cost_model']))
        b['manifest']['source_description']='other declared source'
        self.assertNotEqual(original,backtest_request_hash(v,b['manifest'],b['bars'],b['cost_model']))

    def test_published_manifest_digest_binds_complete_source_to_same_core(self):
        v=version();b=body_for(v);_,simulation=parse_version_parameters(dict(v.parameters))
        manifest,_,result=evaluate_backtest(v,b['manifest'],b['bars'],b['cost_model'])
        source=manual_source(b['manifest'],simulation)
        binding=pipeline_manifest_binding(manifest,source)
        self.assertEqual(binding['core_manifest_hash'],result.manifest_hash)
        self.assertEqual(binding['source_declaration_hash'],content_digest(source))
        self.assertEqual(binding['manifest_hash'],content_digest({k:v for k,v in binding.items() if k!='manifest_hash'}))
        self.assertFalse(source['calendar_verified']);self.assertFalse(source['provider_verified'])
        self.assertIn('caller_declared',source['calendar_basis'])
        # Same exact core, varied only the caller source envelope. Market and
        # rights alternatives here are digest sensitivity checks, not accepted inputs.
        for field,new in (('source_description','other source'),('source_kind','caller_supplied_retrospective'),
                          ('market','OTHER'),('rights_to_use_and_store_results_asserted',False)):
            changed=pipeline_manifest_binding(manifest,{**source,field:new})
            self.assertEqual(changed['core_manifest_hash'],binding['core_manifest_hash'])
            self.assertNotEqual(changed['source_declaration_hash'],binding['source_declaration_hash'])
            self.assertNotEqual(changed['manifest_hash'],binding['manifest_hash'])

    def test_scanner_explicitly_excludes_new_family_before_data_evaluation(self):
        from app.strategy_lab.scanner import scan_universe, ScanOutcome, ScanReason, FIXTURE_UNIVERSES
        result=scan_universe(FIXTURE_UNIVERSES['USA'], [], [version()],as_of=T0+STEP,max_age=STEP,allow_synthetic_fixtures=True)
        self.assertEqual(len(result),1);self.assertIs(result[0].outcome,ScanOutcome.EXCLUDED)
        self.assertIs(result[0].reason,ScanReason.FILTER_PIPELINE_NOT_SUPPORTED)

    def test_legacy_evaluate_api_rejects_pipeline_direct_rule(self):
        from app.strategy_lab.core import evaluate
        with self.assertRaisesRegex(ValueError,'typed sequential'):
            evaluate(Rule.FILTER_PIPELINE_V1,bars_fixture(),symbol='TEST',as_of=T0,
                     expected_bar_end=T0,expected_interval=STEP)


class OwnerPipelineRoutesTests(TestCase):
    def test_create_append_read_promote_roundtrip_and_idempotency(self):
        state=None
        def load(principal,strategy_id):
            self.assertEqual(principal,PRINCIPAL)
            return state if state is not None and state['id']==strategy_id else None
        def save(principal,sid,vid,name,number,spec,digest):
            nonlocal state
            self.assertEqual(principal,PRINCIPAL)
            state={'id':sid,'name':name,'revision':1,'active_version_id':None,'versions':[
                {'id':vid,'version_number':number,'strategy_name':name,'spec':spec,'content_hash':digest,'created_at':T0}]}
            return {'replayed':False}
        def append(principal,sid,revision,key,vid,number,name,spec,digest):
            self.assertEqual(principal,PRINCIPAL);self.assertEqual(sid,state['id']);self.assertEqual(revision,1)
            state['versions'].append({'id':vid,'version_number':number,'strategy_name':name,'spec':spec,'content_hash':digest,'created_at':T0,
                'request_idempotency_key':key,'request_expected_revision':revision})
            state['revision']=2;return {'replayed':False}
        def promote(principal,sid,vid,revision,reason):
            self.assertEqual(principal,PRINCIPAL);self.assertEqual(revision,2)
            state['active_version_id']=vid;state['revision']=3;return {'active_version_id':vid}
        payload={'name':'Synthetic pipeline','version':version_input()}
        with patch('app.main._load_strategy',side_effect=load),patch('app.main.save_strategy',side_effect=save),patch('app.main.save_strategy_version',side_effect=append),patch('app.main.promote_saved_version',side_effect=promote):
            status,headers,raw=post(PATH,payload);self.assertEqual(status,201,raw);self.assertEqual(headers['cache-control'],'no-store')
            first=deepcopy(state['versions'][0]);sid=state['id'];self.assertIsNone(state['active_version_id'])
            self.assertEqual(post(PATH,payload)[0],200)
            changed=parameters();sim=json.loads(changed['simulation']);sim['trade_spec']['stop_distance']='2';changed['simulation']=json.dumps(sim)
            edit={'name':'Synthetic pipeline','version':version_input(changed),'expected_revision':1}
            endpoint=f'{PATH}/{sid}/versions';key='filter-pipeline-test-0002'
            self.assertEqual(post(endpoint,edit,key=key)[0],201)
            self.assertEqual(post(endpoint,edit,key=key)[0],200)
            self.assertEqual(state['versions'][0],first);self.assertIsNone(state['active_version_id'])
            second=state['versions'][1];self.assertNotEqual(first['content_hash'],second['content_hash'])
            self.assertEqual(post(f'{PATH}/{sid}/promotions',{'version_id':str(second['id']),'expected_revision':2,'reason':'synthetic test'})[0],200)
            self.assertEqual(state['active_version_id'],second['id'])
            detail={**second,'version_id':second['id'],'strategy_id':sid,'is_active':True}
            with patch('app.main.load_strategy_version_detail',return_value=detail) as read:
                status,_,raw=request(app,'GET',f'{endpoint}/{second["id"]}',principal=PRINCIPAL)
                self.assertEqual(status,200,raw);self.assertEqual(response_json(raw)['version']['spec'],second['spec'])
                self.assertEqual(read.call_args.args[0],PRINCIPAL)
            self.assertEqual(post(PATH,{'name':'bad','version':version_input(engine='engine-v1')},key='filter-pipeline-invalid-01')[0],400)

    def test_rename_owner_cas_and_promote_no_full_history(self):
        from app.database import StoreRevisionConflict,StoreNotFound
        sid=str(STRATEGY);path=f'{PATH}/{sid}/rename';payload={'name':' new metadata ','expected_revision':1}
        self.assertEqual(post(path,payload,principal=None)[0],401);self.assertEqual(post(path,payload,handler=app)[0],503)
        with patch('app.main.save_strategy_name',return_value={'id':sid,'name':'new metadata','revision':2,'active_version_id':str(VERSION),'archived_at':None}) as save,patch('app.main._load_strategy') as history:
            status,h,raw=post(path,payload);self.assertEqual(status,200,raw);self.assertEqual(h['cache-control'],'no-store');save.assert_called_once_with(PRINCIPAL,STRATEGY,1,'new metadata');history.assert_not_called()
            self.assertEqual(post(path,{**payload,'expected_revision':True})[0],400);self.assertEqual(post(path,{**payload,'name':' '})[0],400);self.assertEqual(post(path,{**payload,'owner_id':str(OTHER)})[0],400)
            save.side_effect=StoreRevisionConflict();self.assertEqual(post(path,payload)[0],412);save.side_effect=StoreNotFound();self.assertEqual(post(path,payload)[0],404)
        with patch('app.main._load_strategy') as history,patch('app.main.promote_saved_version',return_value={'active_version_id':str(VERSION)}) as promote:
            self.assertEqual(post(f'{PATH}/{sid}/promotions',{'version_id':str(VERSION),'expected_revision':1,'reason':'fixture'})[0],200);history.assert_not_called();promote.assert_called_once_with(PRINCIPAL,STRATEGY,VERSION,1,'fixture')

    def test_real_route_manual_without_raw_source_storage_and_gates(self):
        v=version();strategy=stored(v);body=body_for(v);path=f'{PATH}/{STRATEGY}/backtests';saved=[]
        detail={**strategy['versions'][0],'strategy_id':STRATEGY,'version_id':VERSION}
        def save(*args):
            saved.append(args);return {'run_id':args[1],'manifest':args[7],'result':args[8],'provenance':args[9],'created_at':T0,'replayed':False}
        self.assertEqual(post(path,body,principal=None,handler=app)[0],401)
        self.assertEqual(post(path,body,handler=app)[0],503)
        with patch('app.main.load_strategy_version_detail',return_value=None),patch('app.main.save_strategy_run') as store:
            self.assertEqual(post(path,body,principal=AuthenticatedPrincipal(OTHER,b'y'*32))[0],404);store.assert_not_called()
        with patch('app.main.load_strategy_version_detail',return_value=detail) as read_version,patch('app.main._load_strategy') as read_all,patch('app.main.save_strategy_run',side_effect=save):
            status,headers,raw=post(path,body);self.assertEqual(status,201,raw);self.assertEqual(headers['cache-control'],'no-store')
            run=response_json(raw)['run'];self.assertEqual(saved[0][0],PRINCIPAL);self.assertEqual(saved[0][4],'backtest')
            read_version.assert_called_once_with(PRINCIPAL,STRATEGY,VERSION);read_all.assert_not_called()
            self.assertTrue(run['provenance']['simulation_only']);self.assertFalse(run['provenance']['provider_verified']);self.assertTrue(run['provenance']['synthetic']);self.assertFalse(run['provenance']['forward_checkpoint'])
            self.assertNotIn('bars',run['result']);self.assertNotIn('bars',run['manifest']);self.assertEqual(run['result']['filter_traces'][2]['verdict'],'pass')
            _,simulation=parse_version_parameters(dict(v.parameters));source=manual_source(body['manifest'],simulation)
            self.assertFalse(run['provenance']['calendar_verified'])
            digest_fields={k:run['result'][k] for k in ('manifest_digest_schema','core_manifest_hash','source_declaration_hash')}
            self.assertEqual(digest_fields['source_declaration_hash'],content_digest(source))
            self.assertEqual(run['result']['manifest_hash'],content_digest(digest_fields))
            for k in (*digest_fields,'manifest_hash'):
                self.assertEqual(run['result'][k],run['manifest'][k]);self.assertEqual(run['manifest'][k],run['provenance'][k])
            self.assertEqual(saved[0][6],backtest_request_hash(v,body['manifest'],body['bars'],body['cost_model']))
            denied=deepcopy(body);denied['manifest']['rights_to_use_and_store_results']=False
            self.assertEqual(post(path,denied)[0],400);self.assertEqual(len(saved),1)
            with patch('app.main.load_strategy_run_detail',return_value={**run,'strategy_id':STRATEGY,'version_id':VERSION}) as read:
                status,_,raw=request(app,'GET',f'{PATH}/{STRATEGY}/runs/{run["run_id"]}',principal=PRINCIPAL)
                self.assertEqual(status,200,raw);self.assertEqual(response_json(raw)['run']['result'],run['result']);self.assertEqual(read.call_args.args[0],PRINCIPAL)

    def test_point_lookup_rejects_mismatched_identity_without_store(self):
        v=version();body=body_for(v);path=f'{PATH}/{STRATEGY}/backtests'
        detail={**stored(v)['versions'][0],'strategy_id':STRATEGY,'version_id':VERSION}
        for wrong in ({**detail,'strategy_id':OTHER},{**detail,'version_id':OTHER},{**detail,'content_hash':'b'*64}):
            with patch('app.main.load_strategy_version_detail',return_value=wrong),patch('app.main.save_strategy_run') as save:
                self.assertEqual(post(path,body)[0],503);save.assert_not_called()

    def test_quant_provider_routes_reject_new_family_without_fetch_or_write(self):
        strategy=stored();body={'version_id':str(VERSION)};base=f'{PATH}/{STRATEGY}'
        with patch('app.main._load_strategy_active_only',return_value=strategy),patch('app.main.save_strategy_run') as save,patch('app.strategy_lab.provider_preview.bounded_provider_preview') as fetch:
            self.assertEqual(post(base+'/quant-fixture',body)[0],409)
            self.assertEqual(post(base+'/market-preview',{**body,'kind':'stock_bars','start':'2026-01-05T15:00:00Z','end':'2026-01-05T15:01:00Z'})[0],409)
            self.assertEqual(post(base+'/quant-import',{**body,'dataset':{}})[0],409)
            save.assert_not_called();fetch.assert_not_called()
