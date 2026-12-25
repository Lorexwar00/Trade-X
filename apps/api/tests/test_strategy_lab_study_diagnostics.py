from copy import deepcopy
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal as D, localcontext
from unittest import TestCase
from app.strategy_lab.core import _decimal_context
from app.strategy_lab.research_study import window
from app.strategy_lab.study_diagnostics import periodic_metrics,parse_diagnostics
from app.strategy_lab.portfolio_simulation import simulate,ExecutionShock
from app.strategy_lab.persistence import content_digest
from test_strategy_lab_research_study import study_input,run
from test_strategy_lab_portfolio_simulation import stamp,policy

class StudyDiagnosticsTests(TestCase):
    def test_opt_in_shocks_sealed_before_oos_and_baseline_unchanged(self):
        a,raw,c=study_input();base=run(a,raw,c)
        c['diagnostics']={'periods_per_year':525600,'adverse_open_gap_bps':'100','delay_expected_opens':1};r=run(a,raw,c)
        self.assertEqual(base['candidate_ranking'],r['candidate_ranking']);self.assertEqual(base['oos'],r['oos']);self.assertEqual(base['folds'],r['folds'])
        self.assertNotEqual(base['selection_digest'],r['selection_digest']);self.assertEqual(r['selection_digest'],content_digest(r['selection_seal']));self.assertEqual(r['selection_seal']['selection_inputs']['diagnostics_declared'],c['diagnostics'])
        d=r['diagnostics_oos'];self.assertEqual([x['scenario'] for x in d['execution_shocks']],['adverse_open_gap','delayed_expected_open']);self.assertTrue(all(x['execution_shock']['simulated_counterfactual_only'] for x in d['execution_shocks']));self.assertTrue(any(x['reason']=='expected_open_delayed' for x in d['execution_shocks'][1]['signal_trace']))
        self.assertTrue(any(x['reason']=='hypothetical_adverse_open_gap' for x in d['execution_shocks'][0]['signal_trace']))
        self.assertEqual(d['metrics']['benchmark_return_pct'],'0');self.assertEqual(d['metrics']['risk_free_period_return'],'0');self.assertIsNone(d['metrics']['cagr_pct'])
        self.assertEqual(r,run(a,raw,c))
        future=deepcopy(raw);cut=r['oos_window']['first_close']
        for b in future['streams'][0]['bars']:
            if b['bar_end']>=cut:b.update(high='100',low='97')
        changed=run(a,future,c);self.assertEqual(r['selection_digest'],changed['selection_digest']);self.assertNotEqual(r['diagnostics_oos'],changed['diagnostics_oos'])
    def test_no_selection_no_diagnostics_and_strict_bounds(self):
        a,raw,c=study_input(minimum=20);c['diagnostics']={'periods_per_year':252,'adverse_open_gap_bps':'100','delay_expected_opens':1};r=run(a,raw,c)
        self.assertIsNone(r['diagnostics_oos']);self.assertEqual(r['simulation_runs'],4)
        for k,bad in [('periods_per_year',True),('adverse_open_gap_bps','1001'),('delay_expected_opens',0)]:
            invalid={**c['diagnostics'],k:bad}
            with self.assertRaises(ValueError):parse_diagnostics(invalid)
    def test_gap_reference_no_change_to_source_and_delay_preserves_signal(self):
        a,_,_=study_input();before=a.evidence
        x=simulate([a],policy(),requested_start=stamp(1),requested_end=stamp(9),diagnostic_shock=ExecutionShock(D('100'),0))
        self.assertEqual(a.evidence,before)
        self.assertTrue(any(s['reason']=='hypothetical_adverse_open_gap' for s in x['signals']))
        y=simulate([a],policy(),requested_start=stamp(1),requested_end=stamp(9),diagnostic_shock=ExecutionShock(D(0),1))
        first=next(f for f in y['fills'] if f['phase']=='entry');self.assertEqual(first['signal_at'],stamp(1));self.assertEqual(first['at'],stamp(2))
        with self.assertRaises(ValueError):simulate([replace(a,policy=replace(a.policy,fill_mode='quote_at_detection'))],policy(),requested_start=stamp(1),requested_end=stamp(9),diagnostic_shock=ExecutionShock(D('100'),0))
    def test_metrics_regular_golden_missing_irregular_and_no_downside(self):
        a,_,_=study_input();p=a.evidence.streams[0];w=window(tuple(stamp(i) for i in range(1,5)));equity=[D(100),D(110),D(99),D('108.9')];r={'equity_series':[{'at':t,'equity':e} for t,e in zip(w.decisions,equity)],'open_positions':[]}
        m=periodic_metrics(r,w,p,12)
        with localcontext(_decimal_context()):
            # Returns 0.1, -0.1, 0.1; mean 1/30, sample sd sqrt(1/75)
            self.assertLess(abs(m['sharpe']-(D(1)/30)/(D(1)/75).sqrt()*D(12).sqrt()),D('1e-30'))
            self.assertLess(abs(m['sortino']-D(2)),D('1e-30'))
        self.assertIsNone(m['cagr_pct']);self.assertEqual(m['benchmark_return_pct'],0)
        missing=replace(p,bars=tuple(b for b in p.bars if b.bar_end!=stamp(2)))
        q=periodic_metrics(r,w,missing,12);self.assertIsNone(q['benchmark_return_pct']);self.assertIsNone(q['sharpe'])
        rr=deepcopy(r);rr['equity_series'][1]['equity']=None;self.assertIsNone(periodic_metrics(rr,w,p,12)['sharpe'])
        w2=window((stamp(1),stamp(2),stamp(4),stamp(5)));r2={'equity_series':[{'at':t,'equity':e} for t,e in zip(w2.decisions,equity)],'open_positions':[]};self.assertIsNone(periodic_metrics(r2,w2,p,12)['sharpe'])
