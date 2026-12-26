"""G04A deterministic golden vectors, point-in-time grid and temporal tests."""
import json,unittest
from datetime import datetime,timedelta,timezone,date
from decimal import Decimal as D,localcontext
from app.strategy_lab.core import Bar,_decimal_context
from app.strategy_lab.advanced_indicators import Indicator,read_bars,read_quote,parse_indicator,DEF
from app.strategy_lab.advanced_pipeline import (Stream,Ref,Condition,Group,Stage,AdvancedSpec,Session,Quote,StreamEvidence,Evidence,evaluate,parse_json,resample_closed,catalog,Verdict)
from app.strategy_lab.data_contracts import fixture_calendar

O=datetime(2026,1,1,tzinfo=timezone.utc)
def stream(id='asset',symbol='DEMO',interval=60,currency='USD',feed='fixture'):return Stream(id,symbol,'TEST',feed,currency,interval)
def bars(s,values,*,start=O,volumes=None,skip=(),late=(),high_extra=D(1),low_extra=D(1)):
    out=[];step=timedelta(seconds=s.interval_seconds)
    for i,x in enumerate(values):
        if i in skip:continue
        c=D(x);a=start+i*step;b=a+step;v=100 if volumes is None else volumes[i]
        out.append(Bar(s.symbol,a,b,b+(timedelta(minutes=1) if i in late else timedelta()),c,c+high_extra,c-low_extra,c,v))
    return tuple(out)
def evidence(s,values,**kwargs):
    return StreamEvidence(s,(Session(O,O+len(values)*timedelta(seconds=s.interval_seconds)),),bars(s,values,**kwargs))
def threshold(metric='close',threshold='100',op='gt',period=1,stream_id='asset',negate=False):return Condition(Ref(stream_id,Indicator(metric,period)),op,'threshold',D(threshold),negate=negate)
def group(*filters,mode='all',k=None):return Group(mode,tuple(filters),k)
def run(spec,streams,start=1,end=100):return evaluate(spec,Evidence(tuple(streams),'synthetic',True),requested_start=O+timedelta(minutes=start),requested_end=O+timedelta(minutes=end))['decisions']

