"""G05 single event engine, exact hypothetical accounting and causal gates."""
from dataclasses import replace
from datetime import datetime,timedelta,timezone
from decimal import Decimal as D, localcontext
import json,unittest
from uuid import uuid5,NAMESPACE_URL
from app.strategy_lab.core import Bar
from app.strategy_lab.advanced_pipeline import Stream,Session,Quote,StreamEvidence,Evidence
from app.strategy_lab.persistence import build_version,content_digest,result_payload
from app.strategy_lab.portfolio_simulation import InstrumentTerms,LegPolicy,PortfolioPolicy,Leg,simulate
from test_strategy_lab_advanced_bridge import simple_spec
O=datetime(2026,1,1,tzinfo=timezone.utc)
def stamp(n):return O+timedelta(minutes=n)
def terms(**kw):return replace(InstrumentTerms('USD',D('0.01'),D(1),D(1),'quantity','quantity'),**kw)
def policy(**kw):return replace(PortfolioPolicy('USD',D(1000),8,D(100),D(100),D(100),3,5,120,None,3),**kw)
def legpolicy(q='4',**kw):return replace(LegPolicy(terms(),'fixed',D(q),'pinned_absolute',D(1),2,'pinned_absolute',D(2),None,None,D(1),'ohlc_assumed',10,60,D(1),'stop_first','base','test'),**kw)
def leg(rows,*,symbol='ONE',direction='long',q='4',threshold='100',op='eq',lp=None,quotes=(),late=(),skip=(),sessions=None,fee='0',spread='0',participation='1',currency='USD',offset=0):
    spec=simple_spec();flow=json.loads(spec['parameters']['pipeline']);stream=Stream('asset',symbol,'SYNTHETIC','caller',currency,60);flow['streams']=[stream.document()];flow['stages'][0]['group']['filters'][0].update(operator=op,right={'kind':'threshold','value':threshold});spec['parameters']['pipeline']=json.dumps(flow);s=json.loads(spec['parameters']['simulation']);s['trade_spec'].update(direction=direction,quantity=q);s['execution_policy'].update(spread_bps=spread,max_volume_participation=participation);s['cost_model'].update(commission_per_unit=fee);spec['parameters']['simulation']=json.dumps(s)
    version=build_version(str(uuid5(NAMESPACE_URL,symbol)),1,spec,version_id=str(uuid5(NAMESPACE_URL,symbol+direction+q)),created_at=O)
    bars=[]
    for i,(o,h,l,c,v) in enumerate(rows):
        if i in skip:continue
        a,b=stamp(i+offset),stamp(i+offset+1);bars.append(Bar(symbol,a,b,b+timedelta(seconds=1 if i in late else 0),D(o),D(h),D(l),D(c),v))
    sess=sessions or (Session(stamp(offset),stamp(offset+len(rows))),)
    return Leg(version,Evidence((StreamEvidence(stream,sess,tuple(bars),quotes),),'synthetic',True),lp or legpolicy(q))
