from datetime import datetime,timedelta,timezone
from decimal import Decimal as D
from dataclasses import replace
from uuid import UUID
from unittest import TestCase
from app.strategy_lab.core import Bar
from app.strategy_lab.advanced_indicators import Indicator
from app.strategy_lab.advanced_pipeline import Stream,Ref,Condition,Group,Stage,AdvancedSpec,Session,StreamEvidence,Evidence,evaluate,Verdict
from app.strategy_lab.manual_filter import ManualField,ManualObservation,ManualCondition,ManualInputs
O=datetime(2026,1,1,tzinfo=timezone.utc)
OWNER=UUID(int=1)
FIELD=ManualField('manual','COT','v1','net_position','decimal','contracts')
def obs(ref=-7,revision=1,id='a',value=10,pub=None,record=None,quality='accepted',field=FIELD,owner=OWNER):
    ref=O+timedelta(days=ref)
    return ManualObservation(owner,field,revision,id,ref,pub or ref,record or pub or ref,quality,None if value is None else D(value))
def cond(selector='current',threshold=0,age=30*86400,stage=0,field=FIELD):
    return ManualCondition(stage,field,selector,'gt',D(threshold),age)
def result(rows,c=None,cutoff=O):
    return ManualInputs(OWNER,tuple(rows)).evaluate(c or cond(),cutoff)

class ManualSelection(TestCase):
    def test_future_publication_and_ingestion(self):
        future=O+timedelta(days=1)
        for new in (obs(-1,id='b',pub=future),obs(-1,id='b',record=future)):
            self.assertEqual(result([obs(),new]).observation_ids,('a',))
    def test_revision_and_distinct_reference(self):
        rows=[obs(-14,id='previous',value=3),obs(-7,id='old',value=7),obs(-7,revision=2,id='new',value=12)]
        self.assertEqual(result(rows).observation_ids,('new',))
        self.assertEqual(result(rows,cond('previous')).value,D(3))
        self.assertEqual(result(rows,cond('delta')).value,D(9))
        self.assertEqual(result(rows[1:],cond('previous')).reason,'manual_history_insufficient')
    def test_missing_stale_and_unusable(self):
        self.assertEqual(result([]).reason,'manual_missing')
        self.assertEqual(result([obs()],cond(age=60)).reason,'manual_stale')
        self.assertEqual(result([obs(-14,id='old'),obs(-7,id='bad',quality='rejected')]).reason,'manual_unusable')
        self.assertEqual(result([obs(-14,id='old'),obs(-7,id='bad',value=None)],cond('previous')).reason,'manual_unusable')
    def test_scope_and_exact_types(self):
        with self.assertRaises(ValueError):ManualInputs(OWNER,(obs(owner=UUID(int=2)),))
        self.assertEqual(result([obs(field=replace(FIELD,unit='percent'))]).reason,'manual_missing')
        self.assertEqual(result([obs()],cond(field=replace(FIELD,schema='v2'))).reason,'manual_missing')
        with self.assertRaises(ValueError):ManualInputs(OWNER,(obs(),obs(id='duplicate')))
        with self.assertRaises(ValueError):obs(value='NaN')

def fixture():
    s=Stream('asset','DEMO','TEST','fixture','USD',60)
    values=[101,102,103,104]
    rows=tuple(Bar(s.symbol,O+timedelta(minutes=i),O+timedelta(minutes=i+1),O+timedelta(minutes=i+1),D(v),D(v+1),D(v-1),D(v),100) for i,v in enumerate(values))
    evidence=Evidence((StreamEvidence(s,(Session(O,O+timedelta(minutes=4)),),rows),),'synthetic',True)
    technical=Group('all',(Condition(Ref('asset',Indicator('close',1)),'gt','threshold',D(100)),))
    spec=AdvancedSpec('asset',(s,),'workflow_v1',(Stage(technical),))
    return spec,evidence
class EngineGate(TestCase):
    def run_engine(self,rows,c):
        spec,evidence=fixture()
        return evaluate(spec,evidence,requested_start=O+timedelta(minutes=1),requested_end=O+timedelta(minutes=5),manual_conditions=(c,),manual_inputs=ManualInputs(OWNER,tuple(rows)))['decisions']
    def test_unknown_prevents_technical_evaluation(self):
        for d in self.run_engine([],cond()):
            self.assertEqual(d.verdict,Verdict.UNKNOWN)
            self.assertEqual(d.groups[0].filters[0].verdict,Verdict.SKIPPED)
            self.assertEqual(d.groups[0].manual[0].reason,'manual_missing')
    def test_pass_and_fail_are_mandatory(self):
        for d in self.run_engine([obs()],cond(threshold=11)):
            self.assertEqual(d.verdict,Verdict.FAIL)
            self.assertEqual(d.reason,'manual_guard_failed')
            self.assertEqual(d.groups[0].filters[0].verdict,Verdict.SKIPPED)
        for d in self.run_engine([obs()],cond()):
            self.assertEqual(d.verdict,Verdict.PASS)
            self.assertEqual(d.groups[0].manual[0].observation_ids,('a',))

    def test_bias_is_rechecked_before_second_stage(self):
        spec,evidence=fixture()
        spec=replace(spec,stages=(spec.stages[0],Stage(spec.stages[0].group,'strict_next')))
        initial=obs(ref=0)
        changed=obs(ref=0,revision=2,id='revision',value=0,pub=O+timedelta(minutes=2),record=O+timedelta(minutes=2))
        out=evaluate(spec,evidence,requested_start=O+timedelta(minutes=1),requested_end=O+timedelta(minutes=3),
                     manual_conditions=(cond(),),manual_inputs=ManualInputs(OWNER,(initial,changed)))
        a,b=out['decisions']
        self.assertEqual(a.reason,'stage_matched_next_decision_only')
        self.assertEqual(b.reason,'bias_invalidated')
        self.assertEqual(b.groups[1].verdict,Verdict.SKIPPED)
        self.assertEqual(tuple(t.observation_ids for _,t in out['manual_checks']),(('a',),('revision',)))
