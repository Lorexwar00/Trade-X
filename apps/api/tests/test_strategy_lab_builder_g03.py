"""G03 native builder contract, deterministic synthetic preview and archive guards."""
from copy import deepcopy
import json
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from app.main import app
from app.database import StoreRevisionConflict,StoreNotFound
from app.strategy_lab.strategy_catalog import catalog_document,lint_version_document
from app.strategy_lab.builder_preview import preview_document
from app.strategy_lab.persistence import build_version,content_digest
from asgi_harness import request,response_json
from test_strategy_lab_filter_pipeline_bridge import post,PATH,PRINCIPAL,STRATEGY,T0


def template(index=0):
    cat=next(f['pipeline_catalog'] for f in catalog_document()['families'] if f['rule']=='filter_pipeline_v1')
    return {'rule':'filter_pipeline_v1','engine_version':'filter-pipeline-v1','parameters':{'pipeline':json.dumps(cat['templates'][index]['pipeline']),'simulation':json.dumps(cat['simulation_defaults'])}}


class BuilderG03Tests(TestCase):
    def test_catalogue_fixture_templates_match_authoritative_lint(self):
        fixture=Path(__file__).resolve().parents[2]/'web/tests/fixtures/builder-catalog.json'
        self.assertEqual(json.loads(fixture.read_text()),catalog_document())
        for i in range(2):
            spec=template(i);lint=lint_version_document(spec)
            self.assertTrue(lint['valid'],lint)
            self.assertEqual(lint['semantic_hash'],content_digest({'rule':lint['rule'],'engine_version':lint['engine_version'],'parameters':lint['normalized_parameters']}))
            v1=build_version('alpha',1,spec,created_at=T0);v2=build_version('beta',2,{**spec,'parameters':lint['normalized_parameters']},created_at=T0)
            self.assertNotEqual(v1.content_hash,v2.content_hash);self.assertEqual(v1.parameters,v2.parameters)
            self.assertEqual(lint_version_document({**spec,'parameters':lint['normalized_parameters'],'reason':'new draft'})['semantic_hash'],lint['semantic_hash'])
        changed=template();p=json.loads(changed['parameters']['pipeline']);p['stages'][0]['filters'][0]['threshold']='1';changed['parameters']['pipeline']=json.dumps(p)
        self.assertNotEqual(lint_version_document(changed)['semantic_hash'],lint_version_document(template())['semantic_hash'])
        bad=template();p=json.loads(bad['parameters']['pipeline']);p['stages'][0]['filters'][0]['threshold']='1e10';bad['parameters']['pipeline']=json.dumps(p)
        self.assertFalse(lint_version_document(bad)['valid'])

    def test_preview_actual_asgi_no_save_and_known_trace(self):
        spec=template();path=PATH+'/builder-preview'
        self.assertEqual(post(path,spec,principal=None)[0],401)
        self.assertEqual(post(path,spec,handler=app)[0],503)
        with patch('app.main.save_strategy') as save,patch('app.main.save_strategy_run') as run:
            status,headers,raw=post(path,spec);self.assertEqual(status,200,raw);doc=response_json(raw)
            self.assertEqual(headers['cache-control'],'no-store');self.assertEqual(doc,preview_document(spec));self.assertEqual(doc,json.loads((Path(__file__).resolve().parents[2]/'web/tests/fixtures/builder-preview.json').read_text()));self.assertTrue(doc['synthetic']);self.assertFalse(doc['persisted']);self.assertEqual(doc['trace']['verdict'],'pass');self.assertEqual(doc['unavailable_trace']['verdict'],'unknown')
            self.assertLessEqual(len(doc['chart']),32);self.assertEqual(doc['semantic_hash'],lint_version_document(spec)['semantic_hash'])
            bad=deepcopy(spec);bad['engine_version']='wrong';self.assertFalse(response_json(post(path,bad)[2])['valid'])
            self.assertFalse(response_json(post(path,{'rule':'breakout_20_closes','engine_version':'engine-v1','parameters':{'lookback':'20'}})[2])['valid'])
            save.assert_not_called();run.assert_not_called()

    def test_archive_actual_asgi_owner_csrf_cas_and_strict_shape(self):
        path=PATH+f'/{STRATEGY}/archive';payload={'archived':True,'expected_revision':2}
        self.assertEqual(post(path,payload,principal=None)[0],401);self.assertEqual(post(path,payload,handler=app)[0],503)
        with patch('app.main.save_strategy_archive',return_value={'id':STRATEGY,'archived_at':T0,'revision':3}) as save:
            status,headers,raw=post(path,payload);self.assertEqual(status,200,raw);self.assertEqual(headers['cache-control'],'no-store');save.assert_called_once_with(PRINCIPAL,STRATEGY,2,True)
            self.assertEqual(post(path,{**payload,'archived':1})[0],400)
            self.assertEqual(post(path,{**payload,'owner_id':'untrusted'})[0],400)
            self.assertEqual(save.call_count,1)
        with patch('app.main.save_strategy_archive',side_effect=StoreRevisionConflict):self.assertEqual(post(path,payload)[0],412)
        with patch('app.main.save_strategy_archive',side_effect=StoreNotFound):self.assertEqual(post(path,payload)[0],404)

    def test_archived_quant_is_not_active_or_preview_eligible(self):
        from app.main import _load_strategy_active_only,_active_quant_version
        row={'id':STRATEGY,'active_version_id':'33333333-3333-4333-8333-333333333333','archived_at':T0}
        with patch('app.main.load_strategy_detail',return_value=row),patch('app.main.load_strategy_version_detail') as detail:
            archived=_load_strategy_active_only(PRINCIPAL,STRATEGY)
            self.assertIsNone(_active_quant_version(archived));detail.assert_not_called()
