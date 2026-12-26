"""Offline deterministic review only: no psycopg import, DB, DNS or network."""
import contextlib,datetime as dt,hashlib,io,json,types,unittest
from pathlib import Path
from unittest.mock import patch
import release as r

def at(epoch):return dt.datetime.fromtimestamp(epoch,dt.timezone.utc).isoformat()
def fields():
    return {"TX_RELEASE_PG_HOST":r.HOST,"TX_RELEASE_PG_PORT":str(r.PORT),"TX_RELEASE_PG_USER":r.ADMIN_USER,"TX_RELEASE_PG_DATABASE":r.APP_DB,"TX_RELEASE_PG_PASSWORD":"fixture-only"}
def env(now=1800000000):
    rid="11111111-2222-3333-4444-555555555555"; name="tx-stage2-release-test"
    image=r.PACKAGE+"@sha256:"+"a"*64
    read={
      "project_id":r.PROJECT,"environment_id":r.ENVIRONMENT,"runner_id":rid,"runner_name":name,
      "source_image":image,"candidate_sha":r.CANDIDATE,"wrapper_sha256":r.digest(Path(r.__file__).read_bytes()),
      "database_service_id":r.PG_SERVICE,"database_service_name":"Postgres","database_deployment_id":r.PG_DEPLOY,"database_deployment_status":"SUCCESS",
      "database_volume_id":r.PG_VOLUME,"database_volume_name":"postgres-volume","database_volume_attached":True,"database_volume_service_id":r.PG_SERVICE,
      "database_mount_path":"/var/lib/postgresql/data","database_private_host":r.HOST,"database_private_port":r.PORT,"database_user":r.ADMIN_USER,"database_name":r.APP_DB,"database_public_access":False,
      "old_api_deployment_id":r.OLD_API,"old_web_deployment_id":r.OLD_WEB,"originals_staged_changes":0,
      "backup_id":"22222222-2222-3333-4444-555555555555","backup_created_at_utc":at(now-60),
      "backup_size_mb":865,"backup_service_id":r.PG_SERVICE,"backup_volume_instance_id":r.PG_VOLUME_INSTANCE,
      "observed_at_utc":at(now),"deadline_utc":now+1200}
    out={"RAILWAY_PROJECT_ID":r.PROJECT,"RAILWAY_ENVIRONMENT_ID":r.ENVIRONMENT,"RAILWAY_SERVICE_ID":rid,"RAILWAY_SERVICE_NAME":name,"RAILWAY_DEPLOYMENT_ID":"44444444-2222-3333-4444-555555555555",
       **fields(),"TX_RELEASE_EXPECTED_RUNNER_ID":rid,"TX_RELEASE_EXPECTED_RUNNER_NAME":name,
       "TX_RELEASE_EXPECTED_IMAGE_REF":image,"TX_RELEASE_DEADLINE_UTC":str(now+1200)}
    return patch_readback(out,read)
def patch_readback(e,v):
    b=r.compact(v);return {**e,"TX_RELEASE_READBACK_JSON":b,"TX_RELEASE_READBACK_SHA256":r.digest(b.encode())}
class FakeRead:
    def __init__(self,x):self.x=x
    def read_bytes(self):return self.x
class Cursor:
    def __init__(self,rows):self.rows=list(rows)
    def fetchall(self):return self.rows
class FakeError(Exception):
    sqlstate="55P03"
