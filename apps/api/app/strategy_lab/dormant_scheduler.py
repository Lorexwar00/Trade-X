from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime,timezone
import json
import math
import multiprocessing
import os
import select
import socket
import time
from types import MappingProxyType
from typing import Callable,Mapping,Protocol
from uuid import UUID

MAX_EVALUATION_BYTES=800_000
MAX_EVALUATION_SECONDS=45
# Deliberately empty: no observed-capture evaluator is wired to the application.
# This is not a registry of strategies or permission to start the scheduler.
OBSERVED_EVALUATORS:Mapping[str,Callable[["ClaimedJob",float],dict]]=MappingProxyType({})
AGGREGATE_FIELDS=frozenset({'sample_count','scored_count','accepted_count','win_count','loss_count','unresolved_count',
                            'net_expectancy_r','max_drawdown_r','expected_shortfall_975_r','brier_score'})
COUNT_FIELDS=frozenset({'sample_count','scored_count','accepted_count','win_count','loss_count','unresolved_count'})


@dataclass(frozen=True,slots=True)
class SchedulerReadiness:
    ready:bool
    reasons:tuple[str,...]


def scheduler_readiness(environ:Mapping[str,str]|None=None,*,observed_evaluator_installed:bool=False)->SchedulerReadiness:
    env=os.environ if environ is None else environ;reasons=[]
    for key,reason in (('TX_FORWARD_WORKER_ENABLED','worker_disabled'),('TX_OBSERVED_CAPTURE_VERIFIED','observed_capture_not_verified'),('TX_OBSERVED_COLLECTOR_VERIFIED','trusted_collector_not_verified'),('TX_OBSERVED_CLOCK_VERIFIED','receipt_clock_not_verified'),('TX_OBSERVED_GRANT_REGISTRY_VERIFIED','per_feed_grants_not_verified'),('TX_FORWARD_BACKUP_POLICY_VERIFIED','backup_retention_not_verified'),('TX_FORWARD_CALENDAR_VERIFIED','calendar_not_verified'),('TX_ALPACA_DATA_RIGHTS_VERIFIED','provider_rights_not_verified'),('TX_ALPACA_STORAGE_RIGHTS_VERIFIED','provider_storage_rights_not_verified')):
        if env.get(key)!='true':reasons.append(reason)
    dsn=env.get('TX_FORWARD_WORKER_DATABASE_URL')
    if not dsn:reasons.append('dedicated_worker_database_not_configured')
    elif dsn==env.get('TX_DATABASE_URL'):reasons.append('worker_database_identity_not_separate')
    if observed_evaluator_installed is not True:reasons.append('observed_evaluator_not_installed')
    return SchedulerReadiness(not reasons,tuple(reasons))


@dataclass(frozen=True,slots=True)
class ClaimedJob:
    job_id:UUID
    lease_token:UUID
    lease_expires:datetime
    owner_id:UUID
    strategy_id:UUID
    version_id:UUID
    version_hash:str
    market:str
    session_key:str
    window_start:datetime
    window_end:datetime
    snapshot_id:UUID
    snapshot_hash:str
    captured_at:datetime
    latest_available_at:datetime
    payload:dict

    @classmethod
    def from_record(cls,row:dict)->ClaimedJob:
        if type(row) is not dict or set(row)!={x for x in cls.__dataclass_fields__}:raise ValueError('invalid scoped scheduler claim')
        item=cls(**row)
        for name in ('job_id','lease_token','owner_id','strategy_id','version_id','snapshot_id'):
            if type(getattr(item,name)) is not UUID:raise ValueError('invalid claim identity')
        for name in ('lease_expires','window_start','window_end','captured_at','latest_available_at'):
            ts=getattr(item,name)
            if type(ts) is not datetime or ts.tzinfo is None or ts.utcoffset() is None:raise ValueError('invalid claim timestamp')
        for name in ('version_hash','snapshot_hash'):
            value=getattr(item,name)
            if type(value) is not str or len(value)!=64 or any(c not in '0123456789abcdef' for c in value):raise ValueError('invalid claim hash')
        if not item.window_start<item.window_end<=item.captured_at or item.latest_available_at>item.captured_at or item.lease_expires<=item.captured_at:raise ValueError('invalid claim timing')
        if type(item.payload) is not dict or item.payload.get('evidence_mode')!='as_observed' or item.payload.get('version_hash')!=item.version_hash:raise ValueError('claim needs trusted observed snapshot')
        return item


