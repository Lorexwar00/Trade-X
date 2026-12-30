from datetime import datetime,timezone
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4,UUID
from app.main import app
from app.strategy_lab.manual_alert_preview import ManualAlertPreviewInput,reminder_slots,preview_manual_alert
from app.database import StoreNotFound
from test_manual_registry_m5 import SNAP,ROOT,I,PRINCIPAL
from test_strategy_lab_filter_pipeline_bridge import post
from asgi_harness import response_json,request

DRAFT={'target_kind':'manual_instrument','target_id':I,'cadence_unit':'week','cadence_every':1,'timezone':'Europe/Rome','wall_time':'09:00','local_weekday':3,'local_day':None,'local_month':None}
BODY={'draft':DRAFT,'anchor_date':'2026-07-15'}
PATH=ROOT+'/'+I+'/alert-preview'
class ManualAlertM7(TestCase):
 def check(self,r,status):
    code,h,body=r;self.assertEqual(code,status,body);self.assertEqual(h['cache-control'],'no-store');return response_json(body)
 def model(self,anchor,**kwargs):return ManualAlertPreviewInput.model_validate({'anchor_date':anchor,'draft':DRAFT|kwargs})
 def test_calendar_slots(self):
    utc=timezone.utc
    for model,cut,expected in [(self.model('2026-07-15'),datetime(2026,7,18,tzinfo=utc),(datetime(2026,7,15,7,tzinfo=utc),datetime(2026,7,22,7,tzinfo=utc))),(self.model('2026-01-15',cadence_unit='month',cadence_every=3,local_weekday=None,local_day=15),datetime(2026,6,1,tzinfo=utc),(datetime(2026,4,15,7,tzinfo=utc),datetime(2026,7,15,7,tzinfo=utc))),(self.model('2024-02-28',cadence_unit='year',cadence_every=2,local_weekday=None,local_day=28,local_month=2),datetime(2026,2,28,8,tzinfo=utc),(datetime(2026,2,28,8,tzinfo=utc),datetime(2028,2,28,8,tzinfo=utc)))]:
        self.assertEqual(reminder_slots(model,cut),expected)
    self.assertIsNone(reminder_slots(self.model('2026-07-15'),datetime(2026,7,14,tzinfo=utc))[0])
    two=self.model('2026-07-15',cadence_unit='day',cadence_every=2,local_weekday=None)
    self.assertEqual(reminder_slots(two,datetime(2026,7,17,7,tzinfo=utc)),(datetime(2026,7,17,7,tzinfo=utc),datetime(2026,7,19,7,tzinfo=utc)))
 def test_dst_invalid_anchor_and_status(self):
    for anchor,cut in [('2026-03-29',datetime(2026,3,28,tzinfo=timezone.utc)),('2026-10-25',datetime(2026,10,24,tzinfo=timezone.utc))]:
        with self.assertRaises(ValueError):reminder_slots(self.model(anchor,cadence_unit='day',local_weekday=None,wall_time='02:30'),cut)
    with self.assertRaises(ValueError):reminder_slots(self.model('2026-07-16'),datetime(2026,7,18,tzinfo=timezone.utc))
    m=ManualAlertPreviewInput.model_validate(BODY)
    self.assertEqual(preview_manual_alert(m,SNAP)['status'],'receipt_since_slot')
    self.assertEqual(preview_manual_alert(m,SNAP|{'current':None})['status'],'pending_update')
    self.assertEqual(preview_manual_alert(self.model('2026-07-22'),SNAP)['status'],'not_due_yet')
 @patch('app.strategy_lab.manual_registry._run_one')
 def test_route_authorized_read_only_preview(self,db):
    self.check(post(PATH,BODY,principal=None),401);self.check(post(PATH,BODY,handler=app),503)
    self.check(post(PATH+'?cutoff=2026-07-18',BODY),400)
    self.check(post(PATH,{'anchor_date':BODY['anchor_date'],'draft':DRAFT|{'target_id':str(uuid4())}}),400);db.assert_not_called()
    db.return_value={'doc':SNAP};out=self.check(post(PATH,BODY),200);p=out['alert_preview'];self.assertEqual(p['next_due_at'],'2026-07-22T07:00:00+00:00');self.assertFalse(p['persisted']);self.assertFalse(p['dispatch_enabled']);self.assertFalse(p['actual_alerts_enabled']);self.assertEqual(out['snapshot'],SNAP);self.assertFalse(out['manual_execution_enabled']);self.assertEqual(db.call_args.args[1],(PRINCIPAL.session_hash,PRINCIPAL.owner_id,UUID(I),None));self.assertIn('get_my_manual_snapshot',db.call_args.args[0]);self.assertEqual(db.call_count,1)
    db.reset_mock();db.side_effect=StoreNotFound();self.check(post(PATH,BODY),404);db.assert_called_once()
