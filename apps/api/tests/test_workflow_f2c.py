"""Independent numeric checks, malformed fields and fail-closed workflow tests."""
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal as D,localcontext
from fractions import Fraction as Q
from itertools import product
from unittest import TestCase
from app.strategy_lab.advanced_indicators import Indicator,WORKFLOW_KEYS,read_bars,parse_indicator
from app.strategy_lab.advanced_pipeline import (AdvancedSpec,Stage,Ref,Condition,Verdict,catalog,parse_spec)
from app.strategy_lab.strategy_catalog import _detailed_advanced_catalog
from test_strategy_lab_advanced_pipeline import stream,threshold,group,evidence,run,bars

class F2C(TestCase):
    def test_fraction_reference(self):
        # Closed form geometric weights rather than the production recurrence.
        x=list(map(Q,[10,14,13,15,11,16,20,18]))
        data=bars(stream(),list(map(int,x)))
        def smooth(v,n,alpha):
            q=1-alpha
            return sum(v[:n])/n*q**(len(v)-n)+sum(alpha*q**j*z for j,z in enumerate(reversed(v[n:])))
        def w(v):return smooth(v,2,Q(1,2))
        changes=[b-a for a,b in zip(x,x[1:])]
        gains=w([max(n,0) for n in changes]);losses=w([max(-n,0) for n in changes])
        macd=[smooth(x[:i],2,Q(2,3))-smooth(x[:i],3,Q(1,2)) for i in range(3,len(x)+1)]
        signal=smooth(macd,2,Q(2,3))
        expect={'close':18,'high':19,'low':17,'sma':19,'rma':w(x),'ema':smooth(x,2,Q(2,3)),
            'rsi_wilder':100*gains/(gains+losses),'atr':w([max(2,1+abs(z)) for z in changes]),
            'macd_line':macd[-1],'macd_signal':signal,'macd_histogram':macd[-1]-signal,
            'donchian_prior_high':21,'donchian_prior_low':15}
        for key,answer in expect.items():
            kw={'slow_period':3} if key.startswith('macd_') else {}
            if key in ('macd_signal','macd_histogram'):kw['signal_period']=2
            i=Indicator(key,1 if key in ('close','low','high') else 2,**kw)
            actual=read_bars(i,data).value
            self.assertAlmostEqual(actual,D(answer.numerator)/D(answer.denominator),places=22,msg=key)

    def test_all_events_positive_and_tied_pivots(self):
        for key,a,b in [('hh',14,16),('lh',16,14),('hl',4,8),('ll',8,4)]:
            for candidate,expected in [(b,1),(a,0)]:
                data=bars(stream(),[10]*6+[a,10,10,candidate,10])
                self.assertEqual(read_bars(Indicator(key,1),data).value,expected)
        for side,direction,sign in [('high','up',1),('low','down',-1)]:
            data=bars(stream(),[10]*6+[10+3*sign,10,10,10,10+5*sign])
            self.assertEqual(read_bars(Indicator('confirmed_swing_'+side,1),data[:8]).value,1)
            self.assertEqual(read_bars(Indicator('bos_'+direction,1),data).value,1)
            wick=replace(data[-1],high=D(16),low=D(4),close=D(10))
            self.assertEqual(read_bars(Indicator('sweep_'+side,1),data[:-1]+(wick,)).value,1)

    def test_all_keys_min_max_and_missing_secondary(self):
        a,b=stream(),stream('other','PEER')
        good=threshold(threshold='0')
        for key in sorted(WORKFLOW_KEYS):
            info=catalog()['metrics'][key]
            doc=info['defaults']
            i=parse_indicator(doc)
            for p in [True,1.5,info['period_min']-1,info['period_max']+1]:
                with self.assertRaises(ValueError):parse_indicator(dict(doc,period=p))
            for p in (info['period_min'],info['period_max']):
                params=dict(doc,period=p)
                if 'slow_period' in params:
                    if p==200:
                        with self.assertRaises(ValueError):parse_indicator(params)
                        params.update(period=199,slow_period=200)
                    else:params['slow_period']=p+1
                parse_indicator(params)
            test=Condition(Ref('other',i),'gt','threshold',D(0),negate=True)
            for mode,first in product(['all','any'],[True,False]):
                rules=(good,test) if first else (test,good)
                spec=AdvancedSpec('asset',(a,b),'workflow_v1',(Stage(group(*rules,mode=mode)),Stage(group(good),'strict_next')))
                for ev in [evidence(b,[101,102],late=(0,1)),evidence(b,[101,102],skip=(0,1))]:
                    traces=run(spec,[evidence(a,[102,104]),ev])
                    self.assertTrue(all(t.verdict is Verdict.UNKNOWN and t.groups[1].verdict is Verdict.SKIPPED for t in traces),key)
            data=bars(a,[100+n%7 for n in range(i.minimum_bars)])
            self.assertIsNone(read_bars(i,data[:-1]).value)

    def test_prefix_invariance_23(self):
        a=stream()
        values=[100+(k*7%17) for k in range(185)]
        for key in WORKFLOW_KEYS:
            i=parse_indicator(catalog()['metrics'][key]['defaults'])
            f=Condition(Ref('asset',i),'gt','threshold',D(0))
            spec=AdvancedSpec('asset',(a,),'workflow_v1',(Stage(group(f)),))
            prefix=run(spec,[evidence(a,values[:180])],175,181)
            future=run(spec,[evidence(a,values[:180]+[10000]*5)],175,181)
            self.assertEqual(prefix,future,key)

    def test_delta_prior_cutoff_and_range(self):
        a=stream()
        for op,t,expected in [('delta_gt','0',True),('delta_lt','2',True),('delta_gt','1',False)]:
            f=threshold(op=op,threshold=t)
            spec=AdvancedSpec('asset',(a,),'workflow_v1',(Stage(group(f)),))
            out=run(spec,[evidence(a,[100,101])])
            self.assertEqual(out[0].verdict,Verdict.UNKNOWN)
            self.assertEqual(out[1].verdict is Verdict.PASS,expected)
            self.assertEqual(run(spec,[evidence(a,[100,101],late=(0,))])[1].verdict,Verdict.UNKNOWN)
            with self.assertRaises(ValueError):replace(spec,mode='then')
        f=Condition(Ref('asset',Indicator('close',1)),'between','threshold',D(100),D(101))
        spec=AdvancedSpec('asset',(a,),'workflow_v1',(Stage(group(f)),))
        self.assertEqual([d.verdict for d in run(spec,[evidence(a,[99,100,101,102])])],[Verdict.FAIL,Verdict.PASS,Verdict.PASS,Verdict.FAIL])

    def test_retest_requires_real_legs(self):
        for mutation in ('or','not','wrong','symbol','clock','zero','string','extra'):
            p=_detailed_advanced_catalog()['templates'][2]['pipeline']
            last=p['stages'][-1];g=last['group'];f=g['filters'][-1]
            if mutation=='or':g['mode']='any'
            if mutation=='not':f['negate']=True
            if mutation=='wrong':f['operator']='lt'
            if mutation=='symbol':p['streams'][0]['symbol']='OTHER'
            if mutation=='clock':f['left']['stream']='hour'
            if mutation=='zero':last['window_bars']=0
            if mutation=='string':last['repeat']='1'
            if mutation=='extra':f['right']['extra']=True
            with self.assertRaises(ValueError,msg=mutation):parse_spec(p)

    def test_bounded_windows(self):
        one=group(threshold())
        for repeat,window in ((1,1),(16,16),(16,32)):Stage(one,'within',repeat,window)
        for repeat,window in ((1,0),(17,17),(16,15),(1,33)):
            with self.assertRaises(ValueError):Stage(one,'within',repeat,window)
        for count in (0,5):
            with self.assertRaises(ValueError):group(*([threshold()]*count))
        for count in (0,7):
            with self.assertRaises(ValueError):AdvancedSpec('asset',(stream(),),'workflow_v1',tuple(Stage(one,'strict_next' if i else 'start') for i in range(count)))
