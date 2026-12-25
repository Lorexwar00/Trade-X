"""G08 owner-only watchlist metadata and explicitly dormant monitoring entry points."""
from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from unittest import TestCase
from unittest.mock import patch
from app.main import app
from app.database import StoreRevisionConflict,StoreNotFound
from app.strategy_lab.persistence import result_payload
from app.strategy_lab.watchlist_manager import watchlist_document
from asgi_harness import request,response_json
from test_strategy_lab_filter_pipeline_bridge import post,PATH,PRINCIPAL,STRATEGY,VERSION
from test_strategy_lab_screening_context import member
from test_strategy_lab_screening_bridge import version,screen_body
from test_strategy_lab_capital_bridge import detail,summary

MEMBER={'mic':'SYNTHETIC','symbol':'DEMO','currency':'USD','country':'ZZ','asset_class':'other','timezone':'UTC','listed_at':'2025-01-01T00:00:00Z','expected_revision':0,'member':True,'watchlisted':True,'blacklisted':False}
POLICY={'strategy_id':str(STRATEGY),'version_id':str(VERSION),'expected_revision':0,'enabled':True,'candidate_min':2,'cooldown_seconds':60,'muted_until':None}

def get(path,principal=PRINCIPAL):return request(app,'GET',path,principal=principal)

class MonitoringBridgeTests(TestCase):
 def test_watchlist_exact_owner_and_revision(self):
    path=PATH+'/watchlist';rows=[result_payload(member())]
    self.assertEqual(get(path,None)[0],401);self.assertEqual(post(path,MEMBER,principal=None)[0],401);self.assertEqual(post(path,MEMBER,handler=app)[0],503)
    with patch('app.main.load_watchlist_revisions',return_value=rows) as load,patch('app.main.save_watchlist_member',return_value=rows) as save:
        code,h,raw=get(path);self.assertEqual(code,200,raw);load.assert_called_once_with(PRINCIPAL);doc=response_json(raw);self.assertFalse(doc['provider_verified']);self.assertEqual(h['cache-control'],'no-store');self.assertEqual(doc['current'][0]['instrument_id'],'SYNTHETIC:DEMO')
        code,h,raw=post(path,MEMBER);self.assertEqual(code,200,raw);self.assertEqual(save.call_args.args[0],PRINCIPAL);self.assertEqual(save.call_args.args[1][-4:],(0,True,True,False));self.assertEqual(h['cache-control'],'no-store')
        for invalid in ({**MEMBER,'effective_at':'2020-01-01T00:00:00Z'},{**MEMBER,'owner_id':str(PRINCIPAL.owner_id)},{**MEMBER,'expected_revision':False},{**MEMBER,'member':False}, {**MEMBER,'listed_at':'2099-01-01T00:00:00Z'}):self.assertEqual(post(path,invalid)[0],400)
        self.assertEqual(save.call_count,1);save.side_effect=StoreRevisionConflict();self.assertEqual(post(path,MEMBER)[0],412)
 def test_status_fixture_and_dormant_policy(self):
    path=PATH+'/monitoring-status';self.assertEqual(get(path,None)[0],401)
    with patch('app.main.load_forward_dashboard',return_value=None) as load,patch('app.main.save_forward_alert_policy') as save,patch('app.main.ack_forward_alert') as ack,patch('app.main.save_strategy_run') as run:
        code,h,raw=get(path);self.assertEqual(code,200,raw);load.assert_called_once_with(PRINCIPAL);doc=response_json(raw);self.assertFalse(doc['draft_installed']);self.assertFalse(doc['worker_readiness']['ready']);self.assertFalse(doc['continuous_forward_enabled']);self.assertFalse(doc['provider_storage_enabled']);self.assertEqual(h['cache-control'],'no-store')
        fixture=PATH+'/monitoring-fixture';self.assertEqual(post(fixture,{},principal=None)[0],401);self.assertEqual(post(fixture,{},handler=app)[0],503);self.assertEqual(post(fixture,{'source':'live'})[0],400)
        code,h,raw=post(fixture,{});self.assertEqual(code,200,raw);doc=response_json(raw);self.assertTrue(doc['synthetic']);self.assertFalse(doc['as_observed']);self.assertFalse(doc['persisted']);self.assertFalse(doc['actual_alerts_enabled'])
        self.assertEqual(post(PATH+'/alert-policy',POLICY)[0],503);self.assertEqual(post(PATH+'/ack-alert',{'alert_id':str(VERSION)})[0],503);save.assert_not_called();ack.assert_not_called();run.assert_not_called()
        load.return_value={'draft_installed':True,'schedules':[],'jobs':[],'alerts':[],'alert_policies':[]};save.return_value={'revision':1};ack.return_value=False
        code,h,raw=post(PATH+'/alert-policy',POLICY);self.assertEqual(code,200,raw);doc=response_json(raw);self.assertFalse(doc['worker_activated']);self.assertFalse(doc['external_delivery_enabled']);self.assertEqual(save.call_args.args[0],PRINCIPAL)
        self.assertEqual(post(PATH+'/alert-policy',{**POLICY,'owner_id':str(PRINCIPAL.owner_id)})[0],400);self.assertEqual(post(PATH+'/ack-alert',{'alert_id':str(VERSION)})[0],404);ack.return_value=True;self.assertEqual(post(PATH+'/ack-alert',{'alert_id':str(VERSION)})[0],200);self.assertEqual(ack.call_args.args[0],PRINCIPAL);run.assert_not_called()
 def test_saved_watchlist_is_only_owner_metadata_not_market_rights(self):
    v=version();p=screen_body(v,True);p.update(universe=None,use_saved_watchlist=True);path=PATH+'/screen-preview';rows=[result_payload(member())]
    with patch('app.main.load_strategy_detail',return_value=summary(v)),patch('app.main.load_strategy_version_detail',return_value=detail(v)),patch('app.main.load_watchlist_revisions',return_value=rows) as load,patch('app.main.save_strategy_run') as save:
        code,h,raw=post(path,p);self.assertEqual(code,200,raw);doc=response_json(raw);self.assertEqual(doc['rows'][0]['outcome'],'candidate');self.assertFalse(doc['source_verified']);self.assertFalse(doc['as_observed']);self.assertFalse(doc['persisted']);load.assert_called_once_with(PRINCIPAL)
        b=deepcopy(p);b['datasets'][0]['dataset']['rights_asserted']=False;self.assertEqual(post(path,b)[0],400)
        b=deepcopy(p);b['universe']={};self.assertEqual(post(path,b)[0],400)
        future=datetime(2027,1,1,tzinfo=timezone.utc);load.return_value=[result_payload(member(effective_at=future,available_at=future))];self.assertEqual(post(path,p)[0],400);save.assert_not_called()
