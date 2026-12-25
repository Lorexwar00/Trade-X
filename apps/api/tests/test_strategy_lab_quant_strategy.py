import unittest
from dataclasses import replace
from decimal import Decimal as D, localcontext
from app.strategy_lab.quantitative import _context, MetricResult
from app.strategy_lab.quant_strategy import (
    NS, EvidenceMode, Timeframe, FRAME_NS, StrategyConfig, EvidenceStamp,
    SessionEvidence, QuoteTick, TradeTick, FeatureBar, CloseSchedule, LabeledSample,
    aggregate_20s_trades, extract_features, fit_logistic, evaluate_research_signal,
)

BASE=1_800_000_000*NS
OBS=EvidenceMode.AS_OBSERVED
RETRO=EvidenceMode.RETROSPECTIVE
SESSION=SessionEvidence(BASE,BASE+240*60*NS,'fixture_calendar')
CONFIG=StrategyConfig('v1','AAA','BBB',Timeframe.MIN1,20,60,OBS)
DECISION=BASE+22*60*NS


def stamp(ns,source='fixture_capture',*,available=None):
    seen=ns if available is None else available
    return EvidenceStamp(ns,seen,seen,OBS,source,'fixture_record')


def bar(symbol,start,end,open_,close,frame=Timeframe.MIN1,session=SESSION):
    with localcontext(_context()):
        high=max(open_,close)*D('1.001');low=min(open_,close)*D('.999')
    return FeatureBar(symbol,frame,start,stamp(end,'fixture_price'),session,open_,high,low,close,D('100'))


def fixtures():
    benchmark_returns=[D('.001'),D('-.001'),D('.002'),D('-.002')]*5+[D('.001')]
    noise=[D('.0002'),D('-.00015'),D('.0001'),D('-.00005')]*5
    with localcontext(_context()):
        a_returns=[x*D('1.1')+y for x,y in zip(benchmark_returns[:-1],noise)]+[D('.01')]
        series=[]
        for symbol,returns in (('AAA',a_returns),('BBB',benchmark_returns)):
            price=D('100');rows=[]
            for i,ret in enumerate([D('0')]+returns):
                start=BASE+i*60*NS;next_price=price*(D('1')+ret)
                rows.append(bar(symbol,start,start+60*NS,price,next_price));price=next_price
            series.append(tuple(rows))
    schedule=CloseSchedule(tuple(x.end_ns for x in series[0]),'fixture_calendar')
    q=QuoteTick('AAA',stamp(DECISION-NS,'fixture_bbo'),D('100'),D('8'),D('100.1'),D('2'))
    return series[0],series[1],schedule,q


def labels(config=CONFIG,n=200):
    result=[]
    for i in range(n):
        d=BASE-(n+1-i)*60*NS;win=i%5!=4
        result.append(LabeledSample(config.fingerprint,config.mode,d,d,d+60*NS,d+60*NS,
            'fixture_feature_'+str(i),'fixture_outcome_'+str(i),D('10') if win else D('-10'),
            D('.02') if win else D('-.005'),D('.001'),win))
    return tuple(result)


def feature(config=CONFIG,*,quotes=None,asset=None,bench=None,higher_schedule=None,higher_bars=()):
    a,b,s,q=fixtures()
    return extract_features(config,decision_ns=DECISION,base_schedule=s,
        asset_bars=a if asset is None else asset,benchmark_bars=b if bench is None else bench,
        quotes=(q,) if quotes is None else quotes,higher_schedule=higher_schedule,higher_bars=higher_bars)


