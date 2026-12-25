import unittest
from dataclasses import replace
from datetime import datetime, timezone
from decimal import Decimal as D, localcontext
from app import database
from app.strategy_lab.forward import ForwardWork, CheckpointResult, CommitState
from app.strategy_lab.forward_runner import BatchState
from app.strategy_lab.quantitative import _context
from app.strategy_lab.quant_strategy import (
    NS, EvidenceMode, Timeframe, StrategyConfig, EvidenceStamp, SessionEvidence,
    QuoteTick, FeatureBar, CloseSchedule,
)
from app.strategy_lab.quant_walkforward import (
    SimulationPolicy, DecisionContext, Opportunity, QuantFixture, FillState,
    simulate_horizon, run_quant_walk_forward, research_spec_hash, run_quant_fixture_forward_once,
)

BASE=1_800_000_000*NS
OBS=EvidenceMode.AS_OBSERVED
CONFIG=StrategyConfig('11111111-1111-4111-8111-111111111111','AAA','BBB',Timeframe.MIN1,20,60,OBS)
POLICY=SimulationPolicy(10*NS,D('1'),D('1'),D('1.5'))
SESSION=SessionEvidence(BASE,BASE+3600*NS,'fixture_calendar')
TENANT='22222222-2222-4222-8222-222222222222'
STRATEGY='33333333-3333-4333-8333-333333333333'
FIRST=BASE+22*60*NS
SECOND=BASE+24*60*NS
END=SECOND+60*NS


