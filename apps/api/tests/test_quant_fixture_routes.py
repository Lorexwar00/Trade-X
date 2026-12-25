import json
import unittest
from datetime import datetime,timezone
from unittest.mock import patch
from uuid import UUID

from app.auth_boundary import AuthenticatedPrincipal
from app.main import app,api
from app.strategy_lab.core import Rule
from app.strategy_lab.persistence import build_version,version_spec,evaluate_backtest
from app.strategy_lab.quant_spec import QUANT_PARAMETERS,QUANT_RULE,QUANT_ENGINE_VERSION,parse_quant_spec
from app.strategy_lab.quant_fixture import make_server_fixture
from app.strategy_lab.quant_strategy import EvidenceMode
from asgi_harness import request,response_json

OWNER=UUID('11111111-1111-4111-8111-111111111111')
STRATEGY=UUID('22222222-2222-4222-8222-222222222222')
VERSION=UUID('33333333-3333-4333-8333-333333333333')
NOW=datetime(2026,1,1,tzinfo=timezone.utc)
PRINCIPAL=AuthenticatedPrincipal(OWNER,b'x'*32)
PATH=f'/api/v1/me/strategies/{STRATEGY}'
HEADERS={'content-type':'application/json','idempotency-key':'quant-route-fixture-key-0001'}


def stored():
    v=build_version(str(STRATEGY),1,{'rule':QUANT_RULE,'parameters':dict(QUANT_PARAMETERS),'engine_version':QUANT_ENGINE_VERSION},version_id=str(VERSION),created_at=NOW)
    return v,{'id':STRATEGY,'active_version_id':VERSION,'versions':[{'id':VERSION,'version_number':1,'created_at':NOW,'spec':version_spec(v),'content_hash':v.content_hash}]}


async def trusted_write(scope,receive,send):
    scope.setdefault('state',{})['tx_csrf_verified']=True
    await app(scope,receive,send)


def post(payload=None):
    return request(trusted_write,'POST',PATH+'/quant-fixture',principal=PRINCIPAL,headers=HEADERS,body=json.dumps(payload or {'version_id':str(VERSION)}).encode())


class ImmutableSpecTests(unittest.TestCase):
    def test_explicit_config_roundtrip_and_legacy_backtest_rejects_quant(self):
        version,_=stored();self.assertIs(version.rule,Rule.QUANT_L1_RESIDUAL)
        config,policy=parse_quant_spec(version.version_id,dict(version.parameters))
        self.assertIs(config.mode,EvidenceMode.RETROSPECTIVE);self.assertEqual(str(config.extra_roundtrip_bps),'5.0')
        self.assertEqual(config.version_id,str(VERSION))
        with self.assertRaisesRegex(ValueError,'dedicated quantitative'):evaluate_backtest(version,{},[],{})
        for change in ({'lookback':'999'},{'foo':'unknown'},{'horizon_seconds':'20','latency_seconds':'30'}):
            with self.assertRaises(ValueError):parse_quant_spec(str(VERSION),{**QUANT_PARAMETERS,**change})
        missing=dict(QUANT_PARAMETERS);missing.pop('risk_cap')
        with self.assertRaises(ValueError):parse_quant_spec(str(VERSION),missing)
        with self.assertRaisesRegex(ValueError,'engine version'):
            build_version(str(STRATEGY),1,{'rule':QUANT_RULE,'parameters':QUANT_PARAMETERS,'engine_version':'wrong'},version_id=str(VERSION))

    def test_full_server_fixture_is_bounded_and_synthetic(self):
        config,policy=parse_quant_spec(str(VERSION),QUANT_PARAMETERS)
        fixture,cutoff=make_server_fixture(config,policy)
        self.assertEqual(fixture.warmup_count,200)
        self.assertEqual(len(fixture.opportunities),203)
        self.assertTrue(fixture.fixture_id.startswith('trade-x:fixture:'))
        self.assertTrue(all(x.stamp.mode is EvidenceMode.RETROSPECTIVE for x in fixture.asset_bars))
        self.assertTrue(all(x.context.market=='SYNTH' for x in fixture.opportunities))
        self.assertTrue(all(x.decision_ns+config.horizon_seconds*10**9<=cutoff for x in fixture.opportunities))
        self.assertEqual(len(fixture.snapshot_hash),64)
        heavy,heavy_policy=parse_quant_spec(str(VERSION),{**QUANT_PARAMETERS,'lookback':'128','timeframe':'20s','horizon_seconds':'20'})
        heavy_fixture,_=make_server_fixture(heavy,heavy_policy)
        self.assertLessEqual(len(heavy_fixture.opportunities),61)
        self.assertTrue(all(x.context.market=='SYNTH' for x in heavy_fixture.opportunities))



