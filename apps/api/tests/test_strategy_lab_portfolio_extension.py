"""Declared FX & simulated short maintenance: deterministic ledger and fail-closed."""
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal as D
import unittest
from app.strategy_lab.portfolio_extension import Extension,FXRate,parse_extension
from app.strategy_lab.portfolio_simulation import simulate
from app.strategy_lab.portfolio_contract import capital_documents
from app.strategy_lab.persistence import result_payload,content_digest
from test_strategy_lab_portfolio_simulation import leg,policy,terms,legpolicy,BASE,stamp,run
from test_strategy_lab_capital_bridge import dataset_for

def fx(n,rate,*,available=None,base='EUR',quote='USD'):
 return FXRate(base,quote,'owned-fixture-fx',stamp(n),stamp(n if available is None else available),D(rate))
def ext(rates=(),maintenance=None,age=3600):
 return Extension('Synthetic declared research rates',age,tuple(rates),None if maintenance is None else D(maintenance),True)
def sim(*legs,extension,stop=5):return simulate(legs,policy(),requested_start=stamp(1),requested_end=stamp(stop),extension=extension)
def eur(rows=BASE,**kw):return leg(rows,symbol='EURSYM',currency='EUR',q='2',fee='1',lp=legpolicy('2',terms=terms(currency='EUR')),**kw)
class PortfolioExtensionTests(unittest.TestCase):
 def test_golden_fx_cash_fee_and_realized_gain(self):
  a=eur();e=ext([fx(0,'1.1'),fx(2,'1.2')]);r=sim(a,extension=e)
  self.assertEqual([(x['price'],x['fee'],x['fx_rate'],x['price_currency']) for x in r['fills']],[(D(100),D('2.2'),D('1.1'),'EUR'),(D(99),D('2.4'),D('1.2'),'EUR')])
  self.assertEqual([x['cash_delta'] for x in r['ledger']],[D('-222.2'),D('235.2')]);self.assertEqual(r['final_cash'],D(1013));self.assertEqual(r['realized_net_pnl'],D(13));self.assertEqual(r['fees'],D('4.6'))
  self.assertEqual(r,sim(a,extension=e))
 def test_multicurrency_risk_caps_and_order(self):
  a=eur();b=leg(BASE,symbol='USD',q='2');e=ext([fx(0,'1.1'),fx(2,'1.2')])
  r=sim(a,b,extension=e);self.assertEqual(r,sim(b,a,extension=e));self.assertEqual(r['final_cash'],D(1011));self.assertEqual(r['realized_net_pnl'],D(11));self.assertEqual(r['fees'],D('4.6'))
  self.assertEqual({x['price_currency'] for x in r['fills']},{'EUR','USD'})
 def test_fx_late_stale_conflicting_and_future_prefix(self):
  a=eur()
  for e,reason in [(ext([fx(0,'1.1',available=2)]),'fx_missing_at_cutoff'),(ext([fx(0,'1.1')],age=10),'fx_stale_at_cutoff'),(ext([fx(0,'1.1'),fx(0,'1.2')]),'fx_conflicting_or_duplicate_event')]:
   r=sim(a,extension=e);self.assertFalse(r['fills']);self.assertIn(reason,[x['reason'] for x in r['signals']])
  base=ext([fx(0,'1.1')]);future=ext([fx(0,'1.1'),fx(3,'9')]);self.assertEqual(sim(a,extension=base,stop=3),sim(a,extension=future,stop=3))
  # A still-open position at the exclusive end cannot use a newly available rate exactly there.
  self.assertEqual(sim(a,extension=base,stop=2),sim(a,extension=ext([fx(0,'1.1'),fx(2,'9')]),stop=2));self.assertTrue(sim(a,extension=base,stop=2)['open_positions'])
  # Exit evidence cannot be converted using a rate arriving later; retry at a later closed bar only.
  e=ext([fx(1,'1.1'),fx(3,'1.2')],age=30);r=sim(a,extension=e,stop=4);self.assertEqual([x['at'] for x in r['fills']],[stamp(1),stamp(3)]);self.assertIn('fx_stale_at_cutoff',[x['reason'] for x in r['signals']])
 def test_margin_trigger_deferred_partial_and_unresolved(self):
  rows=[(100,100,100,100,100),(100,130,100,130,100),(130,140,130,140,100),(140,145,140,145,100),(145,145,145,145,100)]
  a=leg(rows,direction='short',q='8',lp=legpolicy('8',stop_mode='absolute',stop_value=D(1000),target_mode='absolute',target_value=D(10)))
  e=ext(maintenance='100');r=sim(a,extension=e)
  self.assertEqual([(x['phase'],x['at'],x['reason']) for x in r['fills']],[('entry',stamp(1),'hypothetical_next_open_full_liquidity_assumption'),('exit',stamp(3),'maintenance_margin')]);self.assertEqual(r['maintenance_events'][0]['at'],stamp(2));self.assertEqual(r['maintenance_events'][0]['required'],D(1040));self.assertEqual(r['maintenance_events'][0]['equity'],D(760));self.assertEqual(r['final_cash'],D(680));self.assertFalse(r['open_positions'])
  self.assertEqual(len(sim(a,extension=e,stop=3)['fills']),1)
  missing=leg(rows,direction='short',q='8',skip=(2,),lp=a.policy);x=sim(missing,extension=e);self.assertEqual(len(x['fills']),1);self.assertTrue(x['open_positions'][0]['unresolved']);self.assertIsNone(x['final_equity'])
  # Stale FX makes maintenance indeterminate; no invented liquidation.
  foreign=leg(rows,direction='short',q='8',currency='EUR',lp=replace(a.policy,terms=terms(currency='EUR')));u=sim(foreign,extension=ext([fx(1,'1')],maintenance='100',age=30));self.assertTrue(any(x['state']=='unknown' for x in u['maintenance_events']));self.assertFalse(any(x['reason']=='maintenance_margin' for x in u['fills']));self.assertIsNone(u['final_equity'])
  thin=list(rows);thin[2]=(130,140,130,140,2);b=leg(thin,direction='short',q='8',lp=a.policy);y=sim(b,extension=e);self.assertEqual([x['quantity'] for x in y['fills']],[D(8),D(2),D(6)])
 def test_intrabar_fx_trigger_never_uses_pretrigger_quote_or_ohlc_and_cooldown(self):
  from app.strategy_lab.advanced_pipeline import Quote
  rows=[(100,100,100,100,100)]*5
  lp=legpolicy('8',terms=terms(currency='EUR'),stop_mode='absolute',stop_value=D(1000),target_mode='absolute',target_value=D(10))
  rates=ext([fx(0,'1'),fx(1.5,'1.3')],maintenance='100')
  a=leg(rows,direction='short',q='8',currency='EUR',lp=lp)
  r=sim(a,extension=rates)
  self.assertEqual(r['maintenance_events'][0]['at'],stamp(1.5));self.assertEqual(r['maintenance_events'][0]['equity'],D(760))
  self.assertEqual([(x['phase'],x['at']) for x in r['fills']],[('entry',stamp(1)),('exit',stamp(3))]);self.assertEqual(r['final_cash'],D(760))
  self.assertIn('maintenance_full_posttrigger_bar_required',[x['reason'] for x in r['signals']]);self.assertIn('maintenance_same_event_reentry_blocked',[x['reason'] for x in r['signals']]);self.assertIn('maintenance_liquidation_cooldown',[x['reason'] for x in r['signals']])
  bad=list(rows);bad[1]=(100,150,50,100,0);b=leg(bad,direction='short',q='8',currency='EUR',lp=lp)
  self.assertEqual(sim(a,extension=rates)['fills'],sim(b,extension=rates)['fills'])
  quotes=(Quote(stamp(1)-timedelta(seconds=1),stamp(1),D(100),D(101),D(8),D(8)),Quote(stamp(1.05),stamp(1.05),D(99),D(100),D(8),D(8)),Quote(stamp(2.8),stamp(2.9),D(99),D(100),D(8),D(8)))
  q=leg(rows,direction='short',q='8',currency='EUR',quotes=quotes,lp=replace(lp,fill_mode='quote_at_detection',quote_max_age_seconds=120))
  z=sim(q,extension=rates)
  self.assertEqual([(x['phase'],x['at']) for x in z['fills']],[('entry',stamp(1)),('exit',stamp(3))]);self.assertEqual(z['fills'][1]['quote_event_at'],stamp(2.8));self.assertGreater(z['fills'][1]['quote_available_at'],stamp(1.5));self.assertIn('maintenance_posttrigger_quote_unavailable',[x['reason'] for x in z['signals']])
  q_no=leg(rows,direction='short',q='8',currency='EUR',quotes=quotes[:2],lp=q.policy);u=sim(q_no,extension=rates);self.assertEqual(len(u['fills']),1);self.assertTrue(u['open_positions'][0]['unresolved'])
 def test_mixed_synthetic_candle_and_declared_fx_provenance(self):
  from datetime import datetime,timezone
  a=eur();p=result_payload(policy());row=FXRate('EUR','USD','owned-declared',datetime(2026,3,10,tzinfo=timezone.utc),datetime(2026,3,10,tzinfo=timezone.utc),D('1.1'));p['research_extension']=ext([row],age=86400).document()
  m,r,prov,_=capital_documents([(a.version,None,result_payload(a.policy))],p,retain=False,rights_asserted=False)
  for doc in (m,r,prov):self.assertFalse(doc['synthetic']);self.assertTrue(doc['candles_all_synthetic']);self.assertTrue(doc['mixed_evidence']);self.assertEqual(doc['fx_source_kind'],'caller_declared_retrospective')
 def test_contract_no_retention_and_source_digest(self):
  a=eur();p=result_payload(policy());e=ext([fx(0,'1.1'),fx(2,'1.2')]);p['research_extension']=e.document()
  raw=dataset_for(a);m,r,prov,_=capital_documents([(a.version,raw,result_payload(a.policy))],p,retain=False,rights_asserted=False)
  self.assertFalse(m['retained_derived_results']);self.assertEqual(m['research_extension']['evidence_digest'],content_digest(e.document()));self.assertNotIn('rates',m['research_extension']);self.assertEqual(prov['portfolio_extension_evidence_digest'],m['research_extension']['evidence_digest']);self.assertEqual(D(r['final_cash']),D(1013))
  with self.assertRaisesRegex(ValueError,'transient'):capital_documents([(a.version,raw,result_payload(a.policy))],p,retain=True,rights_asserted=True)
  with self.assertRaises(ValueError):capital_documents([(a.version,raw,result_payload(a.policy))],{**p,'research_extension':{**e.document(),'rights_asserted':False}},retain=False,rights_asserted=False)
 def test_legacy_and_parse(self):
  a=leg(BASE);self.assertEqual(run(a),simulate([a],policy(),requested_start=stamp(1),requested_end=stamp(5),extension=None))
  # Golden canonical hashes measured from exact prior A-v2 engine blob.
  for legs,expected in [((a,),'2e120ec327ab8291b97cea7da2bfade01b78692702b7ad1945ccc37be5922f5e'),((leg(BASE,fee='0.5'),),'c4d99506cc13371f5a7c6fac65193a8079a952786074692508e949ac02621b16'),((leg(BASE,symbol='AAA',q='8'),leg(BASE,symbol='BBB',q='8')),'82648990eee1999716ac7f3e8aa6d5f5c746a42eac6c916a9091694a7b781305'),((leg(BASE,lp=legpolicy(terms=terms(volume_unit='unknown_or_ticks'))),),'3d1c5947997498c16dfddeeb3487ce77b875753823d225d856898384fa067b1b')]:self.assertEqual(content_digest(run(*legs)),expected)
  e=ext([fx(0,'1')],maintenance='20');self.assertEqual(e,parse_extension(e.document()))
  with self.assertRaises(ValueError):parse_extension({**e.document(),'rights_asserted':False})
  with self.assertRaises(ValueError):parse_extension({**e.document(),'fx_max_age_seconds':True})
 def test_asgi_owner_multicurrency_preview_and_no_save(self):
  from unittest.mock import patch
  from test_strategy_lab_capital_bridge import payload,detail,summary,PATH,post,response_json
  a=eur();b=leg(BASE,symbol='USD',q='2')
  p=result_payload(policy());p['research_extension']=ext([fx(0,'1.1'),fx(2,'1.2')]).document()
  body={'portfolio_policy':p,'legs':[{'strategy_id':x.version.strategy_id,**{k:v for k,v in payload(x).items() if k!='portfolio_policy'}} for x in (a,b)]}
  summaries={x.version.strategy_id:summary(x.version) for x in (a,b)};versions={x.version.version_id:detail(x.version) for x in (a,b)}
  with patch('app.main.load_strategy_detail',side_effect=lambda principal,sid:summaries.get(str(sid))),patch('app.main.load_strategy_version_detail',side_effect=lambda principal,sid,vid:versions.get(str(vid))),patch('app.main.save_strategy_run') as save:
   status,_,raw=post(PATH+'/portfolio-preview',body);self.assertEqual(status,200,raw);out=response_json(raw);self.assertFalse(out['persisted']);self.assertEqual(D(out['result']['final_cash']),D(1011));self.assertEqual({x['price_currency'] for x in out['result']['fills']},{'EUR','USD'});save.assert_not_called()
   self.assertEqual(post(PATH+'/portfolio-preview',body,principal=None)[0],401)
   wrong={**payload(a),'portfolio_policy':p,'rights_to_store_results':True};self.assertEqual(post(PATH+'/'+a.version.strategy_id+'/capital-backtest',wrong)[0],400);save.assert_not_called()
   summaries.pop(b.version.strategy_id);self.assertEqual(post(PATH+'/portfolio-preview',body)[0],404);save.assert_not_called()
