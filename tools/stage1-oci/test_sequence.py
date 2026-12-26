"""Offline regression tests for single-run admission and phase sequencing.
No network, PostgreSQL, credentials, or deployment; psycopg deliberately stubbed.
"""
import contextlib, datetime as dt, hashlib, io, ipaddress, json, os, sys, time, types, unittest
from unittest.mock import patch, call, Mock
# CI host does not need psycopg for these deterministic tests.
pg=types.ModuleType("psycopg");pg.sql=types.SimpleNamespace();pg.connect=Mock(side_effect=AssertionError("network forbidden"))
ci=types.ModuleType("psycopg.conninfo");ci.make_conninfo=Mock(return_value="synthetic-dsn")
sys.modules["psycopg"]=pg;sys.modules["psycopg.conninfo"]=ci
import entrypoint as ep
import api_oci as api
RID="11111111-2222-3333-4444-555555555555"
DID="11111111-2222-3333-4444-666666666666"
DBID="22222222-3333-4444-5555-666666666666"
VOLID="33333333-4444-5555-6666-777777777777"
RN="temp-runner";DN="temp-clone";VN="temp-volume";HOST="temp-clone.railway.internal"
IP=ipaddress.ip_address("fd00::7")
def now(offset=0): return (dt.datetime.now(dt.timezone.utc)+dt.timedelta(seconds=offset)).isoformat()
def canonical(e,key,digest_key,obj):
    raw=ep.compact(obj);e[key]=raw;e[digest_key]=ep.digest(raw.encode())
def synthetic():
    # Deliberately fake values; no true URI or credential is put into a test file or printed.
    e={"TX_STAGE1_PHASE":"api-sequence","TX_STAGE1_DEADLINE_UTC":str(int(time.time())+600),
       "RAILWAY_PROJECT_ID":ep.PROJ,"RAILWAY_ENVIRONMENT_ID":ep.ENV,
       "RAILWAY_SERVICE_ID":RID,"RAILWAY_SERVICE_NAME":RN,"RAILWAY_DEPLOYMENT_ID":DID,
       "TX_STAGE1_EXPECTED_RUNNER_ID":RID,"TX_STAGE1_EXPECTED_RUNNER_NAME":RN,
       "TX_STAGE1_EXPECTED_MANIFEST_SHA256":"a"*64,"TX_STAGE1_EXPECTED_IMAGE_REF":ep.PACKAGE+"@sha256:"+"b"*64,
       "TX_STAGE1_EXPECTED_HOST":HOST,"CLONE_HOST":HOST,"CLONE_DB":"fake_db","CLONE_USER":"fake_user",
       "CLONE_PASSWORD":"synthetic-not-a-secret","TX_STAGE1_EXPECTED_CLONE_DB_SERVICE_ID":DBID,
       "TX_STAGE1_EXPECTED_CLONE_DB_SERVICE_NAME":DN,"TX_STAGE1_EXPECTED_CLONE_VOLUME_ID":VOLID,
       "TX_STAGE1_EXPECTED_CLONE_VOLUME_NAME":VN}
    canonical(e,"TX_STAGE1_IMAGE_READBACK_JSON","TX_STAGE1_IMAGE_READBACK_SHA256",
       {"project_id":ep.PROJ,"environment_id":ep.ENV,"runner_service_id":RID,"runner_service_name":RN,
        "source_image":e["TX_STAGE1_EXPECTED_IMAGE_REF"],"observed_at_utc":now()})
    canonical(e,"TX_STAGE1_CLONE_READBACK_JSON","TX_STAGE1_EXPECTED_CLONE_READBACK_SHA256",
       {"project_id":ep.PROJ,"environment_id":ep.ENV,"runner_service_id":RID,"runner_service_name":RN,
        "database_service_id":DBID,"database_service_name":DN,"database_deployment_status":"SUCCESS",
        "volume_id":VOLID,"volume_name":VN,"volume_attached":True,"volume_service_id":DBID,
        "mount_path":"/var/lib/postgresql/data","private_host":HOST,"observed_at_utc":now()})
    return e