class EvidenceAndAggregationTests(unittest.TestCase):
    def test_explicit_retro_delay_not_observed_capture(self):
        with self.assertRaises(ValueError):EvidenceStamp(BASE,BASE,BASE+NS,RETRO,'fixture','absent')
        with self.assertRaises(ValueError):EvidenceStamp(BASE,BASE+NS,BASE+NS,OBS,'fixture','claim',NS)
        retrospective=EvidenceStamp(BASE,BASE+NS,BASE+2*NS,RETRO,'provider_retrospective','declared_latency_v1',NS)
        self.assertFalse(retrospective.eligible(BASE,RETRO))
        self.assertTrue(retrospective.eligible(BASE+NS,RETRO))
        with self.assertRaises(ValueError):retrospective.eligible(BASE+NS,OBS)

    def test_trade_bars_no_synthetic_empty_or_future_and_fractional_volume(self):
        def tick(offset,price,size,trade_id,available=None):return TradeTick('AAA',stamp(BASE+offset,'fixture_trades',available=available),D(price),D(size),trade_id)
        t=(tick(NS,'100','.25','1'),tick(2*NS,'101','.125','2'),
           tick(40*NS+1,'99','.5','3'),tick(41*NS,'102','.5','4',BASE+70*NS))
        out=aggregate_20s_trades(t,symbol='AAA',session=SESSION,decision_ns=BASE+60*NS,mode=OBS,finalizations=(stamp(BASE+20*NS,'fixture_trades',available=BASE+21*NS),stamp(BASE+60*NS,'fixture_trades')))
        self.assertEqual(len(out.bars),2) # 20..40s has no observed trades, no fabricated candle
        self.assertEqual((out.bars[0].open,out.bars[0].close,out.bars[0].volume),(D('100'),D('101'),D('.375')))
        self.assertEqual(out.bars[1].close,D('99'))
        self.assertEqual(out.bars[1].stamp.available_ns,BASE+60*NS)
        self.assertIn('no empty bars imputed',out.note)

    def test_equal_nanosecond_conflicting_trade_prices_no_arbitrary_open_close(self):
        a=TradeTick('AAA',stamp(BASE+NS,'fixture_trades'),D('100'),D('1'),'1')
        b=TradeTick('AAA',stamp(BASE+NS,'fixture_trades'),D('101'),D('1'),'2')
        out=aggregate_20s_trades((a,b),symbol='AAA',session=SESSION,decision_ns=BASE+20*NS,mode=OBS,finalizations=(stamp(BASE+20*NS,'fixture_trades'),))
        self.assertEqual(out.bars,());self.assertEqual(out.omitted_ambiguous_buckets,1)

    def test_daily_bar_uses_actual_session_not_fixed_day(self):
        s=SessionEvidence(BASE,BASE+(6*3600+1800)*NS,'fixture_exchange_close')
        valid=bar('AAA',s.opens_ns,s.closes_ns,D('100'),D('101'),Timeframe.DAY1,s)
        self.assertEqual(valid.end_ns-valid.start_ns,(6*3600+1800)*NS)
        with self.assertRaises(ValueError):bar('AAA',s.opens_ns,s.closes_ns-NS,D('100'),D('101'),Timeframe.DAY1,s)


