from copy import deepcopy
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal as D
import json
from unittest import TestCase
from app.strategy_lab.advanced_indicators import Indicator,read_bars
from app.strategy_lab.snapshot_input import ExternalSnapshot,SnapshotRequirement
from test_strategy_lab_filter_pipeline_bridge import post,PATH
from asgi_harness import response_json
from app.strategy_lab.advanced_contract import preview_manual
from app.strategy_lab.advanced_pipeline import (AdvancedSpec,Stage,Ref,Condition,Evidence,
                                               evaluate,Verdict,parse_json)
from test_strategy_lab_advanced_pipeline import O,stream,threshold,group,evidence,run,bars
from test_strategy_lab_advanced_bridge import manual_dataset,simple_spec

class F2B(TestCase):
    def test_recursive_vectors(self):
        for key,values,expected,extra in [
            ('rma',[10,12,16],D('13.5'),{}),
            ('ema',[10,12,16],D(43)/3,{}),
            ('rsi_wilder',[10,12,11],D(200)/3,{}),
            ('atr',[10,12,11],D('2.5'),{}),
            ('macd_line',[10,11,12,13],D('.5'),dict(slow_period=3)),
            ('macd_signal',[10,11,12,13],D('.5'),dict(slow_period=3,signal_period=2)),
            ('macd_histogram',[10,11,12,13],D(0),dict(slow_period=3,signal_period=2))
        ]:
            i=Indicator(key,2,**extra)
            data=bars(stream(),values)
            self.assertAlmostEqual(read_bars(i,data).value,expected,places=20)
            self.assertEqual(read_bars(i,data[:i.minimum_bars-1]).reason,'insufficient_warmup')

    def test_pivot_events(self):
        for key,a,b in [('hh',12,14),('lh',14,12),('hl',6,8),('ll',8,6)]:
            rows=bars(stream(),[10]*6+[a,10,10,b,10])
            value=read_bars(Indicator(key,1),rows)
            self.assertEqual(value.value,1,key)
            self.assertEqual([p.at for p in value.pivots],[rows[6].bar_end,rows[9].bar_end])
            self.assertEqual(value.pivots[-1].confirmed,rows[-1].bar_end)
        self.assertIsNone(read_bars(Indicator('confirmed_swing_high',1),rows[:2]).value)
        self.assertEqual(read_bars(Indicator('confirmed_swing_high',1),bars(stream(),[10,12,12])).value,0)

    def test_break_and_sweep(self):
        for side,a,b in [('high',12,14),('low',8,6)]:
            rows=bars(stream(),[10]*6+[a,10,10,10,b])
            bos=Indicator('bos_up' if side=='high' else 'bos_down',1)
            sweep=Indicator('sweep_'+side,1)
            self.assertEqual(read_bars(bos,rows).value,1)
            self.assertEqual(read_bars(sweep,rows).value,0)
            wick=replace(rows[-1],close=D(10),open=D(10),low=D(5),high=D(15))
            self.assertEqual(read_bars(sweep,rows[:-1]+(wick,)).value,1)
            late=list(rows)
            late[7]=replace(rows[7],available_at=rows[-1].bar_end)
            self.assertEqual(read_bars(bos,late).reason,'reference_not_known_at_open')
            self.assertEqual(read_bars(bos,bars(stream(),[10]*11)).reason,'confirmed_reference_missing')

    def test_cross_price_and_averages(self):
        for left,right in [(Indicator('close',1),Indicator('ema',2)),(Indicator('sma',2),Indicator('sma',3))]:
            f=Condition(Ref('asset',left),'cross_up','series',right=Ref('asset',right))
            spec=AdvancedSpec('asset',(stream(),),'workflow_v1',(Stage(group(f)),))
            result=run(spec,[evidence(stream(),[12,11,10,15])])
            self.assertEqual(result[-1].verdict,Verdict.PASS)
            self.assertEqual(result[0].verdict,Verdict.UNKNOWN)
            self.assertEqual(run(spec,[evidence(stream(),[12,11,10,15,2,100])])[:4],result)

    def test_recursive_gap(self):
        spec=AdvancedSpec('asset',(stream(),),'workflow_v1',(Stage(group(threshold('ema','0',period=2))),))
        out=run(spec,[evidence(stream(),[11]*6,skip=(2,))])
        self.assertEqual(out[-1].verdict,Verdict.UNKNOWN)

    def test_snapshot_gate(self):
        sample=ExternalSnapshot('macro','r1',O,O+timedelta(minutes=2),'accepted',D(3))
        pin=SnapshotRequirement(0,'macro','r1',120)
        spec=AdvancedSpec('asset',(stream(),),'workflow_v1',(Stage(group(threshold())),))
        data=Evidence((evidence(stream(),[101]*3),),'synthetic',True)
        def decisions(binding):
            return evaluate(spec,data,requested_start=O,requested_end=O+timedelta(minutes=4),
                            requirements=(binding,))['decisions']
        self.assertEqual(decisions(pin)[0].groups[0].filters[0].reason,'snapshot_missing')
        ready=replace(pin,snapshot=sample)
        self.assertEqual([x.verdict for x in decisions(ready)],[Verdict.UNKNOWN,Verdict.PASS,Verdict.UNKNOWN])
        for change in [dict(revision='r2'),dict(quality='unverified'),dict(value=None)]:
            blocked=replace(pin,snapshot=replace(sample,**change))
            self.assertTrue(all(x.verdict is Verdict.UNKNOWN for x in decisions(blocked)))

    def test_manual_replay_budget_and_funnel(self):
        doc=simple_spec()
        params=doc['parameters']
        p=json.loads(params['pipeline'])
        p['mode']='workflow_v1'
        p['stages'].append(dict(deepcopy(p['stages'][0]),transition='strict_next'))
        params['pipeline']=json.dumps(p)
        raw=manual_dataset(doc)
        step=timedelta(minutes=1)
        for count in [65,256,257]:
            rows=[]
            for k in range(count):
                t=O+step*(k+1)
                v=99 if k<63 else 101
                rows.append(dict(raw['streams'][0]['bars'][0],bar_start=(t-step).isoformat(),
                    bar_end=t.isoformat(),available_at=t.isoformat(),low='98',high='102',close=str(v)))
            raw['streams'][0]['bars']=rows
            raw['streams'][0]['sessions'][0]['close']=t.isoformat()
            raw['requested_end']=(t+timedelta(microseconds=1)).isoformat()
            if count>256:
                with self.assertRaisesRegex(ValueError,'257/256'):preview_manual(params,raw)
                continue
            out=preview_manual(params,raw)
            status,headers,body=post(PATH+'/advanced-preview',{'version':doc,'dataset':raw})
            self.assertEqual(status,200,body[:300])
            self.assertEqual(response_json(body)['decisions'],out['decisions'])
            self.assertEqual(len(out['decisions']),count)
            self.assertEqual(out['decisions'][64]['verdict'],'pass')
            if count==65:
                a,b=out['funnel']
                self.assertEqual((a['reached'],a['pass'],a['fail'],a['unknown']),(64,1,63,0))
                self.assertEqual(b['completed'],1)
                previous=out['decisions']
            else:self.assertEqual(previous,out['decisions'][:65])
        spec=parse_json(params['pipeline'])
        with self.assertRaisesRegex(ValueError,'65/64'):
            run(spec,[evidence(spec.streams[0],[101]*65)])
