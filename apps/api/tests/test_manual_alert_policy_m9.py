from datetime import date
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4,UUID
from app.main import app
from app.database import StoreRevisionConflict,StoreNotFound,StoreUnavailable
from asgi_harness import request,response_json
from test_strategy_lab_filter_pipeline_bridge import post,PATH,PRINCIPAL
from test_manual_alert_preview_m7 import BODY as PREVIEW,I
ROOT=PATH+'/manual-alert-policies'
P,OP=str(uuid4()),str(uuid4())
BODY={'policy_id':P,'operation_id':OP,'expected_revision':0,'enabled':True,'schedule':PREVIEW}
ROW={'policy_id':P,'operation_id':OP,'instrument_id':I,'revision':1,'enabled':True,'anchor_date':'2026-07-15','cadence_unit':'week','cadence_every':1,'timezone':'Europe/Rome','wall_time':'09:00','recorded_at':'2026-07-18T19:30:00+00:00'}
class ManualAlertPolicyM9(TestCase):
 def check(self,r,status):
    code,h,body=r;self.assertEqual(code,status,body);self.assertEqual(h['cache-control'],'no-store');return response_json(body)
 def get(self,path=ROOT,principal=PRINCIPAL):return request(app,'GET',path,principal=principal)
 @patch('app.strategy_lab.manual_registry._run_one')
 def test_auth_validation_and_no_transport(self,db):
    self.check(self.get(principal=None),401);self.check(post(ROOT,BODY,principal=None),401);self.check(post(ROOT,BODY,handler=app),503)
    self.check(self.get(ROOT+'?owner_id='+I),400);self.check(post(ROOT+'?cutoff=2026-07-18',BODY),400)
    for patch_body in ({'owner_id':I},{'dispatch':True},{'expected_revision':True},{'expected_revision':65},{'enabled':'false'},{'schedule':PREVIEW|{'anchor_date':'2026-07-16'}},{'schedule':PREVIEW|{'draft':PREVIEW['draft']|{'timezone':'undefined/zone'}}}):
        self.check(post(ROOT,BODY|patch_body),400)
    db.assert_not_called()
 @patch('app.strategy_lab.manual_registry._run_one')
 def test_save_list_exact_scope_and_no_dispatch(self,db):
    db.return_value={'doc':ROW};out=self.check(post(ROOT,BODY),200);self.assertEqual(out['policy'],ROW);self.assertTrue(out['policy_storage_enabled'])
    for key in ('scheduler_enabled','occurrences_enabled','acknowledgements_enabled','dispatch_enabled','actual_alerts_enabled'):self.assertFalse(out[key])
    sql,args=db.call_args.args;self.assertIn('save_my_manual_alert_policy',sql);self.assertEqual(args,(PRINCIPAL.session_hash,PRINCIPAL.owner_id,UUID(P),UUID(OP),UUID(I),0,True,date(2026,7,15),'week',1,'Europe/Rome','09:00'))
    self.check(post(ROOT,BODY),200);self.assertEqual(db.call_args.args[1],args)
    db.return_value={'doc':[ROW]};out=self.check(self.get(),200);self.assertEqual(out['policies'],[ROW]);self.assertEqual(db.call_args.args[1],(PRINCIPAL.session_hash,PRINCIPAL.owner_id))
    # Adapter can represent the final reserved disabling revision; actual cap/CAS requires PG.
    op=str(uuid4());disabled=BODY|{'operation_id':op,'expected_revision':64,'enabled':False};db.return_value={'doc':ROW|{'operation_id':op,'revision':65,'enabled':False}}
    self.assertFalse(self.check(post(ROOT,disabled),200)['policy']['enabled'])
 @patch('app.strategy_lab.manual_registry._run_one')
 def test_safe_errors_and_malformed_receipts(self,db):
    for exc,status in ((StoreRevisionConflict(),412),(StoreNotFound(),404),(StoreUnavailable(),503)):
        db.side_effect=exc;self.check(post(ROOT,BODY),status)
    db.side_effect=None
    for bad in (ROW|{'owner_id':I},ROW|{'instrument_id':str(uuid4())},ROW|{'operation_id':str(uuid4())},ROW|{'wall_time':'10:00'},ROW|{'recorded_at':'2026-07-18T19:30:00-00:00'},ROW|{'revision':65}):
        db.return_value={'doc':bad};self.check(post(ROOT,BODY),503)
    db.return_value={'doc':[ROW,ROW]};self.check(self.get(),503)
    db.return_value={'doc':[ROW|{'owner_id':I}]};self.check(self.get(),503)
