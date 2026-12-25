import unittest
import time
from multiprocessing.process import BaseProcess
from datetime import datetime,timedelta,timezone
from unittest.mock import Mock,patch
from uuid import uuid4
from app.strategy_lab.dormant_scheduler import (ClaimedJob,scheduler_readiness,run_scheduler_once,
                                                 _run_bounded_evaluator,OBSERVED_EVALUATORS)

NOW=datetime(2026,1,1,12,tzinfo=timezone.utc)
FLAGS={key:'true' for key in ('TX_FORWARD_WORKER_ENABLED','TX_OBSERVED_CAPTURE_VERIFIED','TX_OBSERVED_COLLECTOR_VERIFIED','TX_OBSERVED_CLOCK_VERIFIED','TX_OBSERVED_GRANT_REGISTRY_VERIFIED','TX_FORWARD_BACKUP_POLICY_VERIFIED','TX_FORWARD_CALENDAR_VERIFIED','TX_ALPACA_DATA_RIGHTS_VERIFIED','TX_ALPACA_STORAGE_RIGHTS_VERIFIED')}
FLAGS.update({'TX_FORWARD_WORKER_DATABASE_URL':'dedicated-worker-fixture-dsn','TX_DATABASE_URL':'distinct-runtime-fixture-dsn'})


def claim():
    row={'job_id':uuid4(),'lease_token':uuid4(),'lease_expires':NOW+timedelta(seconds=90),
         'owner_id':uuid4(),'strategy_id':uuid4(),'version_id':uuid4(),'version_hash':'a'*64,
         'market':'TEST','session_key':'fixture','window_start':NOW-timedelta(minutes=2),'window_end':NOW-timedelta(minutes=1),
         'snapshot_id':uuid4(),'snapshot_hash':'b'*64,'captured_at':NOW-timedelta(seconds=30),'latest_available_at':NOW-timedelta(seconds=35),
         'payload':{'evidence_mode':'as_observed','version_hash':'a'*64,'disposable_fixture_only':True}}
    return ClaimedJob.from_record(row)


def fast_aggregate(_job,_deadline):
    return {'sample_count':1,'scored_count':1,'net_expectancy_r':0.125}


def slow_aggregate(_job,_deadline):
    time.sleep(5)
    return {'sample_count':1}


def raw_payload_aggregate(_job,_deadline):
    return {'quotes':[{'bid':10,'ask':11}]}


def partial_wire_child(_evaluator,_job,_deadline,send):
    send.sendall(b'J{"sample_count":')
    time.sleep(5)


class DormantSchedulerTests(unittest.TestCase):
    def test_default_and_same_runtime_credentials_deny_before_claim(self):
        store=Mock();out=run_scheduler_once(store=store,environ={})
        self.assertEqual(out.state,'disabled');self.assertIn('worker_disabled',out.reasons);store.claim.assert_not_called()
        self.assertEqual(dict(OBSERVED_EVALUATORS),{})
        no_eval=Mock();out=run_scheduler_once(store=no_eval,environ=FLAGS)
        self.assertEqual(out.state,'disabled');self.assertIn('observed_evaluator_not_installed',out.reasons);no_eval.claim.assert_not_called()
        ready=scheduler_readiness({**FLAGS,'TX_FORWARD_WORKER_DATABASE_URL':FLAGS['TX_DATABASE_URL']},observed_evaluator_installed=True)
        self.assertFalse(ready.ready);self.assertIn('worker_database_identity_not_separate',ready.reasons)
        self.assertFalse(scheduler_readiness(FLAGS).ready) # no observed evaluator installed by default

    def test_one_claim_server_envelope_and_no_user_session(self):
        job=claim();store=Mock();store.claim.return_value=job
        store.commit.return_value={'outcome_state':'created','outcome_reason':'ready','run_id':str(uuid4())}
        with patch('app.strategy_lab.dormant_scheduler.OBSERVED_EVALUATORS',{'fixture':fast_aggregate}):
            result=run_scheduler_once(store=store,evaluator_key='fixture',environ=FLAGS,clock=lambda:NOW)
        self.assertEqual(result.state,'created');store.claim.assert_called_once_with();store.commit.assert_called_once()
        supplied,payload=store.commit.call_args.args
        self.assertEqual(supplied,job);self.assertEqual(payload['snapshot_hash'],job.snapshot_hash);self.assertEqual(payload['version_hash'],job.version_hash)
        self.assertTrue(payload['simulation_only']);self.assertFalse(payload['synthetic']);self.assertNotIn('session_hash',payload)
        self.assertEqual(payload['evaluation'],{'sample_count':1,'scored_count':1,'net_expectancy_r':0.125})

    def test_lease_or_deadline_no_commit(self):
        job=claim();store=Mock();store.claim.return_value=job
        with patch('app.strategy_lab.dormant_scheduler.OBSERVED_EVALUATORS',{'fixture':fast_aggregate}):
            out=run_scheduler_once(store=store,evaluator_key='fixture',environ=FLAGS,clock=lambda:job.lease_expires)
        self.assertEqual(out.state,'retry');store.commit.assert_not_called()
        deadline=time.monotonic()+0.1
        with self.assertRaises(TimeoutError):_run_bounded_evaluator(slow_aggregate,job,deadline)
        with self.assertRaises(ValueError):_run_bounded_evaluator(raw_payload_aggregate,job,time.monotonic()+5)
        store.commit.assert_not_called()

    def test_partial_ipc_deadline_no_commit_end_to_end(self):
        store=Mock();store.claim.return_value=claim();started=time.monotonic()
        with patch('app.strategy_lab.dormant_scheduler.OBSERVED_EVALUATORS',{'fixture':fast_aggregate}), \
             patch('app.strategy_lab.dormant_scheduler.MAX_EVALUATION_SECONDS',0.5), \
             patch('app.strategy_lab.dormant_scheduler._evaluate_in_child',partial_wire_child):
            out=run_scheduler_once(store=store,evaluator_key='fixture',environ=FLAGS,clock=lambda:NOW)
        self.assertEqual(out.state,'retry');store.commit.assert_not_called()
        self.assertLess(time.monotonic()-started,2.0) # not the child sleep; bounded cleanup allowed

    def test_startup_consumes_same_deadline(self):
        original_start=BaseProcess.start
        def delayed_start(process):
            time.sleep(0.15)
            return original_start(process)
        store=Mock();store.claim.return_value=claim()
        with patch('app.strategy_lab.dormant_scheduler.OBSERVED_EVALUATORS',{'fixture':fast_aggregate}), \
             patch('app.strategy_lab.dormant_scheduler.MAX_EVALUATION_SECONDS',0.1), \
             patch.object(BaseProcess,'start',delayed_start):
            out=run_scheduler_once(store=store,evaluator_key='fixture',environ=FLAGS,clock=lambda:NOW)
        self.assertEqual(out.state,'retry');store.commit.assert_not_called()

if __name__=='__main__':unittest.main()