class SchedulerStore(Protocol):
    def claim(self)->ClaimedJob|None:...
    def commit(self,job:ClaimedJob,result:dict)->dict:...


class DedicatedWorkerStore:
    """Separate DB principal; worker has EXECUTE only and cannot choose owner/version."""
    def __init__(self):
        dsn=os.environ.get('TX_FORWARD_WORKER_DATABASE_URL')
        if not dsn or dsn==os.environ.get('TX_DATABASE_URL'):raise ValueError('dedicated worker identity required')
        self._dsn=dsn # never log/repr this store
    def _connect(self):
        import psycopg
        from psycopg.rows import dict_row
        conn=psycopg.connect(self._dsn,connect_timeout=3,row_factory=dict_row,options='-c statement_timeout=5000 -c lock_timeout=3000')
        # The login is NOINHERIT and has only SET ROLE membership in the
        # dedicated capability role. Its session_user remains available to
        # the narrow SQL role-proof function.
        conn.execute('SET ROLE trade_x_forward_worker')
        return conn
    def claim(self)->ClaimedJob|None:
        with self._connect() as conn:row=conn.execute('SELECT * FROM trade_x.claim_due_forward_job()').fetchone()
        return None if row is None else ClaimedJob.from_record(row)
    def commit(self,job:ClaimedJob,result:dict)->dict:
        from psycopg.types.json import Jsonb
        with self._connect() as conn:row=conn.execute('SELECT * FROM trade_x.commit_leased_forward_job(%s,%s,%s)',(job.job_id,job.lease_token,Jsonb(result))).fetchone()
        if type(row) is not dict or row.get('outcome_state') not in ('created','replayed','excluded'):raise ValueError('invalid commit response')
        return row


@dataclass(frozen=True,slots=True)
class WorkerOutcome:
    state:str
    reasons:tuple[str,...]=()
    run_id:str|None=None


def _evaluate_in_child(evaluator:Callable[[ClaimedJob,float],dict],job:ClaimedJob,deadline:float,send_conn)->None:
    """Evaluate in a killable child; never send raw evaluation failures to logs."""
    try:
        value=evaluator(job,deadline)
        if type(value) is not dict:
            send_conn.sendall(b'!invalid')
            return
        encoded=json.dumps(value,allow_nan=False,separators=(',',':')).encode('utf-8')
        if len(encoded)>MAX_EVALUATION_BYTES:
            send_conn.sendall(b'!oversize')
        else:
            send_conn.sendall(b'J'+encoded)
    except BaseException:
        try:send_conn.sendall(b'!failed')
        except Exception:pass
    finally:
        send_conn.close()


