"""G07 actual ASGI route, exact owner/CSRF/no retention and replay semantics."""
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch
from app.main import app
from app.strategy_lab.persistence import result_payload
from app.strategy_lab.research_study import StudyCancelled
from test_strategy_lab_research_study import study_input,grid
from test_strategy_lab_capital_bridge import detail,summary
from test_strategy_lab_portfolio_simulation import policy
from test_strategy_lab_filter_pipeline_bridge import post,PATH,PRINCIPAL
from asgi_harness import response_json

class ResearchBridgeTests(TestCase):
    def request_body(self):
        a,raw,c=study_input(optimizer=grid());return a,{'version_ids':[a.version.version_id],'dataset':raw,'leg_policy':result_payload(a.policy),'portfolio_policy':result_payload(policy()),'config':c}
    def test_exact_owner_csrf_no_write_and_deterministic_replay(self):
        a,p=self.request_body();path=f'{PATH}/{a.version.strategy_id}/research-preview';self.assertEqual(post(path,p,principal=None)[0],401);self.assertEqual(post(path,p,handler=app)[0],503)
        with patch('app.main.load_strategy_detail',return_value=summary(a.version)),patch('app.main.load_strategy_version_detail',return_value=detail(a.version)),patch('app.main.save_strategy_run') as store,patch('app.main.save_strategy') as create,patch('app.main.promote_saved_version') as promote:
            status,h,raw=post(path,p);self.assertEqual(status,200,raw);doc=response_json(raw);self.assertFalse(doc['persisted']);self.assertFalse(doc['promotion_performed']);self.assertEqual(h['cache-control'],'no-store');self.assertEqual(doc['status'],'completed_research_only');self.assertEqual(doc['manifest']['base_version_id'],a.version.version_id);self.assertEqual(doc,response_json(post(path,p)[2]));store.assert_not_called();create.assert_not_called();promote.assert_not_called()
            for mutate in (lambda x:x['dataset'].update(rights_asserted=False),lambda x:x['dataset'].update(source_kind='provider_download'),lambda x:x['version_ids'].append(x['version_ids'][0]),lambda x:x.update(owner_id=str(PRINCIPAL.owner_id)),lambda x:x['config']['split'].update(gap_bars=0),lambda x:x['dataset'].update(requested_end='2099-01-01T00:00:00Z')):
                q=deepcopy(p);mutate(q);self.assertEqual(post(path,q)[0],400)
            store.assert_not_called()
    def test_archive_crossowner_and_cancel_fail_closed(self):
        a,p=self.request_body();path=f'{PATH}/{a.version.strategy_id}/research-preview'
        with patch('app.main.load_strategy_detail',return_value=None),patch('app.main.load_strategy_version_detail') as read:self.assertEqual(post(path,p)[0],404);read.assert_not_called()
        with patch('app.main.load_strategy_detail',return_value=summary(a.version,True)),patch('app.main.load_strategy_version_detail') as read:self.assertEqual(post(path,p)[0],409);read.assert_not_called()
        with patch('app.main.load_strategy_detail',return_value=summary(a.version)),patch('app.main.load_strategy_version_detail',return_value=None):self.assertEqual(post(path,p)[0],404)
        with patch('app.main.load_strategy_detail',return_value=summary(a.version)),patch('app.main.load_strategy_version_detail',return_value=detail(a.version)),patch('app.strategy_lab.research_study.research_study',side_effect=StudyCancelled()),patch('app.main.save_strategy_run') as save:
            self.assertEqual(post(path,p)[0],408);self.assertEqual(post(path,p)[0],408);save.assert_not_called()
