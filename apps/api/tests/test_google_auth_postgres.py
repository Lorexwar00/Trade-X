from __future__ import annotations
import os
import unittest
from datetime import datetime,timedelta,timezone
from uuid import uuid4
from app import database
from app.auth_boundary import AuthenticatedPrincipal
from app.google_auth import GOOGLE_ISSUER
from app.session_adapter import session_token_hash
ADMIN=os.environ.get('TX_TEST_ADMIN_DATABASE_URL');RUNTIME=os.environ.get('TX_TEST_API_DATABASE_URL');MIGRATOR=os.environ.get('TX_MIGRATOR_DATABASE_URL')

@unittest.skipUnless(ADMIN and RUNTIME and MIGRATOR,'explicit disposable PostgreSQL DSNs not configured')
class GoogleSessionPostgresTests(unittest.TestCase):
    def test_issue_single_immutable_subject_resolve_revoke_and_no_runtime_table_access(self):
        import psycopg
        old=os.environ.get('TX_DATABASE_URL');os.environ['TX_DATABASE_URL']=RUNTIME
        owner=None;subject='test-google-'+str(uuid4());one=session_token_hash(os.urandom(32));two=session_token_hash(os.urandom(32));three=session_token_hash(os.urandom(32));now=datetime.now(timezone.utc)
        try:
            with psycopg.connect(ADMIN) as conn:self.assertEqual(conn.execute('SELECT count(*) FROM trade_x.app_user WHERE issuer=%s',(GOOGLE_ISSUER,)).fetchone()[0],0)
            # Bypass the Python input guard to exercise SQL validation itself.
            with psycopg.connect(RUNTIME) as conn:
                for invalid_subject in ('', 'x'*513, 'invalid subject', 'é'):
                    with self.subTest(invalid_subject=invalid_subject[:20]),self.assertRaises(psycopg.Error) as denied:
                        with conn.transaction():
                            conn.execute('SELECT owner_id FROM trade_x.issue_google_session(%s,%s,%s,%s)',(three,invalid_subject,now,now+timedelta(hours=1)))
                    self.assertEqual(denied.exception.sqlstate,'22023')
            with psycopg.connect(ADMIN) as conn:self.assertEqual(conn.execute('SELECT count(*) FROM trade_x.app_user WHERE issuer=%s',(GOOGLE_ISSUER,)).fetchone()[0],0)
            owner=database.issue_google_session(one,subject,now,now+timedelta(hours=1));self.assertIsNotNone(owner)
            self.assertEqual(database.issue_google_session(two,subject,now,now+timedelta(hours=1)),owner)
            self.assertEqual(database.resolve_session_owner(one,GOOGLE_ISSUER),owner);self.assertEqual(database.resolve_session_owner(two,GOOGLE_ISSUER),owner)
            self.assertIsNotNone(database.get_profile(AuthenticatedPrincipal(owner_id=owner,session_hash=one)))
            with self.assertRaises(database.StoreUnauthenticated):database.issue_google_session(three,'different-subject',now,now+timedelta(hours=1))
            with self.assertRaises(database.StoreInvalidInput):database.issue_google_session(three,subject,now,now+timedelta(hours=13))
            self.assertIsNone(database.resolve_session_owner(three,GOOGLE_ISSUER))
            self.assertFalse(database.revoke_google_session(AuthenticatedPrincipal(owner_id=uuid4(),session_hash=one)))
            self.assertTrue(database.revoke_google_session(AuthenticatedPrincipal(owner_id=owner,session_hash=one)));self.assertIsNone(database.resolve_session_owner(one,GOOGLE_ISSUER));self.assertEqual(database.resolve_session_owner(two,GOOGLE_ISSUER),owner)
            with psycopg.connect(RUNTIME) as conn:
                for sql in ['SELECT * FROM trade_x.auth_session','SELECT * FROM trade_x.app_user','UPDATE trade_x.auth_session SET revoked_at=now()','INSERT INTO trade_x.app_user(issuer,subject) VALUES (\'urn:test\',\'forbidden\')']:
                    with self.subTest(sql=sql),self.assertRaises(psycopg.Error) as denied:
                        with conn.transaction():conn.execute(sql)
                    self.assertEqual(denied.exception.sqlstate,'42501')
            with psycopg.connect(ADMIN) as conn:conn.execute("UPDATE trade_x.app_user SET status='disabled' WHERE id=%s",(owner,))
            self.assertIsNone(database.resolve_session_owner(two,GOOGLE_ISSUER))
            with self.assertRaises(database.StoreUnauthenticated):database.issue_google_session(three,subject,datetime.now(timezone.utc),datetime.now(timezone.utc)+timedelta(hours=1))
        finally:
            # Cleanup only the unique fixture subject created by this test, never a pre-existing user.
            with psycopg.connect(ADMIN) as conn:
                row=conn.execute('SELECT id FROM trade_x.app_user WHERE issuer=%s AND subject=%s',(GOOGLE_ISSUER,subject)).fetchone()
                if row:
                    conn.execute('DELETE FROM trade_x.auth_session WHERE owner_id=%s',(row[0],));conn.execute('DELETE FROM trade_x.user_profile WHERE owner_id=%s',(row[0],));conn.execute('DELETE FROM trade_x.app_user WHERE id=%s',(row[0],))
            if old is None:os.environ.pop('TX_DATABASE_URL',None)
            else:os.environ['TX_DATABASE_URL']=old
