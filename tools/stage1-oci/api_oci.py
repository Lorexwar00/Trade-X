import base64, datetime as dt, hashlib, hmac, ipaddress, json, os, re, secrets, signal, socket, subprocess, sys, time, urllib.request, urllib.error
from pathlib import Path
import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo
import entrypoint as launcher

phase=None; deadline=0; host=None; selected=None; admin=None; baseenv={}
ROOT=Path("/opt/tx")
PHASES=("baseline","candidate","rollback")
PHASE_DIR={"baseline":"api-old","candidate":"api-new","rollback":"api-old"}
# Admission is initialized only by setup(), never by an environment flag.
admitted=None; admitted_at=0.0; admitted_until=0.0; pinned_dns=None; held_identity=None; held_session=None
phase_map={"baseline":"2d78cf64fc5fffe7659577611a0402bd875a3427","candidate":"874c690184dcc3c904c4626611a4f08705949b7b","rollback":"2d78cf64fc5fffe7659577611a0402bd875a3427"}
versions_old=["0001_foundation","0002_strategy_lab","0003_strategy_summary_paging","0004_strategy_run_history","0005_strategy_read_pages","0006_strategy_read_details","0007_resolve_active_session_owner","0008_forward_checkpoints","0009_google_oidc_sessions"]
versions_new=["0011_strategy_archive","0012_user_watchlist","0014_strategy_rename","0015_derived_research_history","0016_derived_research_disposition","0017_derived_portfolio_history","0018_strategy_run_disposition"]
CANDIDATE_MIGRATION_SHA256={
 "0011_strategy_archive":"d6c53ac3a2d139990b00cfa27545fcdc21695464ef74f7b7e18cac4259225931",
 "0012_user_watchlist":"3a48634e681d42440ac9d4e481c6433fa41e94e4e5c44a5fd4f149600c09d448",
 "0014_strategy_rename":"2b8a366ea9254664ee406c289eabd1e269f8b466c1b2280f5bb262450261f462",
 "0015_derived_research_history":"8172e44024f2484c2146eabd43a1dfe0debec9cd8b360ba6711b88fa6a4ff1e8",
 "0016_derived_research_disposition":"a34510f2447da4afd7cf48a3f8f9e0e54a72ee603743017470ed29401c317285",
 "0017_derived_portfolio_history":"a6b1785c6069e44e97170a7bfbdee05334288565f6eaa2d9248ce068fbe040c2",
 "0018_strategy_run_disposition":"f4af1b7ae6ac804087fb77f6cd9cd2ee4724e0d4f758462bbdafa527c48bb7c4",
}
DORMANT_TABLES=["forward_capture_grant","forward_capture_snapshot","forward_schedule","forward_job","forward_alert_policy","forward_internal_alert"]
DORMANT_FUNCTIONS=["forward_capture_one_way_purge_guard","lock_active_forward_owner","purge_expired_forward_capture_payloads","forward_payload_scope_ok","guard_forward_capture_insert","enable_my_forward_schedule","disable_my_forward_schedule","require_forward_worker_login","claim_due_forward_job","commit_leased_forward_job","set_my_forward_alert_policy","emit_internal_forward_alert","forward_job_alert_trigger","forward_schedule_alert_trigger","get_my_forward_dashboard","ack_my_forward_alert","purge_expired_forward_alerts"]
DORMANT_TRIGGERS=["forward_capture_payload_one_way_purge","forward_capture_insert_consent","forward_job_internal_alert","forward_schedule_internal_alert"]
ORIGINAL_SERVICE_IDS={"6c4b7967-a7f1-426b-b17b-e586704462c9","11f01b1e-ec65-44fc-b49b-5ee303f3ad1d","29fb1303-d695-4e20-b3b5-20d7dc6f64e0"}
ORIGINAL_SERVICE_NAMES={"Trade-X-Web","Trade-X-API","Postgres"}
ORIGINAL_VOLUME_IDS={"049831df-6c05-440b-8ec3-2eae19f548f7"}

def emit(tag): print("TX_STAGE1 "+tag,flush=True)
def require(ok,tag):
    if not ok: raise RuntimeError(tag)
def seconds(limit):
    remaining=min(int(deadline-time.time()),int(admitted_until-time.monotonic()))
    require(remaining>15,"DEADLINE")
    return min(limit,remaining-10)