class QuantRouteTests(unittest.TestCase):
    def test_status_owner_scoped_no_provider_keys_and_no_network(self):
        _,strategy=stored()
        self.assertEqual(request(app,'GET',PATH+'/quant-status')[0],401)
        with patch('app.main._load_strategy',return_value=strategy),patch.dict('os.environ',{'TX_ALPACA_KEY_ID':'secret-fixture-id','TX_ALPACA_SECRET_KEY':'secret-fixture-key'}):
            status,headers,body=request(app,'GET',PATH+'/quant-status',principal=PRINCIPAL)
        self.assertEqual(status,200);self.assertEqual(headers['cache-control'],'no-store')
        data=response_json(body);self.assertTrue(data['fixture_available']);self.assertTrue(data['provider']['credentials_configured'])
        self.assertFalse(data['provider']['live_read_enabled']);self.assertFalse(data['provider']['continuous_forward'])
        self.assertNotIn(b'secret-fixture',body)
        self.assertNotIn('/api/v1/me/strategies/{strategy_id}/quant-fixture',api.openapi()['paths'])

    def test_fixture_write_requires_trusted_csrf_and_rejects_client_labels(self):
        body=json.dumps({'version_id':str(VERSION)}).encode()
        self.assertEqual(request(app,'POST',PATH+'/quant-fixture',headers=HEADERS,body=body)[0],401)
        self.assertEqual(request(app,'POST',PATH+'/quant-fixture',principal=PRINCIPAL,headers=HEADERS,body=body)[0],503)
        with patch('app.main.save_strategy_run') as store:
            self.assertEqual(post({'version_id':str(VERSION),'labels':[{'gross_return':'999'}]})[0],400)
            store.assert_not_called()

    def test_real_route_persists_server_generated_fixture_and_exact_ns_strings(self):
        _,strategy=stored();saved=[]
        def save(*args):
            saved.append(args)
            return {'run_id':args[1],'manifest':args[7],'result':args[8],'provenance':args[9],'created_at':NOW,'replayed':len(saved)>1}
        with patch('app.main._load_strategy',return_value=strategy),patch('app.main.save_strategy_run',side_effect=save),patch('app.strategy_lab.quant_fixture.FIXTURE_BASE_BARS',30):
            status,headers,body=post()
            replay,_,replay_body=post()
        self.assertEqual((status,replay),(201,200));self.assertEqual(headers['cache-control'],'no-store')
        run=response_json(body)['run'];self.assertEqual(run['result']['family'],QUANT_RULE)
        self.assertEqual(run['provenance']['rights_scope'],'local_fixture_only')
        self.assertTrue(run['provenance']['synthetic']);self.assertFalse(run['provenance']['provider_verified'])
        self.assertIn('not atomic active-at-commit',run['manifest']['version_selection_policy'])
        self.assertFalse(run['manifest']['forward_checkpoint'])
        self.assertIsInstance(run['result']['evaluation']['opportunities'][0]['decision_ns'],str)
        self.assertEqual(saved[0][6],saved[1][6]);self.assertEqual(run['run_id'],response_json(replay_body)['run']['run_id'])
        self.assertEqual(saved[0][0],PRINCIPAL);self.assertEqual(saved[0][4],'backtest')

    def test_active_version_change_rechecked_before_store(self):
        _,strategy=stored();changed={**strategy,'active_version_id':None}
        with patch('app.main._load_strategy',side_effect=[strategy,changed]),patch('app.strategy_lab.quant_fixture.FIXTURE_BASE_BARS',25),patch('app.main.save_strategy_run') as store:
            status,_,_=post()
        self.assertEqual(status,412);store.assert_not_called()
        with patch('app.main._load_strategy',return_value=changed),patch('app.main.save_strategy_run') as store:
            self.assertEqual(post()[0],409);store.assert_not_called()

    def test_market_preview_requires_owner_csrf_and_server_approval(self):
        _,strategy=stored();payload={'version_id':str(VERSION),'kind':'stock_bars','scope':'asset_and_benchmark','start':'2026-06-01T10:00:00Z','end':'2026-06-01T10:01:00Z'}
        body=json.dumps(payload).encode();path=PATH+'/market-preview'
        self.assertEqual(request(app,'POST',path,headers=HEADERS,body=body)[0],401)
        self.assertEqual(request(app,'POST',path,headers=HEADERS,body=body,principal=PRINCIPAL)[0],503)
        with patch('app.main._load_strategy',return_value=strategy),patch.dict('os.environ',{},clear=True),patch('app.strategy_lab.provider_preview.subprocess.Popen') as popen:
            status,_,_=request(trusted_write,'POST',path,headers=HEADERS,body=body,principal=PRINCIPAL)
            self.assertEqual(status,503);popen.assert_not_called()
        with patch('app.main._load_strategy',return_value=strategy),patch('app.strategy_lab.provider_preview.bounded_provider_preview',return_value={'records':[],'as_observed':False,'persisted':False}) as fetch:
            status,headers,data=request(trusted_write,'POST',path,headers=HEADERS,body=body,principal=PRINCIPAL)
            self.assertEqual(status,200);self.assertEqual(headers['cache-control'],'no-store')
            self.assertEqual(fetch.call_args.args[0].symbols,('AAA','BBB'))
            self.assertFalse(response_json(data)['preview']['persisted'])
        bad={**payload,'start':'2026-06-01T10:00:00.000000001Z'}
        with patch('app.main._load_strategy',return_value=strategy),patch('app.strategy_lab.provider_preview.bounded_provider_preview') as fetch:
            self.assertEqual(request(trusted_write,'POST',path,headers=HEADERS,body=json.dumps(bad).encode(),principal=PRINCIPAL)[0],400)
            fetch.assert_not_called()


