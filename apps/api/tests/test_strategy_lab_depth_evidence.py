"""Declared L2 only: golden, point-in-time and actual ASGI non-persistence."""
import json,unittest
from datetime import timedelta
from dataclasses import replace
from decimal import Decimal as D
from unittest.mock import patch
from app.strategy_lab.depth_evidence import Level,Snapshot,Depth,parse_depth,DEPTH_METRIC
from app.strategy_lab.advanced_pipeline import Quote,Indicator,Ref,Evidence,Session,effective_evidence,resample_closed,evaluate
from app.strategy_lab.advanced_contract import preview_manual,preview_synthetic,_evidence_document
from app.strategy_lab.persistence import content_digest,build_version,result_payload
from app.strategy_lab.research_study import clipped,window
from test_strategy_lab_trade_features import tm,spec,observation
from test_strategy_lab_advanced_pipeline import stream,evidence
from test_strategy_lab_filter_pipeline_bridge import parameters as v1_parameters,post,PATH
from test_strategy_lab_advanced_bridge import response_json

def sample():
 a=stream();base=evidence(a,[100]*5);t=tm(1)-timedelta(seconds=1)
 snap=Snapshot(t,tm(1),True,(Level(D('99.99'),D(2)),Level(D('99.98'),D(7))),(Level(D('100.01'),D(2)),Level(D('100.02'),D(1))))
 q=Quote(t,tm(1),D('99.99'),D('100.01'),D(2),D(2))
 return a,replace(base,quotes=(q,),depth=Depth(D('.01'),(snap,)))
def obs(a,data,n=2,cut=1,max_age=10):
 return observation(spec(Ref(a.id,Indicator(DEPTH_METRIC,n,max_age_seconds=max_age)),(a,)),Evidence((data,),'caller_declared_retrospective',True),cut)
def rawdata(a,base):
 return {'source_kind':'caller_declared_retrospective','source_description':'owned synthetic L2 fixture','rights_asserted':True,'requested_start':tm(1).isoformat(),'requested_end':(tm(1)+timedelta(microseconds=1)).isoformat(),'streams':[{'stream':a.document(),'sessions':[{'open':x.opens.isoformat(),'close':x.closes.isoformat()} for x in base.sessions],'bars':[{'bar_start':x.bar_start.isoformat(),'bar_end':x.bar_end.isoformat(),'available_at':x.available_at.isoformat(),**{k:str(getattr(x,k)) for k in ('open','high','low','close')},'volume':x.volume} for x in base.bars],'quotes':[{'event_at':q.event_at.isoformat(),'available_at':q.available_at.isoformat(),**{k:None if getattr(q,k) is None else str(getattr(q,k)) for k in ('bid','ask','bid_size','ask_size')}} for q in base.quotes],**({'depth_book':base.depth.document()} if base.depth is not None else {})}]}
