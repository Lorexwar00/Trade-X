"""New declared granular and paired metrics; no actual market data."""
import json,unittest
from datetime import timedelta
from dataclasses import replace
from decimal import Decimal as D
from app.strategy_lab.advanced_pipeline import *
from app.strategy_lab.advanced_pipeline import _Reader
from app.strategy_lab.trade_evidence import *
from app.strategy_lab.advanced_contract import parse_preview_dataset,_evidence_document,synthetic_inputs,preview_manual
from app.strategy_lab.persistence import content_digest
from test_strategy_lab_advanced_pipeline import O,stream,bars,evidence,group
from test_strategy_lab_filter_pipeline_bridge import parameters as v1_parameters,post,PATH
from test_strategy_lab_advanced_bridge import response_json
from unittest.mock import patch

def tm(n):return O+timedelta(minutes=n)
def one(s,i,cut=1):
 return Trade(tm(cut-1)+timedelta(seconds=i+1),tm(cut),i+1,D(s[0]),D(s[1]))
def spec(ref,streams):
 return AdvancedSpec(streams[0].id,tuple(streams),'same_close',(Stage(group(Condition(ref,'gt','threshold',D(0)))),))
def observation(sp,ev,cut=1):
 return evaluate(sp,ev,requested_start=tm(cut),requested_end=tm(cut)+timedelta(microseconds=1))['decisions'][0].groups[0].filters[0].left
def sample():
 a=stream();base=evidence(a,[100,101,102,103,104]);base=replace(base,bars=(replace(base.bars[0],open=D(100),high=D(101),low=D(100),close=D(101),volume=7),)+base.bars[1:]);t=Tape(D('0.01'),tuple(one(x,i) for i,x in enumerate([('100','2'),('101','3'),('100','1'),('101','1')])),(CompleteInterval(tm(0),tm(1),tm(1)),));return a,replace(base,tape=t)
