"""G06 actual ASGI boundaries; no provider, data retention or trading."""
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch
from app.main import app
from app.strategy_lab.persistence import build_version,result_payload
from test_strategy_lab_filter_pipeline_bridge import post,PATH,STRATEGY,VERSION,T0,PRINCIPAL
from test_strategy_lab_advanced_bridge import simple_spec,manual_dataset
from test_strategy_lab_capital_bridge import detail,summary
from test_strategy_lab_screening_context import filters,member,universe_raw,nfilters,stamp,news_pack,news_event
from asgi_harness import response_json

SCREEN={'mode':'synthetic','as_of':'2026-03-10T21:00:00Z','versions':[],'filters':result_payload(filters()),'universe':None,'datasets':[]}
NEWS={'mode':'synthetic','as_of':'2026-03-10T21:00:00Z','filters':result_payload(nfilters()),'package':None}

def version():return build_version(str(STRATEGY),1,simple_spec(),version_id=str(VERSION),created_at=T0)
def screen_body(v,manual=False):
    p={**deepcopy(SCREEN),'versions':[{'strategy_id':v.strategy_id,'version_id':v.version_id}]}
    if manual:
        m=member();raw=manual_dataset(simple_spec());p.update(mode='caller_declared',as_of=stamp(1).isoformat(),universe=universe_raw(m),datasets=[{'instrument_id':m.instrument_id,'version_id':v.version_id,'volume_unit':'quantity','dataset':raw}])
    return p

class ScreeningBridgeTests(TestCase):
    def test_owner_auth_csrf_scope_and_duplicate_guards(self):
        p=screen_body(version());path=PATH+'/screen-preview';self.assertEqual(post(path,p,principal=None)[0],401);self.assertEqual(post(path,p,handler=app)[0],503)
        with patch('app.main.load_strategy_detail') as lookup,patch('app.main.load_strategy_version_detail') as get,patch('app.main.save_strategy_run') as store:
            self.assertEqual(post(path,{**p,'versions':p['versions']*2})[0],400);lookup.assert_not_called();get.assert_not_called();store.assert_not_called()
            lookup.return_value=None;self.assertEqual(post(path,p)[0],404);get.assert_not_called()
            lookup.return_value=summary(version(),True);self.assertEqual(post(path,p)[0],409);get.assert_not_called()
            lookup.return_value=summary(version());get.return_value=None;self.assertEqual(post(path,p)[0],404);store.assert_not_called()
    def test_synthetic_and_manual_exact_no_write(self):
        v=version();path=PATH+'/screen-preview'
        with patch('app.main.load_strategy_detail',return_value=summary(v)),patch('app.main.load_strategy_version_detail',return_value=detail(v)),patch('app.main.save_strategy_run') as save:
            status,headers,raw=post(path,screen_body(v));self.assertEqual(status,200,raw);out=response_json(raw);self.assertFalse(out['persisted']);self.assertFalse(out['risk_eligible']);self.assertEqual(headers['cache-control'],'no-store');self.assertTrue(all(r['version_id']==v.version_id for r in out['rows']))
            p=screen_body(v,True);status,headers,raw=post(path,p);self.assertEqual(status,200,raw);out=response_json(raw);self.assertEqual(out['rows'][0]['outcome'],'candidate');self.assertFalse(out['source_verified']);self.assertFalse(out['as_observed']);self.assertEqual(headers['cache-control'],'no-store')
            for mutate in (lambda x:x['universe'].update(rights_asserted=False),lambda x:x['datasets'][0]['dataset'].update(rights_asserted=False),lambda x:x['datasets'][0]['dataset'].update(source_kind='provider_download'),lambda x:x['datasets'][0].update(instrument_id='wrong-id'),lambda x:x['datasets'].append(deepcopy(x['datasets'][0])),lambda x:x.update(owner_id=str(PRINCIPAL.owner_id))):
                b=deepcopy(p);mutate(b);self.assertEqual(post(path,b)[0],400)
            save.assert_not_called()
    def test_news_actual_metadata_no_write(self):
        path=PATH+'/news-preview';self.assertEqual(post(path,NEWS,principal=None)[0],401);self.assertEqual(post(path,NEWS,handler=app)[0],503)
        with patch('app.main.save_strategy_run') as run,patch('app.main.save_strategy') as save:
            status,h,raw=post(path,NEWS);self.assertEqual(status,200,raw);doc=response_json(raw);self.assertTrue(doc['synthetic']);self.assertTrue(any(x['temporal_status']=='upcoming_announcement_only' for x in doc['events']));self.assertEqual(h['cache-control'],'no-store')
            p={**deepcopy(NEWS),'mode':'caller_declared','as_of':stamp(1).isoformat(),'package':news_pack([news_event()])};status,h,raw=post(path,p);self.assertEqual(status,200,raw);doc=response_json(raw);self.assertEqual(len(doc['events']),1);self.assertFalse(doc['provider_verified']);self.assertFalse(doc['persisted']);self.assertFalse(doc['as_observed'])
            p['package']['sources'][0]['rights_asserted']=False;status,_,raw=post(path,p);self.assertEqual(status,200,raw);self.assertEqual(response_json(raw)['events'],[])
            p['package']['universe']['rights_asserted']=False;self.assertEqual(post(path,p)[0],400);run.assert_not_called();save.assert_not_called()
