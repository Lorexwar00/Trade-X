"""Owner-scoped G05 HTTP boundary, source/manifest and result-only persistence."""
from copy import deepcopy
from dataclasses import replace
from unittest import TestCase
from unittest.mock import patch
from app.main import app
from app.strategy_lab.persistence import content_digest,result_payload,version_spec
from app.strategy_lab.portfolio_contract import capital_documents
from test_strategy_lab_portfolio_simulation import leg,legpolicy,policy,BASE,stamp
from test_strategy_lab_filter_pipeline_bridge import post,PATH,PRINCIPAL
from asgi_harness import response_json

def dataset_for(a):
    s=a.evidence.streams[0]
    return {'source_kind':'caller_declared_retrospective','source_description':'owned synthetic test data, not provider',
        'rights_asserted':True,'requested_start':stamp(1).isoformat(),'requested_end':stamp(5).isoformat(),
        'streams':[{'stream':s.stream.document(),'sessions':[{'open':x.opens.isoformat(),'close':x.closes.isoformat()} for x in s.sessions],
        'bars':[{**{k:result_payload({'x':getattr(b,k)})['x'] for k in ('bar_start','bar_end','available_at','open','high','low','close','volume')}} for b in s.bars],'quotes':[]}]}
def payload(a):
    return {'version_id':a.version.version_id,'dataset':dataset_for(a),'leg_policy':result_payload(a.policy),'portfolio_policy':result_payload(policy())}
def summary(v,archived=False):return {'id':v.strategy_id,'archived_at':stamp(4).isoformat() if archived else None}
def detail(v):
    return {'strategy_id':v.strategy_id,'version_id':v.version_id,'version_number':v.version_number,'spec':version_spec(v),'content_hash':v.content_hash,'created_at':v.created_at}

