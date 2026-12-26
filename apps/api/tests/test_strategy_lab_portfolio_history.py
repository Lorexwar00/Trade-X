"""Exact compact portfolio projection/owner authority; synthetic fixtures only."""
from copy import deepcopy
from pathlib import Path
from decimal import Decimal as D
from datetime import datetime,timezone
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4
from app.main import app,_verified_portfolio_record
from app.database import StoreUnavailable,StoreNotFound
from app.strategy_lab.portfolio_history import summarize_portfolio,verify_summary,scope_doc,SHAPE
from app.strategy_lab.portfolio_contract import capital_documents
from app.strategy_lab.persistence import canonical_json,content_digest,result_payload
from test_strategy_lab_portfolio_extension import eur,ext,fx,leg,BASE,policy
from test_strategy_lab_capital_bridge import dataset_for,detail,summary
from test_strategy_lab_filter_pipeline_bridge import post,PATH,PRINCIPAL
from asgi_harness import response_json,request


def fixture_body():
 a,b=eur(),leg(BASE,symbol='USDCOMPACT',q='2');versions=[a.version,b.version];p=result_payload(policy());p['research_extension']=ext([fx(0,'1.1'),fx(2,'1.2')]).document()
 body={'legs':[{'strategy_id':x.version.strategy_id,'version_id':x.version.version_id,'expected_revision':2,'dataset':dataset_for(x),'leg_policy':result_payload(x.policy)} for x in (a,b)],'portfolio_policy':p,'rights_to_store_derived':True}
 return a,b,versions,body

def compute(versions,body):
 return capital_documents([(v,next(x['dataset'] for x in body['legs'] if x['version_id']==v.version_id),next(x['leg_policy'] for x in body['legs'] if x['version_id']==v.version_id)) for v in versions],body['portfolio_policy'],retain=False,rights_asserted=False)