def run(*legs,pol=None,end=5,start=1):return simulate(legs,pol or policy(),requested_start=stamp(start),requested_end=stamp(end))
BASE=[(100,100,100,100,100),(100,103,99,101,100),(101,103,100,102,100),(102,102,102,102,100),(102,102,102,102,100)]
class PortfolioTests(unittest.TestCase):
    def test_long_stop_first_and_target_sensitivity_cash(self):
        a=leg(BASE,fee='0.5');x=run(a)
        self.assertEqual([(f['phase'],f['price'],f['quantity']) for f in x['fills']],[('entry',D(100),D(4)),('exit',D(99),D(4))]);self.assertEqual(x['ambiguous_intrabar_count'],1);self.assertEqual(x['realized_net_pnl'],D(-8));self.assertEqual(x['fees'],D(4));self.assertEqual(x['final_cash'],D(992));self.assertEqual(x['final_equity'],D(992));self.assertEqual(x['open_positions'],[])
        y=run(replace(a,policy=replace(a.policy,intrabar_policy='target_first')))
        self.assertEqual(y['realized_net_pnl'],D(4));self.assertEqual(y['final_cash'],D(1004));self.assertEqual(y['fills'][1]['reason'],'target');self.assertEqual(y['ambiguous_intrabar_count'],1)
        self.assertEqual(x,run(a));self.assertEqual(content_digest(x),content_digest(run(a)))
    def test_short_collateral_and_multiplier_reconciliation(self):
        rows=[BASE[0],(100,100,97,98,100),BASE[2],BASE[3],BASE[4]]
        a=leg(rows,direction='short',fee='1',lp=legpolicy(terms=terms(multiplier=D(2))))
        x=run(a);self.assertEqual(x['fills'][0]['side'],'sell');self.assertEqual(x['ledger'][0]['cash_after'],D(1796));self.assertEqual(x['ledger'][0]['short_collateral'],D(1600));self.assertEqual(x['ledger'][0]['available_cash'],D(196));self.assertEqual(x['realized_net_pnl'],D(8));self.assertEqual(x['final_cash'],D(1008));self.assertEqual(x['short_collateral'],D(0))
    def test_sizing_cost_cap_tick_lot_and_no_future_volume(self):
        rows=[BASE[0],(100,101,100,101,0),(101,101,101,101,100),BASE[3],BASE[4]]
        a=leg(rows,q='9',fee='1',spread='10',lp=legpolicy('9',terms=terms(lot=D(2),tick=D('0.1')),sizing='risk_cash',sizing_value=D(10),target_mode='r_multiple',target_value=D(2)))
        x=run(a,pol=policy(max_concentration_pct=D(25)))
        self.assertEqual(x['fills'][0]['quantity'],D(2));self.assertEqual(x['fills'][0]['price'],D('100.1'));entry=x['ledger'][0];self.assertEqual(entry['cash_after'],D('797.8'));self.assertEqual(x['fills'][0]['at'],stamp(1));self.assertFalse(any(f['phase']=='exit' and f['at']==stamp(1) for f in x['fills']))
        signal=next(v for v in x['signals'] if v['reason']=='entry_simulated');self.assertLessEqual(signal['estimated_stop_loss'],D(10))
    def test_partial_liquidity_pending_and_target_fraction(self):
        rows=[BASE[0],(100,103,100,102,2),(102,103,101,102,10),(102,102,98,99,10),(99,99,99,99,10)]
        a=leg(rows,participation='0.5',lp=legpolicy(target_fraction=D('0.5')));x=run(a)
        self.assertEqual([f['quantity'] for f in x['fills']],[D(4),D(1),D(1),D(2)])
        self.assertEqual([f['price'] for f in x['fills']],[D(100),D(102),D(102),D(99)])
        self.assertEqual(x['realized_net_pnl'],D(2));self.assertEqual(x['final_cash'],D(1002));self.assertEqual(x['open_positions'],[])
    def test_trailing_updates_next_bar_and_time_exit(self):
        rows=[BASE[0],(100,101,100,101,100),(101,104,101,103,100),(103,103,101,102,100),(102,102,102,102,100)]
        a=leg(rows,lp=legpolicy(target_mode='absolute',target_value=D(20),trailing_distance=D(1)))
        x=run(a);self.assertEqual(x['fills'][1]['at'],stamp(4));self.assertEqual(x['fills'][1]['price'],D(103));self.assertEqual(x['fills'][1]['reason'],'stop_gap')
        y=run(replace(a,policy=replace(a.policy,trailing_distance=None,max_holding_bars=1)))
        self.assertEqual(y['fills'][1]['reason'],'time_exit');self.assertEqual(y['fills'][1]['at'],stamp(2))
    def test_gap_and_missing_late_exit_fail_closed(self):
        rows=[BASE[0],(100,100,100,100,100),(95,97,94,96,10),(96,97,95,96,10),BASE[4]]
        x=run(leg(rows));self.assertEqual(x['fills'][1]['price'],D(95));self.assertEqual(x['fills'][1]['reason'],'stop_gap')
        for args in ({'skip':(2,)},{'late':(2,)}):
            y=run(leg(rows,**args));self.assertEqual(len(y['fills']),1);self.assertTrue(y['open_positions'][0]['unresolved']);self.assertIsNone(y['final_equity'])
        z=run(leg(rows,skip=(1,)));self.assertEqual(z['fills'],[]);self.assertIn('expected_open_missing_or_not_in_snapshot',[s['reason'] for s in z['signals']])
    def test_expiry_and_quote_liquidity(self):
        rows=[BASE[0],(100,103,99,101,100),BASE[2],BASE[3],BASE[4]]
        qs=(Quote(stamp(1),stamp(1),D(99),D(100),D(4),D(2)),Quote(stamp(2),stamp(2),D(98),D(99),D(1),D(2)),Quote(stamp(3),stamp(3),D(97),D(98),D(1),D(2)))
        a=leg(rows,quotes=qs,lp=legpolicy(fill_mode='quote_at_detection'));x=run(a)
        self.assertEqual([f['quantity'] for f in x['fills']],[D(2),D(1),D(1)]);self.assertEqual([f['price'] for f in x['fills']],[D(100),D(98),D(97)]);self.assertEqual(x['realized_net_pnl'],D(-5));self.assertEqual(x['fills'][0]['quote_event_at'],stamp(1))
        late=(replace(qs[0],available_at=stamp(1)+timedelta(seconds=1)),*qs[1:]);self.assertEqual(run(leg(rows,quotes=late,lp=a.policy))['fills'],[])
        no_size=(replace(qs[0],ask_size=None),*qs[1:]);self.assertEqual(run(leg(rows,quotes=no_size,lp=a.policy))['fills'],[])
        self.assertEqual(run(leg(rows,lp=legpolicy(terms=terms(volume_unit='unknown_or_ticks'))))['open_positions'][0]['pending_exit'],'stop')
    def test_multi_asset_same_cash_and_fx_deny_deterministic(self):
        rows=[BASE[0],(100,101,100,101,100),BASE[2],BASE[3],BASE[4]]
        a=leg(rows,symbol='AAA',q='8');b=leg(rows,symbol='BBB',q='8');x=run(a,b);y=run(b,a)
        self.assertEqual(x,y);self.assertEqual([f['quantity'] for f in x['fills'] if f['phase']=='entry'],[D(8),D(2)]);self.assertGreaterEqual(x['ledger'][1]['available_cash'],D(0))
        c=leg(rows,symbol='CCC',currency='EUR',lp=legpolicy(terms=terms(currency='EUR')))
        with self.assertRaisesRegex(ValueError,'FX unavailable'):run(a,c)
        with self.assertRaisesRegex(ValueError,'one selected'):run(a,a)
        with self.assertRaisesRegex(ValueError,'one selected immutable version per strategy'):run(a,replace(b,version=replace(b.version,strategy_id=a.version.strategy_id)))
        z=run(a,b,pol=policy(max_abs_correlation=D('0.9')));self.assertEqual(len([f for f in z['fills'] if f['phase']=='entry']),1);self.assertIn('correlation_unavailable_or_limit',[s['reason'] for s in z['signals']])
    def test_loss_cooldown_and_future_prefix(self):
        rows=[(100,100,100,100,100),(100,101,98,100,100),(100,101,99,100,100),(100,101,99,100,100),(100,101,99,100,100)]
        a=leg(rows,op='ge');x=run(a,pol=policy(max_loss_streak=1));self.assertEqual(len([f for f in x['fills'] if f['phase']=='entry']),1);self.assertIn('loss_streak_cooldown',[s['reason'] for s in x['signals']])
        altered=leg(rows[:3]+[(100,1000,1,100,100),(100,101,99,100,100)],op='ge');p=policy(max_loss_streak=1)
        self.assertEqual(run(a,pol=p,end=3),run(altered,pol=p,end=3))
    def test_declared_calendars_different_and_zero_risk_unknown(self):
        a=leg(BASE,symbol='A');b=leg(BASE,symbol='B',offset=1)
        x=run(a,b,end=6);self.assertTrue(x['declared_calendar_bounds']['SYNTHETIC:A']['window_outside_declared_bounds']);self.assertTrue(any(f['instrument']=='SYNTHETIC:B' for f in x['fills']))
        y=run(leg(BASE,lp=legpolicy(stop_mode='atr',stop_value=D(2),atr_period=10)));self.assertEqual(y['fills'],[]);self.assertIn('stop_target_or_atr_unavailable',[s['reason'] for s in y['signals']])
        with self.assertRaises(ValueError):run(leg(BASE,lp=legpolicy(sizing_value=D(3))))

    def test_expiry_on_declared_session_gap_and_drawdown(self):
        rows=[BASE[0],(100,103,99,101,100),BASE[2],BASE[3],BASE[4]]
        a=leg(rows);stream=a.evidence.streams[0];b=stream.bars[1]
        late_open=replace(b,bar_start=stamp(10),bar_end=stamp(11),available_at=stamp(11))
        e=Evidence((StreamEvidence(stream.stream,(Session(stamp(0),stamp(1)),Session(stamp(10),stamp(11))),(stream.bars[0],late_open)),),'synthetic',True)
        x=run(replace(a,evidence=e,policy=replace(a.policy,entry_expiry_minutes=3)),end=11)
        self.assertEqual(x['fills'],[]);self.assertIn('candidate_expired',[s['reason'] for s in x['signals']])
        repeated=leg([(100,100,100,100,100),(100,101,98,100,100),(100,101,98,100,100),(100,101,98,100,100),(100,101,98,100,100)],op='ge',q='5')
        y=run(repeated,pol=policy(max_drawdown_pct=D('0.4')));self.assertEqual(len([f for f in y['fills'] if f['phase']=='entry']),1);self.assertIn('drawdown_limit',[s['reason'] for s in y['signals']])
    def test_quote_side_capacity_cannot_be_reused_and_cost_stress(self):
        rows=[BASE[0],(100,103,99,101,100),BASE[2],BASE[3],BASE[4]]
        qs=(Quote(stamp(1),stamp(1),D(99),D(100),D(8),D(4)),Quote(stamp(2),stamp(2),D(98),D(99),D(1),D(4)))
        a=leg(rows,quotes=qs,lp=legpolicy(fill_mode='quote_at_detection',quote_max_age_seconds=120))
        x=run(a);self.assertEqual([f['quantity'] for f in x['fills']],[D(4),D(1)]);self.assertEqual(x['open_positions'][0]['quantity'],D(3));self.assertIn('exit_liquidity_unavailable',[s['reason'] for s in x['signals']])
        base=leg(rows,fee='1',spread='5');z=run(base);stress=run(replace(base,policy=replace(base.policy,cost_scenario='adverse')))
        self.assertGreater(stress['fees'],z['fees']);self.assertLess(stress['final_cash'],z['final_cash'])

    def test_quote_entry_independent_of_future_candle_and_end(self):
        rows=[BASE[0],(100,103,99,101,100),BASE[2],BASE[3],BASE[4]]
        q=(Quote(stamp(1),stamp(1),D(99),D(100),D(8),D(2)),)
        lp=legpolicy(fill_mode='quote_at_detection')
        present=leg(rows,quotes=q,lp=lp);missing=leg(rows,quotes=q,lp=lp,skip=(1,));late=leg(rows,quotes=q,lp=lp,late=(1,))
        for a in (present,missing,late):
            short=run(a,end=2);long=run(a,end=3)
            self.assertEqual(len(short['fills']),1);self.assertEqual(short['fills'][0],long['fills'][0]);self.assertEqual(short['fills'][0]['quantity'],D(2));self.assertEqual(short['fills'][0]['at'],stamp(1))
        self.assertTrue(run(late,end=3)['open_positions'][0]['unresolved']);self.assertTrue(run(missing,end=3)['open_positions'][0]['unresolved'])
        # OHLC open proxy assumes only the open of an unchanged supplied row;
        # later full-bar availability never changes an earlier modeled fill.
        a=leg(rows,late=(1,))
        self.assertEqual(run(a,end=2)['fills'][0],run(a,end=3)['fills'][0])
    def test_reversed_legs_with_open_positions_exact(self):
        rows=[BASE[0],(100,100,100,100,100),(100,100,100,100,100),(100,100,100,100,100),(100,100,100,100,100)]
        a=leg(rows,symbol='AAA',q='2');b=leg(rows,symbol='BBB',q='2')
        x=run(a,b,end=3);y=run(b,a,end=3)
        self.assertEqual([p['instrument'] for p in x['open_positions']],['SYNTHETIC:AAA','SYNTHETIC:BBB']);self.assertEqual(x,y);self.assertEqual(content_digest(x),content_digest(y))