def timeout(_signum,_frame): raise TimeoutError("DEADLINE")
def dsn(user,password,statement_ms=5000,dbname=None):
    return make_conninfo(host=host,hostaddr=selected,port=5432,dbname=dbname or os.environ["CLONE_DB"],user=user,password=password,
      sslmode="require",connect_timeout=5,options=f"-c statement_timeout={statement_ms} -c lock_timeout=5000 -c idle_in_transaction_session_timeout=10000")

EXTRA_CREDENTIALS={"CLONE_HOST","CLONE_DB","CLONE_USER","CLONE_PASSWORD"}
BINDING_KEYS=(launcher.COMMON|launcher.API_KEYS)-{"TX_STAGE1_CLONE_DATABASE_URL"} | EXTRA_CREDENTIALS | {"RAILWAY_PROJECT_ID","RAILWAY_ENVIRONMENT_ID","RAILWAY_SERVICE_ID","RAILWAY_SERVICE_NAME","RAILWAY_DEPLOYMENT_ID"}
def scope_binding(e):
    require(e.get("TX_STAGE1_PHASE")=="api-sequence","IDENTITY")
    require(e.get("RAILWAY_PROJECT_ID")==launcher.PROJ and e.get("RAILWAY_ENVIRONMENT_ID")==launcher.ENV,"IDENTITY")
    require(not e.get("RAILWAY_GIT_COMMIT_SHA"),"IDENTITY")
    require(all(k in BINDING_KEYS for k in e if k.startswith("TX_STAGE1_")),"EXTRA_SECRET_ENV")
    require(not any(launcher.BAD.search(k) and k not in (launcher.CLONE_ALLOWED|EXTRA_CREDENTIALS) for k in e),"EXTRA_SECRET_ENV")
    require("TX_STAGE1_CLONE_DATABASE_URL" not in e,"EXTRA_SECRET_ENV")
    runner_id=e.get("TX_STAGE1_EXPECTED_RUNNER_ID"); runner_name=e.get("TX_STAGE1_EXPECTED_RUNNER_NAME")
    require(bool(runner_id and runner_name) and e.get("RAILWAY_SERVICE_ID")==runner_id and e.get("RAILWAY_SERVICE_NAME")==runner_name,"RUNNER_IDENTITY")
    require(runner_id not in ORIGINAL_SERVICE_IDS and runner_name not in ORIGINAL_SERVICE_NAMES,"ORIGINAL_RUNNER_REFUSED")
    require(re.fullmatch(launcher.UUID,runner_id) is not None and re.fullmatch(launcher.UUID,e.get("RAILWAY_DEPLOYMENT_ID","")) is not None,"RUNNER_IDENTITY")
    expected_host=e.get("TX_STAGE1_EXPECTED_HOST")
    require(e.get("CLONE_HOST")==expected_host and re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}\.railway\.internal",expected_host or "") is not None and expected_host!="postgres.railway.internal","CLONE_HOST")
    require(all(re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,62}",e.get(k,"")) is not None for k in ("CLONE_USER","CLONE_DB")),"CLONE_CREDENTIALS")
    pw=e.get("CLONE_PASSWORD","")
    require(1<=len(pw)<=512 and all(33<=ord(x)<=126 for x in pw),"CLONE_CREDENTIALS")
    return tuple((k,e.get(k)) for k in sorted(BINDING_KEYS))
def clone_readback(e):
    raw=e["TX_STAGE1_CLONE_READBACK_JSON"]; expected_digest=e["TX_STAGE1_EXPECTED_CLONE_READBACK_SHA256"]
    require(re.fullmatch(r"[0-9a-f]{64}",expected_digest or "") is not None and hashlib.sha256(raw.encode()).hexdigest()==expected_digest,"READBACK_DIGEST")
    r=json.loads(raw)
    keys={"project_id","environment_id","runner_service_id","runner_service_name","database_service_id","database_service_name","database_deployment_status","volume_id","volume_name","volume_attached","volume_service_id","mount_path","private_host","observed_at_utc"}
    require(isinstance(r,dict) and set(r)==keys and raw==json.dumps(r,sort_keys=True,separators=(",",":")),"READBACK_SCHEMA")
    dbid=e.get("TX_STAGE1_EXPECTED_CLONE_DB_SERVICE_ID"); dbname=e.get("TX_STAGE1_EXPECTED_CLONE_DB_SERVICE_NAME")
    volid=e.get("TX_STAGE1_EXPECTED_CLONE_VOLUME_ID"); volname=e.get("TX_STAGE1_EXPECTED_CLONE_VOLUME_NAME")
    require(all((dbid,dbname,volid,volname)) and re.fullmatch(launcher.UUID,dbid) is not None and re.fullmatch(launcher.UUID,volid) is not None,"READBACK_EXPECTED_IDS")
    runner_id=e["TX_STAGE1_EXPECTED_RUNNER_ID"];runner_name=e["TX_STAGE1_EXPECTED_RUNNER_NAME"]
    require(dbid != runner_id and dbname != runner_name,"READBACK_DATABASE")
    require(r["project_id"]==e["RAILWAY_PROJECT_ID"] and r["environment_id"]==e["RAILWAY_ENVIRONMENT_ID"],"READBACK_SCOPE")
    require(r["runner_service_id"]==runner_id and r["runner_service_name"]==runner_name,"READBACK_RUNNER")
    require(r["database_service_id"]==dbid and r["database_service_name"]==dbname and dbid not in ORIGINAL_SERVICE_IDS and dbname not in ORIGINAL_SERVICE_NAMES,"READBACK_DATABASE")
    require(r["database_deployment_status"] in {"SUCCESS","ACTIVE","RUNNING"},"READBACK_DATABASE_NOT_READY")
    require(r["volume_id"]==volid and r["volume_name"]==volname and volid not in ORIGINAL_VOLUME_IDS and r["volume_attached"] is True and r["volume_service_id"]==dbid and r["mount_path"]=="/var/lib/postgresql/data","READBACK_VOLUME")
    require(r["private_host"]==e["CLONE_HOST"],"READBACK_HOST")
    return r
def resolve_private(host):
    addrs={ipaddress.ip_address(x[4][0]) for x in socket.getaddrinfo(host,5432,0,socket.SOCK_STREAM)}
    require(bool(addrs) and all(a.is_private and not a.is_loopback and not a.is_unspecified and not a.is_link_local and not a.is_multicast for a in addrs),"CLONE_DNS")
    return frozenset(addrs)
def setup():
    global deadline,host,selected,admin,baseenv,admitted,admitted_at,admitted_until,pinned_dns
    require(admitted is None,"IDENTITY")
    e=os.environ
    # BOTH provider readbacks must be fresh when this single immutable runner boots.
    # This check is not reset or extended on later phases or a process restart.
    binding=scope_binding(e)
    launcher.verify_image_readback(e)
    launcher.verify_manifest(e,"api-sequence")
    r=clone_readback(e)
    require(-30 <= launcher.utc_age(r["observed_at_utc"]) <= 300,"READBACK_STALE")
    deadline=int(e["TX_STAGE1_DEADLINE_UTC"])
    require(15 < deadline-time.time() <= 7200,"DEADLINE")
    require(all(launcher.PINS.get(k)==v for k,v in phase_map.items()),"IDENTITY")
    host=e["CLONE_HOST"]
    pinned_dns=resolve_private(host)
    selected=str(sorted(pinned_dns,key=lambda a:(a.version!=6,int(a)))[0])
    baseenv={k:e[k] for k in ("PATH","HOME","LANG","LC_ALL","VIRTUAL_ENV","LD_LIBRARY_PATH") if k in e}
    admitted_at=time.monotonic();admitted_until=admitted_at+min(1200,deadline-time.time())
    admitted=binding
    signal.signal(signal.SIGALRM,timeout);signal.alarm(seconds(1200))
    admin=dsn(e["CLONE_USER"],e["CLONE_PASSWORD"])
def db_identity(c,expected_db=None):
    row=c.execute("""SELECT host(inet_server_addr()),current_user,current_database(),
     current_setting('server_version_num')::integer,
     (SELECT system_identifier::text FROM pg_control_system()),
     pg_postmaster_start_time(),(SELECT oid::text FROM pg_database WHERE datname=current_database()),pg_backend_pid()""").fetchone()
    addr,user,dbname,version,system_id,started,dboid,pid=row
    require(ipaddress.ip_address(addr)==ipaddress.ip_address(selected) and user==os.environ["CLONE_USER"] and dbname==(expected_db or os.environ["CLONE_DB"]) and version==180007 and bool(system_id and started and dboid and pid),"CLONE_TARGET")
    return (user,version,system_id,started,dboid,pid,dbname)
def connect(info,expected_db=None):
    c=psycopg.connect(info)
    try:
        db_identity(c,expected_db)
        c.commit()
        return c
    except BaseException:
        c.close();raise
def check_held(db):
    require(db is held_session and held_identity is not None and db_identity(db)==held_identity,"CLONE_CONTINUITY")
    db.commit()
def phase_work(stage):
    require(stage in PHASES and phase_map[stage]==launcher.PINS[stage],"IDENTITY")
    path=ROOT/PHASE_DIR[stage]
    require((path/"app").is_dir() and (path/"migrations").is_dir(),"LOCAL_MIGRATIONS")
    return path
def phase_guard(db,stage,*,check_postgres=False):
    # A monotonic, in-process continuity gate; no externally injectable mode bypass.
    # Immutable initial readback timestamps remain unchanged and BOTH are bound.
    require(admitted is not None and 0<=time.monotonic()-admitted_at<=1200,"DEADLINE")
    seconds(1200)
    e=os.environ
    require(scope_binding(e)==admitted,"READBACK_BINDING")
    launcher.image_readback(e);clone_readback(e)
    launcher.verify_manifest(e,"api-sequence")
    phase_work(stage)
    require(resolve_private(host)==pinned_dns and ipaddress.ip_address(selected) in pinned_dns,"CLONE_DNS")
    check_held(db)
    if check_postgres:
        with connect(dsn(e["CLONE_USER"],e["CLONE_PASSWORD"],dbname="postgres"),"postgres") as postgres_db:
            pi=db_identity(postgres_db,"postgres")
            require(pi[:4]==held_identity[:4] and cluster_dormant(postgres_db),"CLUSTER_DORMANT")

def cluster_dormant(c):
    # Metadata only. Refuse configured cron, logical subscriptions/slots or archiving.
    return c.execute("""
      SELECT current_setting('server_version_num')::integer=180007
       AND current_setting('archive_mode')='off'
       AND NOT EXISTS (SELECT 1 FROM pg_subscription)
       AND NOT EXISTS (SELECT 1 FROM pg_replication_slots WHERE slot_type='logical')
       AND NOT EXISTS (SELECT 1 FROM pg_extension WHERE extname='pg_cron')
       AND coalesce(current_setting('cron.database_name',true),'') IN ('','postgres',current_database())
    """).fetchone()[0]
def dormant(c):
    ok=c.execute("""
      SELECT
       NOT EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='trade_x' AND c.relname=ANY(%s))
       AND NOT EXISTS (SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='trade_x' AND p.proname=ANY(%s))
       AND NOT EXISTS (SELECT 1 FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='trade_x' AND NOT t.tgisinternal AND t.tgname=ANY(%s))
       AND NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='trade_x_forward_worker')
    """,(DORMANT_TABLES,DORMANT_FUNCTIONS,DORMANT_TRIGGERS)).fetchone()[0]
    return ok

def scram(password):
    enc=lambda b:base64.b64encode(b).decode("ascii")
    salt=secrets.token_bytes(16)
    salted=hashlib.pbkdf2_hmac("sha256",password.encode("ascii"),salt,4096)
    stored=hashlib.sha256(hmac.digest(salted,b"Client Key","sha256")).digest()
    server=hmac.digest(salted,b"Server Key","sha256")
    return f"SCRAM-SHA-256$4096:{enc(salt)}${enc(stored)}:{enc(server)}"
def role_name(kind):
    return "tx_stage1_"+kind+"_"+secrets.token_hex(8)
roles=[]
def create_role(c,kind):
    name,pw=role_name(kind),secrets.token_urlsafe(32)
    expiry=dt.datetime.fromtimestamp(deadline,dt.timezone.utc).isoformat()
    c.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {} VALID UNTIL {} NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS").format(sql.Identifier(name),sql.Literal(scram(pw)),sql.Literal(expiry)))
    roles.append(name)
    if kind=="run":
      c.execute(sql.SQL("GRANT trade_x_app_runtime TO {} WITH INHERIT TRUE, SET FALSE, ADMIN FALSE").format(sql.Identifier(name)))
    else:
      c.execute(sql.SQL("GRANT trade_x_app_migrator TO {} WITH INHERIT FALSE, SET TRUE, ADMIN FALSE").format(sql.Identifier(name)))
    return dsn(name,pw,45000 if kind=="mig" else 5000)
def history(c,expected):
    rows=c.execute("SELECT version, checksum, execution_state FROM trade_x.schema_migration_history ORDER BY version").fetchall()
    require([r[0] for r in rows]==expected and all(r[2]=="applied" for r in rows),"HISTORY_VERSIONS")
    # Exact migration_files rule from app/migrate.py, identical on both pinned refs.
    pattern=re.compile(r"^(?!0000)([0-9]{4}_[a-z0-9_]+)\.sql$")
    local={match.group(1):hashlib.sha256(path.read_bytes()).digest()
           for path in sorted((phase_work(phase)/"migrations").glob("*.sql"))
           if (match:=pattern.fullmatch(path.name))}
    require(list(local)==(versions_old+versions_new if phase=="candidate" else versions_old),"LOCAL_MIGRATIONS")
    pinned={v:bytes.fromhex(h) for v,h in CANDIDATE_MIGRATION_SHA256.items()}
    require(phase!="candidate" or all(local.get(v)==sha for v,sha in pinned.items()),"LOCAL_CANDIDATE_CHECKSUM")
    expected_hashes=dict(local)
    expected_hashes.update(pinned)
    require(all(v in expected_hashes and bytes(sha)==expected_hashes[v] for v,sha,state in rows),"HISTORY_CHECKSUM")
    require(dormant(c),"DORMANT")
    return rows
def app_health(runtime):
    env={**baseenv,"TX_DATABASE_URL":runtime}
    proc=subprocess.Popen([sys.executable,"-m","uvicorn","app.main:app","--host","127.0.0.1","--port","8187","--no-access-log","--log-level","warning"],env=env,cwd=phase_work(phase),stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    def fetch(path):
      try:
        with opener.open("http://127.0.0.1:8187"+path,timeout=2) as res:return res.status,json.loads(res.read(4096))
      except urllib.error.HTTPError as ex:return ex.code,None
    try:
      expires=time.monotonic()+seconds(30)
      while time.monotonic()<expires:
        require(proc.poll() is None,"API_START")
        try:
          if fetch("/health")== (200,{"status":"ok"}):break
        except (urllib.error.URLError,TimeoutError):pass
        time.sleep(.5)
      else:raise RuntimeError("API_HEALTH")
      require(fetch("/health/ready")== (200,{"status":"ready"}),"API_READY")
      require(fetch("/api/v1/me/strategies")[0]==401,"ANON_FAIL_CLOSED")
    finally:
      proc.terminate()
      try:proc.wait(timeout=5)
      except subprocess.TimeoutExpired:proc.kill();proc.wait(timeout=3)
    emit("HTTP_HEALTH_READY_ANON_PASS")
def migrate(migrator,expected):
    require(phase=="candidate","OLD_MIGRATOR_BLOCKED")
    p=subprocess.run([sys.executable,"-m","app.migrate"],env={**baseenv,"TX_MIGRATOR_DATABASE_URL":migrator},
      cwd=phase_work(phase),stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=seconds(300),text=True)
    if p.returncode!=0:
      m=re.fullmatch(r"migration ([0-9]{4}_[a-z0-9_]+) failed \(SQLSTATE ([A-Z0-9]{5})\)\n?",p.stderr)
      if m and m.group(1) in versions_old+versions_new: emit("MIGRATION_SQLSTATE "+m.group(1)+" "+m.group(2))
    require(p.returncode==0 and not p.stderr and p.stdout.splitlines()==expected,"MIGRATION_RESULT")
def cleanup_roles(db):
    if not roles:return
    try:
      # No reconnect after an identity/transport failure, even for cleanup.
      check_held(db)
      with db.transaction():
        for name in roles:
          require(re.fullmatch(r"tx_stage1_(run|mig)_[0-9a-f]{16}",name) is not None,"TEMP_ROLE_NAME")
          db.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(name)))
      roles.clear()
      emit("TEMP_ROLES_DROPPED")
    except BaseException:
      emit("TEMP_ROLE_CLEANUP_FAIL")
      raise RuntimeError("TEMP_ROLE_CLEANUP_FAIL") from None