def restamp(e,kind,offset):
    rawkey,dig={"clone":("TX_STAGE1_CLONE_READBACK_JSON","TX_STAGE1_EXPECTED_CLONE_READBACK_SHA256"),
        "image":("TX_STAGE1_IMAGE_READBACK_JSON","TX_STAGE1_IMAGE_READBACK_SHA256")}[kind]
    d=json.loads(e[rawkey]);d["observed_at_utc"]=now(offset);canonical(e,rawkey,dig,d)
class TestAdmission(unittest.TestCase):
    def setUp(self):
        api.admitted=None;api.admitted_at=0;api.admitted_until=0
        api.held_session=None;api.held_identity=None;api.roles.clear();api.phase=None
        pg.connect.reset_mock()
        self.e=synthetic()
    def admit(self,e=None):
        with patch.dict(os.environ,e or self.e,clear=True),patch.object(ep,"verify_manifest"),patch.object(api,"resolve_private",return_value=frozenset({IP})),patch.object(api.signal,"signal"),patch.object(api.signal,"alarm"):
            api.setup()
    def test_freshness_both_initial(self):
        for kind in ("image","clone"):
            self.e=synthetic();restamp(self.e,kind,-301)
            with self.assertRaises((ValueError,RuntimeError)):self.admit()
            self.assertIsNone(api.admitted)
        self.e=synthetic()
        self.admit()
        self.assertIsNotNone(api.admitted)
        pg.connect.assert_not_called()
    def test_standalone_modes_and_unknown_env_refused(self):
        for phase in ("baseline","candidate","rollback","made-up"):
            with patch.dict(os.environ,{"TX_STAGE1_PHASE":phase},clear=True),self.assertRaises(ValueError):
                ep.run()
            with patch.dict(os.environ,{**self.e,"TX_STAGE1_PHASE":phase},clear=True),self.assertRaises(RuntimeError):
                api.scope_binding(os.environ)
        with patch.dict(os.environ,{**self.e,"TX_STAGE1_SKIP_FRESHNESS":"1"},clear=True),self.assertRaises(RuntimeError):
            api.scope_binding(os.environ)
        pg.connect.assert_not_called()
    def test_old_db_wrong_host_wrong_volume_and_extra_secret(self):
        for key,value in (("TX_STAGE1_EXPECTED_CLONE_DB_SERVICE_ID",next(iter(api.ORIGINAL_SERVICE_IDS))),
                          ("TX_STAGE1_EXPECTED_CLONE_VOLUME_ID",next(iter(api.ORIGINAL_VOLUME_IDS))),
                          ("CLONE_HOST","postgres.railway.internal"),("ALPACA_API_KEY","fake"),
                          ("TX_STAGE1_CLONE_DATABASE_URL","fake")):
            api.admitted=None
            with self.assertRaises((ValueError,RuntimeError)):
                self.admit({**self.e,key:value})
            self.assertIsNone(api.admitted)
        pg.connect.assert_not_called()
    def test_digest_and_binding_tamper(self):
        self.admit()
        for kind in ("image","clone"):
            e=dict(self.e);restamp(e,kind,0.5)
            with patch.dict(os.environ,e,clear=True),self.assertRaisesRegex(RuntimeError,"READBACK_BINDING"):
                api.phase_guard(object(),"candidate")
        self.assertEqual(api.admitted,api.scope_binding(self.e))
        pg.connect.assert_not_called()
    def test_continuity_not_timestamp_refresh(self):
        self.admit()
        # Admission age can exceed five minutes ONLY inside same monotonic run.
        # Exact originally admitted env unchanged; no provider timestamp rewrite.
        with patch.dict(os.environ,self.e,clear=True),patch.object(ep,"verify_manifest"),patch.object(api,"phase_work"),patch.object(api,"check_held"),patch.object(api,"resolve_private",return_value=frozenset({IP})),patch.object(api.time,"monotonic",return_value=api.admitted_at+310):
            api.phase_guard(object(),"candidate")
        with patch.dict(os.environ,self.e,clear=True),patch.object(api.time,"monotonic",return_value=api.admitted_until+1),self.assertRaisesRegex(RuntimeError,"DEADLINE"):
            api.phase_guard(object(),"candidate")
    def test_dns_drift_and_connection_identity(self):
        self.admit()
        with patch.dict(os.environ,self.e,clear=True),patch.object(ep,"verify_manifest"),patch.object(api,"phase_work"),patch.object(api,"resolve_private",return_value=frozenset({ipaddress.ip_address("fd00::8")})),self.assertRaisesRegex(RuntimeError,"CLONE_DNS"):
            api.phase_guard(object(),"candidate")
        db=Mock();api.held_session=db;api.held_identity=("expected",)
        with patch.object(api,"db_identity",return_value=("different",)),self.assertRaisesRegex(RuntimeError,"CLONE_CONTINUITY"):
            api.check_held(db)
        db.commit.assert_not_called()