class FeatureTests(unittest.TestCase):
    def test_paired_prior_regression_current_residual_and_cost(self):
        f=feature()
        self.assertIsNotNone(f.alpha.value);self.assertIsNotNone(f.beta.value)
        self.assertEqual(f.residual.sample_count,20)
        self.assertGreater(f.residual.value,D('0'))
        self.assertEqual(f.imbalance.value,D('.6'))
        self.assertIsNotNone(f.parkinson.value)
        self.assertIsNotNone(f.estimated_roundtrip_cost.value)
        self.assertEqual(f.estimated_roundtrip_cost.unit,'return_fraction')
        self.assertIsNotNone(f.score.value);self.assertFalse(f.reasons)
        self.assertIsNone(f.roll.value) # OHLC proxy not used for Roll
        self.assertEqual(f.digest,feature().digest)

    def test_missing_late_and_bad_bbo_no_score_even_when_candles_exist(self):
        _,_,_,q=fixtures()
        stale=replace(q,stamp=stamp(DECISION-20*NS,'fixture_bbo'))
        bad=replace(q,stamp=stamp(DECISION-1,'fixture_bbo'),bid=D('101'))
        late=replace(q,stamp=stamp(DECISION-1,'fixture_bbo',available=DECISION+1))
        self.assertEqual(feature(quotes=(stale,)).imbalance.unavailable_reason,'stale_quote')
        self.assertEqual(feature(quotes=(q,bad)).imbalance.unavailable_reason,'crossed_quote')
        self.assertIsNone(feature(quotes=()).score.value)
        self.assertEqual(feature(quotes=(q,late)).digest,feature(quotes=(q,)).digest)

    def test_missing_benchmark_close_and_late_current_bar_block_prediction(self):
        a,b,_,_=fixtures()
        self.assertIsNone(feature(bench=b[:-1]).score.value)
        late=replace(a[-1],stamp=stamp(DECISION,'fixture_price',available=DECISION+NS))
        self.assertIsNone(feature(asset=a[:-1]+(late,)).score.value)

    def test_higher_timeframe_confirmation_uses_completed_expected_closes(self):
        cfg=replace(CONFIG,confirmation_timeframe=Timeframe.MIN5)
        rows=(bar('AAA',BASE+600*NS,BASE+900*NS,D('100'),D('101'),Timeframe.MIN5),
              bar('AAA',BASE+900*NS,BASE+1200*NS,D('101'),D('102'),Timeframe.MIN5))
        schedule=CloseSchedule(tuple(x.end_ns for x in rows),'fixture_calendar')
        self.assertTrue(feature(cfg,higher_schedule=schedule,higher_bars=rows).higher_confirmed)
        self.assertIsNone(feature(cfg).higher_confirmed)
        lower=replace(rows[-1],close=D('100.5'),low=D('100'))
        self.assertFalse(feature(cfg,higher_schedule=schedule,higher_bars=(rows[0],lower)).higher_confirmed)


class FitAndDecisionTests(unittest.TestCase):
    def test_fit_deterministic_and_future_label_does_not_change_digest(self):
        history=labels(n=30)
        first=fit_logistic(CONFIG,history,decision_ns=DECISION)
        not_yet=LabeledSample(CONFIG.fingerprint,OBS,DECISION-60*NS,DECISION-60*NS,DECISION,DECISION,'future_feature','future_outcome',D('9'),D('.1'),D('.001'),True)
        second=fit_logistic(CONFIG,history+(not_yet,),decision_ns=DECISION)
        self.assertEqual(first,second);self.assertEqual(first.sample_count,30)
        self.assertLess(first.completed_through_ns,DECISION)
        self.assertEqual(first.iterations,64)

    def test_wrong_version_horizon_and_overlapping_labels_rejected(self):
        history=labels(n=20)
        with self.assertRaises(ValueError):fit_logistic(replace(CONFIG,version_id='v2'),history,decision_ns=DECISION)
        with self.assertRaises(ValueError):fit_logistic(CONFIG,(replace(history[0],label_end_ns=history[0].label_end_ns-1),)+history[1:],decision_ns=DECISION)
        with self.assertRaises(ValueError):fit_logistic(CONFIG,history+(replace(history[-1],feature_digest='duplicate'),),decision_ns=DECISION)

    def test_complete_research_decision_and_risk_metrics_not_orders(self):
        f=feature();result=evaluate_research_signal(CONFIG,f,labels())
        self.assertGreater(result.probability.value,result.threshold.value)
        self.assertGreater(result.ev_net.value,D('0'))
        self.assertGreater(result.binary_half_kelly.value,D('0'))
        self.assertLessEqual(result.binary_half_kelly.value,D('.02'))
        self.assertLessEqual(result.moment_half_kelly.value,D('.02'))
        self.assertIsNotNone(result.horizon_return_variance.value)
        self.assertIsNotNone(result.expected_shortfall_975.value)
        self.assertTrue(result.signal,result.reasons)
        self.assertNotEqual(result.fit_digest,result.feature_digest)
        self.assertIn('Analysis/simulation only',result.note)

    def test_insufficient_completed_tail_evidence_and_no_quote_abstain(self):
        small=evaluate_research_signal(CONFIG,feature(),labels(n=30))
        self.assertFalse(small.signal)
        self.assertIn('insufficient_tail_sample',small.reasons)
        missing=evaluate_research_signal(CONFIG,feature(quotes=()),labels())
        self.assertFalse(missing.signal);self.assertIsNone(missing.probability.value)


