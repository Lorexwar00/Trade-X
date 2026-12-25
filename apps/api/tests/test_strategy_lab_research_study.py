"""G07 pure chronological evidence and deterministic selection tests."""
from copy import deepcopy
from dataclasses import replace
from datetime import datetime,timezone
from decimal import Decimal as D
from unittest import TestCase
from unittest.mock import patch
import json
from app.strategy_lab.research_study import research_study,split_grid,contextual_ranking,bootstrap,candidates,StudyCancelled,funnel,window
from app.strategy_lab.persistence import result_payload,content_digest,build_version
from test_strategy_lab_portfolio_simulation import leg,policy,stamp
from test_strategy_lab_capital_bridge import dataset_for
from app.strategy_lab.advanced_contract import parse_version_parameters,canonical_parameters

ROWS=[(100,103,100,100,100)]*45

def study_input(*,gap=1,minimum=2,train=8,validation=7,oos=7,folds=2,mode='rolling',optimizer=None,ablation=None):
    a=leg(ROWS,op='ge',threshold='100',q='1',fee='0.1');raw=dataset_for(a);raw['requested_end']=stamp(45).isoformat();cfg={'requested_start':None,'requested_end':None,'split':{'mode':mode,'train_bars':train,'validation_bars':validation,'oos_bars':oos,'fold_count':folds,'gap_bars':gap,'min_closed_trades':minimum},'optimizer':optimizer,'seed':87,'bootstrap_block':2,'bootstrap_reps':100,'ablation':ablation};return a,raw,cfg

def run(a,raw,c,vs=None):return research_study(vs or [a.version],raw,result_payload(a.policy),result_payload(policy()),c)
def grid(mode='grid'):return {'mode':mode,'stage_index':0,'filter_index':0,'minimum':'99','maximum':'101','step':'1','sample_count':2}

