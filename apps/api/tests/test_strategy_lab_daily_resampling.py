"""G10 D1 session-primary and explicit caller stream derivation proofs."""
from copy import deepcopy
from dataclasses import replace
from datetime import datetime,timedelta,timezone
from decimal import Decimal as D
from unittest import TestCase
from unittest.mock import patch
import json
from app.strategy_lab.core import Bar
from app.strategy_lab.advanced_pipeline import Stream,Session,StreamEvidence,Evidence
from app.strategy_lab.advanced_contract import parse_version_parameters,canonical_parameters,parse_preview_dataset,_evidence_document,preview_manual
from app.strategy_lab.portfolio_simulation import simulate
from app.strategy_lab.persistence import content_digest,result_payload,version_spec
from app.strategy_lab.portfolio_contract import capital_documents
from app.strategy_lab.research_study import research_study
from test_strategy_lab_portfolio_simulation import leg,policy,stamp
from test_strategy_lab_capital_bridge import dataset_for,summary,detail
from test_strategy_lab_filter_pipeline_bridge import post,PATH
from asgi_harness import response_json

def configure(a,streams,primary,condition_stream):
    params=dict(a.version.parameters);d=json.loads(params['pipeline']);d['streams']=[s.document() for s in streams];d['primary']=primary;d['stages'][0]['group']['filters'][0]['left']['stream']=condition_stream
    params['pipeline']=json.dumps(d);v=replace(a.version,parameters=tuple(sorted(canonical_parameters(params).items())))
    return v

def daily_case(days=5,late=(),missing=()):
    a=leg([(100,103,100,100,100)]*days,q='1',op='ge');scope=replace(a.evidence.streams[0].stream,interval_seconds=86400,bar_mode='session_day')
    opens=datetime(2026,1,2,14,30,tzinfo=timezone.utc);sessions=[];bars=[]
    for i in range(days):
        day=opens+timedelta(days=(i if i==0 else i+2));end=day+timedelta(hours=3 if i==1 else 6,minutes=30)
        sessions.append(Session(day,end,day.date()))
        if i not in missing:bars.append(Bar(scope.symbol,day,end,end+timedelta(seconds=1 if i in late else 0),D(100),D(103),D(100),D(100),100))
    version=configure(a,[scope],scope.id,scope.id)
    return replace(a,version=version,evidence=Evidence((StreamEvidence(scope,tuple(sessions),tuple(bars)),),'synthetic',True),policy=replace(a.policy,entry_expiry_minutes=10080)),tuple(sessions)

def raw_for(a,start,end):
    return {'source_kind':'caller_declared_retrospective','source_description':'owned synthetic session fixture','rights_asserted':True,'requested_start':start.isoformat(),'requested_end':end.isoformat(),'streams':[stream_raw(s) for s in a.evidence.streams]}
def stream_raw(s):
    return {'stream':s.stream.document(),'sessions':[{'open':x.opens.isoformat(),'close':x.closes.isoformat(),**({'trading_day':x.trading_day.isoformat()} if x.trading_day is not None else {})} for x in s.sessions],'bars':[{k:result_payload({'x':getattr(b,k)})['x'] for k in ('bar_start','bar_end','available_at','open','high','low','close','volume')} for b in s.bars],'quotes':[]}