class FakeDB:
    def __init__(self,rows,fail=None):
        self.rows=rows;self.fail=fail;self.writes=[];self.xact=0;self.current_checksum=None
    def execute(self,q,args=None):
        if q.startswith("SELECT version,checksum"):return Cursor(self.rows)
        if q=="SET LOCAL ROLE trade_x_schema_owner":return None
        if q.startswith("SELECT pg_advisory_xact_lock"):
            assert args==(r.LOCK,);self.xact+=1;return None
        if q.startswith("SELECT set_config"):
            self.current_checksum=args[0];return None
        raise AssertionError("unexpected SQL")
    @contextlib.contextmanager
    def transaction(self):
        before=list(self.rows)
        try:yield
        except BaseException:self.rows[:]=before;raise
    def apply(self,b):
        if b==self.fail:raise FakeError()
        assert self.current_checksum==hashlib.sha256(b.encode()).hexdigest()
        self.rows.append((b,bytes.fromhex(self.current_checksum),"applied",100,"temporary",None,None))
        self.writes.append(b)

class FakeSQL:
    SQL=staticmethod(lambda s:s)
    Identifier=staticmethod(lambda s:s)
    Literal=staticmethod(lambda s:s)
class RoleDB:
    def __init__(self,fail=None,oid="12345"):
        self.fail=fail;self.oid=oid;self.commands=[];self.exists=False;self.login=True;self.members=False
    def execute(self,q,args=None):
        if q.startswith("SELECT NOT EXISTS"):return types.SimpleNamespace(fetchone=lambda:(not self.exists,))
        if q.startswith("CREATE ROLE"):
            self.commands.append("CREATE")
            if self.fail=="create":raise FakeError()
            self.exists=True;return None
        if q.startswith("GRANT"):
            self.commands.append("GRANT");self.members=True;return None
        if q.startswith("SELECT oid::text"):
            return types.SimpleNamespace(fetchone=lambda:(self.oid,) if self.exists and self.login==args[1] else None)
        if q.startswith("SELECT r.rolname,m.rolname"):
            return Cursor([("trade_x_app_migrator",args[0],False,False,True)] if self.members else [])
        if q.startswith("ALTER ROLE"):
            self.commands.append("NOLOGIN");self.login=False;return None
        if q.startswith("DROP ROLE"):
            self.commands.append("DROP");self.exists=False;return None
        raise AssertionError(q)
    @contextlib.contextmanager
    def transaction(self):
        yield
        if self.fail=="commit":raise FakeError()