class AdvancedIndicatorTests(unittest.TestCase):
    def setUp(self):self.s=stream();self.rows=bars(self.s,[10,11,12,13,14])
    def check(self,i,expected,rows=None):
        v=read_bars(i,self.rows if rows is None else rows);self.assertIsNone(v.reason);self.assertAlmostEqual(v.value,D(expected),places=10);return v
    def test_trend_golden(self):
        self.check(Indicator('sma',3),'13');self.check(Indicator('ema',3),'13');self.check(Indicator('close_vs_ema_pct',3),'7.6923076923076923');self.check(Indicator('wma',3),'13.3333333333333333');self.check(Indicator('roc_pct',2),'16.6666666666666667');self.check(Indicator('macd_line',2,slow_period=3),'0.5');self.check(Indicator('macd_signal',2,slow_period=3,signal_period=2),'0.5');self.check(Indicator('macd_histogram',2,slow_period=3,signal_period=2),'0');self.check(Indicator('adx_wilder',2),'100');self.check(Indicator('stochastic_k',3),'75');self.check(Indicator('theil_sen_time_slope',4),'0.016666666666666667');self.check(Indicator('theil_sen_time_slope',2),'0.016666666666666667')
    def test_wilder_and_warmup_golden(self):
        r=bars(self.s,[10,12,11,14]);self.check(Indicator('atr',2),'3.25',r);self.check(Indicator('atr_pct',2),'23.2142857142857143',r);self.check(Indicator('rsi_wilder',2),'88.8888888888888889',r)
        for i in [Indicator('ema',4),Indicator('rsi_wilder',3),Indicator('atr',3),Indicator('adx_wilder',3)]:self.assertEqual(read_bars(i,r[:3]).reason,'insufficient_warmup')
        x=bars(self.s,[50,50,50,50,10,10,10,10]);v=read_bars(Indicator('ema',2),x);self.assertIsNotNone(v.sensitivity);self.assertGreater(v.sensitivity,D(0));self.assertEqual(v.warning,'recursive_seed_sensitivity');self.assertEqual(read_bars(Indicator('ema',2),x[:3]).warning,'recursive_warmup_sensitivity_not_evaluated')
    def test_volatility_and_levels_distinct(self):
        with localcontext(_decimal_context()):upper=D(13)+D(2)*(D(2)/D(3)).sqrt()
        self.check(Indicator('bollinger_upper',3,multiplier=D(2)),str(upper));self.check(Indicator('bollinger_lower',3,multiplier=D(2)),str(D(26)-upper));self.check(Indicator('donchian_prior_high',2),'14');self.check(Indicator('donchian_prior_low',2),'11');self.check(Indicator('close_vs_prior_max_close_pct',2),'7.6923076923076923')
        self.assertGreater(read_bars(Indicator('parkinson_volatility_pct',3),self.rows).value,D(0))
    def test_volume_and_quote_quality(self):
        rows=bars(self.s,[10,11,12],volumes=[10,20,30]);self.check(Indicator('relative_volume',2),'2',rows);self.check(Indicator('volume',1),'30',rows)
        self.assertEqual(read_bars(Indicator('relative_volume',2),bars(self.s,[10,11,12],volumes=[0,0,1])).reason,'volume_reference_zero')
        self.assertEqual(read_bars(Indicator('relative_volume',2),bars(self.s,[10,11,12],volumes=[10,None,30])).reason,'volume_unavailable')
        self.assertEqual(read_bars(Indicator('session_bar_vwap_proxy',1),rows).reason,'incomplete_session_from_open')
        self.assertAlmostEqual(read_bars(Indicator('session_bar_vwap_proxy',1),rows,complete_session=True).value,D(680)/D(60),places=20)
        q=Indicator('l1_size_imbalance',1,max_age_seconds=10);self.assertEqual(read_quote(q,D(99),D(101),D(15),D(4)).value,D('0.5789473684210526315789473684210526'));self.assertEqual(read_quote(q,D(99),D(101),None,D(4)).reason,'quote_size_unavailable');self.assertEqual(read_quote(Indicator('quote_spread_bps',1,max_age_seconds=10),D(99),D(101),None,None).value,D(200))
    def test_catalog_gated_not_fake_inputs(self):
        c=catalog();self.assertEqual(len(c['metrics']),31);self.assertFalse(c['metrics']['trade_poc_price']['available_without_feed']);self.assertIn('complete_intervals',c['metrics']['trade_poc_price']['input_fields']);self.assertFalse(c['gated_research']['platt_probability']['available']);self.assertFalse(c['gated_research']['footprint_l2_l3']['available'])
        for key in DEF:self.assertEqual(parse_indicator(c['metrics'][key]['defaults']).metric,key)
        with self.assertRaises(ValueError):parse_indicator({'metric':'macd_line','period':12,'slow_period':26,'signal_period':9})