class FakeDB:
    def transaction(self):return contextlib.nullcontext()
    def __enter__(self):return self
    def __exit__(self,*args):return False
    def commit(self):pass
    def execute(self,*args):return types.SimpleNamespace(fetchone=lambda:(True,))
class TestSequence(unittest.TestCase):
    def test_candidate_only_migrate_and_preserves_history(self):
        db=FakeDB();old=[("old",b"a","applied")];new=old+[("new",b"b","applied")]
        with patch.object(api,"phase_guard"),patch.object(api,"cluster_dormant",return_value=True),patch.object(api,"history",side_effect=[old,old,old,new,new,new,new,new]),patch.object(api,"create_role",return_value="fake"),patch.object(api,"cleanup_roles"),patch.object(api,"app_health"),patch.object(api,"migrate") as migrate,patch.object(api,"emit"):
            api.phase="baseline";s=api.run_phase(db,"baseline",None)
            api.phase="candidate";s=api.run_phase(db,"candidate",s)
            api.phase="rollback";self.assertEqual(api.run_phase(db,"rollback",s),new)
            self.assertEqual(migrate.call_args_list,[call("fake",["applied "+v for v in api.versions_new]),call("fake",["migrations already current"])])
    def test_history_mismatch_stops_before_role(self):
        api.phase="candidate"
        with patch.object(api,"phase_guard"),patch.object(api,"cluster_dormant",return_value=True),patch.object(api,"history",return_value=["unexpected"]),patch.object(api,"create_role") as role,patch.object(api,"cleanup_roles"),patch.object(api,"emit"),self.assertRaisesRegex(RuntimeError,"IMMUTABLE_HISTORY"):
            api.run_phase(FakeDB(),"candidate",["expected"])
        role.assert_not_called()
    def test_failed_phase_prevents_rollback_and_pass(self):
        order=[]
        def run(db,stage,previous):
            order.append(stage)
            if stage=="candidate":raise RuntimeError("MIGRATION_RESULT")
            return ["baseline"]
        e=synthetic()
        with patch.dict(os.environ,e,clear=True),patch.object(api,"setup"),patch.object(api,"connect",return_value=FakeDB()),patch.object(api,"db_identity",return_value=("fake",)),patch.object(api,"run_phase",side_effect=run),patch.object(api.signal,"alarm"),patch.object(api,"emit") as emit:
            self.assertEqual(api.main(),1)
        self.assertEqual(order,["baseline","candidate"])
        emit.assert_called_with("PHASE_FAIL MIGRATION_RESULT")
        self.assertNotIn(call("API_SEQUENCE_PASS"),emit.call_args_list)
if __name__=="__main__":unittest.main(verbosity=2)
