import hashlib
import os
from pathlib import Path
from datetime import datetime,timedelta,timezone
from concurrent.futures import ThreadPoolExecutor
from queue import Queue
from time import monotonic,sleep
import unittest
from uuid import uuid4

ADMIN=os.environ.get('TX_TEST_ADMIN_DATABASE_URL')
API=os.environ.get('TX_TEST_API_DATABASE_URL')
WORKER=os.environ.get('TX_TEST_FORWARD_WORKER_DATABASE_URL')
OPT_IN=os.environ.get('TX_TEST_SCHEDULER_DRAFT')=='1'

@unittest.skipUnless(OPT_IN and ADMIN and API and WORKER,'explicit disposable scheduler draft DB/worker login required')
class DormantSchedulerPostgresTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import psycopg
        from psycopg.types.json import Jsonb
        from psycopg.rows import dict_row
        cls.pg=psycopg;cls.J=staticmethod(Jsonb);cls.dict_row=staticmethod(dict_row)
        with psycopg.connect(ADMIN) as conn:
            if conn.execute("SELECT to_regclass('trade_x.forward_schedule')").fetchone()[0] is None:
                sql=(Path(__file__).resolve().parents[1]/'scheduler_migrations'/'0010_forward_scheduler_draft.sql').read_text()
                conn.execute('SET LOCAL ROLE trade_x_schema_owner');conn.execute(sql)
        with psycopg.connect(WORKER) as conn:
            row=conn.execute("""SELECT pg_has_role(session_user,'trade_x_forward_worker','member'),pg_has_role(session_user,'trade_x_app_runtime','member'),
                r.rolsuper,r.rolinherit,r.rolbypassrls,
                (SELECT count(*) FROM pg_auth_members m WHERE m.member=r.oid AND m.roleid<>(SELECT oid FROM pg_roles WHERE rolname='trade_x_forward_worker')),
                EXISTS(SELECT 1 FROM pg_auth_members m WHERE m.member=r.oid AND m.roleid=(SELECT oid FROM pg_roles WHERE rolname='trade_x_forward_worker') AND NOT m.inherit_option AND m.set_option AND NOT m.admin_option),
                EXISTS(SELECT 1 FROM pg_auth_members m WHERE m.member=r.oid AND m.admin_option)
                FROM pg_roles r WHERE r.rolname=session_user""").fetchone()
            assert row==(True,False,False,False,False,0,True,False),'actual dedicated NOINHERIT non-superuser worker login required'

    def _fixture(self,*,observed=True):
        owner,other,strategy,version,version2=(uuid4() for _ in range(5));session=hashlib.sha256(uuid4().bytes).digest();other_session=hashlib.sha256(uuid4().bytes).digest()
        now=datetime.now(timezone.utc);vhash=hashlib.sha256(version.bytes).hexdigest();v2hash=hashlib.sha256(version2.bytes).hexdigest()
        with self.pg.connect(ADMIN) as conn:
            for who,token in ((owner,session),(other,other_session)):
                conn.execute('INSERT INTO trade_x.app_user(id,issuer,subject) VALUES(%s,%s,%s)',(who,'urn:tx:scheduler-disposable-test',str(uuid4())))
                conn.execute('INSERT INTO trade_x.auth_session(owner_id,issuer,session_id_hash,issued_at,expires_at) VALUES(%s,%s,%s,%s,%s)',(who,'urn:tx:scheduler-disposable-test',token,now,now+timedelta(days=1)))
            conn.execute('INSERT INTO trade_x.strategy(id,owner_id,name) VALUES(%s,%s,%s)',(strategy,owner,'Disposable scheduler fixture'))
            for ver,num,h in ((version,1,vhash),(version2,2,v2hash)):
                spec={'engine_version':'quant-observed-v1' if observed else 'quant-research-v1','rule':'quant_l1_residual_v1'}
                conn.execute('INSERT INTO trade_x.strategy_version(id,strategy_id,owner_id,version_number,strategy_name,content_hash,spec) VALUES(%s,%s,%s,%s,%s,%s,%s)',(ver,strategy,owner,num,'Fixture',h,self.J(spec)))
            conn.execute('UPDATE trade_x.strategy SET active_version_id=%s WHERE id=%s',(version,strategy))
            conn.execute('INSERT INTO trade_x.strategy_promotion_audit(id,owner_id,strategy_id,previous_version_id,active_version_id,reason,promoted_at) VALUES(%s,%s,%s,NULL,%s,%s,%s)',(uuid4(),owner,strategy,version,'fixture promotion',now-timedelta(days=1)))
            conn.execute('INSERT INTO trade_x.forward_capture_grant(owner_id,strategy_id,version_id,version_hash,market,session_key,source_id,rights_reference,rights_until,storage_until,derived_retention_permanent,derived_retention_reference,capture_verified,enabled) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,true,%s,true,true)',(owner,strategy,version,vhash,'TEST','regular','disposable-capture-fixture','disposable-rights-fixture',now+timedelta(days=1),now+timedelta(days=2),'disposable-test-only retention fixture'))
        return dict(owner=owner,other=other,session=session,other_session=other_session,strategy=strategy,version=version,version2=version2,version_hash=vhash,now=now)

    def _enable(self,f,*,confirmed=True,other=False):
        with self.pg.connect(API) as conn:
            return conn.execute('SELECT trade_x.enable_my_forward_schedule(%s,%s,%s,%s,%s,%s,%s,%s,%s)',(f['other_session'] if other else f['session'],f['other'] if other else f['owner'],f['strategy'],f['version'],'TEST','regular',60,datetime.now(timezone.utc)+timedelta(minutes=2),confirmed)).fetchone()[0]

    def _disable(self,f,sid,*,other=False):
        with self.pg.connect(API) as conn:return conn.execute('SELECT trade_x.disable_my_forward_schedule(%s,%s,%s)',(f['other_session'] if other else f['session'],f['other'] if other else f['owner'],sid)).fetchone()[0]

    def _due(self,f,sid,*,capture=True):
        # Disposable-only elapsed window fixture; never change live schedule clock.
        start=f['now']-timedelta(minutes=3);end=start+timedelta(minutes=1);captured=end+timedelta(seconds=5)
        with self.pg.connect(ADMIN) as conn:
            conn.execute('UPDATE trade_x.forward_schedule SET next_window_start=%s WHERE id=%s',(start,sid))
            if capture:
                payload={'evidence_mode':'as_observed','source_id':'disposable-capture-fixture','version_hash':f['version_hash'],'fixture_test_only':True}
                digest=conn.execute("SELECT encode(sha256(convert_to(%s::jsonb::text,'UTF8')),'hex')",(self.J(payload),)).fetchone()[0]
                conn.execute('INSERT INTO trade_x.forward_capture_snapshot(id,owner_id,strategy_id,version_id,market,session_key,source_id,window_start,window_end,observed_through,captured_at,latest_available_at,retention_until,snapshot_hash,payload) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)',(uuid4(),f['owner'],f['strategy'],f['version'],'TEST','regular','disposable-capture-fixture',start,end,end,captured,end,f['now']+timedelta(days=1),digest,self.J(payload)))

    def _worker(self):
        conn=self.pg.connect(WORKER,row_factory=self.dict_row,options='-c statement_timeout=10000')
        conn.execute('SET ROLE trade_x_forward_worker')
        return conn

    def _claim(self):
        with self._worker() as conn:return conn.execute('SELECT * FROM trade_x.claim_due_forward_job()').fetchone()

    def _result(self,job):return {'simulation_only':True,'synthetic':False,'snapshot_hash':job['snapshot_hash'],'version_hash':job['version_hash'],'evaluation':{'sample_count':1}}

    def _commit(self,job,payload=None):
        with self._worker() as conn:return conn.execute('SELECT * FROM trade_x.commit_leased_forward_job(%s,%s,%s)',(job['job_id'],job['lease_token'],self.J(self._result(job) if payload is None else payload))).fetchone()

    def _expire_while_capture_locked(self,f,job=None):
        # Disposable fixture only: demonstrate a grant expiring while the
        # claim/commit waits on a separately held capture-row exclusive lock.
        with self.pg.connect(ADMIN) as conn:
            until=conn.execute("UPDATE trade_x.forward_capture_grant SET rights_until=clock_timestamp()+interval '3 seconds' WHERE owner_id=%s AND strategy_id=%s RETURNING rights_until",(f['owner'],f['strategy'])).fetchone()[0]
        pid_queue=Queue()
        def invoke():
            with self._worker() as conn:
                pid_queue.put(conn.execute('SELECT pg_backend_pid() AS pid').fetchone()['pid'])
                if job is None:return conn.execute('SELECT * FROM trade_x.claim_due_forward_job()').fetchone()
                return conn.execute('SELECT * FROM trade_x.commit_leased_forward_job(%s,%s,%s)',(job['job_id'],job['lease_token'],self.J(self._result(job)))).fetchone()
        with self.pg.connect(ADMIN) as locker,ThreadPoolExecutor(max_workers=1) as pool:
            locker.execute('SELECT id FROM trade_x.forward_capture_snapshot WHERE owner_id=%s AND strategy_id=%s FOR UPDATE',(f['owner'],f['strategy']))
            future=pool.submit(invoke)
            try:
                pid=pid_queue.get(timeout=2)
                end=monotonic()+2
                while monotonic()<end:
                    if locker.execute('SELECT cardinality(pg_blocking_pids(%s))>0',(pid,)).fetchone()[0]:break
                    sleep(0.02)
                else:self.fail('worker did not wait for locked capture before expiry')
                self.assertTrue(locker.execute('SELECT clock_timestamp()<%s',(until,)).fetchone()[0])
                locker.execute('SELECT pg_sleep(GREATEST(0,extract(epoch FROM %s::timestamptz-clock_timestamp()))+0.05)',(until,))
            finally:locker.rollback()
            return future.result(timeout=5)

    def _counts(self,f):
        with self.pg.connect(ADMIN) as conn:return (conn.execute('SELECT count(*) FROM trade_x.strategy_run WHERE owner_id=%s',(f['owner'],)).fetchone()[0],conn.execute('SELECT count(*) FROM trade_x.strategy_forward_checkpoint WHERE owner_id=%s',(f['owner'],)).fetchone()[0])

    def test_owner_consent_permissions_and_no_capture_no_job(self):
        f=self._fixture()
        with self.assertRaises(self.pg.errors.InvalidParameterValue):self._enable(f,confirmed=False)
        with self.assertRaises(self.pg.errors.NoDataFound):self._enable(f,other=True)
        retro=self._fixture(observed=False)
        with self.assertRaises(self.pg.errors.InvalidParameterValue):self._enable(retro)
        sid=self._enable(f);self.addCleanup(self._disable,f,sid)
        self.assertFalse(self._disable(f,sid,other=True))
        self._due(f,sid,capture=False);self.assertIsNone(self._claim());self.assertEqual(self._counts(f),(0,0))
        with self.assertRaises(self.pg.errors.InsufficientPrivilege),self.pg.connect(API) as conn:conn.execute('SELECT * FROM trade_x.claim_due_forward_job()')
        with self.assertRaises(self.pg.errors.InsufficientPrivilege),self.pg.connect(WORKER) as conn:conn.execute('SELECT * FROM trade_x.forward_capture_snapshot')
        with self.assertRaises(self.pg.errors.InsufficientPrivilege),self._worker() as conn:conn.execute('SELECT * FROM trade_x.forward_capture_snapshot')
        with self.assertRaises(self.pg.errors.InsufficientPrivilege),self._worker() as conn:conn.execute('UPDATE trade_x.forward_capture_grant SET enabled=false')

    def test_atomic_job_commit_identical_replay_and_conflicting_replay(self):
        f=self._fixture();sid=self._enable(f);self.addCleanup(self._disable,f,sid);self._due(f,sid)
        job=self._claim();self.assertIsNotNone(job);self.assertEqual(job['owner_id'],f['owner']);self.assertEqual(job['version_id'],f['version']);self.assertIsNone(self._claim())
        empty=self._result(job);empty['evaluation']={}
        with self.assertRaises(self.pg.errors.InvalidParameterValue):self._commit(job,empty)
        created=self._commit(job);self.assertEqual(created['outcome_state'],'created');self.assertEqual(self._counts(f),(1,1))
        replay=self._commit(job);self.assertEqual(replay['outcome_state'],'replayed');self.assertEqual(replay['run_id'],created['run_id']);self.assertEqual(self._counts(f),(1,1))
        altered=self._result(job);altered['evaluation']={'sample_count':2}
        with self.assertRaises(self.pg.errors.SerializationFailure):self._commit(job,altered)
        self.assertEqual(self._counts(f),(1,1))

    def test_expired_lease_rotates_and_promotion_race_excludes(self):
        f=self._fixture();sid=self._enable(f);self.addCleanup(self._disable,f,sid);self._due(f,sid);old=self._claim()
        with self.pg.connect(ADMIN) as conn:conn.execute('UPDATE trade_x.forward_job SET lease_expires=statement_timestamp()-interval \'1 second\' WHERE id=%s',(old['job_id'],))
        with self.assertRaises(self.pg.errors.SerializationFailure):self._commit(old)
        current=self._claim();self.assertEqual(current['job_id'],old['job_id']);self.assertNotEqual(current['lease_token'],old['lease_token'])
        with self.assertRaises(self.pg.errors.InvalidAuthorizationSpecification):self._commit(old)
        with self.pg.connect(ADMIN) as conn:
            conn.execute('UPDATE trade_x.strategy SET active_version_id=%s WHERE id=%s',(f['version2'],f['strategy']))
            conn.execute('INSERT INTO trade_x.strategy_promotion_audit(id,owner_id,strategy_id,previous_version_id,active_version_id,reason) VALUES(%s,%s,%s,%s,%s,%s)',(uuid4(),f['owner'],f['strategy'],f['version'],f['version2'],'fixture promotion race'))
        result=self._commit(current);self.assertEqual(result['outcome_state'],'excluded');self.assertEqual(result['outcome_reason'],'version_no_longer_active_at_commit');self.assertEqual(self._counts(f),(0,0))

    def test_rights_revoked_after_claim_prevents_commit(self):
        f=self._fixture();sid=self._enable(f);self.addCleanup(self._disable,f,sid);self._due(f,sid);job=self._claim()
        with self.pg.connect(ADMIN) as conn:conn.execute('UPDATE trade_x.forward_capture_grant SET enabled=false WHERE owner_id=%s AND strategy_id=%s',(f['owner'],f['strategy']))
        result=self._commit(job);self.assertEqual(result['outcome_state'],'excluded');self.assertEqual(result['outcome_reason'],'capture_rights_or_derived_retention_revoked');self.assertEqual(self._counts(f),(0,0))

    def test_rights_expire_while_waiting_for_capture_lock_before_claim(self):
        f=self._fixture();sid=self._enable(f);self.addCleanup(self._disable,f,sid);self._due(f,sid)
        self.assertIsNone(self._expire_while_capture_locked(f));self.assertEqual(self._counts(f),(0,0))
        with self.pg.connect(ADMIN) as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM trade_x.forward_job WHERE schedule_id=%s',(sid,)).fetchone()[0],0)

    def test_rights_expire_while_waiting_for_capture_lock_before_commit(self):
        f=self._fixture();sid=self._enable(f);self.addCleanup(self._disable,f,sid);self._due(f,sid);job=self._claim()
        result=self._expire_while_capture_locked(f,job)
        self.assertEqual(result['outcome_state'],'excluded');self.assertEqual(result['outcome_reason'],'capture_rights_or_derived_retention_revoked');self.assertEqual(self._counts(f),(0,0))

    def test_worker_admin_option_is_rejected(self):
        from psycopg import sql
        with self.pg.connect(WORKER) as conn:login=conn.execute('SELECT session_user').fetchone()[0]
        with self.pg.connect(ADMIN) as conn:
            conn.execute(sql.SQL('GRANT trade_x_forward_worker TO {} WITH ADMIN TRUE').format(sql.Identifier(login)))
        try:
            with self.assertRaises(self.pg.errors.InvalidAuthorizationSpecification):self._claim()
        finally:
            with self.pg.connect(ADMIN) as conn:
                conn.execute(sql.SQL('REVOKE ADMIN OPTION FOR trade_x_forward_worker FROM {}').format(sql.Identifier(login)))

if __name__=='__main__':unittest.main()