class AdvancedPipelineTests(unittest.TestCase):
    def test_roundtrip_exact_and_no_lossy_modes(self):
        a=stream();g=group(threshold());s=AdvancedSpec(a.id,(a,),'same_close',(Stage(g),));self.assertEqual(s,parse_json(s.canonical_json()));self.assertEqual(json.loads(s.canonical_json())['schema'],'filter-pipeline-v2')
        for bad in [s.canonical_json().replace('"mode":"same_close"','"mode":"then","mode":"same_close"'),s.canonical_json().replace('"period":1','"period":true')]:
            with self.assertRaises(ValueError):parse_json(bad)
        with self.assertRaises(ValueError):AdvancedSpec('asset',(a,),'same_close',(Stage(g,repeat=2,window_bars=2),))
        with self.assertRaises(ValueError):AdvancedSpec('asset',(a,),'then',(Stage(g),Stage(g)))
    def test_multi_timeframe_completed_available_and_future_append(self):
        a=stream(interval=900);h=stream('hour','DEMO',3600);base=evidence(a,[100]*16);hour=evidence(h,[101,200,300,400],late=(0,));f=Condition(Ref('hour',Indicator('close',1)),'gt','threshold',D(100));sp=AdvancedSpec('asset',(a,h),'same_close',(Stage(group(f)),))
        out=run(sp,(base,hour),15,91);self.assertEqual([x.verdict for x in out],[Verdict.UNKNOWN,Verdict.UNKNOWN,Verdict.UNKNOWN,Verdict.UNKNOWN,Verdict.PASS,Verdict.PASS]);self.assertEqual(out[3].groups[0].filters[0].reason,'expected_bar_late');t=out[-1].groups[0].filters[0].left;self.assertEqual(t.expected_end,O+timedelta(hours=1));self.assertEqual(t.available_at,O+timedelta(hours=1,minutes=1));self.assertEqual(t.reading.value,D(101))
        truncated=StreamEvidence(h,hour.sessions,hour.bars[:1]);self.assertEqual(out,run(sp,(base,truncated),15,91));self.assertEqual(run(sp,(base,),75,76)[0].verdict,Verdict.UNKNOWN)
    def test_benchmark_unit_scope_and_late(self):
        a=stream();b=stream('benchmark','BENCH');r=Ref('asset',Indicator('close',1));f=Condition(r,'gt','series',right=Ref('benchmark',Indicator('close',1)));sp=AdvancedSpec('asset',(a,b),'same_close',(Stage(group(f)),));out=run(sp,(evidence(a,[100,105,106]),evidence(b,[101,102,103],late=(1,))),1,4);self.assertEqual([x.verdict for x in out],[Verdict.FAIL,Verdict.UNKNOWN,Verdict.PASS])
        with self.assertRaises(ValueError):AdvancedSpec('asset',(a,stream('benchmark','BENCH',currency='EUR')),'same_close',(Stage(group(f)),))
        with self.assertRaises(ValueError):run(sp,(evidence(a,[100,105]),evidence(stream('benchmark','BENCH',feed='different'),[101,102])),1,3)
        with self.assertRaises(ValueError):Condition(r,'gt','series',right=Ref('benchmark',Indicator('rsi_wilder',2)))
    def test_session_grid_missing_no_carry_resample_and_dst(self):
        a=stream(interval=900);h=stream('hour','DEMO',3600);ses=(Session(O,O+timedelta(minutes=75)),Session(O+timedelta(hours=2),O+timedelta(hours=2,minutes=45)));source=StreamEvidence(a,ses,bars(a,[100,101,102,103,104])+bars(a,[105,106,107],start=O+timedelta(hours=2)));higher=resample_closed(source,h,as_of=O+timedelta(hours=3));self.assertEqual(len(higher.bars),1);self.assertEqual(higher.bars[0].bar_end,O+timedelta(hours=1));self.assertEqual(higher.bars[0].volume,400)
        missing=StreamEvidence(a,ses,tuple(r for r in source.bars if r.bar_end!=O+timedelta(minutes=30)));self.assertEqual(len(resample_closed(missing,h,as_of=O+timedelta(hours=3)).bars),0)
        spec=AdvancedSpec('asset',(a,h),'same_close',(Stage(group(threshold(stream_id='hour'))),));out=run(spec,(source,higher),60,166);self.assertEqual([d.verdict for d in out],[Verdict.PASS,Verdict.PASS,Verdict.UNKNOWN,Verdict.UNKNOWN,Verdict.UNKNOWN]);self.assertEqual(out[-1].groups[0].filters[0].reason,'no_closed_bar_this_session')
        dst=fixture_calendar('XNAS',date(2026,3,6),date(2026,3,9));self.assertNotEqual(dst['sessions'][0]['open'][11:16],dst['sessions'][-1]['open'][11:16]);self.assertFalse(dst['calendar_verified'])
    def test_session_day_variable_market_close_and_no_fake_24h(self):
        a=stream(interval=900);daily=Stream('daily','DEMO','TEST','fixture','USD',86400,'session_day')
        day1=date(2026,1,1);day2=date(2026,1,2)
        first=(Session(O,O+timedelta(hours=2),day1),Session(O+timedelta(hours=3),O+timedelta(hours=4),day1));second=(Session(O+timedelta(days=1),O+timedelta(days=1,hours=1),day2),)
        sessions=first+second;raw=bars(a,[100]*8)+bars(a,[101]*4,start=first[1].opens)+bars(a,[102]*4,start=second[0].opens);source=StreamEvidence(a,sessions,raw)
        agg=resample_closed(source,daily,as_of=second[0].closes);self.assertEqual(len(agg.bars),2);self.assertEqual((agg.bars[0].bar_start,agg.bars[0].bar_end,agg.bars[0].volume),(O,first[-1].closes,1200));self.assertEqual(agg.bars[1].bar_end,second[0].closes)
        self.assertEqual(len(resample_closed(source,daily,as_of=first[0].closes).bars),0)  # lunch not a daily close
        self.assertEqual(len(resample_closed(source,daily,as_of=second[0].opens+timedelta(minutes=30)).bars),1)
        sp=AdvancedSpec('asset',(a,daily),'same_close',(Stage(group(threshold(stream_id='daily',threshold='100'))),));out=evaluate(sp,Evidence((source,agg),'synthetic',True),requested_start=second[0].opens+timedelta(minutes=15),requested_end=second[0].closes+timedelta(seconds=1))['decisions'];self.assertEqual([x.verdict for x in out],[Verdict.PASS]*4);self.assertEqual(out[0].groups[0].filters[0].left.expected_end,first[-1].closes);self.assertEqual(out[-1].groups[0].filters[0].left.expected_end,second[0].closes)
        late=Bar(daily.symbol,agg.bars[-1].bar_start,agg.bars[-1].bar_end,agg.bars[-1].available_at+timedelta(minutes=1),agg.bars[-1].open,agg.bars[-1].high,agg.bars[-1].low,agg.bars[-1].close,agg.bars[-1].volume);d=StreamEvidence(daily,sessions,(agg.bars[0],late));self.assertEqual(evaluate(sp,Evidence((source,d),'synthetic',True),requested_start=second[0].closes,requested_end=second[0].closes+timedelta(seconds=1))['decisions'][0].verdict,Verdict.UNKNOWN)
        with self.assertRaises(ValueError):StreamEvidence(Stream('fixed','DEMO','TEST','fixture','USD',86400),sessions,agg.bars)
        with self.assertRaises(ValueError):StreamEvidence(daily,(Session(O,O+timedelta(hours=2)),),())
    def test_k_of_n_not_unknown_and_missing_decision(self):
        a=stream();b=stream('benchmark','BENCH');unknown=threshold(stream_id='benchmark',negate=True);yes=threshold(threshold='99');no=threshold(threshold='200');base=evidence(a,[100,101,102],skip=(1,))
        for k,last in [(1,Verdict.PASS),(2,Verdict.UNKNOWN),(3,Verdict.FAIL)]:
            sp=AdvancedSpec('asset',(a,b),'same_close',(Stage(group(unknown,yes,no,mode='k_of_n',k=k)),));out=run(sp,(base,),1,4);self.assertEqual(out[1].verdict,Verdict.UNKNOWN);self.assertEqual(out[-1].verdict,last)
    def test_same_close_vs_then_repeat_expiry_prior_event(self):
        a=stream();base=evidence(a,[101,102,103,104,105,106]);g=group(threshold());same=AdvancedSpec('asset',(a,),'same_close',(Stage(g),Stage(g)));self.assertEqual(run(same,(base,),1,6)[0].verdict,Verdict.PASS)
        then=AdvancedSpec('asset',(a,),'then',(Stage(g),Stage(g,'strict_next',2,2)));out=run(then,(base,),1,7);self.assertEqual([t.verdict for t in out],[Verdict.FAIL,Verdict.FAIL,Verdict.PASS,Verdict.FAIL,Verdict.FAIL,Verdict.PASS]);self.assertEqual(out[2].match_start,O+timedelta(minutes=1))
        absent=AdvancedSpec('asset',(a,),'then',(Stage(g),Stage(group(threshold(threshold='999')),'within',1,2)));self.assertEqual(run(absent,(base,),1,7)[3].reason,'sequence_expired')
        previous=Condition(Ref('asset',Indicator('close',1)),'gt','previous_event',right=Ref('asset',Indicator('close',1)));seq=AdvancedSpec('asset',(a,),'then',(Stage(g),Stage(group(previous),'strict_next')));t=run(seq,(base,),1,4)[1];self.assertEqual(t.verdict,Verdict.PASS);self.assertEqual(t.groups[1].filters[0].right.cutoff,O+timedelta(minutes=1))
    def test_negative_window_unknown_reset_and_elapsed_expiry(self):
        a=stream();g=group(threshold());neg=Stage(group(threshold(threshold='200')),'within',2,2,'not_within');sp=AdvancedSpec('asset',(a,),'then',(Stage(g),neg));out=run(sp,(evidence(a,[101,102,103,104]),),1,5);self.assertEqual(out[2].verdict,Verdict.PASS)
        missing=run(sp,(evidence(a,[101,102,103,104],skip=(1,)),),1,5);self.assertEqual(missing[1].verdict,Verdict.UNKNOWN);self.assertNotEqual(missing[2].verdict,Verdict.PASS)
        reset=AdvancedSpec('asset',(a,),'then',(Stage(g),Stage(g,'within',2,3)),group(threshold(threshold='102')));out=run(reset,(evidence(a,[101,102,103,104]),),1,5);self.assertEqual(out[2].reason,'explicit_reset');self.assertNotEqual(out[2].verdict,Verdict.PASS)
        sessions=(Session(O,O+timedelta(minutes=1)),Session(O+timedelta(hours=1),O+timedelta(hours=1,minutes=1)));base=StreamEvidence(a,sessions,bars(a,[101])+bars(a,[102],start=O+timedelta(hours=1)));elapsed=AdvancedSpec('asset',(a,),'then',(Stage(g),Stage(g,'within',1,2,'positive',5)));self.assertEqual(run(elapsed,(base,),1,62)[1].reason,'sequence_expired')
    def test_cross_previous_availability_and_quote_age(self):
        a=stream();f=threshold(threshold='100',op='cross_up');sp=AdvancedSpec('asset',(a,),'same_close',(Stage(group(f)),));out=run(sp,(evidence(a,[99,101,102]),),1,4);self.assertEqual([t.verdict for t in out],[Verdict.UNKNOWN,Verdict.PASS,Verdict.FAIL]);self.assertEqual(run(sp,(evidence(a,[99,101,102],late=(0,)),),1,4)[1].verdict,Verdict.UNKNOWN)
        base=evidence(a,[101,102,103]);q=Quote(O+timedelta(seconds=55),O+timedelta(seconds=56),D(99),D(101),None,D(4));ev=StreamEvidence(a,base.sessions,base.bars,(q,));qr=Ref('asset',Indicator('l1_size_imbalance',1,max_age_seconds=10));qsp=AdvancedSpec('asset',(a,),'same_close',(Stage(group(Condition(qr,'gt','threshold',D(0)))),));out=run(qsp,(ev,),1,4);self.assertEqual(out[0].groups[0].filters[0].reason,'quote_size_unavailable');self.assertEqual(out[1].groups[0].filters[0].reason,'quote_stale')
        q2=Quote(O+timedelta(seconds=55),O+timedelta(seconds=56),D(99),D(101),D(15),D(4));self.assertEqual(run(qsp,(StreamEvidence(a,base.sessions,base.bars,(q2,)),),1,2)[0].verdict,Verdict.PASS)
    def test_fail_closed_limits_rights_and_revision(self):
        a=stream();sp=AdvancedSpec('asset',(a,),'same_close',(Stage(group(threshold())),));base=evidence(a,[110]*70)
        with self.assertRaises(ValueError):run(sp,(base,),1,71)
        with self.assertRaises(ValueError):Evidence((base,),'provider_download',True)
        with self.assertRaises(ValueError):Evidence((base,),'caller_declared_retrospective',False)
        with self.assertRaises(ValueError):StreamEvidence(a,base.sessions,(base.bars[0],base.bars[0]))
        with self.assertRaises(ValueError):StreamEvidence(a,base.sessions,(Bar('WRONG',base.bars[0].bar_start,base.bars[0].bar_end,base.bars[0].available_at,D(10),D(11),D(9),D(10)),))
        with self.assertRaises(ValueError):threshold(threshold='1E100000')

if __name__=='__main__':unittest.main()
