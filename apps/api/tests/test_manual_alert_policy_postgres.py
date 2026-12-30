"""Opt-in real M9 integration gate; explicit disposable test DSNs only."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import os
from threading import Barrier
from unittest import TestCase, skipUnless
from uuid import uuid4

from app.auth_boundary import AuthenticatedPrincipal
from app.database import StoreInvalidInput, StoreNotFound, StoreRevisionConflict, StoreUnauthenticated
from app.strategy_lab.manual_alert_policy import list_policies, save_policy
from app.strategy_lab.manual_registry import create_instrument

ADMIN = os.environ.get("TX_TEST_ADMIN_DATABASE_URL")
API = os.environ.get("TX_TEST_API_DATABASE_URL")
MIGRATOR = os.environ.get("TX_MIGRATOR_DATABASE_URL")

@skipUnless(ADMIN and API and MIGRATOR, "explicit disposable PostgreSQL DSNs not configured")
class ManualAlertPolicyPostgres(TestCase):
    def setUp(self):
        import psycopg
        self.psycopg = psycopg
        self.owners = [uuid4(), uuid4()]
        self.ids = [uuid4(), uuid4()]
        self.hashes = [sha256(uuid4().bytes).digest(), sha256(uuid4().bytes).digest()]
        self.old = os.environ.get("TX_DATABASE_URL")
        os.environ["TX_DATABASE_URL"] = API
        self.addCleanup(self.cleanup)
        now = datetime.now(timezone.utc)
        with psycopg.connect(ADMIN) as conn:
            for owner, digest in zip(self.owners, self.hashes):
                conn.execute("INSERT INTO trade_x.app_user(id,issuer,subject) VALUES(%s,%s,%s)",(owner,"urn:trade-x:manual-alert-test",str(owner)))
                conn.execute("INSERT INTO trade_x.auth_session(owner_id,issuer,session_id_hash,issued_at,expires_at) VALUES(%s,%s,%s,%s,%s)",(owner,"urn:trade-x:manual-alert-test",digest,now,now+timedelta(hours=1)))
        for i in range(2):
            create_instrument(self.principal(i),{"id":str(self.ids[i]),"label":"Synthetic COT","group_label":"Settimanali","cadence_unit":"week","cadence_every":1,"fields":[{"key":"net","label":"Net","unit":"contracts"}]})
    def cleanup(self):
        try:
            with self.psycopg.connect(ADMIN) as conn:
                conn.execute("SET LOCAL session_replication_role = 'replica'")
                for table in ("manual_alert_policy_revision","manual_instrument","auth_session"):
                    conn.execute(f"DELETE FROM trade_x.{table} WHERE owner_id = ANY(%s)",(self.owners,))
                conn.execute("DELETE FROM trade_x.app_user WHERE id = ANY(%s)",(self.owners,))
        finally:
            if self.old is None: os.environ.pop("TX_DATABASE_URL",None)
            else: os.environ["TX_DATABASE_URL"] = self.old
    def principal(self,i=0):
        return AuthenticatedPrincipal(owner_id=self.owners[i],session_hash=self.hashes[i])
    def body(self,i=0):
        return {"policy_id":str(uuid4()),"operation_id":str(uuid4()),"expected_revision":0,"enabled":True,"schedule":{"anchor_date":"2026-07-15","draft":{"target_kind":"manual_instrument","target_id":str(self.ids[i]),"cadence_unit":"week","cadence_every":1,"timezone":"Europe/Rome","wall_time":"09:00","local_weekday":3,"local_day":None,"local_month":None}}}
    def test_owner_acl_replay_and_revoked_session(self):
        p=self.principal(); original=self.body(); a=save_policy(p,original)
        with self.assertRaises(StoreNotFound): save_policy(self.principal(1),original)
        self.assertEqual(list_policies(self.principal(1)),[])
        with self.assertRaises(StoreUnauthenticated): list_policies(AuthenticatedPrincipal(owner_id=self.owners[1],session_hash=self.hashes[0]))
        changed=original|{"operation_id":str(uuid4()),"expected_revision":1,"enabled":False}
        b=save_policy(p,changed); self.assertEqual(b["revision"],2);self.assertFalse(b["enabled"])
        self.assertEqual(save_policy(p,original),a)
        with self.assertRaises(StoreRevisionConflict): save_policy(p,original|{"enabled":False})
        with self.assertRaises(StoreRevisionConflict): save_policy(p,original|{"operation_id":str(uuid4())})
        self.assertEqual(list_policies(p),[b])
        for sql in ("SELECT * FROM trade_x.manual_alert_policy_revision","UPDATE trade_x.manual_alert_policy_revision SET enabled=false WHERE false","DELETE FROM trade_x.manual_alert_policy_revision WHERE false","INSERT INTO trade_x.manual_alert_policy_revision SELECT * FROM trade_x.manual_alert_policy_revision WHERE false"):
            with self.psycopg.connect(API) as conn:
                with self.assertRaises(self.psycopg.errors.InsufficientPrivilege):conn.execute(sql)
                conn.rollback()
        with self.psycopg.connect(ADMIN) as conn:
            conn.execute("UPDATE trade_x.auth_session SET revoked_at=clock_timestamp() WHERE owner_id=%s",(self.owners[0],))
        with self.assertRaises(StoreUnauthenticated):list_policies(p)
    def test_concurrent_distinct_and_exact_replay(self):
        p=self.principal(); a=self.body(); save_policy(p,a)
        b=a|{"operation_id":str(uuid4()),"expected_revision":1,"enabled":False}
        c=a|{"operation_id":str(uuid4()),"expected_revision":1}
        def run_pair(bodies):
            gate=Barrier(2)
            def run(d):
                gate.wait(timeout=10)
                try:return save_policy(p,d)
                except StoreRevisionConflict:return None
            with ThreadPoolExecutor(max_workers=2) as pool:return list(pool.map(run,bodies))
        first=run_pair([b,c]);self.assertEqual(sum(r is not None for r in first),1)
        last=list_policies(p)[0];self.assertEqual(last["revision"],2)
        d=a|{"operation_id":str(uuid4()),"expected_revision":2,"enabled":False}
        both=run_pair([d,d]);self.assertEqual(both[0],both[1]);self.assertEqual(both[0]["revision"],3)
        self.assertEqual(list_policies(p),[both[0]])
    def test_caps_and_reserved_final_disable(self):
        p=self.principal();a=self.body();save_policy(p,a)
        for expected in range(1,64):save_policy(p,a|{"operation_id":str(uuid4()),"expected_revision":expected})
        with self.assertRaises(StoreInvalidInput):save_policy(p,a|{"operation_id":str(uuid4()),"expected_revision":64})
        final=save_policy(p,a|{"operation_id":str(uuid4()),"expected_revision":64,"enabled":False})
        self.assertEqual(final["revision"],65);self.assertFalse(final["enabled"])
        for _ in range(31):save_policy(p,self.body())
        self.assertEqual(len(list_policies(p)),32)
        with self.assertRaises(StoreInvalidInput):save_policy(p,self.body())