class DepthTests(unittest.TestCase):
 def test_golden_top_n_and_no_quote_inference(self):
  a,b=sample();o=obs(a,b);self.assertEqual(o.reading.value,D('.5'));self.assertEqual(o.reading.sample_count,4);self.assertEqual(o.available_at,tm(1));self.assertEqual(o.evidence_at,b.depth.snapshots[0].event_at);self.assertEqual(obs(a,b,1).reading.value,D(0))
  self.assertEqual(obs(a,b,3).reading.reason,'depth_top_levels_incomplete');self.assertEqual(obs(a,replace(b,depth=None)).reading.reason,'depth_unavailable');self.assertEqual(obs(a,b,cut=2).reading.reason,'depth_stale')
  self.assertEqual(obs(a,replace(b,depth=replace(b.depth,snapshots=(replace(b.depth.snapshots[0],complete=False),)))).reading.reason,'depth_top_levels_incomplete')
  self.assertEqual(obs(a,replace(b,quotes=())).reading.reason,'depth_comparable_bbo_unavailable')
  self.assertEqual(obs(a,replace(b,quotes=(replace(b.quotes[0],bid_size=None),))).reading.reason,'depth_comparable_bbo_quantity_unavailable')
  for bad in [replace(b.quotes[0],bid=D('99.98')),replace(b.quotes[0],bid_size=D(3))]:
   self.assertEqual(obs(a,replace(b,quotes=(bad,))).reading.reason,'depth_comparable_bbo_contradiction')
 def test_causal_future_late_contradiction_and_scope(self):
  a,b=sample();s=b.depth.snapshots[0];q=b.quotes[0];late=replace(q,available_at=tm(2));old=obs(a,replace(b,quotes=(late,)))
  self.assertEqual(old.reading.reason,'depth_comparable_bbo_unavailable')
  self.assertEqual(old,obs(a,replace(b,quotes=(replace(late,bid_size=D(999)),))))
  future=replace(s,event_at=tm(2),available_at=tm(2),complete=False);future_q=replace(q,event_at=tm(2),available_at=tm(2),bid_size=D(999));extra=replace(b,depth=replace(b.depth,snapshots=(s,future)),quotes=(q,future_q))
  sp=spec(Ref('asset',Indicator(DEPTH_METRIC,2,max_age_seconds=10)),(a,));args=dict(requested_start=tm(1),requested_end=tm(1)+timedelta(microseconds=1));self.assertEqual(evaluate(sp,Evidence((b,),'caller_declared_retrospective',True),**args),evaluate(sp,Evidence((extra,),'caller_declared_retrospective',True),**args))
  self.assertEqual(obs(a,b),obs(a,extra));self.assertEqual(b.depth.document(),extra.depth.clipped(tm(1)).document())
  e=Evidence((extra,),'caller_declared_retrospective',True);self.assertEqual(clipped(e,window((tm(1),))).streams[0].depth.document(),b.depth.document());self.assertIsNone(clipped(e,window((tm(0),))).streams[0].depth)
  separated=replace(b,sessions=(Session(tm(0),tm(1)),Session(tm(2),tm(5))),bars=(b.bars[0],)+b.bars[2:]);self.assertEqual(obs(a,separated,cut=3,max_age=300).reading.reason,'depth_unavailable','no carry across closed/reopened session')
  later=obs(a,extra,cut=2);self.assertEqual(later.reading.reason,'depth_top_levels_incomplete','do not use older complete snapshot after newer visible incomplete')
  derived=resample_closed(b,replace(a,id='higher',interval_seconds=300),as_of=tm(5));self.assertIsNone(derived.depth);self.assertEqual(derived.quotes,())
 def test_strict_parser_bounds_and_mask(self):
  a,b=sample();s=b.depth.snapshots[0];d=b.depth;raw=d.document()
  for bad in [dict(raw,quantity_unit='ticks'),dict(raw,price_basis='other'),dict(raw,tick='0.03'),dict(raw,snapshots=[{**raw['snapshots'][0],'complete':1}]),dict(raw,snapshots=[{**raw['snapshots'][0],'bids':list(reversed(raw['snapshots'][0]['bids']))}]),dict(raw,snapshots=[{**raw['snapshots'][0],'bids':[{'price':'101','quantity':'2'}]}]),dict(raw,snapshots=[{**raw['snapshots'][0],'bids':[{'price':'99.99','quantity':'0'}]}]),dict(raw,snapshots=raw['snapshots']*2)]:
   with self.assertRaises(ValueError):parse_depth(bad,lambda t:__import__('datetime').datetime.fromisoformat(t))
  with self.assertRaises(ValueError):replace(b,depth=replace(d,snapshots=(replace(s,event_at=tm(6),available_at=tm(6)),)))
  e=Evidence((b,),'caller_declared_retrospective',True);self.assertEqual(effective_evidence(e,volume_unit='quantity',quote_size_unit='quantity'),e)
  for units in [{'volume_unit':'unknown_or_ticks'},{'volume_unit':'quantity','quote_size_unit':'unknown'}]:
   eff=effective_evidence(e,**units);self.assertIsNone(eff.streams[0].depth);self.assertIsNone(obs(a,eff.streams[0]).reading.value);self.assertNotEqual(content_digest(_evidence_document(e)),content_digest(_evidence_document(eff)))
  self.assertNotIn('depth_book',_evidence_document(Evidence((replace(b,depth=None),),'caller_declared_retrospective',True))['streams'][0])
 def test_actual_asgi_no_save_and_rights(self):
  a,b=sample();sp=spec(Ref('asset',Indicator(DEPTH_METRIC,2,max_age_seconds=10)),(a,));params={'pipeline':sp.canonical_json(),'simulation':v1_parameters()['simulation']};version={'rule':'filter_pipeline_v2','engine_version':'filter-pipeline-v2','parameters':params};raw=rawdata(a,b)
  def left(doc):return doc['decisions'][0]['groups'][0]['filters'][0]['left']
  self.assertEqual(left(preview_manual(params,raw))['value'],'0.5')
  self.assertEqual(left(preview_synthetic(params))['reason'],'depth_unavailable')
  with patch('app.main.save_strategy_run',side_effect=AssertionError('no save')) as save:
   status,_,resp=post(PATH+'/advanced-preview',{'version':version,'dataset':raw});self.assertEqual(status,200,resp);doc=response_json(resp);self.assertFalse(doc['persisted']);self.assertFalse(doc['provider_verified']);self.assertEqual(left(doc)['value'],'0.5')
   raw['streams'][0]['quotes'][0]['bid_size']='3';status,_,resp=post(PATH+'/advanced-preview',{'version':version,'dataset':raw});self.assertEqual(status,200,resp);self.assertEqual(left(response_json(resp))['reason'],'depth_comparable_bbo_contradiction')
   bad=rawdata(a,b);bad['streams'][0]['stream']['feed']='different';self.assertEqual(post(PATH+'/advanced-preview',{'version':version,'dataset':bad})[0],400)
   self.assertEqual(post(PATH+'/advanced-preview',{'version':version,'dataset':{**raw,'rights_asserted':False}})[0],400);save.assert_not_called()

