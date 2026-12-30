import json
from dataclasses import replace
from datetime import date,time,timedelta
from unittest import TestCase
from zoneinfo import ZoneInfo
from app.strategy_lab.advanced_contract import synthetic_inputs
from app.strategy_lab.advanced_pipeline import AdvancedSpec,Stage,Indicator,evaluate,Verdict,resample_closed
from app.strategy_lab.advanced_indicators import read_bars
from app.strategy_lab.builder_preview import preview_document
from app.strategy_lab.data_contracts import local_utc
from test_strategy_lab_advanced_bridge import advanced_template
from test_strategy_lab_advanced_pipeline import stream,threshold,group,evidence,run

class Workflow(TestCase):
    def setUp(self):
        self.doc=advanced_template(2)
        self.spec,self.ev,self.start,self.end,self.fast=synthetic_inputs(self.doc['parameters'])

    def trace(self,ev):
        return evaluate(self.spec,ev,requested_start=self.start,requested_end=self.end)['decisions']

    def test_preview_funnel_and_clock(self):
        result=preview_document(self.doc)
        self.assertEqual(result,preview_document(self.doc))
        self.assertEqual([x['completed'] for x in result['funnel']],[1]*4)
        match,=[x for x in result['decisions'] if x['verdict']=='pass']
        self.assertEqual(match['zone']['stream'],'asset')
        self.assertEqual(match['zone']['known_at'],match['zone']['at'])
        self.assertEqual(len(match['groups'][3]['filters']),4)
        self.assertEqual(match['cutoff'],self.fast.bars[207].bar_end.isoformat())
        self.assertFalse(result['persisted'])

    def test_reconfirm(self):
        p=json.loads(self.doc['parameters']['pipeline'])
        p['stages'][-1]['repeat']=2
        self.doc['parameters']['pipeline']=json.dumps(p)
        decisions=preview_document(self.doc)['decisions']
        self.assertEqual(decisions[16]['reason'],'consecutive_observations_pending')
        self.assertEqual(decisions[17]['verdict'],'pass')

    def test_zone_break_and_late(self):
        for late in (True,False):
            rows=list(self.fast.bars)
            b=rows[207]
            rows[207]=replace(b,available_at=b.available_at+timedelta(seconds=1)) if late else replace(b,low=b.low-5,close=b.low-5)
            ev=replace(self.ev,streams=tuple(replace(x,bars=tuple(rows)) if x==self.fast else x for x in self.ev.streams))
            out=self.trace(ev)
            self.assertFalse(any(x.verdict is Verdict.PASS for x in out))
            if late:self.assertEqual(out[16].verdict,Verdict.UNKNOWN)
            else:self.assertEqual(out[16].reason,'zone_invalidated')

    def test_or_unknown_and_mixed_clock(self):
        s=stream()
        a=threshold(threshold='0')
        b=threshold('sma','0',period=2)
        spec=AdvancedSpec('asset',(s,),'workflow_v1',(Stage(group(a,b,mode='any')),))
        out=run(spec,[evidence(s,[101,102])])
        self.assertEqual([x.verdict for x in out],[Verdict.UNKNOWN,Verdict.PASS])
        with self.assertRaises(ValueError):
            replace(spec,streams=(s,stream('other',interval=300)),stages=(Stage(group(a,threshold(stream_id='other'))),))

    def test_multiple_instruments_same_clock(self):
        a,b=stream(),stream('peer','DEMO2')
        one,two=threshold(),threshold(stream_id='peer')
        spec=AdvancedSpec('asset',(a,b),'workflow_v1',(Stage(group(one,two)),))
        result=run(spec,[evidence(a,[101,101]),evidence(b,[99,101])])
        self.assertEqual([x.verdict for x in result],[Verdict.FAIL,Verdict.PASS])
        missing=run(spec,[evidence(a,[101])])
        self.assertEqual(missing[0].verdict,Verdict.UNKNOWN)

    def test_registry_primitives(self):
        bars=self.fast.bars[:3]
        self.assertEqual(read_bars(Indicator('donchian_prior_low',2),bars).value,bars[0].low)
        self.assertEqual(read_bars(Indicator('high',1),bars).value,bars[-1].high)
        self.assertEqual(read_bars(Indicator('low',1),bars).value,bars[-1].low)

    def test_expiry_bias_and_reset(self):
        s=stream()
        spec=AdvancedSpec('asset',(s,),'workflow_v1',(Stage(group(threshold())),Stage(group(threshold(threshold='110')),'within',1,2)))
        def check(config,values):return [x.reason for x in run(config,[evidence(s,values)])]
        self.assertEqual(check(spec,[101,102,103,112])[1:],['condition_failed','sequence_expired','stage_matched_next_decision_only'])
        self.assertEqual(check(spec,[101,99])[1],'bias_invalidated')
        self.assertEqual(check(replace(spec,reset=group(threshold(threshold='105'))),[101,111])[1],'explicit_reset')

    def test_no_future_swing_or_incomplete_resample(self):
        hour=self.spec.streams[1]
        cut=self.fast.bars[202].bar_end
        rows=resample_closed(self.fast,hour,as_of=cut).bars
        self.assertEqual(len(rows),16)
        pivot=Indicator('confirmed_swing_low',1)
        self.assertIsNone(read_bars(pivot,rows[-2:]).value)
        self.assertEqual(read_bars(pivot,rows).value,0)
        self.assertEqual(read_bars(pivot,resample_closed(self.fast,hour,as_of=self.fast.bars[203].bar_end).bars).value,1)
        changed=replace(self.fast,sessions=(replace(self.fast.sessions[0],closes=self.fast.sessions[0].closes+timedelta(minutes=5)),))
        with self.assertRaises(ValueError):
            self.trace(replace(self.ev,streams=(*self.ev.streams[:-1],changed)))

    def test_dst(self):
        z=ZoneInfo('America/New_York')
        self.assertEqual([local_utc(date(2026,3,d),time(9,30),z).hour for d in (6,9)],[14,13])
        for day,h in [(date(2026,3,8),2),(date(2026,11,1),1)]:
            with self.assertRaises(ValueError):local_utc(day,time(h,30),z)