class PortfolioHistoryTests(TestCase):
 def test_exact_projection_golden_fx_and_raw_absence(self):
    a,b,vs,body=fixture_body();m,r,p,_=compute(vs,body);doc=summarize_portfolio(vs,{v.strategy_id:2 for v in vs},content_digest(body),m,r,p);self.assertEqual(D(doc['metrics']['final_cash']),D(1011));self.assertEqual(D(doc['metrics']['fees']),D('4.6'));self.assertEqual(doc['extension']['fx_observation_count'],2);self.assertEqual(doc['original_result_digest'],r['result_hash']);self.assertEqual(doc['original_manifest_digest'],m['manifest_hash']);self.assertEqual(doc['scope_digest'],content_digest(scope_doc(doc)));self.assertFalse(doc['promotion_performed']);self.assertEqual(doc['source_kind'],'caller_declared_retrospective');self.assertEqual(doc,verify_summary(doc));self.assertEqual(doc['bindings'],sorted(doc['bindings'],key=lambda x:x['strategy_id']))
    for key in ('rates','ledger','fills','open_positions','quotes','bars','trades','source_description','decision_trace','equity_series'):
        self.assertNotIn('"'+key+'":',canonical_json(doc))
    self.assertEqual(doc,summarize_portfolio(list(reversed(vs)),{v.strategy_id:2 for v in vs},content_digest(body),m,r,p))
    sql=(Path(__file__).resolve().parents[1]/'migrations/0017_derived_portfolio_history.sql').read_text();self.assertIn('$portfolio$'+canonical_json(SHAPE)+'$portfolio$',sql)
 def test_mixed_actual_evidence_and_resealed_tamper(self):
    a,b,vs,body=fixture_body()
    for l in body['legs']:l['dataset']=None
    from app.strategy_lab.portfolio_extension import FXRate
    from test_strategy_lab_portfolio_extension import ext
    at=datetime(2026,3,10,tzinfo=timezone.utc);body['portfolio_policy']['research_extension']=ext([FXRate('EUR','USD','owned',at,at,D('1.1'))],age=86400).document()
    m,r,p,_=compute(vs,body);doc=summarize_portfolio(vs,{v.strategy_id:2 for v in vs},content_digest(body),m,r,p);self.assertEqual(doc['source_kind'],'mixed_synthetic_caller_declared');self.assertEqual(verify_summary(doc),doc)
    rid=uuid4();record={'id':str(rid),'request_hash':doc['request_hash'],'summary_digest':content_digest(doc),'summary':doc,'retention_assertion':True,'retention':{'state':'visible'}};self.assertEqual(_verified_portfolio_record(record,rid),record)
    for mutate in (lambda d:d['extension'].update(rates=[1]),lambda d:d['bindings'][0].update(simulation_digest='0'*64),lambda d:d['metrics'].update(fills_count=True),lambda d:d.update(source_kind='synthetic'),lambda d:d['bindings'].reverse(),lambda d:d.update(raw_retained=True)):
        bad=deepcopy(record);mutate(bad['summary']);bad['summary_digest']=content_digest(bad['summary']);self.assertRaises(StoreUnavailable,_verified_portfolio_record,bad,rid)
 def test_optional_provenance_exact_and_semantic_aggregate_guards(self):
    a,b,vs,body=fixture_body();m,r,p,_=compute(vs,body);rev={v.strategy_id:2 for v in vs};req=content_digest(body)
    for mutate in (lambda x:x.update(portfolio_extension_evidence_digest='0'*64),lambda x:x.pop('portfolio_extension_evidence_digest'),lambda x:x.update(mixed_evidence=not x['mixed_evidence']),lambda x:x.update(effective_evidence_digests=['0'*64]*2)):
        bad=deepcopy(p);mutate(bad);self.assertRaises(ValueError,summarize_portfolio,vs,rev,req,m,r,bad)
    body['legs'][0]['leg_policy']['terms']['volume_unit']='unknown_or_ticks';m,r,p,_=compute(vs,body);self.assertIn('effective_evidence_digests',p);doc=summarize_portfolio(vs,rev,req,m,r,p);self.assertNotEqual(doc['bindings'][0]['effective_evidence_digest'],doc['bindings'][0]['evidence_digest']) if doc['bindings'][0]['strategy_id']==a.version.strategy_id else self.assertNotEqual(doc['bindings'][1]['effective_evidence_digest'],doc['bindings'][1]['evidence_digest'])
    for mutate in (lambda x:x.pop('effective_evidence_digests'),lambda x:x.update(effective_evidence_digests=['0'*64]*2),lambda x:x.update(effective_evidence_digests=list(reversed(x['effective_evidence_digests'])))):
        bad=deepcopy(p);mutate(bad);self.assertRaises(ValueError,summarize_portfolio,vs,rev,req,m,r,bad)
    # No-extension manifest cannot gain an unrelated provenance digest.
    usd1,usd2=leg(BASE,symbol='PNLA'),leg(BASE,symbol='PNLB');vv=[usd1.version,usd2.version];rev2={v.strategy_id:2 for v in vv};mp,rp,pp,_=capital_documents([(x.version,dataset_for(x),result_payload(x.policy)) for x in (usd1,usd2)],result_payload(policy()),retain=False,rights_asserted=False);closed=summarize_portfolio(vv,rev2,req,mp,rp,pp);self.assertEqual(closed['metrics']['open_positions_count'],0)
    self.assertRaises(ValueError,summarize_portfolio,vv,rev2,req,mp,rp,{**pp,'portfolio_extension_evidence_digest':'0'*64})
    for updates in ({'initial_cash':'0'},{'fees':'-1'},{'short_collateral':'-2'},{'final_gross_exposure':'-5'},{'final_equity':None},{'final_gross_exposure':None},{'final_gross_exposure':'1'},{'short_collateral':'1'},{'final_equity':'1'}):
        bad=deepcopy(closed);bad['metrics'].update(updates);bad['scope_digest']=content_digest(scope_doc(bad));self.assertRaises(ValueError,verify_summary,bad)
        rid=uuid4();record={'id':str(rid),'request_hash':bad['request_hash'],'summary_digest':content_digest(bad),'summary':bad,'retention_assertion':True,'retention':{'state':'visible'}};self.assertRaises(StoreUnavailable,_verified_portfolio_record,record,rid)
    bad=deepcopy(closed);bad['bindings'][1].update(symbol=bad['bindings'][0]['symbol'],market=bad['bindings'][0]['market']);bad['scope_digest']=content_digest(scope_doc(bad));self.assertRaises(ValueError,verify_summary,bad)
    sql=(Path(__file__).resolve().parents[1]/'migrations/0017_derived_portfolio_history.sql').read_text();self.assertEqual(sql.count("USING(owner_id=nullif(current_setting('app.owner_id',true),'')::uuid) WITH CHECK(owner_id=nullif(current_setting('app.owner_id',true),'')::uuid)"),2)
 def test_real_asgi_owner_cas_explicit_rights_and_exact_replay(self):
    a,b,vs,body=fixture_body();by={v.version_id:detail(v) for v in vs};current={v.strategy_id:{**summary(v),'revision':2,'active_version_id':v.version_id} for v in vs};saved=[]
    def record(*args):
        _,rid,key,req,digest,doc=args;stored={'id':str(rid),'request_hash':req,'summary_digest':digest,'summary':doc,'retention_assertion':True,'retention':{'state':'visible'}};saved.append(stored);return {'record':stored,'replayed':False}
    path=PATH+'/portfolio-history'
    with patch('app.main.get_portfolio_research',return_value=None) as get,patch('app.main.record_portfolio_research',side_effect=record) as write,patch('app.main.load_strategy_detail',side_effect=lambda p,s:current.get(str(s))) as strategy,patch('app.main.load_strategy_version_detail',side_effect=lambda p,s,v:by.get(str(v))) as version,patch('app.main.save_strategy_run') as legacy:
        self.assertEqual(post(path,body,principal=None)[0],401);self.assertEqual(post(path,body,handler=app)[0],503);self.assertEqual(post(path,{**body,'rights_to_store_derived':False})[0],400);get.assert_not_called();write.assert_not_called()
        bad=deepcopy(body);bad['legs'][1]['strategy_id']=bad['legs'][0]['strategy_id'];self.assertEqual(post(path,bad)[0],400);strategy.assert_not_called()
        bad=deepcopy(body);bad['legs'][1]['expected_revision']=3;self.assertEqual(post(path,bad)[0],412);write.assert_not_called()
        missing=current.pop(a.version.strategy_id);self.assertEqual(post(path,body)[0],404);current[a.version.strategy_id]=missing;write.assert_not_called()
        code,_,raw=post(path,body);self.assertEqual(code,201,raw);self.assertEqual(D(response_json(raw)['record']['summary']['metrics']['final_cash']),D(1011));legacy.assert_not_called();write.assert_called_once()
        get.return_value=saved[0];strategy.reset_mock();version.reset_mock();code,_,raw=post(path,body);self.assertEqual(code,200,raw);self.assertTrue(response_json(raw)['replayed']);strategy.assert_not_called();version.assert_not_called();write.assert_called_once()
        get.side_effect=StoreNotFound;self.assertEqual(post(path,body)[0],404);write.assert_called_once()
    with patch('app.main.list_portfolio_research',return_value={'records':[]}) as load: self.assertEqual(request(app,'GET',path,principal=PRINCIPAL)[0],200);load.assert_called_once()
    with patch('app.main.dispose_portfolio_research',return_value={'state':'hidden','revision':1,'physical_erasure_verified':False}) as dispose:
        u=path+'/'+saved[0]['id']+'/disposition';d={'expected_revision':0,'action':'hide','expires_at':None,'confirmed':True};self.assertEqual(post(u,{**d,'confirmed':False})[0],400);dispose.assert_not_called();self.assertEqual(post(u,d)[0],200);dispose.assert_called_once()