def dt(ns):return datetime.fromtimestamp(ns//NS,tz=timezone.utc)


def stamp(ns,source='fixture_price',available=None):
    seen=ns if available is None else available
    return EvidenceStamp(ns,seen,seen,OBS,source,'fixture_capture_'+str(ns))


def quote(ns,bid='100',ask='100.1',size='10',available=None):
    return QuoteTick('AAA',stamp(ns,'fixture_bbo',available),D(bid),D(size),D(ask),D(size))


def make_bars():
    rows=[]
    with localcontext(_context()):
        prices=[D('100'),D('100')]
        for i in range(25):
            prev=tuple(prices);bench_ret=[D('.001'),D('-.001'),D('.002'),D('-.002')][i%4]
            asset_ret=bench_ret*D('1.1')+[D('.0002'),D('-.00015'),D('.0001'),D('-.00005')][(i//2)%4]
            if i in (21,23):asset_ret=D('.009')
            prices=[prices[0]*(D('1')+asset_ret),prices[1]*(D('1')+bench_ret)]
            start=BASE+i*60*NS;end=start+60*NS
            for j,symbol in enumerate(('AAA','BBB')):
                rows.append(FeatureBar(symbol,Timeframe.MIN1,start,stamp(end),SESSION,prev[j],max(prev[j],prices[j])*D('1.001'),min(prev[j],prices[j])*D('.999'),prices[j],D('10')))
    return tuple(x for x in rows if x.symbol=='AAA'),tuple(x for x in rows if x.symbol=='BBB')


def fixture():
    asset,bench=make_bars();opportunities=[];quotes=[]
    for i,decision in enumerate((FIRST,SECOND)):
        closes=tuple(x.end_ns for x in asset if x.end_ns<=decision)[-22:]
        context=DecisionContext('XNAS','America/New_York','regular','fixture_regime',decision,'fixture_context')
        opportunities.append(Opportunity(decision,CloseSchedule(closes,SESSION.source_id),context))
        quotes.extend((quote(decision),quote(decision+10*NS,'100','100.1'),quote(decision+60*NS,'101','101.1')))
    return QuantFixture('trade-x:fixture:quant-walkforward',CONFIG,POLICY,tuple(opportunities),asset,bench,tuple(quotes),warmup_count=1)


class FillSimulationTests(unittest.TestCase):
    def test_arrival_latency_bid_ask_size_and_explicit_costs(self):
        quotes=(quote(FIRST,'99','100'),quote(FIRST+10*NS,'100','101'),quote(FIRST+60*NS,'105','106'))
        result=simulate_horizon(CONFIG,POLICY,quotes,decision_ns=FIRST,as_of_ns=FIRST+60*NS,session=SESSION)
        self.assertEqual(result.state,FillState.FILLED)
        self.assertEqual(result.entry.target_ns,FIRST+10*NS)
        self.assertEqual(result.entry.quote.stamp.event_ns,FIRST+10*NS)
        self.assertGreater(result.entry.price,D('101'));self.assertLess(result.exit.price,D('105'))
        self.assertGreater(result.roundtrip_cost,D('0'))
        with localcontext(_context()):self.assertEqual(result.gross_return-result.net_return,result.roundtrip_cost)
        self.assertIsNotNone(result.outcome_digest)

    def test_bad_stale_or_insufficient_quote_never_fabricates_fill(self):
        small=(quote(FIRST+10*NS,size='.5'),quote(FIRST+60*NS))
        result=simulate_horizon(CONFIG,POLICY,small,decision_ns=FIRST,as_of_ns=FIRST+60*NS,session=SESSION)
        self.assertEqual(result.state,FillState.NO_ENTRY);self.assertEqual(result.reason,'displayed_size_insufficient');self.assertIsNone(result.net_return)
        crossed=(quote(FIRST+10*NS,'102','101'),quote(FIRST+60*NS))
        self.assertEqual(simulate_horizon(CONFIG,POLICY,crossed,decision_ns=FIRST,as_of_ns=FIRST+60*NS,session=SESSION).state,FillState.NO_ENTRY)
        no_exit=(quote(FIRST+10*NS),)
        result=simulate_horizon(CONFIG,POLICY,no_exit,decision_ns=FIRST,as_of_ns=FIRST+60*NS,session=SESSION)
        self.assertEqual(result.state,FillState.NO_EXIT);self.assertIsNotNone(result.entry);self.assertIsNone(result.net_return)
        late=(quote(FIRST+10*NS,available=FIRST+11*NS),quote(FIRST+60*NS))
        self.assertEqual(simulate_horizon(CONFIG,POLICY,late,decision_ns=FIRST,as_of_ns=FIRST+60*NS,session=SESSION).state,FillState.NO_ENTRY)
        self.assertEqual(simulate_horizon(CONFIG,POLICY,(),decision_ns=FIRST,as_of_ns=FIRST+59*NS,session=SESSION).state,FillState.PENDING)


class WalkForwardTests(unittest.TestCase):
    def test_server_generated_labels_prior_only_and_warmup_not_performance(self):
        f=fixture();result=run_quant_walk_forward(f,as_of_ns=END)
        self.assertEqual(result.seeded_count,1);self.assertEqual(result.scored_count,1)
        self.assertEqual(result.completed_label_count,2)
        first,second=result.opportunities
        self.assertIsNone(first.research);self.assertIsNotNone(first.training_label)
        self.assertEqual(first.training_label.label_end_ns,FIRST+60*NS)
        self.assertLess(first.training_label.label_available_ns,SECOND)
        self.assertEqual(second.research.sample_count,1)
        self.assertEqual(second.research.threshold.value,CONFIG.probability_threshold) # seed labels are not scored rejections
        self.assertFalse(second.research.signal)
        self.assertEqual(second.training_label.feature_digest,second.feature_digest)
        context=result.contextual[0]
        self.assertEqual(context.scored_opportunities,1);self.assertEqual(context.signal_count,0)
        self.assertEqual(context.closed_count,0);self.assertIsNone(context.mean_simulated_net_return)
        self.assertTrue(context.limited_sample)
        self.assertEqual(result.snapshot_hash,f.snapshot_hash)

    def test_future_exit_quote_changes_outcome_not_prior_decision_or_fit(self):
        f=fixture();old=run_quant_walk_forward(f,as_of_ns=END)
        changed=replace(f,quotes=f.quotes[:-1]+(quote(END,'109','109.1'),))
        new=run_quant_walk_forward(changed,as_of_ns=END)
        self.assertEqual(old.opportunities[1].research,new.opportunities[1].research)
        self.assertEqual(old.opportunities[1].feature_digest,new.opportunities[1].feature_digest)
        self.assertNotEqual(old.opportunities[1].hypothetical.outcome_digest,new.opportunities[1].hypothetical.outcome_digest)
        self.assertNotEqual(old.snapshot_hash,new.snapshot_hash)

    def test_overlap_future_context_and_config_cost_change_fail(self):
        f=fixture()
        with self.assertRaisesRegex(ValueError,'nonoverlapping'):
            replace(f,opportunities=(f.opportunities[0],replace(f.opportunities[1],decision_ns=FIRST+1,context=replace(f.opportunities[1].context,available_ns=FIRST))))
        with self.assertRaises(ValueError):replace(f.opportunities[0],context=replace(f.opportunities[0].context,available_ns=FIRST+1))
        with self.assertRaisesRegex(ValueError,'extra bps'):replace(f,policy=replace(f.policy,fee_bps_per_side=D('2')))


class MockCheckpointPort:
    def __init__(self,active=CONFIG.version_id,tenant=TENANT):
        self.tenant_id=tenant;self.active=active;self.calls=[];self.saved={}
    def active_version_id(self,strategy_id):return self.active
    def commit_forward(self,work,plan,result):
        self.calls.append((work,plan,result))
        prior=self.saved.get(work.work_key)
        if prior is not None:
            if prior!=result.result_json:return CheckpointResult(CommitState.CONFLICT,work.work_key,None)
            return CheckpointResult(CommitState.REPLAYED,work.work_key,work.deterministic_run_id)
        self.saved[work.work_key]=result.result_json
        return CheckpointResult(CommitState.CREATED,work.work_key,work.deterministic_run_id)


def forward_work(f):
    return ForwardWork(TENANT,STRATEGY,CONFIG.version_id,'XNAS','regular',dt(SECOND),dt(END),dt(END+NS),dt(END),dt(END+NS),f.snapshot_hash,dt(END),dt(END),True,False,'approved',True)


class PersistentPortTests(unittest.TestCase):
    def test_scoped_pinned_fixture_checkpoint_replay_payload(self):
        f=fixture();work=forward_work(f);store=MockCheckpointPort();pin=research_spec_hash(f.config,f.policy)
        first=run_quant_fixture_forward_once(work,f,store=store,observed_at=dt(END+NS),approved_research_spec_hash=pin)
        self.assertEqual(first.state,BatchState.CHECKPOINT);self.assertEqual(first.checkpoint.state,CommitState.CREATED)
        payload=store.calls[0][2].payload()
        self.assertTrue(payload['simulation_only']);self.assertTrue(payload['synthetic'])
        self.assertEqual(payload['research_spec_hash'],pin)
        self.assertEqual(payload['evaluation']['version_id'],CONFIG.version_id)
        self.assertEqual(payload['evaluation']['snapshot_hash'],f.snapshot_hash)
        replay=run_quant_fixture_forward_once(work,f,store=store,observed_at=dt(END+NS),approved_research_spec_hash=pin)
        self.assertEqual(replay.checkpoint.state,CommitState.REPLAYED)

    def test_wrong_owner_version_pin_and_changed_frozen_snapshot_fail_before_commit(self):
        f=fixture();work=forward_work(f);pin=research_spec_hash(f.config,f.policy)
        with self.assertRaises(database.StoreUnauthenticated):run_quant_fixture_forward_once(work,f,store=MockCheckpointPort(tenant='other'),observed_at=dt(END+NS),approved_research_spec_hash=pin)
        store=MockCheckpointPort(active='another-version')
        self.assertEqual(run_quant_fixture_forward_once(work,f,store=store,observed_at=dt(END+NS),approved_research_spec_hash=pin).state,BatchState.NOT_SELECTED)
        self.assertFalse(store.calls)
        store=MockCheckpointPort()
        self.assertEqual(run_quant_fixture_forward_once(work,f,store=store,observed_at=dt(END+NS),approved_research_spec_hash='bad').state,BatchState.INVALID_INPUT)
        changed=replace(f,quotes=f.quotes[:-1]+(quote(END,'109','109.1'),))
        self.assertEqual(run_quant_fixture_forward_once(work,changed,store=store,observed_at=dt(END+NS),approved_research_spec_hash=pin).state,BatchState.INVALID_INPUT)
        self.assertFalse(store.calls)


class ReviewWalkForwardRegressionTests(unittest.TestCase):
    def test_predecision_and_same_entry_quote_do_not_fill_horizon(self):
        cfg=replace(CONFIG,max_quote_age_seconds=300)
        earlier=(quote(FIRST-NS),)
        result=simulate_horizon(cfg,POLICY,earlier,decision_ns=FIRST,as_of_ns=FIRST+60*NS,session=SESSION)
        self.assertEqual(result.state,FillState.NO_ENTRY)
        self.assertEqual(result.reason,'no_new_eligible_quote')
        single=(quote(FIRST+10*NS),)
        result=simulate_horizon(cfg,POLICY,single,decision_ns=FIRST,as_of_ns=FIRST+60*NS,session=SESSION)
        self.assertEqual(result.state,FillState.NO_EXIT);self.assertEqual(result.reason,'no_new_eligible_quote')
        self.assertIsNone(result.net_return)

    def test_session_close_blocks_entry_or_exit_without_next_session_proof(self):
        rows=(quote(FIRST+10*NS),quote(FIRST+60*NS))
        immediate=SessionEvidence(FIRST-10*NS,FIRST+10*NS,'fixture_calendar')
        self.assertEqual(simulate_horizon(CONFIG,POLICY,rows,decision_ns=FIRST,as_of_ns=FIRST+60*NS,session=immediate).state,FillState.NO_ENTRY)
        close=SessionEvidence(FIRST-10*NS,FIRST+60*NS,'fixture_calendar')
        result=simulate_horizon(CONFIG,POLICY,rows,decision_ns=FIRST,as_of_ns=FIRST+60*NS,session=close)
        self.assertEqual(result.state,FillState.NO_EXIT);self.assertEqual(result.reason,'exit_at_or_after_unverified_session_close')
        self.assertIsNone(result.net_return)

    def test_scored_acceptance_history_independent_from_completed_labels(self):
        from app.strategy_lab.quant_strategy import AcceptanceObservation, evaluate_research_signal, extract_features
        f=fixture();last=f.opportunities[-1]
        features=extract_features(CONFIG,decision_ns=last.decision_ns,base_schedule=last.base_schedule,asset_bars=f.asset_bars,benchmark_bars=f.benchmark_bars,quotes=f.quotes)
        history=(AcceptanceObservation(CONFIG.fingerprint,OBS,FIRST,FIRST,True),)
        baseline=evaluate_research_signal(CONFIG,features,()).threshold.value
        adjusted=evaluate_research_signal(CONFIG,features,(),acceptance_history=history).threshold.value
        self.assertEqual(baseline,CONFIG.probability_threshold)
        self.assertGreater(adjusted,baseline) # actual scored decision, even absent outcome label
        future=AcceptanceObservation(CONFIG.fingerprint,OBS,SECOND,SECOND,False)
        self.assertEqual(evaluate_research_signal(CONFIG,features,(),acceptance_history=history+(future,)).threshold.value,adjusted)

if __name__=='__main__':unittest.main()