class TradeFeatureTests(unittest.TestCase):
 def test_poc_tie_vwap_and_roll(self):
  a,base=sample();ev=Evidence((base,),'synthetic',True)
  for key,val in [('trade_poc_price',D(101)),('trade_vwap_price',D(704)/D(7))]:
   sp=spec(Ref('asset',Indicator(key,1)),(a,));o=observation(sp,ev);self.assertAlmostEqual(o.reading.value,val,places=20);self.assertEqual(o.available_at,tm(1));self.assertEqual(o.reading.sample_count,4)
  t=replace(base.tape,trades=tuple(one(x,i) for i,x in enumerate([('101','1'),('100','1'),('100','1'),('101','1')])));tie=replace(base,tape=t,bars=(replace(base.bars[0],open=D(101),volume=4),)+base.bars[1:]);self.assertEqual(observation(spec(Ref('asset',Indicator('trade_poc_price',1)),(a,)),Evidence((tie,),'synthetic',True)).reading.value,D(100))
  self.assertGreater(observation(spec(Ref('asset',Indicator('roll_trade_spread',1)),(a,)),ev).reading.value,D(0))
  self.assertEqual(metric(base.tape,[(tm(0),tm(1)),(tm(2),tm(3))],tm(3),'roll_trade_spread',())[2],'roll_noncontiguous_trade_window')
 def test_no_tape_missing_late_and_future_unchanged(self):
  a,base=sample();sp=spec(Ref('asset',Indicator('trade_poc_price',1)),(a,))
  for tb in [None,replace(base.tape,complete=()),replace(base.tape,complete=(CompleteInterval(tm(0),tm(1),tm(2)),))]:
   self.assertIsNone(observation(sp,Evidence((replace(base,tape=tb),),'synthetic',True)).reading.value)
  future=Trade(tm(1)+timedelta(seconds=1),tm(2),99,D('999'),D('1000'));t=replace(base.tape,trades=base.tape.trades+(future,),complete=base.tape.complete+(CompleteInterval(tm(1),tm(2),tm(2)),));old=observation(sp,Evidence((base,),'synthetic',True));new=observation(sp,Evidence((replace(base,tape=t),),'synthetic',True));self.assertEqual(old,new)
  self.assertEqual(t.clipped(tm(1)).document(),base.tape.document())
 def test_raw_basis_contradiction_and_no_late_peek(self):
  a,base=sample();sp=spec(Ref('asset',Indicator('trade_poc_price',1)),(a,));bad=replace(base,tape=replace(base.tape,trades=(replace(base.tape.trades[0],price=D(999)),)+base.tape.trades[1:]));self.assertEqual(observation(sp,Evidence((bad,),'synthetic',True)).reading.reason,'trade_raw_ohlcv_contradiction_or_empty')
  qty=replace(base,bars=(replace(base.bars[0],volume=999),)+base.bars[1:]);self.assertEqual(observation(sp,Evidence((qty,),'synthetic',True)).reading.reason,'trade_raw_ohlcv_contradiction_or_empty')
  # A non-primary late raw bar does not expose its contradicting OHLCV.
  b=stream('other','OTHER');paired=replace(base,stream=b,bars=tuple(replace(x,symbol=b.symbol) for x in base.bars));late=replace(paired,bars=(replace(paired.bars[0],available_at=tm(2)),)+paired.bars[1:]);sp=spec(Ref('other',Indicator('trade_poc_price',1)),(a,b));one=observation(sp,Evidence((base,late),'synthetic',True));mutated=replace(late,bars=(replace(late.bars[0],high=D(999),volume=999),)+late.bars[1:]);two=observation(sp,Evidence((base,mutated),'synthetic',True));self.assertEqual(one,two);self.assertEqual(one.reading.reason,'trade_raw_basis_missing_or_late')
 def test_strict_cover_and_explicit_units(self):
  a,base=sample()
  for t in (replace(base.tape,complete=(CompleteInterval(tm(0)+timedelta(seconds=1),tm(1),tm(1)),)),):
   with self.assertRaises(ValueError):replace(base,tape=t)
  with self.assertRaises(ValueError):replace(base.tape,tick=D('0.03'))
  with self.assertRaises(ValueError):replace(base.tape,trades=(replace(base.tape.trades[0],available_at=tm(2)),)+base.tape.trades[1:])
  with self.assertRaises(ValueError):parse_tape({**base.tape.document(),'quantity_unit':'ticks'},lambda t:__import__('datetime').datetime.fromisoformat(t))
  with self.assertRaises(ValueError):replace(base.tape,price_basis='different_price_basis')
 def test_beta_and_residual_no_future_fit(self):
  a,b=stream(),stream('bench','BENCH');aset=evidence(a,['100','110','132','145.2','174.24','191.664']);bset=evidence(b,['100','105','115.5','121.275','133.4025','140.072625'])
  i=Indicator('theil_sen_benchmark_beta',3,benchmark_stream='bench');sp=spec(Ref('asset',i),(a,b));ev=Evidence((aset,bset),'synthetic',True);o=observation(sp,ev,5);self.assertAlmostEqual(o.reading.value,D(2),places=12)
  i=Indicator('benchmark_residual_zscore',3,benchmark_stream='bench');sp=spec(Ref('asset',i),(a,b));self.assertIsNone(observation(sp,ev,5).reading.value) # perfectly fitted residual variance zero
  altered=replace(aset,bars=bars(a,['100','112','130','146','177','190']));actual=observation(sp,Evidence((altered,bset),'synthetic',True),5)
  self.assertIsNotNone(actual.reading.value)
  future=replace(altered,bars=altered.bars[:-1]+(replace(altered.bars[-1],open=D(999),close=D(999),high=D(1000),low=D(998)),));self.assertEqual(actual,observation(sp,Evidence((future,bset),'synthetic',True),5))
  late=replace(bset,bars=bset.bars[:3]+(replace(bset.bars[3],available_at=tm(6)),)+bset.bars[4:]);self.assertEqual(observation(sp,Evidence((altered,late),'synthetic',True),5).reading.reason,'paired_close_missing_late_or_unaligned')
  with self.assertRaises(ValueError):spec(Ref('asset',Indicator('benchmark_residual_zscore',3,benchmark_stream='asset')),(a,b))
 def test_cache_parity_and_source_digest(self):
  a,base=sample();f=Condition(Ref('asset',Indicator('trade_poc_price',1)),'gt','threshold',D(0));sp=AdvancedSpec('asset',(a,),'same_close',(Stage(group(f,f)),));ev=Evidence((base,),'synthetic',True)
  args=dict(requested_start=tm(1),requested_end=tm(1)+timedelta(microseconds=1));a1=evaluate(sp,ev,**args);a2=evaluate(sp,ev,**args,cache_enabled=False);self.assertEqual(a1['decisions'],a2['decisions']);self.assertLess(a1['work'],a2['work'])
  other=replace(base,tape=replace(base.tape,trades=(replace(base.tape.trades[0],quantity=D(100)),)+base.tape.trades[1:]),bars=(replace(base.bars[0],volume=105),)+base.bars[1:]);self.assertNotEqual(content_digest(_evidence_document(ev)),content_digest(_evidence_document(Evidence((other,),'synthetic',True))))
  self.assertNotEqual(observation(sp,ev),observation(sp,Evidence((other,),'synthetic',True)))
 def test_fixture_native_manual_parser(self):
  a,base=sample();sp=spec(Ref('asset',Indicator('trade_poc_price',1)),(a,))
  sim=json.loads(v1_parameters()['simulation']);params={'pipeline':sp.canonical_json(),'simulation':json.dumps(sim)}
  _,eff,_,_,_=synthetic_inputs(params);self.assertIsNotNone(eff.streams[0].tape)
  raw={'source_kind':'caller_declared_retrospective','source_description':'owned synthetic test data','rights_asserted':True,'requested_start':tm(1).isoformat(),'requested_end':(tm(1)+timedelta(microseconds=1)).isoformat(),'streams':[{'stream':a.document(),'sessions':[{'open':x.opens.isoformat(),'close':x.closes.isoformat()} for x in base.sessions],'bars':[{'bar_start':x.bar_start.isoformat(),'bar_end':x.bar_end.isoformat(),'available_at':x.available_at.isoformat(),**{k:str(getattr(x,k)) for k in ('open','high','low','close')},'volume':x.volume} for x in base.bars],'quotes':[],'trade_tape':base.tape.document()}]}
  r=preview_manual(params,raw);self.assertEqual(r['decisions'][0]['groups'][0]['filters'][0]['left']['value'],'101');self.assertFalse(r['persisted']);self.assertFalse(r['provider_verified'])
  with self.assertRaises(ValueError):preview_manual(params,{**raw,'rights_asserted':False})
  with patch('app.main.save_strategy_run',side_effect=AssertionError('no save')) as save:
   status,_,resp=post(PATH+'/advanced-preview',{'version':{'rule':'filter_pipeline_v2','engine_version':'filter-pipeline-v2','parameters':params},'dataset':raw});self.assertEqual(status,200,resp);self.assertEqual(response_json(resp)['decisions'][0]['groups'][0]['filters'][0]['left']['value'],'101');save.assert_not_called()
   status,_,resp=post(PATH+'/advanced-preview',{'version':{'rule':'filter_pipeline_v2','engine_version':'filter-pipeline-v2','parameters':params},'dataset':{**raw,'rights_asserted':False}});self.assertEqual(status,400,resp);save.assert_not_called()

