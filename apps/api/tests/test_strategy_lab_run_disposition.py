"""Run visibility HTTP/SQL contract; real owner and replay proofs are in disposable PG tests."""
from datetime import datetime,timezone
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from uuid import UUID
from app.database import StoreNotFound,StoreRevisionConflict,StoreInvalidInput
from app.main import app
from asgi_harness import request,response_json
from test_strategy_lab_filter_pipeline_bridge import post,PATH,PRINCIPAL,STRATEGY,VERSION,T0

RID=UUID('44444444-4444-4444-8444-444444444444')
URL=f'{PATH}/{STRATEGY}/runs/{RID}'
BODY={'expected_revision':0,'action':'hide','expires_at':None,'confirmed':True}
RETENTION={'revision':0,'state':'visible','expires_at':None,'managed':True,'read_only_reason':None,'physical_erasure_verified':False}
HIDDEN={**RETENTION,'revision':1,'state':'hidden'}

class RunDispositionContractTests(TestCase):
    def test_owner_csrf_cas_and_strict_native_shape(self):
        self.assertEqual(post(URL+'/disposition',BODY,principal=None)[0],401)
        self.assertEqual(post(URL+'/disposition',BODY,handler=app)[0],503)
        self.assertEqual(request(app,'GET',URL+'/retention')[0],401)
        with patch('app.main.dispose_strategy_run',return_value=HIDDEN) as write:
            code,headers,raw=post(URL+'/disposition',BODY);self.assertEqual(code,200,raw)
            self.assertEqual(response_json(raw),{'strategy_id':str(STRATEGY),'run_id':str(RID),'retention':HIDDEN})
            self.assertEqual(headers['cache-control'],'no-store')
            write.assert_called_once_with(PRINCIPAL,STRATEGY,RID,0,'hide',None)
            for bad in ({'expected_revision':False},{'expected_revision':33},{'confirmed':False},{'expires_at':'2027-01-01T00:00:00Z'},{'action':'restore'},{'owner_id':'untrusted'}):
                self.assertEqual(post(URL+'/disposition',{**BODY,**bad})[0],400)
            self.assertEqual(post(URL+'/disposition',{**BODY,'action':'expire_at','expires_at':'2026-01-01'})[0],400)
            self.assertEqual(write.call_count,1)
        for err,code in ((StoreNotFound,404),(StoreRevisionConflict,412),(StoreInvalidInput,400)):
            with patch('app.main.dispose_strategy_run',side_effect=err):self.assertEqual(post(URL+'/disposition',BODY)[0],code)
        with patch('app.main.get_strategy_run_retention',return_value=RETENTION) as read:
            code,headers,raw=request(app,'GET',URL+'/retention',principal=PRINCIPAL);self.assertEqual(code,200,raw);read.assert_called_once_with(PRINCIPAL,STRATEGY,RID)
            self.assertEqual(response_json(raw)['retention'],RETENTION);self.assertEqual(headers['cache-control'],'no-store')
        with patch('app.main.get_strategy_run_retention',side_effect=StoreNotFound):self.assertEqual(request(app,'GET',URL+'/retention',principal=PRINCIPAL)[0],404)

    def test_old_summary_contract_unchanged_new_owner_metadata_page(self):
        row={'run_id':RID,'strategy_id':STRATEGY,'version_id':VERSION,'run_kind':'backtest','request_hash':'0'*64,'created_at':T0}
        path=f'{PATH}/{STRATEGY}'
        with patch('app.main.load_strategy_runs',return_value=([row],False)) as plain,patch('app.main.load_visible_strategy_runs',return_value=([{**row,'retention':RETENTION}],False)) as native:
            code,headers,raw=request(app,'GET',path+'/runs',principal=PRINCIPAL);self.assertEqual(code,200,raw);old=response_json(raw)
            code,headers,raw=request(app,'GET',path+'/runs-visible',principal=PRINCIPAL);self.assertEqual(code,200,raw);new=response_json(raw)
            self.assertEqual(new['items'][0]['retention'],RETENTION);self.assertEqual({k:v for k,v in new['items'][0].items() if k!='retention'},old['items'][0])
            self.assertEqual(set(old['items'][0]),set(row));self.assertEqual(set(new),set(old));self.assertEqual(headers['cache-control'],'no-store')
            plain.assert_called_once_with(PRINCIPAL,STRATEGY,50,None);native.assert_called_once_with(PRINCIPAL,STRATEGY,50,None)
        self.assertEqual(request(app,'GET',path+'/runs-visible')[0],401)

    def test_additive_migration_replay_lock_and_backward_shape(self):
        sql=(Path(__file__).resolve().parents[1]/'migrations/0018_strategy_run_disposition.sql').read_text()
        self.assertIn('FOREIGN KEY(run_id,owner_id,strategy_id)',sql)
        self.assertIn('FORCE ROW LEVEL SECURITY',sql)
        self.assertIn("USING(owner_id=nullif(current_setting('app.owner_id',true),'')::uuid)",sql)
        self.assertEqual(sql.count('IF NOT trade_x.run_visible_at(v_owner_id,v_run.id,clock_timestamp())'),2)
        self.assertIn('trade-x-run-history:',sql)
        self.assertIn("p_kind='backtest' AND NOT EXISTS(SELECT 1 FROM trade_x.strategy_forward_checkpoint",sql)
        self.assertNotIn('UPDATE trade_x.strategy_run ',sql);self.assertNotIn('DELETE FROM trade_x.strategy_run ',sql)