class StudyTests(TestCase):
    def test_exact_split_and_purge(self):
        a,raw,c=study_input();rows=tuple(stamp(i) for i in range(1,45));folds,oos,gap,unused=split_grid(rows,c['split']);self.assertEqual(len(folds),2);self.assertEqual(len(gap),1);self.assertEqual(len(set(x for _,v,_ in folds for x in v.decisions)&set(oos.decisions)),0)
        for t,v,g in folds:self.assertLess(t.decisions[-1],g[0]);self.assertLess(g[-1],v.decisions[0]);self.assertEqual(len(t.decisions),8)
        c['split']['mode']='expanding';ff,_,_,_=split_grid(rows,c['split']);self.assertGreater(len(ff[1][0].decisions),len(ff[0][0].decisions))
        with self.assertRaises(ValueError):split_grid(rows[:5],c['split'])
    def test_real_engine_oos_one_selected_after_freeze_and_future_invariance(self):
        a,raw,c=study_input(optimizer=grid());first=run(a,raw,c);self.assertEqual(first['status'],'completed_research_only');self.assertIsNotNone(first['selected_candidate_id']);self.assertFalse(first['promotion_performed']);self.assertFalse(first['persisted']);self.assertEqual(first,run(a,raw,c));self.assertEqual(first['manifest']['manifest_hash'],content_digest({k:v for k,v in first['manifest'].items() if k!='manifest_hash'}));self.assertEqual(first['result_hash'],content_digest({k:v for k,v in first.items() if k!='result_hash'}))
        changed=deepcopy(raw);cut=first['oos_window']['first_close'];oos_rows=[b for b in changed['streams'][0]['bars'] if b['bar_end']>=cut]
        for b in oos_rows:b.update(high='100',low='97')
        second=run(a,changed,c);self.assertEqual(first['selection_digest'],second['selection_digest']);self.assertEqual(first['selected_candidate_id'],second['selected_candidate_id']);self.assertEqual(first['folds'],second['folds']);self.assertNotEqual(first['oos']['realized_net_pnl'],second['oos']['realized_net_pnl']);self.assertNotEqual(first['result_hash'],second['result_hash']);self.assertGreater(len(first['stress_oos']),1);self.assertEqual(len(first['parameter_perturbation_oos']),2)
    def test_grid_bounds_seed_and_no_duplicate_ephemeral(self):
        a,raw,c=study_input(optimizer=grid('sampled'));x,o=candidates([a.version],c['optimizer'],87);y,p=candidates([a.version],c['optimizer'],87);self.assertEqual(x,y);self.assertEqual(o,p);self.assertEqual(len({dict(v.parameters)['pipeline'] for v,_,_ in x}),len(x));self.assertTrue(all(v.version_id.startswith('ephemeral:') for v,k,_ in x if k!='saved_version'))
        bad={**grid(),'maximum':'10000'}
        with self.assertRaises(ValueError):candidates([a.version],bad,87)
        with self.assertRaises(ValueError):candidates([a.version],{**grid(),'step':'0'},87)
    def test_no_holdout_when_inconclusive_and_missing_exit_not_credited(self):
        a,raw,c=study_input(minimum=20);r=run(a,raw,c);self.assertIsNone(r['oos']);self.assertEqual(r['status'],'INCONCLUSIVE');self.assertEqual(r['simulation_runs'],4);self.assertIsNone(r['selected_candidate_id']);self.assertEqual(r['stress_oos'],[])
        a,raw,c=study_input();raw['streams'][0]['bars']=[r for r in raw['streams'][0]['bars'] if r['bar_end']!=stamp(25).isoformat()];x=run(a,raw,c);self.assertIsNone(x['selected_candidate_id']);self.assertIsNone(x['oos'])
    def test_ledger_report_and_funnel_ablation_cost_bootstrap(self):
        a,raw,c=study_input(ablation={'stage_index':0,'filter_index':1});spec=json.loads(dict(a.version.parameters)['pipeline']);cond=deepcopy(spec['stages'][0]['group']['filters'][0]);cond['right']['value']='99';spec['stages'][0]['group']['filters'].append(cond);v=replace(a.version,parameters=tuple(sorted(canonical_parameters({'pipeline':json.dumps(spec),'simulation':dict(a.version.parameters)['simulation']}).items())));a=replace(a,version=v)
        r=run(a,raw,c);self.assertEqual(r['status'],'completed_research_only');o=r['oos'];self.assertEqual(o['closed_cycle_net_pnl'],o['realized_net_pnl']);self.assertEqual(o['completed_cycles'],6);self.assertEqual(o['wins'],6);self.assertIsNone(o['profit_factor']);self.assertIsNone(o['sharpe']);self.assertEqual(o['decision_counts']['expected'],7);self.assertEqual(o['decision_counts']['pass'],7);self.assertEqual(o['final_cash'],o['final_equity']);self.assertEqual(r['ablation_oos']['status'],'diagnostic_not_selection');self.assertEqual(r['ablation_oos']['report']['window'],o['window']);self.assertEqual(r['funnel_oos']['stages'][0]['filters'][0]['counts']['expected'],7);self.assertEqual(r['bootstrap_oos']['status'],'diagnostic');self.assertEqual(r['bootstrap_oos'],run(a,raw,c)['bootstrap_oos']);self.assertGreater(D(r['stress_oos'][2]['report']['fees']),D(r['stress_oos'][0]['report']['fees']));self.assertLess(D(r['stress_oos'][2]['report']['realized_net_pnl']),D(r['stress_oos'][0]['report']['realized_net_pnl']))
    def test_context_prior_availability_and_market_month_regime(self):
        jan={'market':'XNAS','month_utc':1,'session_utc_open_hour':14,'regime':'range'};aug={**jan,'month_utc':8};row=lambda cid,s,ctx,at:{'candidate_id':cid,'context':ctx,'available_at':at,'validation':{'status':'eligible','completed_cycles':10,'score_net_return_minus_drawdown_pct':D(s)}}
        rows=[row('a','4',jan,stamp(1)),row('b','2',jan,stamp(1)),row('a','1',aug,stamp(2)),row('b','5',aug,stamp(2)),row('b','100',jan,stamp(10))]
        self.assertEqual(contextual_ranking(rows,jan,stamp(3),2)['candidate_id'],'a');self.assertEqual(contextual_ranking(rows,aug,stamp(3),2)['candidate_id'],'b');self.assertEqual(contextual_ranking(rows,jan,stamp(0),2)['status'],'INCONCLUSIVE');self.assertEqual(contextual_ranking(rows,jan,stamp(3),100)['status'],'INCONCLUSIVE');self.assertEqual(contextual_ranking(rows,{**jan,'regime':'unknown'},stamp(3),2)['candidate_id'],None)
    def test_same_scope_saved_version_compare_and_reject_different_cost(self):
        a,raw,c=study_input();v=a.version;doc=json.loads(dict(v.parameters)['pipeline']);doc['stages'][0]['group']['filters'][0]['right']['value']='101';v2=replace(v,version_id='second',version_number=2,parameters=tuple(sorted(canonical_parameters({'pipeline':json.dumps(doc),'simulation':dict(v.parameters)['simulation']}).items())));r=run(a,raw,c,[v,v2]);self.assertEqual(len(r['candidate_ranking']),2);self.assertEqual(r['selected_candidate_id'],v.version_id);self.assertFalse(r['candidate_ranking'][1]['eligible'])
        sim=json.loads(dict(v2.parameters)['simulation']);sim['cost_model']['commission_per_unit']='10';other=replace(v2,parameters=tuple(sorted(canonical_parameters({'pipeline':dict(v2.parameters)['pipeline'],'simulation':json.dumps(sim)}).items())))
        with self.assertRaisesRegex(ValueError,'differences are not comparable'):run(a,raw,c,[v,other])
    def test_bootstrap_insufficient_and_reproducibility(self):
        self.assertEqual(bootstrap([D(1)]*4,7,2,100)['status'],'INCONCLUSIVE');r=bootstrap([D(1),D(-2),D(3),D(-4),D(5)],7,2,100);self.assertEqual(r,bootstrap([D(1),D(-2),D(3),D(-4),D(5)],7,2,100));self.assertEqual(r['sample_count'],5)

    def test_cooperative_cancel_and_unknown_volume_signal(self):
        a,raw,c=study_input();counter=[0]
        def cancel():counter[0]+=1;return counter[0]>2
        with self.assertRaises(StudyCancelled):research_study([a.version],raw,result_payload(a.policy),result_payload(policy()),c,cancelled=cancel)
        doc=json.loads(dict(a.version.parameters)['pipeline']);doc['stages'][0]['group']['filters'][0].update(left={'stream':'asset','indicator':{'metric':'volume','period':1}},right={'kind':'threshold','value':'50'});v=replace(a.version,parameters=tuple(sorted(canonical_parameters({'pipeline':json.dumps(doc),'simulation':dict(a.version.parameters)['simulation']}).items())));a=replace(a,version=v,policy=replace(a.policy,terms=replace(a.policy.terms,volume_unit='unknown_or_ticks')));r=run(a,raw,c);self.assertIsNone(r['oos']);self.assertNotEqual(r['manifest']['source_evidence_digest'],r['manifest']['effective_evidence_digest']);self.assertGreater(r['folds'][0]['training_reports'][0]['report']['decision_counts']['unknown'],0)

    def test_complete_recomputable_selection_seal_and_context_time(self):
        a,raw,c=study_input(optimizer={**grid(),'minimum':'100','maximum':'100','step':'1'});x=run(a,raw,c);changed=deepcopy(c);changed['optimizer']['step']='2';y=run(a,raw,changed);self.assertNotEqual(x['selection_digest'],y['selection_digest']);self.assertEqual(x['oos'],y['oos']);self.assertEqual(x['selection_digest'],content_digest(x['selection_seal']));self.assertEqual(x['selection_seal']['development_folds_digest'],content_digest(x['folds']));self.assertEqual(x['selection_seal']['selection_inputs']['optimizer_declared']['step'],'1')
        for f in x['folds']:
            self.assertEqual(f['prior_context']['as_of'],f['validation']['first_close']);self.assertLess(f['train']['end_exclusive'],f['prior_context']['as_of'])
        source=deepcopy(raw);source['source_description']='another permitted source declaration';z=run(a,source,c);self.assertNotEqual(x['selection_digest'],z['selection_digest']);self.assertNotEqual(x['manifest']['manifest_hash'],z['manifest']['manifest_hash'])
    def test_comparison_diff_and_ledger_audit(self):
        a,raw,c=study_input(optimizer=grid());r=run(a,raw,c);self.assertTrue(any(x['semantic_changes'] for x in r['candidate_comparison'] if x['kind']=='ephemeral_threshold'));ledger=r['oos_ledger'];self.assertEqual(D(r['oos']['initial_cash'])+sum((D(x['cash_delta']) for x in ledger['ledger']),D(0)),D(r['oos']['final_cash']));self.assertEqual(sum((D(x['fee']) for x in ledger['fills']),D(0)),D(r['oos']['fees']))

    def test_context_embargo_observation_only_known_at_validation_start(self):
        a,raw,c=study_input();x=run(a,raw,c);first=x['folds'][0];gap=first['gap_closes'][-1];changed=deepcopy(raw);b=next(b for b in changed['streams'][0]['bars'] if b['bar_end']==gap);b['close']='101';y=run(a,changed,c);other=y['folds'][0];self.assertEqual(first['training_reports'],other['training_reports']);self.assertEqual(first['prior_context']['context']['regime'],'range');self.assertEqual(other['prior_context']['context']['regime'],'trend_up');self.assertEqual(other['prior_context']['as_of'],other['validation']['first_close']);self.assertLess(gap,other['prior_context']['as_of']);self.assertLess(other['train']['end_exclusive'],gap)

    def test_funnel_skipped_denominator_not_failure(self):
        a,raw,c=study_input();spec,_=parse_version_parameters(dict(a.version.parameters));doc=spec.document();doc['stages'][0]['group']['filters'][0]['right']['value']='101';doc['stages'].append(deepcopy(doc['stages'][0]));from app.strategy_lab.advanced_pipeline import parse_spec
        f=funnel(parse_spec(doc),a.evidence,window(tuple(stamp(i) for i in range(1,6))));self.assertEqual(f['expected_decisions'],5);self.assertEqual(f['stages'][0]['counts']['fail'],5);self.assertEqual(f['stages'][1]['counts']['skipped'],5);self.assertEqual(f['stages'][1]['filters'][0]['counts']['skipped'],5);self.assertEqual(f['stages'][1]['counts']['evaluated'],0)

    def test_inconclusive_does_not_read_unused_final_embargo_context(self):
        a,raw,c=study_input(minimum=20);x=run(a,raw,c);self.assertIsNone(x['oos']);self.assertIsNone(x['prior_oos_context']);self.assertEqual(x['prior_oos_context_unavailable_reason'],'no_eligible_candidate_holdout_context_not_opened');self.assertEqual(x['manifest']['digest_observation_scope'],'development_only_no_oos_simulation');self.assertEqual(x['simulation_runs'],4)
        changed=deepcopy(raw);gap=x['oos_gap_closes'][-1];b=next(b for b in changed['streams'][0]['bars'] if b['bar_end']==gap);b['close']='101';y=run(a,changed,c);self.assertEqual(x,y);self.assertEqual(x['selection_digest'],y['selection_digest']);self.assertEqual(x['manifest']['manifest_hash'],y['manifest']['manifest_hash']);self.assertEqual(x['result_hash'],y['result_hash'])