def with_tape(a):
    from app.strategy_lab.persistence import build_version,version_spec
    p=dict(a.version.parameters);doc=json.loads(p['pipeline']);f=doc['stages'][0]['group']['filters'][0];f['left']['indicator']={'metric':'trade_poc_price','period':1};f['operator']='gt';f['right']={'kind':'threshold','value':'0'};p['pipeline']=json.dumps(doc)
    v=build_version(a.version.strategy_id,a.version.version_number,{'rule':'filter_pipeline_v2','engine_version':'filter-pipeline-v2','parameters':p},version_id=a.version.version_id,created_at=a.version.created_at)
    base=a.evidence.streams[0];trades=[];complete=[]
    for bar in base.bars:
        dt=(bar.bar_end-bar.bar_start)/5
        for i,price in enumerate((bar.open,bar.low,bar.high,bar.close),1):
            trades.append(Trade(bar.bar_start+dt*i,bar.available_at,len(trades)+1,price,D(bar.volume)/D(4)))
        complete.append(CompleteInterval(bar.bar_start,bar.bar_end,bar.available_at))
    return replace(a,version=v,evidence=replace(a.evidence,streams=(replace(base,tape=Tape(D('0.01'),tuple(trades),tuple(complete))),)))

class EffectiveEvidenceTests(unittest.TestCase):
 def test_portfolio_scanner_study_unit_mask_and_provenance(self):
  from test_strategy_lab_portfolio_simulation import leg,BASE,run as cap_run,policy,terms
  from test_strategy_lab_capital_bridge import dataset_for
  from app.strategy_lab.portfolio_contract import capital_documents
  from app.strategy_lab.persistence import result_payload
  from app.strategy_lab.screening import ScreenData,screen
  from test_strategy_lab_screening_context import member,universe,filters
  from test_strategy_lab_research_study import study_input,run as study_run
  a=with_tape(leg(BASE,symbol='DEMO'));masked=replace(a,policy=replace(a.policy,terms=terms(volume_unit='unknown_or_ticks')))
  original=cap_run(a);self.assertGreater(original['signal_counts']['SYNTHETIC:DEMO']['pass'],0);self.assertTrue(original['fills'])
  unknown=cap_run(masked);self.assertEqual(unknown['signal_counts']['SYNTHETIC:DEMO']['unknown'],4);self.assertFalse(unknown['fills'])
  raw=dataset_for(a);raw['streams'][0]['trade_tape']=a.evidence.streams[0].tape.document()
  m,r,p,_=capital_documents([(a.version,raw,result_payload(a.policy))],result_payload(policy()),retain=False,rights_asserted=False);self.assertNotIn('effective_evidence_digest',m['versions'][0]);self.assertTrue(r['fills'])
  m,r,p,_=capital_documents([(a.version,raw,result_payload(masked.policy))],result_payload(policy()),retain=False,rights_asserted=False);self.assertNotEqual(m['versions'][0]['evidence_digest'],m['versions'][0]['effective_evidence_digest']);self.assertEqual(p['effective_evidence_digests'],[m['versions'][0]['effective_evidence_digest']]);self.assertFalse(r['fills'])
  mem=member();s=ScreenData(mem.instrument_id,a.version.version_id,'asset',a.evidence,tm(1),tm(5),'owned synthetic','quantity')
  sc=screen(universe(mem),[a.version],[s],filters(),as_of=tm(1));self.assertEqual(sc['rows'][0]['outcome'],'candidate')
  sc=screen(universe(mem),[a.version],[replace(s,volume_unit='unknown_or_ticks')],filters(),as_of=tm(1));self.assertEqual(sc['rows'][0]['outcome'],'unknown');self.assertNotEqual(sc['rows'][0]['effective_evidence_digest'],sc['rows'][0]['evidence_digest'])
  a0,raw,c=study_input();a0=with_tape(a0);raw['streams'][0]['trade_tape']=a0.evidence.streams[0].tape.document();known=study_run(a0,raw,c);self.assertEqual(known['status'],'completed_research_only')
  bad=replace(a0,policy=replace(a0.policy,terms=replace(a0.policy.terms,volume_unit='unknown_or_ticks')));no=study_run(bad,raw,c);self.assertEqual(no['status'],'INCONCLUSIVE');self.assertIsNone(no['oos']);self.assertNotEqual(no['manifest']['source_evidence_digest'],no['manifest']['effective_evidence_digest'])
 def test_portfolio_unknown_quote_size_masks_signal(self):
  from test_strategy_lab_portfolio_simulation import leg,BASE,run as cap_run,terms
  from app.strategy_lab.persistence import build_version
  a=leg(BASE,symbol='DEMO',quotes=(Quote(tm(1)-timedelta(seconds=1),tm(1),D(99),D(100),D(15),D(4)),))
  p=dict(a.version.parameters);flow=json.loads(p['pipeline']);f=flow['stages'][0]['group']['filters'][0];f['left']['indicator']={'metric':'l1_size_imbalance','period':1,'max_age_seconds':10};f['operator']='gt';f['right']={'kind':'threshold','value':'0'};p['pipeline']=json.dumps(flow);v=build_version(a.version.strategy_id,1,{'rule':'filter_pipeline_v2','engine_version':'filter-pipeline-v2','parameters':p},version_id=a.version.version_id,created_at=a.version.created_at);a=replace(a,version=v)
  self.assertGreater(cap_run(a)['signal_counts']['SYNTHETIC:DEMO']['pass'],0)
  masked=replace(a,policy=replace(a.policy,terms=terms(quote_size_unit='unknown')));r=cap_run(masked);self.assertEqual(r['signal_counts']['SYNTHETIC:DEMO']['unknown'],4);self.assertFalse(r['fills'])