class ReleaseTests(unittest.TestCase):
    def test_role_failed_create_never_drop(self):
        d=RoleDB(fail="create");record=r.TempRole(1800001200)
        with self.assertRaises(FakeError):r.create_temp_role(d,FakeSQL,record,"fixture")
        self.assertFalse(r.cleanup_temp_role(d,FakeSQL,record,lambda:None))
        self.assertEqual(d.commands,["CREATE"])
    def test_role_ambiguous_commit_never_drop(self):
        d=RoleDB(fail="commit");record=r.TempRole(1800001200)
        with self.assertRaises(FakeError):r.create_temp_role(d,FakeSQL,record,"fixture")
        self.assertEqual(record.oid,"12345");self.assertFalse(record.committed)
        with self.assertRaises(r.Refused):r.cleanup_temp_role(d,FakeSQL,record,lambda:None)
        self.assertEqual(d.commands,["CREATE","GRANT"])
    def test_role_oid_mismatch_never_drop(self):
        d=RoleDB();record=r.TempRole(1800001200);r.create_temp_role(d,FakeSQL,record,"fixture");d.oid="12346"
        with self.assertRaises(r.Refused):r.cleanup_temp_role(d,FakeSQL,record,lambda:None)
        self.assertEqual(d.commands,["CREATE","GRANT"])
    def test_role_exact_cleanup(self):
        d=RoleDB();record=r.TempRole(1800001200);r.create_temp_role(d,FakeSQL,record,"fixture")
        self.assertTrue(record.committed);self.assertEqual(record.oid,"12345")
        self.assertTrue(r.cleanup_temp_role(d,FakeSQL,record,lambda:None))
        self.assertEqual(d.commands,["CREATE","GRANT","NOLOGIN","DROP"])

    def test_exact_admission_and_freshness(self):
        now=1800000000;e=env(now)
        self.assertEqual(r.admission(e,now)[1],now+1200)
        for t in (now+301,now-31):
            with self.assertRaises(r.Refused):r.admission(e,t)
    def test_scope_and_provider_metadata_denial(self):
        e=env()
        for k,v in (("RAILWAY_SERVICE_ID",r.PG_SERVICE),("RAILWAY_GIT_COMMIT_SHA",r.CANDIDATE),("RAILWAY_PUBLIC_DOMAIN","public"),("TX_RELEASE_OVERRIDE","true"),("TX_GOOGLE_SECRET","fake"),("TX_RELEASE_EXPECTED_IMAGE_REF",r.BASE_IMAGE),("TX_RELEASE_READBACK_SHA256","0"*64)):
            with self.subTest(k=k),self.assertRaises(r.Refused):r.admission({**e,k:v},1800000000)
        for k,v in (("database_volume_id","wrong"),("database_private_host","wrong"),("database_private_port",5433),("database_user","other"),("database_name","railway"),("database_public_access",True),("originals_staged_changes",1),("backup_volume_instance_id","33333333-2222-3333-4444-555555555555"),("backup_size_mb",2049),("backup_created_at_utc",at(1800000000-901)),("old_api_deployment_id","wrong"),("wrapper_sha256","f"*64)):
            rd=json.loads(e["TX_RELEASE_READBACK_JSON"]);rd[k]=v
            with self.subTest(k=k),self.assertRaises(r.Refused):r.admission(patch_readback(e,rd),1800000000)
    def test_strict_native_fields(self):
        e=fields();self.assertEqual(r.parse_fields(e),"fixture-only")
        for k,v,tag in (("TX_RELEASE_PG_HOST","other.railway.internal","AUTH_HOST"),("TX_RELEASE_PG_PORT","5433","AUTH_PORT"),("TX_RELEASE_PG_USER","test","AUTH_USER"),("TX_RELEASE_PG_DATABASE","railway","AUTH_DATABASE"),("TX_RELEASE_PG_PASSWORD","","AUTH_PASSWORD_SHAPE")):
            with self.subTest(k=k):
                with self.assertRaisesRegex(r.Refused,"^"+tag+"$"):r.parse_fields({**e,k:v})
                absent=dict(e);absent.pop(k)
                with self.assertRaisesRegex(r.Refused,"^"+tag+"$"):r.parse_fields(absent)
    def test_password_is_opaque_native_field(self):
        e=fields()
        for value in ("percent%?/#@= :", "quote'backslash\\space ","synthetic-with-%2F"):
            self.assertEqual(r.parse_fields({**e,"TX_RELEASE_PG_PASSWORD":value}),value)
        for value in ("\x00","\n","\t","x"*513,"${{Postgres.PGPASSWORD}}"):
            with self.assertRaisesRegex(r.Refused,"^AUTH_PASSWORD_SHAPE$"):r.parse_fields({**e,"TX_RELEASE_PG_PASSWORD":value})
    def test_wrong_db_ref_stops_before_dns_and_scrubs_fields(self):
        now=1800000000;e={**env(now),"TX_RELEASE_PG_DATABASE":"railway"}
        with patch.dict(r.os.environ,e,clear=True),patch.object(r.sys,"argv",["release.py"]),patch.object(r.time,"time",return_value=now),patch.object(r.signal,"signal"),patch.object(r.signal,"alarm"),patch.object(r,"pin_check",return_value={}),patch.object(r,"readiness_sql",return_value=("",[])),patch.object(r,"addresses",side_effect=AssertionError("DNS must never be reached")) as dns:
            with self.assertRaisesRegex(r.Refused,"^AUTH_DATABASE$"):r.run()
            self.assertFalse(dns.called)
            self.assertTrue(all(k not in r.os.environ for k in r.PG_FIELDS))
    def test_old_admin_url_refused_not_fallback(self):
        e={**env(),"TX_RELEASE_ADMIN_URL":"legacy-ref"}
        with self.assertRaisesRegex(r.Refused,"^SCOPE$"):r.admission(e,1800000000)
    def test_application_database_identity_vs_maintenance(self):
        ip="10.0.0.2";stamp="boot";sysid="system";dbid="42";pid=123
        def db(name,user):
            row=(ip,user,user,name,180007,stamp,dbid,pid,sysid)
            return types.SimpleNamespace(execute=lambda _q:types.SimpleNamespace(fetchone=lambda:row))
        self.assertEqual(r.identity(db(r.APP_DB,r.ADMIN_USER),ip,r.ADMIN_USER,r.APP_DB,admin=True)[3],"trade_x_test")
        self.assertEqual(r.identity(db(r.MAINTENANCE_DB,r.ADMIN_USER),ip,r.ADMIN_USER,r.MAINTENANCE_DB,admin=True)[3],"postgres")
        for wrong in ("railway","postgres","other"):
            with self.assertRaisesRegex(r.Refused,"^IDENTITY$"):r.identity(db(wrong,r.ADMIN_USER),ip,r.ADMIN_USER,r.APP_DB,admin=True)
    def test_history_exact_and_source_order(self):
        old=[(k,bytes.fromhex(h),"applied",0,"old",None,None) for k,h in r.OLD.items()]
        self.assertEqual(r.history(FakeDB(old),r.OLD),old)
        self.assertEqual(len(r.NEW),7)
        self.assertFalse(any(v.startswith(("0010","0013")) for v in r.ALL))
        for bad in (old[1:],old+[(next(iter(r.NEW)),b"bad","applied",0,"old",None,None)],[(old[0][0],b"bad",*old[0][2:])]+old[1:]):
            with self.assertRaises(r.Refused):r.history(FakeDB(bad),r.OLD)
    def exercise(self,fail=None,remaining=300):
        old=[(k,bytes.fromhex(h),"applied",0,"old",None,None) for k,h in r.OLD.items()]
        rows=list(old);db=FakeDB(rows,fail)
        new={k:hashlib.sha256(k.encode()).hexdigest() for k in r.NEW}
        paths={k:FakeRead(k.encode()) for k in new}
        fake=types.SimpleNamespace(Error=FakeError,ClientCursor=lambda c:types.SimpleNamespace(execute=c.apply))
        with patch.object(r,"NEW",new),patch.object(r,"ALL",{**r.OLD,**new}),contextlib.redirect_stdout(io.StringIO()):
            if fail or remaining<=60:
                with self.assertRaises(r.Refused):r.migrate_sequence(db,db,fake,lambda:None,lambda:remaining,paths,old,"temporary")
            else:
                out=r.migrate_sequence(db,db,fake,lambda:None,lambda:remaining,paths,old,"temporary")
                self.assertEqual(len(out),16)
                self.assertEqual(db.xact,23)
        return old,rows,db.writes
    def test_exact_seven_and_noop(self):
        old,rows,writes=self.exercise()
        self.assertEqual(rows[:9],old);self.assertEqual(writes,list(r.NEW));self.assertEqual(len(rows),16)
    def test_failure_stops_partial_never_replay(self):
        old,rows,writes=self.exercise(fail=list(r.NEW)[2])
        self.assertEqual(writes,list(r.NEW)[:2]);self.assertEqual(len(rows),11);self.assertEqual(rows[:9],old)
        with self.assertRaises(r.Refused):r.history(FakeDB(rows),r.OLD)
        old,rows,writes=self.exercise(remaining=60)
        self.assertEqual(rows,old);self.assertEqual(writes,[])
    def test_scram_shape(self):
        self.assertRegex(r.scram("synthetic-value"),r"^SCRAM-SHA-256\$4096:[A-Za-z0-9+/=]+\$[A-Za-z0-9+/=]+:[A-Za-z0-9+/=]+$")
if __name__=="__main__":unittest.main(verbosity=2)