def run_phase(db,stage,previous_rows):
    global phase
    require(stage in PHASES and phase==stage,"PHASE_ORDER")
    require(not roles,"PHASE_ROLES_REMAIN")
    phase_guard(db,stage,check_postgres=True)
    emit("PHASE_START "+stage)
    try:
      with db.transaction():
        require(cluster_dormant(db),"CLUSTER_DORMANT")
        before=history(db,versions_old if stage!="rollback" else versions_old+versions_new)
        if previous_rows is not None:require(before==previous_rows,"IMMUTABLE_HISTORY")
        runtime=create_role(db,"run")
        migrator=create_role(db,"mig") if stage=="candidate" else None
      emit("CLONE_HISTORY_AND_PRIVILEGE_SETUP_PASS")
      after=before
      if stage=="candidate":
        phase_guard(db,stage)
        migrate(migrator,["applied "+v for v in versions_new])
        phase_guard(db,stage)
        with db.transaction():
          after=history(db,versions_old+versions_new)
          require(after[:len(before)]==before,"IMMUTABLE_HISTORY")
        migrate(migrator,["migrations already current"])
        phase_guard(db,stage)
        with db.transaction():
          require(history(db,versions_old+versions_new)==after,"IMMUTABLE_HISTORY")
        emit("NORMAL_7_MIGRATIONS_AND_NOOP_PASS")
      phase_guard(db,stage)
      app_health(runtime)
      phase_guard(db,stage)
      with db.transaction():
        require(history(db,versions_old if stage=="baseline" else versions_old+versions_new)==after,"IMMUTABLE_HISTORY")
    finally:
      cleanup_roles(db)
    emit("PHASE_PASS "+stage)
    return after