class DailyAndResampleTests(TestCase):
    def test_daily_actual_weekend_next_open_early_close_and_expiry(self):
        a,s=daily_case();p=policy(mark_max_age_minutes=10080);r=simulate([a],p,requested_start=s[0].closes,requested_end=s[-1].closes+timedelta(microseconds=1));fills=r['fills']
        self.assertEqual(fills[0]['signal_at'],s[0].closes);self.assertEqual(fills[0]['at'],s[1].opens);self.assertEqual(fills[1]['at'],s[1].closes)
        self.assertEqual(fills[1]['phase'],'exit');self.assertEqual(fills[0]['price'],D(100));self.assertEqual(fills[1]['price'],D(102));self.assertEqual(r['session_day_execution_scopes'],['SYNTHETIC:ONE']);self.assertGreater(s[1].opens-s[0].closes,timedelta(days=2));self.assertEqual(s[1].closes-s[1].opens,timedelta(hours=3,minutes=30))
        short_expiry=replace(a,policy=replace(a.policy,entry_expiry_minutes=60));q=simulate([short_expiry],p,requested_start=s[0].closes,requested_end=s[-1].closes+timedelta(microseconds=1));self.assertTrue(any(x['reason']=='candidate_expired' for x in q['signals']));self.assertEqual(q['fills'],[])
    def test_daily_late_exit_and_quote_missing_never_fabricate(self):
        a,s=daily_case(late=(1,));p=policy(mark_max_age_minutes=10080);r=simulate([a],p,requested_start=s[0].closes,requested_end=s[-1].closes+timedelta(microseconds=1));self.assertEqual(len(r['fills']),1);self.assertTrue(r['open_positions'][0]['unresolved']);self.assertIsNone(r['final_equity'])
        q=simulate([replace(a,policy=replace(a.policy,fill_mode='quote_at_detection'))],p,requested_start=s[0].closes,requested_end=s[-1].closes+timedelta(microseconds=1));self.assertEqual(q['fills'],[]);self.assertTrue(any(x['reason']=='eligible_quote_or_size_unavailable' for x in q['signals']))
    def test_daily_actual_capital_route_and_study(self):
        a,s=daily_case(days=24);p=policy(mark_max_age_minutes=10080);raw=raw_for(a,s[0].closes,s[-1].closes+timedelta(microseconds=1));body={'version_id':a.version.version_id,'dataset':raw,'leg_policy':result_payload(a.policy),'portfolio_policy':result_payload(p)}
        path=f'{PATH}/{a.version.strategy_id}/capital-preview'
        with patch('app.main.load_strategy_detail',return_value=summary(a.version)),patch('app.main.load_strategy_version_detail',return_value=detail(a.version)),patch('app.main.save_strategy_run') as store:
            status,_,r=post(path,body);self.assertEqual(status,200,r);d=response_json(r);self.assertTrue(d['result']['fills']);self.assertFalse(d['persisted']);store.assert_not_called()
        config={'requested_start':None,'requested_end':None,'split':{'mode':'rolling','train_bars':6,'validation_bars':5,'oos_bars':5,'fold_count':1,'gap_bars':1,'min_closed_trades':2},'optimizer':None,'seed':87,'bootstrap_block':2,'bootstrap_reps':100,'ablation':None}
        data=research_study([a.version],raw,result_payload(a.policy),result_payload(p),config);self.assertTrue(data['candidate_ranking']);self.assertFalse(data['as_observed']);self.assertEqual(data['selection_digest'],content_digest(data['selection_seal']))
    def resample_case(self,late=False):
        a=leg([(100,101,99,100+i,100) if i==0 else (100,103,99,102,100) for i in range(10)],q='1',op='ge',late=(4,) if late else ())
        source=a.evidence.streams[0];session=replace(source.sessions[0],trading_day=source.sessions[0].opens.date());source=replace(source,sessions=(session,))
        higher=replace(source.stream,id='higher',interval_seconds=300);day=replace(source.stream,id='daily',interval_seconds=86400,bar_mode='session_day')
        v=configure(a,[source.stream,higher,day],source.stream.id,higher.id);a=replace(a,version=v,evidence=Evidence((source,),'synthetic',True));raw=raw_for(a,stamp(1),stamp(10)+timedelta(microseconds=1));raw['derive_streams']=[{'target':'higher','source':source.stream.id},{'target':'daily','source':source.stream.id}]
        return a,raw
    def test_resample_complete_same_scope_availability_digest_and_no_quote(self):
        a,raw=self.resample_case(late=True);spec,_=parse_version_parameters(dict(a.version.parameters));e,_,_,_=parse_preview_dataset(spec,raw);ss={s.stream.id:s for s in e.streams}
        self.assertEqual(e.derivations,(('daily','asset'),('higher','asset')));self.assertEqual(len(ss['higher'].bars),2);self.assertEqual(ss['higher'].bars[0].available_at,stamp(5)+timedelta(seconds=1));self.assertEqual(ss['higher'].bars[0].volume,500);self.assertEqual(len(ss['daily'].bars),1);self.assertEqual(ss['daily'].bars[0].volume,1000);self.assertEqual(ss['daily'].quotes,());self.assertEqual(ss['higher'].quotes,())
        direct=deepcopy(raw);direct.pop('derive_streams');direct['streams']=[stream_raw(s) for s in e.streams];manual,_,_,_=parse_preview_dataset(spec,direct)
        self.assertNotEqual(content_digest(_evidence_document(e)),content_digest(_evidence_document(manual)))
        x=preview_manual(dict(a.version.parameters),raw);self.assertEqual(x['derived_streams'],[{'target':'daily','source':'asset'},{'target':'higher','source':'asset'}]);decision=next(y for y in x['decisions'] if y['cutoff']==stamp(5).isoformat());self.assertEqual(decision['verdict'],'unknown')
        with patch('app.main.save_strategy') as save,patch('app.main.save_strategy_run') as store:
            status,_,resp=post(PATH+'/advanced-preview',{'version':{k:version_spec(a.version)[k] for k in ('rule','engine_version','parameters')},'dataset':raw});self.assertEqual(status,200,resp);doc=response_json(resp);self.assertEqual(doc['derived_streams'],x['derived_streams']);self.assertFalse(doc['persisted']);save.assert_not_called();store.assert_not_called()
        missing=deepcopy(raw);missing['streams'][0]['bars'].pop(1);m,_,_,_=parse_preview_dataset(spec,missing);ms={s.stream.id:s for s in m.streams};self.assertEqual(len(ms['higher'].bars),1);self.assertEqual(len(ms['daily'].bars),0)
    def test_resample_deny_chain_overwrite_wrong_scope_missing_rights(self):
        a,raw=self.resample_case();spec,_=parse_version_parameters(dict(a.version.parameters))
        for mutate in [lambda x:x['derive_streams'][1].update(source='higher'),lambda x:x['derive_streams'].append({'target':'higher','source':'asset'}),lambda x:x['derive_streams'][0].update(target='asset'),lambda x:x.update(rights_asserted=False),lambda x:x['derive_streams'].pop()]:
            b=deepcopy(raw);mutate(b)
            with self.assertRaises(ValueError):parse_preview_dataset(spec,b)
        params=dict(a.version.parameters);doc=json.loads(params['pipeline']);doc['streams'][1]['currency']='EUR';params['pipeline']=json.dumps(doc);bad,_=parse_version_parameters(params)
        with self.assertRaises(ValueError):parse_preview_dataset(bad,raw)
        m,r,prov,_=capital_documents([(a.version,raw,result_payload(a.policy))],result_payload(policy()),retain=False,rights_asserted=False)
        self.assertEqual(m['versions'][0]['derived_streams'],[{'target':'daily','source':'asset'},{'target':'higher','source':'asset'}]);self.assertFalse(r['raw_retained']);self.assertEqual(m['manifest_hash'],content_digest({k:v for k,v in m.items() if k!='manifest_hash'}))