class CapitalBridgeTests(TestCase):
    def test_hash_manifest_source_and_policy_and_no_raw(self):
        a=leg(BASE);p=payload(a);items=[(a.version,p['dataset'],p['leg_policy'])]
        m,r,prov,h=capital_documents(items,p['portfolio_policy'],retain=True,rights_asserted=True)
        self.assertTrue(r['fills']);self.assertEqual(m['manifest_hash'],content_digest({k:v for k,v in m.items() if k!='manifest_hash'}));self.assertEqual(r['result_hash'],content_digest({k:v for k,v in r.items() if k!='result_hash'}));self.assertEqual(prov['manifest_hash'],m['manifest_hash']);self.assertFalse(m['raw_retained']);self.assertNotIn('bars',str(m.keys()));self.assertNotIn('streams',m['versions'][0]);self.assertEqual((m,r,prov,h),capital_documents(items,p['portfolio_policy'],retain=True,rights_asserted=True))
        d=deepcopy(p['dataset']);d['source_description']='different declared source'
        m2,_,_,h2=capital_documents([(a.version,d,p['leg_policy'])],p['portfolio_policy'],retain=True,rights_asserted=True);self.assertNotEqual(m['manifest_hash'],m2['manifest_hash']);self.assertNotEqual(h,h2)
        lp=deepcopy(p['leg_policy']);lp['intrabar_policy']='target_first';_,r2,_,h2=capital_documents([(a.version,p['dataset'],lp)],p['portfolio_policy'],retain=True,rights_asserted=True);self.assertNotEqual(h,h2);self.assertNotEqual(r['realized_net_pnl'],r2['realized_net_pnl'])
    def test_actual_preview_and_retention_gates(self):
        a=leg(BASE);p=payload(a);path=f'{PATH}/{a.version.strategy_id}'
        self.assertEqual(post(path+'/capital-preview',p,principal=None)[0],401);self.assertEqual(post(path+'/capital-preview',p,handler=app)[0],503)
        with patch('app.main.load_strategy_detail',return_value=summary(a.version)),patch('app.main.load_strategy_version_detail',return_value=None),patch('app.main.save_strategy_run') as store:
            self.assertEqual(post(path+'/capital-preview',p)[0],404);store.assert_not_called()
        with patch('app.main.load_strategy_detail',return_value=summary(a.version)),patch('app.main.load_strategy_version_detail',return_value=detail(a.version)) as read,patch('app.main.save_strategy_run') as store:
            status,headers,raw=post(path+'/capital-preview',p);self.assertEqual(status,200,raw);doc=response_json(raw);self.assertFalse(doc['persisted']);self.assertEqual(doc['version_id'],a.version.version_id);self.assertFalse(doc['result']['as_observed']);self.assertEqual(headers['cache-control'],'no-store');store.assert_not_called();read.assert_called()
            for mutate in (lambda x:x['dataset'].update(source_kind='provider_download'),lambda x:x['dataset'].update(rights_asserted=False),lambda x:x['leg_policy']['terms'].update(lot=1),lambda x:x['leg_policy'].update(stop_value='999'),lambda x:x.update(owner_id=str(PRINCIPAL.owner_id)),lambda x:x.update(fills=[])):
                bad=deepcopy(p);mutate(bad);self.assertEqual(post(path+'/capital-preview',bad)[0],400)
            self.assertEqual(post(path+'/capital-backtest',p)[0],400);store.assert_not_called()
            def save(*args):return {'run_id':args[1],'manifest':args[7],'result':args[8],'provenance':args[9],'replayed':False}
            store.side_effect=save;body={**p,'rights_to_store_results':True};status,_,raw=post(path+'/capital-backtest',body);self.assertEqual(status,201,raw);out=response_json(raw)['run'];self.assertEqual(out['version_id'],a.version.version_id);self.assertTrue(out['manifest']['rights_to_use_and_store_results_asserted']);self.assertFalse(out['manifest']['raw_retained']);self.assertEqual(len(store.call_args.args),10);self.assertEqual(store.call_args.args[4],'backtest')
            store.side_effect=lambda *args:{**save(*args),'replayed':True};status,_,raw=post(path+'/capital-backtest',body);self.assertEqual(status,200,raw);self.assertEqual(response_json(raw)['run']['run_id'],out['run_id'])
    def test_portfolio_owner_scoped_atomic_preview(self):
        a=leg(BASE,symbol='AAA',q='2');b=leg(BASE,symbol='BBB',q='2')
        p={'portfolio_policy':result_payload(policy()),'legs':[{'strategy_id':x.version.strategy_id,**{k:v for k,v in payload(x).items() if k!='portfolio_policy'}} for x in (a,b)]}
        records={a.version.version_id:detail(a.version),b.version.version_id:detail(b.version)}
        def read(principal,sid,vid):return records.get(str(vid))
        summaries={x.version.strategy_id:summary(x.version) for x in (a,b)}
        with patch('app.main.load_strategy_detail',side_effect=lambda principal,sid:summaries.get(str(sid))),patch('app.main.load_strategy_version_detail',side_effect=read),patch('app.main.save_strategy_run') as save:
            status,_,raw=post(PATH+'/portfolio-preview',p);self.assertEqual(status,200,raw);doc=response_json(raw);self.assertFalse(doc['persisted']);self.assertEqual(len(doc['manifest']['versions']),2);save.assert_not_called()
            reverse=deepcopy(p);reverse['legs'].reverse();status,_,raw=post(PATH+'/portfolio-preview',reverse);self.assertEqual(status,200,raw);self.assertEqual(doc,response_json(raw))
            records.pop(b.version.version_id);self.assertEqual(post(PATH+'/portfolio-preview',p)[0],404);save.assert_not_called()

    def test_duplicate_strategy_denied_before_version_lookup(self):
        a=leg(BASE,symbol='AAA',q='2');b=leg(BASE,symbol='BBB',q='2');b=replace(b,version=replace(b.version,strategy_id=a.version.strategy_id))
        p={'portfolio_policy':result_payload(policy()),'legs':[{'strategy_id':x.version.strategy_id,**{k:v for k,v in payload(x).items() if k!='portfolio_policy'}} for x in (a,b)]}
        with patch('app.main.load_strategy_detail') as summary_read,patch('app.main.load_strategy_version_detail') as read,patch('app.main.save_strategy_run') as save:
            self.assertEqual(post(PATH+'/portfolio-preview',p)[0],400);summary_read.assert_not_called();read.assert_not_called();save.assert_not_called()
        with self.assertRaisesRegex(ValueError,'one selected immutable advanced version per strategy'):
            capital_documents([(x.version,payload(x)['dataset'],payload(x)['leg_policy']) for x in (a,b)],p['portfolio_policy'],retain=False,rights_asserted=False)
    def test_archived_and_foreign_preview_fail_before_simulation_retained_replay_preserved(self):
        a=leg(BASE,symbol='AAA',q='2');b=leg(BASE,symbol='BBB',q='2');p=payload(a);path=f'{PATH}/{a.version.strategy_id}'
        multi={'portfolio_policy':p['portfolio_policy'],'legs':[{'strategy_id':x.version.strategy_id,**{k:v for k,v in payload(x).items() if k!='portfolio_policy'}} for x in (a,b)]}
        with patch('app.main.load_strategy_detail',return_value=summary(a.version,True)) as read,patch('app.main.load_strategy_version_detail') as detail_read,patch('app.main.save_strategy_run') as save:
            self.assertEqual(post(path+'/capital-preview',p)[0],409);detail_read.assert_not_called();save.assert_not_called()
            self.assertEqual(post(PATH+'/portfolio-preview',multi)[0],409);detail_read.assert_not_called();save.assert_not_called()
        with patch('app.main.load_strategy_detail',return_value=None),patch('app.main.load_strategy_version_detail') as detail_read,patch('app.main.save_strategy_run') as save:
            self.assertEqual(post(path+'/capital-preview',p)[0],404);self.assertEqual(post(PATH+'/portfolio-preview',multi)[0],404);detail_read.assert_not_called();save.assert_not_called()
        rows={a.version.strategy_id:summary(a.version),b.version.strategy_id:summary(b.version,True)}
        with patch('app.main.load_strategy_detail',side_effect=lambda principal,sid:rows.get(str(sid))),patch('app.main.load_strategy_version_detail') as detail_read:
            self.assertEqual(post(PATH+'/portfolio-preview',multi)[0],409);detail_read.assert_not_called()
        with patch('app.main.load_strategy_detail',return_value=summary(a.version,True)) as summary_read,patch('app.main.load_strategy_version_detail',return_value=detail(a.version)),patch('app.main.save_strategy_run',side_effect=lambda *args:{'run_id':args[1],'manifest':args[7],'result':args[8],'provenance':args[9],'replayed':True}) as save:
            self.assertEqual(post(path+'/capital-backtest',{**p,'rights_to_store_results':True})[0],200);summary_read.assert_not_called();save.assert_called_once()