SAFE_FAILURES={"CLONE_DNS","CLONE_TARGET","HISTORY_VERSIONS","LOCAL_MIGRATIONS","HISTORY_CHECKSUM","DORMANT","DEADLINE","API_START","API_HEALTH","API_READY","ANON_FAIL_CLOSED","MIGRATION_RESULT","IMMUTABLE_HISTORY","LOCAL_CANDIDATE_CHECKSUM","OLD_MIGRATOR_BLOCKED","CLUSTER_DORMANT","READBACK_BINDING","CLONE_CONTINUITY","PHASE_ORDER","PHASE_ROLES_REMAIN","TEMP_ROLE_CLEANUP_FAIL","CLONE_LOCK"}
def main():
    global phase,held_session,held_identity
    try:
      setup()
    except BaseException:
      emit("REFUSED_SETUP")
      signal.alarm(0)
      return 2
    try:
      # One admin application-DB connection remains open for all phases.
      # Never substitute a second connection if it disconnects or changes identity.
      with connect(admin) as db:
        held_session=db
        held_identity=db_identity(db);db.commit()
        lock=int.from_bytes(hashlib.sha256(("tx-stage1-sequence:"+os.environ["TX_STAGE1_EXPECTED_CLONE_DB_SERVICE_ID"]+":"+os.environ["TX_STAGE1_EXPECTED_CLONE_VOLUME_ID"]).encode()).digest()[:8],"big",signed=True)
        require(db.execute("SELECT pg_try_advisory_lock(%s::bigint)",(lock,)).fetchone()[0] is True,"CLONE_LOCK")
        db.commit()
        row_snapshot=None
        for stage in PHASES:
          phase=stage
          row_snapshot=run_phase(db,stage,row_snapshot)
        require(not roles and phase=="rollback","PHASE_ORDER")
        check_held(db)
      emit("API_SEQUENCE_PASS")
      return 0
    except BaseException as e:
      # No exception data/SQL/DSN/headers or arbitrary text in logs.
      tag=e.args[0] if isinstance(e,RuntimeError) and e.args and isinstance(e.args[0],str) and e.args[0] in SAFE_FAILURES else type(e).__name__
      emit("PHASE_FAIL "+tag)
      return 3 if tag=="TEMP_ROLE_CLEANUP_FAIL" else 1
    finally:
      signal.alarm(0);held_session=None;held_identity=None
if __name__=="__main__":
    if len(sys.argv)!=1:
        emit("REFUSED_SETUP");sys.exit(2)
    sys.exit(main())
