import copy,json,unittest
from datetime import datetime,timezone
from decimal import Decimal as D
from unittest.mock import patch
from app.strategy_lab.adjustment_preview import preview,select_fx
from test_strategy_lab_filter_pipeline_bridge import post,HEADERS,PRINCIPAL,PATH
from test_strategy_lab_advanced_bridge import response_json

def raw():
 return {'source_kind':'caller_declared_retrospective','source_description':'owned synthetic test data','rights_asserted':True,'scope':{'instrument_id':'fixture:XNAS:DEMO','mic':'XNAS','source_id':'fixture','source_symbol':'DEMO','currency':'USD','tick':'0.01','lot':'1','binding_known_at':'2026-01-01T00:00:00Z','binding_valid_from':'2026-01-01T00:00:00Z','binding_valid_until':None},'raw_bar':{'end':'2026-01-02T21:00:00Z','available_at':'2026-01-02T21:00:00Z','open':'100','high':'110','low':'98','close':'108','quantity':'20'},'cutoff':'2026-01-06T21:00:00Z','action_coverage':{'start':'2026-01-01T00:00:00Z','through':'2026-01-06T21:00:00Z','complete_at':'2026-01-06T21:00:00Z','complete_declared':True},'actions':[{'id':'split1','kind':'split','effective_at':'2026-01-05T14:30:00Z','known_at':'2026-01-03T12:00:00Z','split_ratio':'2','cash_dividend':None,'reference_close':None,'reference_available_at':None}],'target_currency':'EUR','fx_max_age_seconds':86400,'fx':[{'source_id':'fixture-fx','base':'USD','quote':'EUR','event_at':'2026-01-06T20:59:00Z','available_at':'2026-01-06T21:00:00Z','rate':'0.9'}]}
def dividend():
 return {'id':'div1','kind':'cash_dividend','effective_at':'2026-01-06T14:30:00Z','known_at':'2026-01-04T12:00:00Z','split_ratio':None,'cash_dividend':'1','reference_close':'50','reference_available_at':'2026-01-05T21:00:00Z'}
class AdjustmentPreviewTests(unittest.TestCase):
 def test_split_dividend_raw_preserved_and_fx(self):
  d=raw();base=preview(d);self.assertEqual(base['raw']['close'],'108');self.assertEqual(base['adjusted']['split_adjusted_ohlc']['close'],'54');self.assertEqual(base['adjusted']['split_adjusted_quantity'],'40');self.assertEqual(base['converted']['research_close_equivalent'],'48.6');self.assertFalse(base['execution_eligible']);self.assertFalse(base['persisted']);self.assertFalse(base['as_observed'])
  d['actions'].append(dividend());r=preview(d);self.assertEqual(r['adjusted']['dividend_adjusted_research_close'],'52.92');self.assertEqual(r['converted']['research_close_equivalent'],'47.628');self.assertNotEqual(base['evidence_digest'],r['evidence_digest'])
 def test_prefix_no_future_and_invalid_scope(self):
  d=raw();x=preview(d);late=dividend();late['known_at']='2026-01-07T21:00:00Z';d['actions'].append(late);d['fx'].append({**d['fx'][0],'event_at':'2026-01-07T21:00:00Z','available_at':'2026-01-07T21:00:00Z','rate':'20'});self.assertEqual(preview(d),x)
  d['scope']['binding_known_at']='2026-01-07T00:00:00Z';self.assertRaises(ValueError,preview,d)
 def test_coverage_delist_and_fx_unknown(self):
  d=raw();d['action_coverage']['complete_declared']=False;r=preview(d);self.assertIsNone(r['adjusted']);self.assertIn('corporate_action_coverage_missing_or_not_known',r['reasons'])
  d=raw();d['fx_max_age_seconds']=1;r=preview(d);self.assertIsNone(r['converted']);self.assertIn('fx_stale_at_cutoff',r['reasons'])
  d=raw();d['fx'].append(copy.deepcopy(d['fx'][0]));self.assertIn('fx_conflicting_or_duplicate_event',preview(d)['reasons'])
  d=raw();d['actions']=[{**d['actions'][0],'kind':'delist','split_ratio':None}];r=preview(d);self.assertTrue(r['delisted']);self.assertFalse(r['execution_eligible'])
  d['actions'][0]['effective_at']='2026-01-02T00:00:00Z';self.assertRaises(ValueError,preview,d)
 def test_route_rights_and_strict_shape_no_persistence(self):
  d=raw();path=PATH+'/adjustment-preview'
  with patch('app.main.save_strategy_run',side_effect=AssertionError('no save')) as save,patch('app.main.load_strategy_detail',side_effect=AssertionError('no DB read')) as read:
   status,_,resp=post(path,d);self.assertEqual(status,200,resp);self.assertFalse(response_json(resp)['persisted'])
   status,_,resp=post(path,{**d,'rights_asserted':False});self.assertEqual(status,400,resp)
   d['scope']['tick']='3';status,_,resp=post(path,d);self.assertEqual(status,400,resp);save.assert_not_called();read.assert_not_called()