class RetrospectiveRouteTests(unittest.TestCase):
    def test_user_import_persists_bounded_source_only_with_rights(self):
        from test_quant_import import source_fixture
        _,_,data,_=source_fixture();_,strategy=stored();body={'version_id':str(VERSION),'dataset':data};path=PATH+'/quant-import'
        self.assertEqual(request(app,'POST',path,headers=HEADERS,body=json.dumps(body).encode())[0],401)
        self.assertEqual(request(app,'POST',path,principal=PRINCIPAL,headers=HEADERS,body=json.dumps(body).encode())[0],503)
        records=[]
        def save(*args):
            records.append(args)
            return {'run_id':args[1],'manifest':args[7],'result':args[8],'provenance':args[9],'created_at':NOW,'replayed':False}
        with patch('app.main._load_strategy',return_value=strategy),patch('app.main.save_strategy_run',side_effect=save):
            status,headers,raw=request(trusted_write,'POST',path,principal=PRINCIPAL,headers=HEADERS,body=json.dumps(body).encode())
            self.assertEqual(status,201);self.assertEqual(headers['cache-control'],'no-store')
            run=response_json(raw)['run'];self.assertFalse(run['provenance']['synthetic']);self.assertFalse(run['provenance']['provider_verified'])
            self.assertEqual(run['result']['source_snapshot'],data)
            self.assertEqual(run['result']['evaluation']['source_kind'],'caller_supplied_retrospective')
            self.assertEqual(run['manifest']['source_snapshot_sha256'],run['result']['source_snapshot_sha256'])
            denied={'version_id':str(VERSION),'dataset':{**data,'rights_to_store':False}}
            self.assertEqual(request(trusted_write,'POST',path,principal=PRINCIPAL,headers=HEADERS,body=json.dumps(denied).encode())[0],400)
            self.assertEqual(len(records),1)

    def test_provider_import_gate_and_replay_before_refetch(self):
        from test_quant_import import source_fixture,provider_bundle,APPROVED
        from app.database import StoreNotFound
        cfg,_,data,_=source_fixture(crypto=True);bundle=provider_bundle(data,cfg)
        params={**QUANT_PARAMETERS,'asset_symbol':'BTC/USD','benchmark_symbol':'ETH/USD','timeframe':'20s','horizon_seconds':'20'}
        version=build_version(str(STRATEGY),1,{'rule':QUANT_RULE,'parameters':params,'engine_version':QUANT_ENGINE_VERSION},version_id=str(VERSION),created_at=NOW)
        strategy={'id':STRATEGY,'active_version_id':VERSION,'versions':[{'id':VERSION,'version_number':1,'created_at':NOW,'spec':version_spec(version),'content_hash':version.content_hash}]}
        payload={'version_id':str(VERSION),'start':data['sessions'][0]['open'],'end':data['retrieved_at'],'availability_delay_ms':0,'calendar_source':data['calendar_source'],'sessions':data['sessions'],'evaluation_start':data['evaluation_start'],'evaluation_end':datetime.fromisoformat(data['evaluation_end'].replace('Z','+00:00')).isoformat()}
        path=PATH+'/quant-provider-import';body=json.dumps(payload).encode()
        with patch('app.main._load_strategy',return_value=strategy),patch.dict('os.environ',{**APPROVED,'TX_ALPACA_STORAGE_RIGHTS_VERIFIED':'false'},clear=True),patch('app.strategy_lab.provider_preview.bounded_crypto_research_bundle') as fetch:
            self.assertEqual(request(trusted_write,'POST',path,principal=PRINCIPAL,headers=HEADERS,body=body)[0],503);fetch.assert_not_called()
        saved=[]
        def save(*args):
            row={'run_id':args[1],'version_id':args[3],'manifest':args[7],'result':args[8],'provenance':args[9],'created_at':NOW,'replayed':False};saved.append(row);return row
        def lookup(*args):
            if not saved:raise StoreNotFound
            return saved[0]
        with patch('app.main._load_strategy',return_value=strategy),patch.dict('os.environ',APPROVED,clear=True),patch('app.strategy_lab.provider_preview.bounded_crypto_research_bundle',return_value=bundle) as fetch,patch('app.main.load_strategy_run_detail',side_effect=lookup),patch('app.main.save_strategy_run',side_effect=save):
            status,_,raw=request(trusted_write,'POST',path,principal=PRINCIPAL,headers=HEADERS,body=body)
            self.assertEqual(status,201,raw)
            run=response_json(raw)['run'];self.assertFalse(run['provenance']['synthetic']);self.assertEqual(run['provenance']['source_kind'],'provider_download_retrospective')
            self.assertFalse(run['provenance']['market_coverage_verified']);self.assertIn('provider_bundle',run['result']['source_snapshot'])
            replay,_,raw2=request(trusted_write,'POST',path,principal=PRINCIPAL,headers=HEADERS,body=body)
            self.assertEqual(replay,200,raw2);self.assertTrue(response_json(raw2)['replayed']);self.assertEqual(fetch.call_count,1);self.assertEqual(len(saved),1)
        with patch('app.main._load_strategy',return_value=strategy),patch.dict('os.environ',APPROVED,clear=True),patch('app.strategy_lab.provider_preview.bounded_crypto_research_bundle') as fetch,patch('app.main.load_strategy_run_detail',side_effect=[StoreNotFound(),saved[0]]):
            replay,_,raw2=request(trusted_write,'POST',path,principal=PRINCIPAL,headers=HEADERS,body=body)
            self.assertEqual(replay,200,raw2);self.assertTrue(response_json(raw2)['replayed']);fetch.assert_not_called()



if __name__=='__main__':unittest.main()