def _run_bounded_evaluator(evaluator:Callable[[ClaimedJob,float],dict],job:ClaimedJob,deadline:float,
                           *,monotonic=time.monotonic)->dict:
    """Hard wall-clock bound, even if an evaluator ignores the supplied deadline."""
    def remaining():
        budget=deadline-monotonic()
        if budget<=0:raise TimeoutError('evaluation deadline elapsed')
        return budget
    remaining()
    ctx=multiprocessing.get_context('spawn')
    # A nonblocking stream permits checking the same absolute deadline even
    # if the child sends only part of its result and then hangs.
    receive,send=socket.socketpair()
    receive.setblocking(False)
    process=ctx.Process(target=_evaluate_in_child,args=(evaluator,job,deadline,send),daemon=True)
    try:
        remaining()
        process.start()
        send.close()
        remaining() # startup consumes the same deadline, not a new timeout
        wire=bytearray()
        while True:
            if not select.select([receive],[],[],remaining())[0]:
                raise TimeoutError('evaluation deadline elapsed')
            remaining()
            try:chunk=receive.recv(min(65536,MAX_EVALUATION_BYTES+2-len(wire)))
            except BlockingIOError:continue
            if not chunk:break
            wire.extend(chunk)
            if len(wire)>MAX_EVALUATION_BYTES+1:raise ValueError('evaluation size limit')
        process.join(timeout=remaining())
        if process.is_alive():raise TimeoutError('evaluation deadline elapsed')
        remaining()
        if process.exitcode!=0:raise ValueError('bounded evaluator failed')
        if not wire.startswith(b'J'):raise ValueError('bounded evaluator failed')
        value=json.loads(wire[1:].decode('utf-8'))
        if type(value) is not dict:raise ValueError('aggregate object required')
        if not value or not set(value).issubset(AGGREGATE_FIELDS):raise ValueError('aggregate-only evaluation required')
        for key,item in value.items():
            if type(item) not in (int,float) or not math.isfinite(item):raise ValueError('finite scalar metrics required')
            if key in COUNT_FIELDS and (type(item) is not int or item<0):raise ValueError('nonnegative integer counts required')
        sample=value.get('sample_count');scored=value.get('scored_count');accepted=value.get('accepted_count')
        if sample is None or scored is not None and scored>sample or accepted is not None and (scored is None or accepted>scored) or any(k in value for k in ('win_count','loss_count','unresolved_count')) and (accepted is None or sum(value.get(k,0) for k in ('win_count','loss_count','unresolved_count'))>accepted):raise ValueError('incoherent aggregate counts')
        if len(wire)-1>MAX_EVALUATION_BYTES:raise ValueError('evaluation size limit')
        remaining()
        return value
    finally:
        receive.close()
        try:send.close()
        except Exception:pass
        # Cleanup is separate from the result deadline; it cannot make a
        # late evaluation acceptable or add another evaluation wait.
        if process.pid is not None:
            if process.is_alive():
                process.terminate();process.join(timeout=0.25)
                if process.is_alive():process.kill();process.join(timeout=0.25)
            if not process.is_alive():process.close()


def run_scheduler_once(*,store:SchedulerStore|None=None,evaluator_key:str='quant_l1_residual_v1',
                       environ:Mapping[str,str]|None=None,clock=lambda:datetime.now(timezone.utc),monotonic=time.monotonic)->WorkerOutcome:
    observed_evaluator=OBSERVED_EVALUATORS.get(evaluator_key) if type(evaluator_key) is str else None
    readiness=scheduler_readiness(environ,observed_evaluator_installed=callable(observed_evaluator))
    if not readiness.ready:return WorkerOutcome('disabled',readiness.reasons)
    # No evaluator is registered in API startup. Only a trusted future observed capture module can call this.
    try:
        port=DedicatedWorkerStore() if store is None else store
        job=port.claim()
    except Exception:return WorkerOutcome('retry',('claim_failed',))
    if job is None:return WorkerOutcome('idle')
    if type(job) is not ClaimedJob or clock()>=job.lease_expires:return WorkerOutcome('retry',('lease_unavailable',))
    deadline=monotonic()+MAX_EVALUATION_SECONDS
    try:
        assert callable(observed_evaluator)
        evaluation=_run_bounded_evaluator(observed_evaluator,job,deadline,monotonic=monotonic)
        if monotonic()>deadline or clock()>=job.lease_expires:return WorkerOutcome('retry',('evaluation_deadline_or_lease',))
        # Evaluator cannot override lease/version/source metadata.
        result={'simulation_only':True,'synthetic':False,'snapshot_hash':job.snapshot_hash,'version_hash':job.version_hash,'evaluation':evaluation}
        reply=port.commit(job,result)
        return WorkerOutcome(reply['outcome_state'],(str(reply.get('outcome_reason','')),),str(reply['run_id']) if reply.get('run_id') else None)
    except Exception:return WorkerOutcome('retry',('evaluation_or_commit_failed',))
