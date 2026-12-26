from copy import deepcopy
from dataclasses import replace
from datetime import datetime,timedelta,timezone
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4
from app.strategy_lab.context_history_rank import rank_history,rank_request
from app.strategy_lab.research_history import summarize
from app.strategy_lab.persistence import content_digest
from test_strategy_lab_research_study import study_input,run
from test_strategy_lab_capital_bridge import detail
from test_strategy_lab_filter_pipeline_bridge import post,PATH
from asgi_harness import response_json

class ContextHistoryTests(TestCase):
 @classmethod
 def setUpClass(cls):
    a,raw,c=study_input();v=replace(a.version,version_id=str(uuid4()),version_number=2);summary=summarize(a.version,'chronological_study','caller_declared_retrospective',run(a,raw,c,[a.version,v]));cls.a=a.version;cls.v=v;cls.scope=summary['scope_digest'];cls.source=summary['source_kind'];cls.ctx=summary['context_rows'][0]['context'];cls.t=datetime(2026,6,1,tzinfo=timezone.utc);cls.cut=cls.t+timedelta(days=3)
    cls.record={'id':str(uuid4()),'kind':summary['kind'],'strategy_id':a.version.strategy_id,'version_id':a.version.version_id,'version_hash':a.version.content_hash,'source_kind':cls.source,'recorded_at':cls.t.isoformat(),'retention':{'state':'visible'},'summary':summary,'summary_digest':content_digest(summary)}
    cls.versions={x.version_id:x.content_hash for x in (a.version,v)}
 def rank(self,records,minimum=1,windows=2):return rank_history(records,self.versions,self.scope,self.source,self.ctx,self.cut,minimum,windows)
 def test_actual_study_saved_versions_prior_only_dedup(self):
    r=self.rank([self.record]);self.assertEqual(r['status'],'prior_context_diagnostic');self.assertEqual(len(r['matched_windows']),2);self.assertEqual(r['suggested_version_id'],min(self.versions));self.assertTrue(all(x['closed_cycles']==12 for x in r['matrix']));self.assertFalse(r['oos_used']);self.assertFalse(r['promotion_performed'])
    later=deepcopy(self.record);later['id']=str(uuid4());later['recorded_at']=(self.t+timedelta(days=1)).isoformat()
    for row in later['summary']['context_rows']:row['validation_score']='999'
    later['summary_digest']=content_digest(later['summary']);z=self.rank([later,self.record]);self.assertEqual(z['matrix'],r['matrix']);self.assertEqual(z['matched_windows'],r['matched_windows']);self.assertEqual(z['excluded']['overlap'],2)
    self.assertEqual(self.rank([later,self.record]),self.rank([self.record,later]))
 def test_future_hidden_unmatched_and_insufficient_no_suggestion(self):
    for mutate in (lambda x:x.update(recorded_at=self.cut.isoformat()),lambda x:x['retention'].update(state='hidden'),lambda x:x['summary']['candidates'][1].update(kind='ephemeral_threshold'),lambda x:x['summary']['context_rows'].pop(1),lambda x:x['summary']['context_rows'][1].update(available_at=self.cut.isoformat()),lambda x:x['summary']['context_rows'][1].update(candidate_hash='0'*64)):
        bad=deepcopy(self.record);mutate(bad);result=self.rank([bad]);self.assertEqual(result['status'],'INCONCLUSIVE');self.assertIsNone(result['suggested_version_id'])
    self.assertIsNone(self.rank([self.record],minimum=99)['suggested_version_id'])
    oos=deepcopy(self.record);oos['summary']['oos_metrics']['return_pct']='999';self.assertEqual(self.rank([oos])['matrix'],self.rank([self.record])['matrix'])
 def test_actual_asgi_owner_verified_versions_and_retention_intent(self):
    body={'version_ids':list(self.versions),'scope_digest':self.scope,'source_kind':self.source,'context':self.ctx,'decision_at':self.cut.isoformat(),'min_closed_cycles':1,'min_matched_windows':2}
    # Use explicit actual recorded timestamp in the past relative to the test clock.
    now=datetime.now(timezone.utc);body['decision_at']=now.isoformat();rec=deepcopy(self.record);rec['recorded_at']=(now-timedelta(seconds=1)).isoformat()
    by={self.a.version_id:self.a,self.v.version_id:self.v};path=f'{PATH}/{self.a.strategy_id}'
    with patch('app.main.load_strategy_version_detail',side_effect=lambda p,s,v:detail(by[str(v)]) if str(v) in by else None),patch('app.main.load_context_records',return_value=[rec]) as load,patch('app.main.dispose_derived_research',return_value={'state':'hidden','revision':1,'physical_erasure_verified':False}) as dispose:
        self.assertEqual(post(path+'/context-ranking',body,principal=None)[0],401);load.assert_not_called()
        self.assertEqual(post(path+'/context-ranking',{**body,'version_ids':[self.a.version_id,str(uuid4())]})[0],404);load.assert_not_called()
        self.assertEqual(post(path+'/context-ranking',{**body,'min_matched_windows':True})[0],400);load.assert_not_called()
        code,_,raw=post(path+'/context-ranking',body);self.assertEqual(code,200,raw);self.assertEqual(response_json(raw)['status'],'prior_context_diagnostic',raw);self.assertFalse(response_json(raw)['promotion_performed'])
        d=path+'/research-history/'+rec['id']+'/disposition';payload={'expected_revision':0,'action':'hide','expires_at':None,'confirmed':True}
        self.assertEqual(post(d,{**payload,'confirmed':False})[0],400);dispose.assert_not_called();self.assertEqual(post(d,payload,principal=None)[0],401);dispose.assert_not_called();self.assertEqual(post(d,payload)[0],200);dispose.assert_called_once()