class ReviewEvidenceRegressionTests(unittest.TestCase):
    def test_observed_bucket_needs_actual_capture_not_decision_timestamp(self):
        trade=TradeTick('AAA',EvidenceStamp(BASE+5*NS,BASE+6*NS,BASE+40*NS,OBS,'fixture_trades','fixture_trade_capture'),D('100'),D('1'),'1')
        kwargs=dict(symbol='AAA',session=SESSION,decision_ns=BASE+80*NS,mode=OBS)
        missing=aggregate_20s_trades((trade,),**kwargs)
        self.assertEqual(missing.bars,());self.assertEqual(missing.omitted_unfinalized_buckets,1)
        with self.assertRaisesRegex(ValueError,'not a string assertion'):
            aggregate_20s_trades((trade,),finalization_evidence_id='arbitrary string',**kwargs)
        early=stamp(BASE+20*NS,'fixture_trades',available=BASE+21*NS)
        self.assertEqual(aggregate_20s_trades((trade,),finalizations=(early,),**kwargs).bars,())
        proof=EvidenceStamp(BASE+20*NS,BASE+60*NS,BASE+65*NS,OBS,'fixture_trades','fixture_finalization')
        result=aggregate_20s_trades((trade,),finalizations=(proof,),**kwargs)
        self.assertEqual(len(result.bars),1);self.assertEqual(result.bars[0].stamp,proof)
        self.assertNotEqual(result.bars[0].stamp.available_ns,kwargs['decision_ns'])
        later=EvidenceStamp(BASE+20*NS,BASE+81*NS,BASE+82*NS,OBS,'fixture_trades','late_finalization')
        self.assertEqual(aggregate_20s_trades((trade,),finalizations=(later,),**kwargs).bars,())

    def test_calendar_identity_overlap_and_stale_schedule_fail_closed(self):
        a,b,s,q=fixtures()
        mixed=replace(a[1],session=replace(SESSION,source_id='different_calendar'))
        self.assertIsNone(feature(asset=(a[0],mixed)+a[2:]).score.value)
        overlapping=replace(a[1],session=SessionEvidence(BASE+60*NS,SESSION.closes_ns,SESSION.source_id))
        self.assertIsNone(feature(asset=(a[0],overlapping)+a[2:]).score.value)
        later=DECISION+60*NS;fresh=replace(q,stamp=stamp(later-NS,'fixture_bbo'))
        stale=extract_features(CONFIG,decision_ns=later,base_schedule=s,asset_bars=a,benchmark_bars=b,quotes=(fresh,))
        self.assertIsNone(stale.score.value)
        self.assertIn('paired_closed_bar_history_unavailable',stale.reasons)

    def test_higher_daily_prior_session_requires_explicit_same_calendar_proof(self):
        cfg=replace(CONFIG,confirmation_timeframe=Timeframe.DAY1)
        old1=SessionEvidence(BASE-2*86400*NS,BASE-(2*86400-3600)*NS,SESSION.source_id)
        old2=SessionEvidence(BASE-86400*NS,BASE-(86400-3600)*NS,SESSION.source_id)
        rows=(bar('AAA',old1.opens_ns,old1.closes_ns,D('99'),D('100'),Timeframe.DAY1,old1),
              bar('AAA',old2.opens_ns,old2.closes_ns,D('100'),D('101'),Timeframe.DAY1,old2))
        schedule=CloseSchedule(tuple(x.end_ns for x in rows),SESSION.source_id)
        self.assertIsNone(feature(cfg,higher_schedule=schedule,higher_bars=rows).higher_confirmed)
        verified=replace(schedule,current_session=SESSION,previous_session=old2)
        self.assertTrue(feature(cfg,higher_schedule=verified,higher_bars=rows).higher_confirmed)

    def test_digest_binds_trade_capture_timestamp_size_and_failure(self):
        a,b,s,q=fixtures()
        row=TradeTick('AAA',stamp(BASE+NS,'fixture_trades'),D('100'),D('.1'),'trade-1')
        def extract(trades):return extract_features(CONFIG,decision_ns=DECISION,base_schedule=s,asset_bars=a,benchmark_bars=b,quotes=(q,),trades=trades)
        one=extract((row,))
        self.assertNotEqual(one.digest,extract((replace(row,size=D('.2')),)).digest)
        self.assertNotEqual(one.digest,extract((replace(row,stamp=stamp(BASE+NS+1,'fixture_trades')),)).digest)
        self.assertNotEqual(one.digest,extract((replace(row,stamp=replace(row.stamp,capture_or_assumption_id='different_capture')),)).digest)
        self.assertNotEqual(one.digest,extract((replace(row,trade_id='trade-2'),)).digest)
        conflict=extract((row,replace(row,price=D('101'))))
        self.assertNotEqual(one.digest,conflict.digest)
        self.assertEqual(conflict.roll.unavailable_reason,'conflicting_trade_id')
        late=replace(row,stamp=stamp(DECISION-1,'fixture_trades',available=DECISION+1))
        self.assertEqual(one.digest,extract((row,late)).digest)

    def test_forged_snapshot_missing_required_metrics_bad_score_and_cost_abstain(self):
        f=feature();history=labels(n=30)
        missing=replace(f,imbalance=MetricResult(None,1,'missing_bbo'),reasons=())
        result=evaluate_research_signal(CONFIG,missing,history)
        self.assertFalse(result.signal);self.assertIsNone(result.probability.value)
        self.assertIn('required_imbalance_unavailable',result.reasons)
        wrong=D('-20') if f.score.value!=D('-20') else D('20')
        result=evaluate_research_signal(CONFIG,replace(f,score=MetricResult(wrong,CONFIG.lookback),reasons=()),history)
        self.assertFalse(result.signal);self.assertIn('snapshot_inconsistent_score',result.reasons)
        result=evaluate_research_signal(CONFIG,replace(f,estimated_roundtrip_cost=MetricResult(D('0'),1,unit='return_fraction'),reasons=()),history)
        self.assertFalse(result.signal);self.assertIn('snapshot_invalid_roundtrip_cost',result.reasons)

    def test_cross_session_missing_tail_and_head_are_not_hidden(self):
        from app.strategy_lab.quant_strategy import _bars_at
        s1=SessionEvidence(BASE,BASE+120*NS,'fixture_calendar')
        s2=SessionEvidence(BASE+300*NS,BASE+420*NS,'fixture_calendar')
        old=bar('AAA',BASE,BASE+20*NS,D('100'),D('101'),Timeframe.SEC20,s1)
        last=bar('AAA',BASE+400*NS,BASE+420*NS,D('101'),D('102'),Timeframe.SEC20,s2)
        schedule=CloseSchedule((old.end_ns,last.end_ns),'fixture_calendar',current_session=s2,previous_session=s1)
        self.assertIsNone(_bars_at((old,last),symbol='AAA',frame=Timeframe.SEC20,schedule=schedule,decision_ns=s2.closes_ns,mode=OBS))
        tail=bar('AAA',BASE+100*NS,BASE+120*NS,D('100'),D('101'),Timeframe.SEC20,s1)
        head=bar('AAA',BASE+300*NS,BASE+320*NS,D('101'),D('102'),Timeframe.SEC20,s2)
        schedule=CloseSchedule((tail.end_ns,head.end_ns),'fixture_calendar',current_session=s2,previous_session=s1)
        self.assertEqual(_bars_at((tail,head),symbol='AAA',frame=Timeframe.SEC20,schedule=schedule,decision_ns=head.end_ns,mode=OBS),(tail,head))

if __name__=='__main__':unittest.main()
