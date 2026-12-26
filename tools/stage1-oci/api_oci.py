import base64, datetime as dt, hashlib, hmac, ipaddress, json, os, re, secrets, signal, socket, subprocess, sys, time, urllib.request, urllib.error
from pathlib import Path
import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo

phase=None; deadline=0; host=None; selected=None; admin=None; baseenv={}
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
    remaining=int(deadline-time.time())
    require(remaining>15,"DEADLINE")
    return min(limit,remaining-10)
def timeout(_signum,_frame): raise TimeoutError("DEADLINE")
def dsn(user,password,statement_ms=5000,dbname=None):
    return make_conninfo(host=host,hostaddr=selected,port=5432,dbname=dbname or os.environ["CLONE_DB"],user=user,password=password,
      sslmode="require",connect_timeout=5,options=f"-c statement_timeout={statement_ms} -c lock_timeout=5000 -c idle_in_transaction_session_timeout=10000")

def setup():
    global phase,deadline,host,selected,admin,baseenv
    try:
        e=os.environ
        phase=e.get("TX_STAGE1_PHASE")
        require(phase in phase_map and e.get("TX_STAGE1_ATTESTED_SOURCE_SHA")==phase_map[phase],"IDENTITY")
        require(e.get("RAILWAY_PROJECT_ID")=="434527d0-f951-4c77-b9f8-42c4b16b8143" and e.get("RAILWAY_ENVIRONMENT_ID")=="90352698-be0d-41c9-b0a8-d59016540a60","IDENTITY")
        runner_id=e.get("TX_STAGE1_EXPECTED_RUNNER_ID"); runner_name=e.get("TX_STAGE1_EXPECTED_RUNNER_NAME")
        require(bool(runner_id and runner_name) and e.get("RAILWAY_SERVICE_ID")==runner_id and e.get("RAILWAY_SERVICE_NAME")==runner_name,"RUNNER_IDENTITY")
        require(runner_id not in ORIGINAL_SERVICE_IDS and runner_name not in ORIGINAL_SERVICE_NAMES,"ORIGINAL_RUNNER_REFUSED")
        deadline=int(e.get("TX_STAGE1_DEADLINE_UTC","0"))
        require(15 < deadline-time.time() <= 7200,"DEADLINE")
        host=e.get("CLONE_HOST"); expected_host=e.get("TX_STAGE1_EXPECTED_HOST")
        require(bool(host and expected_host and host==expected_host and host.endswith(".railway.internal")),"CLONE_HOST")
        clone_keys={"CLONE_HOST","CLONE_DB","CLONE_USER","CLONE_PASSWORD","TX_STAGE1_CLONE_READBACK_JSON","TX_STAGE1_EXPECTED_CLONE_READBACK_SHA256","TX_STAGE1_EXPECTED_CLONE_DB_SERVICE_ID","TX_STAGE1_EXPECTED_CLONE_DB_SERVICE_NAME","TX_STAGE1_EXPECTED_CLONE_VOLUME_ID","TX_STAGE1_EXPECTED_CLONE_VOLUME_NAME"}
        forbidden=re.compile(r"(?:DATABASE|(?:^|_)DB(?:_|$)|POSTGRES|PGHOST|PGPASSWORD|MIGRATOR|OAUTH|GOOGLE|ALPACA|MARKET|FEED|STRIPE|REVENUECAT|API[_-]?KEY|SECRET|TOKEN|PASSWORD|CREDENTIAL|PRIVATE[_-]?KEY)",re.I)
        require(not any(k not in clone_keys and forbidden.search(k) for k in e),"EXTRA_SECRET_ENV")
        raw=e["TX_STAGE1_CLONE_READBACK_JSON"]; expected_digest=e["TX_STAGE1_EXPECTED_CLONE_READBACK_SHA256"]
        require(re.fullmatch(r"[0-9a-f]{64}",expected_digest or "") is not None and hashlib.sha256(raw.encode()).hexdigest()==expected_digest,"READBACK_DIGEST")
        r=json.loads(raw)
        keys={"project_id","environment_id","runner_service_id","runner_service_name","database_service_id","database_service_name","database_deployment_status","volume_id","volume_name","volume_attached","volume_service_id","mount_path","private_host","observed_at_utc"}
        require(isinstance(r,dict) and set(r)==keys and raw==json.dumps(r,sort_keys=True,separators=(",",":")),"READBACK_SCHEMA")
        observed=dt.datetime.fromisoformat(r["observed_at_utc"].replace("Z","+00:00"))
        require(observed.tzinfo is not None and observed.utcoffset() is not None,"READBACK_SCHEMA")
        age=(dt.datetime.now(dt.timezone.utc)-observed.astimezone(dt.timezone.utc)).total_seconds()
        require(-30 <= age <= 300,"READBACK_STALE")
        dbid=e.get("TX_STAGE1_EXPECTED_CLONE_DB_SERVICE_ID"); dbname=e.get("TX_STAGE1_EXPECTED_CLONE_DB_SERVICE_NAME")
        volid=e.get("TX_STAGE1_EXPECTED_CLONE_VOLUME_ID"); volname=e.get("TX_STAGE1_EXPECTED_CLONE_VOLUME_NAME")
        require(all((dbid,dbname,volid,volname)),"READBACK_EXPECTED_IDS")
        require(dbid != runner_id and dbname != runner_name,"READBACK_DATABASE")
        require(r["project_id"]==e["RAILWAY_PROJECT_ID"] and r["environment_id"]==e["RAILWAY_ENVIRONMENT_ID"],"READBACK_SCOPE")
        require(r["runner_service_id"]==runner_id and r["runner_service_name"]==runner_name,"READBACK_RUNNER")
        require(r["database_service_id"]==dbid and r["database_service_name"]==dbname and r["database_service_id"] not in ORIGINAL_SERVICE_IDS and r["database_service_name"] not in ORIGINAL_SERVICE_NAMES,"READBACK_DATABASE")
        require(r["database_deployment_status"] in {"SUCCESS","ACTIVE","RUNNING"},"READBACK_DATABASE_NOT_READY")
        require(r["volume_id"]==volid and r["volume_name"]==volname and r["volume_id"] not in ORIGINAL_VOLUME_IDS and r["volume_attached"] is True and r["volume_service_id"]==dbid and r["mount_path"]=="/var/lib/postgresql/data","READBACK_VOLUME")
        require(r["private_host"]==host,"READBACK_HOST")
        addrs={ipaddress.ip_address(x[4][0]) for x in socket.getaddrinfo(host,5432,0,socket.SOCK_STREAM)}
        require(bool(addrs) and all(a.is_private and not a.is_loopback and not a.is_unspecified for a in addrs),"CLONE_DNS")
        selected=str(sorted(addrs,key=lambda a:(a.version!=6,int(a)))[0])
        baseenv={k:e[k] for k in ("PATH","HOME","LANG","LC_ALL","VIRTUAL_ENV","LD_LIBRARY_PATH") if k in e}
        signal.signal(signal.SIGALRM,timeout); signal.alarm(seconds(1200))
        admin=dsn(e["CLONE_USER"],e["CLONE_PASSWORD"])
    except BaseException:
        print("TX_STAGE1 REFUSED_SETUP",flush=True)
        raise SystemExit(2)