def with_depth(a):
 p=dict(a.version.parameters);doc=json.loads(p['pipeline']);f=doc['stages'][0]['group']['filters'][0];f['left']['indicator']={'metric':DEPTH_METRIC,'period':2,'max_age_seconds':10};f['operator']='gt';f['right']={'kind':'threshold','value':'0'};p['pipeline']=json.dumps(doc)
 v=build_version(a.version.strategy_id,a.version.version_number,{'rule':'filter_pipeline_v2','engine_version':'filter-pipeline-v2','parameters':p},version_id=a.version.version_id,created_at=a.version.created_at)
 base=a.evidence.streams[0];snapshots=[];quotes=[]
 for b in base.bars:
  t=b.bar_end-timedelta(seconds=1);bid=b.close-D('.01');ask=b.close+D('.01')
  snapshots.append(Snapshot(t,b.available_at,True,(Level(bid,D(2)),Level(bid-D('.01'),D(7))),(Level(ask,D(2)),Level(ask+D('.01'),D(1)))))
  quotes.append(Quote(t,b.available_at,bid,ask,D(2),D(2)))
 return replace(a,version=v,evidence=replace(a.evidence,streams=(replace(base,quotes=tuple(quotes),depth=Depth(D('.01'),tuple(snapshots))),)))

class DepthConsumerTests(unittest.TestCase):
 def test_capital_study_scanner_mask_and_provenance(self):
  from test_strategy_lab_portfolio_simulation import leg,BASE,run as cap_run,policy,terms
  from test_strategy_lab_capital_bridge import dataset_for
  from app.strategy_lab.portfolio_contract import capital_documents
  from app.strategy_lab.screening import ScreenData,screen
  from test_strategy_lab_screening_context import member,universe,filters
  from test_strategy_lab_research_study import study_input,run as study_run
  a=with_depth(leg(BASE,symbol='DEMO'));masked=replace(a,policy=replace(a.policy,terms=terms(volume_unit='unknown_or_ticks')))
  self.assertGreater(cap_run(a)['signal_counts']['SYNTHETIC:DEMO']['pass'],0)
  self.assertEqual(cap_run(masked)['signal_counts']['SYNTHETIC:DEMO']['unknown'],4);self.assertFalse(cap_run(masked)['fills'])
  unknown_bbo=replace(a,policy=replace(a.policy,terms=terms(quote_size_unit='unknown')));self.assertEqual(cap_run(unknown_bbo)['signal_counts']['SYNTHETIC:DEMO']['unknown'],4)
  raw=dataset_for(a);raw['streams'][0]['quotes']=rawdata(a.evidence.streams[0].stream,a.evidence.streams[0])['streams'][0]['quotes'];raw['streams'][0]['depth_book']=a.evidence.streams[0].depth.document()
  m,r,p,_=capital_documents([(a.version,raw,result_payload(a.policy))],result_payload(policy()),retain=False,rights_asserted=False);self.assertNotIn('effective_evidence_digest',m['versions'][0]);self.assertTrue(r['fills'])
  m,r,p,_=capital_documents([(a.version,raw,result_payload(masked.policy))],result_payload(policy()),retain=False,rights_asserted=False);self.assertNotEqual(m['versions'][0]['evidence_digest'],m['versions'][0]['effective_evidence_digest']);self.assertEqual(p['effective_evidence_digests'],[m['versions'][0]['effective_evidence_digest']]);self.assertFalse(r['fills'])
  mem=member();s=ScreenData(mem.instrument_id,a.version.version_id,'asset',a.evidence,tm(1),tm(5),'owned synthetic','quantity')
  sc=screen(universe(mem),[a.version],[s],filters(),as_of=tm(1));self.assertEqual(sc['rows'][0]['outcome'],'candidate')
  sc=screen(universe(mem),[a.version],[replace(s,volume_unit='unknown_or_ticks')],filters(),as_of=tm(1));self.assertEqual(sc['rows'][0]['outcome'],'unknown');self.assertNotEqual(sc['rows'][0]['effective_evidence_digest'],sc['rows'][0]['evidence_digest'])
  a0,raw,c=study_input();a0=with_depth(a0);raw['streams'][0]['quotes']=rawdata(a0.evidence.streams[0].stream,a0.evidence.streams[0])['streams'][0]['quotes'];raw['streams'][0]['depth_book']=a0.evidence.streams[0].depth.document()
  self.assertEqual(study_run(a0,raw,c)['status'],'completed_research_only')
  bad=replace(a0,policy=replace(a0.policy,terms=replace(a0.policy.terms,quote_size_unit='unknown')));no=study_run(bad,raw,c);self.assertEqual(no['status'],'INCONCLUSIVE');self.assertIsNone(no['oos']);self.assertNotEqual(no['manifest']['source_evidence_digest'],no['manifest']['effective_evidence_digest'])
