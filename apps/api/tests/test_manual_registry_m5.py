"""M5 ASGI route contract; DB query mocked, not a PostgreSQL integration test."""
from unittest import TestCase
from unittest.mock import patch
from uuid import UUID,uuid4
from app.main import app
from app.database import StoreUnavailable,StoreRevisionConflict,StoreNotFound,StoreInvalidInput
from asgi_harness import request,response_json
from test_strategy_lab_filter_pipeline_bridge import post,PATH,PRINCIPAL
ROOT=PATH+'/manual-instruments'
I,O=str(uuid4()),str(uuid4())
STAMP='2026-07-14T20:00:00+00:00'; LATER='2026-07-17T19:30:00+00:00'; RECEIPT='2026-07-18T19:30:00+00:00'
BODY={'id':I,'label':'COT','group_label':'Trimestrali','cadence_unit':'month','cadence_every':3,'fields':[{'key':'net','label':'Net','unit':'contracts'}]}
ROW={**BODY,'created_at':STAMP}
OBS={'id':O,'reference_at':STAMP,'external_available_at':LATER,'expected_revision':0,'quality':'accepted','provenance':'CFTC manual','values':{'net':'12.50'}}
OBS_ROW={'id':O,'instrument_id':I,'reference_at':STAMP,'external_available_at':LATER,'recorded_at':RECEIPT,'revision':1,'quality':'accepted','provenance':'CFTC manual','field_values':{'net':'12.50'}}
SNAP={'instrument':ROW,'cutoff':RECEIPT,'current':OBS_ROW,'previous':None,'provenance_kind':'owner_declared','history_is_verified_feed':False}
class ManualRegistryM5(TestCase):
 def check(self,result,status):
    code,h,body=result;self.assertEqual(code,status,body);self.assertEqual(h['cache-control'],'no-store');return response_json(body)
 def get(self,path=ROOT,principal=PRINCIPAL):return request(app,'GET',path,principal=principal)
 @patch('app.strategy_lab.manual_registry._run_one')
 def test_scope_and_write_gates(self,db):
    self.check(self.get(principal=None),401);self.check(post(ROOT,BODY,principal=None),401);self.check(post(ROOT,BODY,handler=app),503);db.assert_not_called()
    for path in (ROOT+'?owner_id='+I,ROOT+'/'+I+'/snapshot?cutoff='+STAMP,ROOT+'?x=1&x=2'):
        self.check(self.get(path),400)
    self.check(post(ROOT,BODY|{'owner_id':I}),400)
    self.check(post(ROOT+'?cutoff='+STAMP,BODY),400)
    db.assert_not_called()
    db.return_value={'doc':[ROW]};out=self.check(self.get(),200);self.assertEqual(out['groups'],['Trimestrali']);self.assertFalse(out['manual_execution_enabled']);self.assertEqual(db.call_args.args[1],(PRINCIPAL.session_hash,PRINCIPAL.owner_id))
    db.return_value={'doc':ROW};self.assertEqual(self.check(post(ROOT,BODY),200)['instrument'],ROW);self.assertEqual(db.call_args.args[1][:2],(PRINCIPAL.session_hash,PRINCIPAL.owner_id))
    db.return_value={'doc':OBS_ROW};self.assertEqual(self.check(post(ROOT+'/'+I+'/observations',OBS),200)['observation'],OBS_ROW)
    self.assertEqual(db.call_args.args[1][:4],(PRINCIPAL.session_hash,PRINCIPAL.owner_id,UUID(O),UUID(I)))
    db.return_value={'doc':SNAP};out=self.check(self.get(ROOT+'/'+I+'/snapshot'),200);self.assertFalse(out['historical_replay_verified']);self.assertFalse(out['manual_execution_enabled']);self.assertEqual(out['snapshot']['current']['recorded_at'],RECEIPT);self.assertIsNone(db.call_args.args[1][-1])
 @patch('app.strategy_lab.manual_registry._run_one')
 def test_safe_errors(self,db):
    for exc,status in ((StoreRevisionConflict(),412),(StoreNotFound(),404),(StoreInvalidInput(),400),(StoreUnavailable(),503)):
        db.side_effect=exc;self.check(post(ROOT+'/'+I+'/observations',OBS),status)
    db.side_effect=None
    for invalid in [ROW|{'owner_id':I},ROW|{'fields':[{'key':'net','label':'Net','unit':'contracts','owner_id':I}]}]:
        db.return_value={'doc':[invalid]};self.check(self.get(),503)
    db.return_value={'doc':[ROW,ROW]};self.check(self.get(),503)
    for invalid in [SNAP|{'current':OBS_ROW|{'instrument_id':O}},SNAP|{'previous':OBS_ROW},SNAP|{'current':OBS_ROW|{'field_values':{'other':'1'}}}]:
        db.return_value={'doc':invalid};self.check(self.get(ROOT+'/'+I+'/snapshot'),503)