setup()
def connect(info,expected_db=None):
    c=psycopg.connect(info)
    try:
        addr,user,dbname,version=c.execute("SELECT host(inet_server_addr()),current_user,current_database(),current_setting('server_version_num')::integer").fetchone()
        require(ipaddress.ip_address(addr)==ipaddress.ip_address(selected) and user==os.environ["CLONE_USER"] and dbname==(expected_db or os.environ["CLONE_DB"]) and version==180007,"CLONE_TARGET")
        c.commit()
        return c
    except BaseException:
        c.close(); raise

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
    from app.migrate import migration_files
    local={v:sha for v,p,sha in migration_files(Path("migrations"))}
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
    proc=subprocess.Popen([sys.executable,"-m","uvicorn","app.main:app","--host","127.0.0.1","--port","8187","--no-access-log","--log-level","warning"],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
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
      stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=seconds(300),text=True)
    if p.returncode!=0:
      m=re.fullmatch(r"migration ([0-9]{4}_[a-z0-9_]+) failed \(SQLSTATE ([A-Z0-9]{5})\)\n?",p.stderr)
      if m and m.group(1) in versions_old+versions_new: emit("MIGRATION_SQLSTATE "+m.group(1)+" "+m.group(2))
    require(p.returncode==0 and not p.stderr and p.stdout.splitlines()==expected,"MIGRATION_RESULT")
try:
    # Explicit postgres DB metadata guard in addition to the application DB; no role SQL before both.
    with connect(dsn(os.environ["CLONE_USER"],os.environ["CLONE_PASSWORD"],dbname="postgres"),"postgres") as postgres_db:
      require(cluster_dormant(postgres_db),"CLUSTER_DORMANT")
    with connect(admin) as db:
      require(cluster_dormant(db),"CLUSTER_DORMANT")
      before=history(db,versions_old if phase!="rollback" else versions_old+versions_new)
      runtime=create_role(db,"run")
      migrator=create_role(db,"mig") if phase=="candidate" else None
    emit("CLONE_HISTORY_AND_PRIVILEGE_SETUP_PASS")
    if phase=="candidate":
      migrate(migrator,["applied "+v for v in versions_new])
      with connect(admin) as db:
        after=history(db,versions_old+versions_new)
        require(after[:len(before)]==before,"IMMUTABLE_HISTORY")
      migrate(migrator,["migrations already current"])
      emit("NORMAL_7_MIGRATIONS_AND_NOOP_PASS")
    app_health(runtime)
except BaseException as e:
    # No exception text, SQL, query data, environment, passwords or connection string.
    if isinstance(e,RuntimeError) and e.args and isinstance(e.args[0],str) and e.args[0] in {"CLONE_DNS","CLONE_TARGET","HISTORY_VERSIONS","LOCAL_MIGRATIONS","HISTORY_CHECKSUM","DORMANT","DEADLINE","API_START","API_HEALTH","API_READY","ANON_FAIL_CLOSED","MIGRATION_RESULT","IMMUTABLE_HISTORY","LOCAL_CANDIDATE_CHECKSUM","OLD_MIGRATOR_BLOCKED","CLUSTER_DORMANT"}:
      emit("PHASE_FAIL "+e.args[0])
    else:emit("PHASE_FAIL "+type(e).__name__)
    sys.exit(1)
finally:
    signal.alarm(0)
    if roles:
      try:
        with connect(admin) as db:
          for name in roles:
            require(re.fullmatch(r"tx_stage1_(run|mig)_[0-9a-f]{16}",name) is not None,"TEMP_ROLE_NAME")
            db.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(name)))
        emit("TEMP_ROLES_DROPPED")
      except BaseException:
        emit("TEMP_ROLE_CLEANUP_FAIL")
        sys.exit(3)

emit("PHASE_PASS "+phase)
