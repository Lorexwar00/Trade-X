"""TX Stage2 production migration ONLY. Exact reviewed release; no network except
the original private PostgreSQL endpoint. Secret-free build. Not a general tool."""
import ast,base64,datetime as dt,hashlib,hmac,ipaddress,json,os,re,secrets,signal,socket,sys,time
from pathlib import Path

ROOT=Path("/opt/tx")
SOURCE=ROOT/"api-new"
CANDIDATE="874c690184dcc3c904c4626611a4f08705949b7b"
BASE_IMAGE="ghcr.io/lorexwar00/trade-x-stage1-20261226@sha256:eaf5edca85b4497615317398ade091e45df024492771952e27abc90eee1f4942"
BASE_MANIFEST="25ae2a5ce41c9ec281d5311b8c595b5e67ed749d44054c50a623615b055b040f"
PACKAGE="ghcr.io/lorexwar00/trade-x-stage1-20261226"
PROJECT="434527d0-f951-4c77-b9f8-42c4b16b8143"
ENVIRONMENT="90352698-be0d-41c9-b0a8-d59016540a60"
PG_SERVICE="29fb1303-d695-4e20-b3b5-20d7dc6f64e0"
PG_DEPLOY="cd5d005b-448e-4c8d-9d60-52104251a015"
PG_VOLUME="049831df-6c05-440b-8ec3-2eae19f548f7"
PG_VOLUME_INSTANCE="3397c73f-54c7-4542-b6a2-fd7ce554a5d3"
ORIGINALS={PG_SERVICE,"6c4b7967-a7f1-426b-b17b-e586704462c9","11f01b1e-ec65-44fc-b49b-5ee303f3ad1d"}
OLD_API="2d3bdd06-7223-4362-8f06-8eaebf6f97be"
OLD_WEB="5dbac9df-ef16-40f5-86b3-54e7dab85e80"
HOST="postgres.railway.internal"
PORT=5432
ADMIN_USER="postgres"
APP_DB="trade_x_test"
MAINTENANCE_DB="postgres"
UUID=r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"
SHA=r"[0-9a-f]{64}"
LOCK=0x54584445564D4947
OUTER=int.from_bytes(hashlib.sha256(("tx-stage2:"+PG_SERVICE+":"+PG_VOLUME).encode()).digest()[:8],"big",signed=True)
OLD={
 "0001_foundation":"14d4bb935cbc14ace0e239a8b2c68cc2ed439a1e274dcb64da732244e7340d12",
 "0002_strategy_lab":"6824eeca1d6c5053ae1c6fabb5a71668a4737a3443e073790a4ffc609eca170e",
 "0003_strategy_summary_paging":"876d733f8fb709c16b6e4af83301541a4f8c8d4bc0d551af8aeade933bf85fcd",
 "0004_strategy_run_history":"44d68efa87663c7da3f71425c1fceb38b3271ff4d8488f669325a6efcaab4b4d",
 "0005_strategy_read_pages":"6316af4553529197644df8422746ea4a9704f56b03abd333f0b255c9b6ae2e85",
 "0006_strategy_read_details":"733d12c10dbce218f2fe02bbc4ea8735a969bd5c206e68c753d8cd8977bb8666",
 "0007_resolve_active_session_owner":"fd0a370cf17d1b714610557daed9c7019ca2f341c3add363092019bbfc4a02d8",
 "0008_forward_checkpoints":"96d7e5fd48a7af1ababf79b3a59be5036f11b3ebe45165e7f7627c869f7c38ea",
 "0009_google_oidc_sessions":"920ddb30a86f8a7a8e66018b1c65101a959667dbe1f743a35b022961bc7a9a1b",
}
NEW={
 "0011_strategy_archive":"d6c53ac3a2d139990b00cfa27545fcdc21695464ef74f7b7e18cac4259225931",
 "0012_user_watchlist":"3a48634e681d42440ac9d4e481c6433fa41e94e4e5c44a5fd4f149600c09d448",
 "0014_strategy_rename":"2b8a366ea9254664ee406c289eabd1e269f8b466c1b2280f5bb262450261f462",
 "0015_derived_research_history":"8172e44024f2484c2146eabd43a1dfe0debec9cd8b360ba6711b88fa6a4ff1e8",
 "0016_derived_research_disposition":"a34510f2447da4afd7cf48a3f8f9e0e54a72ee603743017470ed29401c317285",
 "0017_derived_portfolio_history":"a6b1785c6069e44e97170a7bfbdee05334288565f6eaa2d9248ce068fbe040c2",
 "0018_strategy_run_disposition":"f4af1b7ae6ac804087fb77f6cd9cd2ee4724e0d4f758462bbdafa527c48bb7c4",
}
ALL={**OLD,**NEW}
FILES={
 "app/migrate.py":"f47812eb57f82c73b61096bb88c233fed23353acc9f5121a1df6e856b1cfad55",
 "app/database.py":"215d87db7124f1a972d6777f139b6956e3e8ddb78612a7dd8be386b105df580e",
 "requirements.lock":"bc65a7b64d87d61562cb2d377cad118b9b578fe7bf2baab14e1b74c1e0bbc5f0",
}
DORMANT_TABLES=["forward_capture_grant","forward_capture_snapshot","forward_schedule","forward_job","forward_alert_policy","forward_internal_alert"]
DORMANT_FUNCTIONS=["forward_capture_one_way_purge_guard","lock_active_forward_owner","purge_expired_forward_capture_payloads","forward_payload_scope_ok","guard_forward_capture_insert","enable_my_forward_schedule","disable_my_forward_schedule","require_forward_worker_login","claim_due_forward_job","commit_leased_forward_job","set_my_forward_alert_policy","emit_internal_forward_alert","forward_job_alert_trigger","forward_schedule_alert_trigger","get_my_forward_dashboard","ack_my_forward_alert","purge_expired_forward_alerts"]
DORMANT_TRIGGERS=["forward_capture_payload_one_way_purge","forward_capture_insert_consent","forward_job_internal_alert","forward_schedule_internal_alert"]
NEW_TABLES=["user_watchlist_state","user_watchlist_revision","research_holdout_registration","derived_research_record","derived_research_disposition","portfolio_research_record","portfolio_research_disposition","strategy_run_disposition"]
PG_FIELDS={"TX_RELEASE_PG_HOST","TX_RELEASE_PG_PORT","TX_RELEASE_PG_USER","TX_RELEASE_PG_DATABASE","TX_RELEASE_PG_PASSWORD"}
CORE={"TX_RELEASE_EXPECTED_RUNNER_ID","TX_RELEASE_EXPECTED_RUNNER_NAME","TX_RELEASE_EXPECTED_IMAGE_REF","TX_RELEASE_READBACK_JSON","TX_RELEASE_READBACK_SHA256","TX_RELEASE_DEADLINE_UTC"}
ALLOWED=CORE|PG_FIELDS
READBACK_KEYS={"project_id","environment_id","runner_id","runner_name","source_image","candidate_sha","wrapper_sha256","database_service_id","database_service_name","database_deployment_id","database_deployment_status","database_volume_id","database_volume_name","database_volume_attached","database_volume_service_id","database_mount_path","database_private_host","database_private_port","database_user","database_name","database_public_access","old_api_deployment_id","old_web_deployment_id","originals_staged_changes","backup_id","backup_created_at_utc","backup_size_mb","backup_service_id","backup_volume_instance_id","observed_at_utc","deadline_utc"}
BAD=re.compile(r"(?:CLONE|DATABASE|(?:^|_)DB(?:_|$)|POSTGRES|PGHOST|PGPASSWORD|MIGRATOR|OAUTH|GOOGLE|ALPACA|MARKET|FEED|STRIPE|REVENUECAT|API[_-]?KEY|SECRET|TOKEN|PASSWORD|CREDENTIAL|PRIVATE[_-]?KEY)",re.I)
SAFE={"SOURCE","SCOPE","READBACK","STALE","DEADLINE","AUTH_HOST","AUTH_PORT","AUTH_USER","AUTH_DATABASE","AUTH_PASSWORD_SHAPE","DNS","IDENTITY","DB_DORMANT","HISTORY","ROLE","OUTER_LOCK","MIGRATION_LOCK","READINESS","NOOP","CLEANUP","PARTIAL_REFUSED","MIGRATION_SQL","INTERNAL"}
class Refused(RuntimeError): pass
def need(test,tag):
    if not test:raise Refused(tag)
def emit(tag):
    print("TX_RELEASE "+tag,flush=True)
def digest(b):return hashlib.sha256(b).hexdigest()
def compact(v):return json.dumps(v,sort_keys=True,separators=(",",":"))
def utc(s):
    v=dt.datetime.fromisoformat(s.replace("Z","+00:00"))
    need(v.tzinfo is not None,"READBACK")
    return v.timestamp()
def pin_check(source=SOURCE,manifest=ROOT/"manifest.json"):
    b=manifest.read_bytes()
    need(digest(b)==BASE_MANIFEST and json.loads(b)["phase_pins"]["candidate"]==CANDIDATE,"SOURCE")
    need(list(ALL)==sorted(ALL) and len(OLD)==9 and len(NEW)==7,"SOURCE")
    pattern=re.compile(r"^(?!0000)([0-9]{4}_[a-z0-9_]+)\.sql$")
    found={m.group(1):p for p in sorted((source/"migrations").glob("*.sql")) if (m:=pattern.fullmatch(p.name))}
    need(list(found)==list(ALL),"SOURCE")
    for v,p in found.items():need(not p.is_symlink() and digest(p.read_bytes())==ALL[v],"SOURCE")
    for p,h in FILES.items():need(not (source/p).is_symlink() and digest((source/p).read_bytes())==h,"SOURCE")
    return found
def admission(e,now):
    need(e.get("RAILWAY_PROJECT_ID")==PROJECT and e.get("RAILWAY_ENVIRONMENT_ID")==ENVIRONMENT and not e.get("RAILWAY_GIT_COMMIT_SHA") and not e.get("RAILWAY_PUBLIC_DOMAIN"),"SCOPE")
    supplied={k for k in e if k.startswith("TX_")}
    need(CORE<=supplied<=ALLOWED and not any(BAD.search(k) and k not in ALLOWED for k in e) and not any(k.startswith("PG") for k in e),"SCOPE")
    rid=e["TX_RELEASE_EXPECTED_RUNNER_ID"]; name=e["TX_RELEASE_EXPECTED_RUNNER_NAME"]
    need(re.fullmatch(UUID,rid) is not None and rid not in ORIGINALS and re.fullmatch(r"tx-stage2-release-[a-z0-9-]{1,32}",name) is not None,"SCOPE")
    need(rid==e.get("RAILWAY_SERVICE_ID") and name==e.get("RAILWAY_SERVICE_NAME") and re.fullmatch(UUID,e.get("RAILWAY_DEPLOYMENT_ID","")) is not None,"SCOPE")
    image=e["TX_RELEASE_EXPECTED_IMAGE_REF"]
    need(re.fullmatch(re.escape(PACKAGE)+r"@sha256:"+SHA,image) is not None and image!=BASE_IMAGE,"SOURCE")
    raw=e["TX_RELEASE_READBACK_JSON"];r=json.loads(raw)
    need(type(r) is dict and set(r)==READBACK_KEYS and raw==compact(r) and digest(raw.encode())==e["TX_RELEASE_READBACK_SHA256"],"READBACK")
    expected={"project_id":PROJECT,"environment_id":ENVIRONMENT,"runner_id":rid,"runner_name":name,"source_image":image,"candidate_sha":CANDIDATE,"wrapper_sha256":digest(Path(__file__).read_bytes()),"database_service_id":PG_SERVICE,"database_service_name":"Postgres","database_deployment_id":PG_DEPLOY,"database_deployment_status":"SUCCESS","database_volume_id":PG_VOLUME,"database_volume_name":"postgres-volume","database_volume_attached":True,"database_volume_service_id":PG_SERVICE,"database_mount_path":"/var/lib/postgresql/data","database_private_host":HOST,"database_private_port":PORT,"database_user":ADMIN_USER,"database_name":APP_DB,"database_public_access":False,"old_api_deployment_id":OLD_API,"old_web_deployment_id":OLD_WEB,"originals_staged_changes":0,"backup_service_id":PG_SERVICE}
    need(all(r[k]==v and type(r[k]) is type(v) for k,v in expected.items()),"READBACK")
    need(re.fullmatch(UUID,r["backup_id"]) is not None and r["backup_volume_instance_id"]==PG_VOLUME_INSTANCE and type(r["backup_size_mb"]) is int and 0<r["backup_size_mb"]<=2048,"READBACK")
    observed=utc(r["observed_at_utc"]); backup=utc(r["backup_created_at_utc"])
    need(-30<=now-observed<=300 and 0<=observed-backup<=900,"STALE")
    deadline=int(e["TX_RELEASE_DEADLINE_UTC"])
    need(r["deadline_utc"]==deadline and type(r["deadline_utc"]) is int and 45<deadline-now<=1200 and deadline-observed<=1200,"DEADLINE")
    # provider readback is root-produced from actual service/volume and backup list,
    # never by the container; no timestamps are restamped.
    return r,deadline
def parse_fields(e):
    # Native private Railway references, each checked against the exact observed
    # original provider identity. Never parse/join an unescaped credential URI.
    need(e.get("TX_RELEASE_PG_HOST")==HOST,"AUTH_HOST")
    need(e.get("TX_RELEASE_PG_PORT")==str(PORT),"AUTH_PORT")
    need(e.get("TX_RELEASE_PG_USER")==ADMIN_USER,"AUTH_USER")
    need(e.get("TX_RELEASE_PG_DATABASE")==APP_DB,"AUTH_DATABASE")
    pw=e.get("TX_RELEASE_PG_PASSWORD")
    need(isinstance(pw,str) and 1<=len(pw)<=512 and all(32<=ord(x)<=126 for x in pw)
         and re.fullmatch(r"\$\{\{[^{}]+\}\}",pw) is None,"AUTH_PASSWORD_SHAPE")
    return pw
def addresses():
    aset={ipaddress.ip_address(x[4][0]) for x in socket.getaddrinfo(HOST,PORT,0,socket.SOCK_STREAM)}
    need(bool(aset) and all(a.is_private and not a.is_loopback and not a.is_unspecified and not a.is_link_local and not a.is_multicast for a in aset),"DNS")
    return aset
def alarm(_sig,_frame):raise Refused("DEADLINE")
def scram(password):
    enc=lambda b:base64.b64encode(b).decode("ascii")
    salt=secrets.token_bytes(16); salted=hashlib.pbkdf2_hmac("sha256",password.encode(),salt,4096)
    return f"SCRAM-SHA-256$4096:{enc(salt)}${enc(hashlib.sha256(hmac.digest(salted,b'Client Key','sha256')).digest())}:{enc(hmac.digest(salted,b'Server Key','sha256'))}"
def history(c,expected):
    rows=c.execute("SELECT version,checksum,execution_state,applied_at,applied_by,duration_ms,failure_code FROM trade_x.schema_migration_history ORDER BY version").fetchall()
    need([r[0] for r in rows]==list(expected) and all(r[2]=="applied" and bytes(r[1]).hex()==ALL[r[0]] for r in rows),"HISTORY")
    return rows
def dormant(c):
    return c.execute("""SELECT
       current_setting('server_version_num')::integer=180007
       AND current_setting('archive_mode')='off'
       AND NOT EXISTS (SELECT 1 FROM pg_subscription)
       AND NOT EXISTS (SELECT 1 FROM pg_replication_slots WHERE slot_type='logical')
       AND NOT EXISTS (SELECT 1 FROM pg_extension WHERE extname='pg_cron')
       AND coalesce(current_setting('cron.database_name',true),'') IN ('','postgres',current_database())
       AND NOT EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='trade_x' AND c.relname=ANY(%s))
       AND NOT EXISTS (SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='trade_x' AND p.proname=ANY(%s))
       AND NOT EXISTS (SELECT 1 FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='trade_x' AND NOT t.tgisinternal AND t.tgname=ANY(%s))
       AND NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='trade_x_forward_worker')""",(DORMANT_TABLES,DORMANT_FUNCTIONS,DORMANT_TRIGGERS)).fetchone()[0] is True
def role_snapshot(c,excluded=""):
    # Cluster-wide role metadata only; never pg_authid, credential hashes or tenant rows.
    a=c.execute("""SELECT rolname,rolsuper,rolinherit,rolcreaterole,rolcreatedb,rolcanlogin,rolreplication,rolconnlimit,rolvaliduntil,rolbypassrls
      FROM pg_roles WHERE rolname<>%s ORDER BY rolname""",(excluded,)).fetchall()
    b=c.execute("""SELECT r.rolname,m.rolname,g.rolname,a.admin_option,a.inherit_option,a.set_option
      FROM pg_auth_members a JOIN pg_roles r ON r.oid=a.roleid JOIN pg_roles m ON m.oid=a.member JOIN pg_roles g ON g.oid=a.grantor
      WHERE %s NOT IN (r.rolname,m.rolname,g.rolname) ORDER BY 1,2,3""",(excluded,)).fetchall()
    return a,b
def runtime_roles(c):
    names=c.execute("""SELECT rolname FROM pg_roles WHERE rolcanlogin AND NOT rolsuper
      AND pg_has_role(oid,'trade_x_app_runtime','MEMBER') ORDER BY rolname""").fetchall()
    need(bool(names),"ROLE")
    for (name,) in names:
        need(c.execute("""SELECT NOT rolcreaterole AND NOT rolcreatedb AND NOT rolreplication AND NOT rolbypassrls
         AND pg_has_role(oid,'trade_x_app_runtime','USAGE')
         AND NOT pg_has_role(oid,'trade_x_app_migrator','MEMBER')
         AND NOT pg_has_role(oid,'trade_x_schema_owner','MEMBER')
         AND NOT pg_has_role(oid,'trade_x_identity_function_owner','MEMBER')
         AND NOT pg_has_role(oid,'trade_x_foundation_function_owner','MEMBER')
         FROM pg_roles WHERE rolname=%s""",(name,)).fetchone()[0] is True,"ROLE")
    return names
def readiness_sql(source=SOURCE):
    # Derive the exact reviewed candidate provider readiness catalog query, without
    # importing app code or connecting as the existing runtime login. Replace only
    # SQL current_user/session_user with supplied role; actual login tested separately.
    tree=ast.parse((source/"app/database.py").read_text())
    constants=[ast.literal_eval(n.value) for n in tree.body if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=="_RUNTIME_READINESS_FUNCTIONS" for t in n.targets)]
    funcs=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=="runtime_database_ready"]
    need(len(constants)==len(funcs)==1 and len(constants[0])==27,"SOURCE")
    queries=[n.value for n in ast.walk(funcs[0]) if isinstance(n,ast.Constant) and isinstance(n.value,str) and "AS ready" in n.value and "FROM unnest" in n.value]
    need(len(queries)==1 and queries[0].strip().startswith("SELECT") and queries[0].count("%s")==1,"SOURCE")
    return "WITH principal AS (SELECT %s::name AS target) "+re.sub(r"\b(?:current_user|session_user)\b","(SELECT target FROM principal)",queries[0]),list(constants[0])
def check_ready(c,names,query,signatures):
    for (role,) in names:
        need(c.execute(query,(role,signatures)).fetchone()[0] is True,"READINESS")
        need(c.execute("""SELECT count(*)=%s AND bool_and(NOT has_table_privilege(%s,c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
        AND NOT has_any_column_privilege(%s,c.oid,'SELECT,INSERT,UPDATE,REFERENCES'))
        FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='trade_x' AND c.relname=ANY(%s)""",(len(NEW_TABLES),role,role,NEW_TABLES)).fetchone()[0] is True,"READINESS")
def identity(c,ip,user,dbname,*,admin):
    q="""SELECT host(inet_server_addr()),current_user,session_user,current_database(),
     current_setting('server_version_num')::integer,pg_postmaster_start_time(),(SELECT oid::text FROM pg_database WHERE datname=current_database()),pg_backend_pid()"""
    if admin:q+=",(SELECT system_identifier::text FROM pg_control_system())"
    row=c.execute(q).fetchone()
    need(ipaddress.ip_address(row[0])==ipaddress.ip_address(ip) and row[1]==row[2]==user and row[3]==dbname and row[4]==180007 and all(row[5:]),"IDENTITY")
    return row
def migrate_sequence(admin,mig,psycopg,guard,time_left,paths,before,role_name):
    mutations=[]
    # Mirrors exact reviewed apply_migrations() transaction semantics: SET LOCAL
    # ROLE, xact lock, verify checksums/state, set checksum, simple-query SQL.
    # Diff: fixed expected history prefix, session lock, no implicit arbitrary files.
    expected=dict(OLD)
    for version,wanted in NEW.items():
        guard();need(time_left()>60,"DEADLINE");need(history(admin,expected)[:len(before)]==before,"HISTORY")
        b=paths[version].read_bytes();need(digest(b)==wanted,"SOURCE")
        try:
            with mig.transaction():
                mig.execute("SET LOCAL ROLE trade_x_schema_owner")
                mig.execute("SELECT pg_advisory_xact_lock(%s::bigint)",(LOCK,))
                need(history(mig,expected)[:len(before)]==before,"HISTORY")
                mig.execute("SELECT set_config('trade_x.migration_checksum',%s,true)",(wanted,))
                psycopg.ClientCursor(mig).execute(b.decode("utf-8"))
        except psycopg.Error as exc:
            code=exc.sqlstate
            if isinstance(code,str) and re.fullmatch(r"[A-Z0-9]{5}",code):emit("MIGRATION_SQLSTATE "+version+" "+code)
            raise Refused("MIGRATION_SQL") from None
        expected[version]=wanted;mutations.append(version)
        guard();current=history(admin,expected);need(current[:len(before)]==before and all(row[4]==role_name for row in current[len(before):]),"HISTORY")
        emit("APPLIED "+version)
    guard();after=history(admin,ALL);need(after[:len(before)]==before and mutations==list(NEW),"HISTORY")
    # Exact no-op replay: same transaction entry and history/checksum gate for
    # each reviewed normal migration; zero SQL-body executions on existing rows.
    for version in ALL:
        guard()
        with mig.transaction():
            mig.execute("SET LOCAL ROLE trade_x_schema_owner")
            mig.execute("SELECT pg_advisory_xact_lock(%s::bigint)",(LOCK,))
            need(history(mig,ALL)==after and version in ALL,"NOOP")
    guard();need(history(admin,ALL)==after,"NOOP")
    return after

class TempRole:
    def __init__(self,deadline):
        self.name="tx_stage2_mig_"+secrets.token_hex(16)
        self.expiry=dt.datetime.fromtimestamp(deadline,dt.timezone.utc).isoformat()
        self.oid=None
        self.committed=False
    def safe_name(self):return re.fullmatch(r"tx_stage2_mig_[0-9a-f]{32}",self.name) is not None

def role_oid(c,record,login):
    row=c.execute("""SELECT oid::text FROM pg_roles WHERE rolname=%s AND rolcanlogin=%s
      AND NOT rolsuper AND NOT rolcreatedb AND NOT rolcreaterole AND NOT rolinherit
      AND NOT rolreplication AND NOT rolbypassrls AND rolvaliduntil=%s::timestamptz""",
      (record.name,login,record.expiry)).fetchone()
    need(row is not None and re.fullmatch(r"[0-9]+",row[0]) is not None,"ROLE")
    edges=c.execute("""SELECT r.rolname,m.rolname,a.admin_option,a.inherit_option,a.set_option
      FROM pg_auth_members a JOIN pg_roles r ON r.oid=a.roleid JOIN pg_roles m ON m.oid=a.member
      WHERE %s IN (r.rolname,m.rolname)""",(record.name,)).fetchall()
    need(edges==[("trade_x_app_migrator",record.name,False,False,True)],"ROLE")
    return row[0]

def create_temp_role(c,sql,record,secret):
    need(record.safe_name() and record.oid is None and not record.committed,"ROLE")
    need(c.execute("SELECT NOT EXISTS(SELECT 1 FROM pg_roles WHERE rolname=%s)",(record.name,)).fetchone()[0] is True,"ROLE")
    with c.transaction():
        c.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {} VALID UNTIL {} NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS").format(sql.Identifier(record.name),sql.Literal(scram(secret)),sql.Literal(record.expiry)))
        c.execute(sql.SQL("GRANT trade_x_app_migrator TO {} WITH INHERIT FALSE, SET TRUE, ADMIN FALSE").format(sql.Identifier(record.name)))
        record.oid=role_oid(c,record,True)
    # Only a successfully returned transaction context proves commit. If the
    # connection fails while commit is in flight, the record is UNCONFIRMED.
    record.committed=True

def cleanup_temp_role(c,sql,record,verify_identity):
    if not record.committed:
        if record.oid is not None:raise Refused("CLEANUP")
        return False                         # CREATE/GRANT not proven; never drop
    need(record.safe_name() and record.oid is not None,"CLEANUP")
    verify_identity()
    with c.transaction():
        need(role_oid(c,record,True)==record.oid,"CLEANUP")
        c.execute(sql.SQL("ALTER ROLE {} NOLOGIN").format(sql.Identifier(record.name)))
        need(role_oid(c,record,False)==record.oid,"CLEANUP")
        c.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(record.name)))
    return True

def emit_role_remediation(record):
    # OID and our random temporary *role identifier* are not a password. Only
    # expose this bounded metadata to authorized private operator logs on failure.
    if record.safe_name() and record.oid is not None and re.fullmatch(r"[0-9]+",record.oid):
        emit("TEMP_ROLE_REMEDIATION_REQUIRED "+record.name+" OID="+record.oid)

def run():
    # No subprocess, no ambient network/API token. Provider image pin is required;
    # Git source builds with secret-bearing vars are deliberately refused.
    if len(sys.argv)!=1:raise Refused("SCOPE")
    now=time.time(); e=dict(os.environ); r,deadline=admission(e,now)
    # Arm before DNS or DB access; shorter monotonic runtime than fixed owner window.
    until=time.monotonic()+min(600,deadline-now)
    signal.signal(signal.SIGALRM,alarm);signal.alarm(max(1,int(until-time.monotonic())))
    paths=pin_check(); query,signatures=readiness_sql()
    try:pw=parse_fields(e)
    finally:
        for k in PG_FIELDS:os.environ.pop(k,None);e.pop(k,None)
    import psycopg
    from psycopg import sql
    from psycopg.conninfo import make_conninfo
    ips=addresses(); ip=str(sorted(ips,key=lambda a:(a.version!=6,int(a)))[0])
    def info(user,secret,db=APP_DB,statement=5000):
        return make_conninfo(host=HOST,hostaddr=ip,port=PORT,dbname=db,user=user,password=secret,sslmode="require",connect_timeout=5,
            options=f"-c statement_timeout={statement} -c lock_timeout=5000 -c idle_in_transaction_session_timeout=10000")
    def time_left():return min(deadline-time.time(),until-time.monotonic())
    def within():
        need(time_left()>30,"DEADLINE");need(addresses()==ips,"DNS")
        # No arbitrary new admission; operator readback pin remains identical.
        need(all(os.environ.get(k)==v for k,v in e.items() if k.startswith("TX_RELEASE_")),"READBACK")
    need(-30<=time.time()-utc(r["observed_at_utc"])<=300,"STALE")
    within()
    admin=psycopg.connect(info(ADMIN_USER,pw),autocommit=True)
    record=None;mig=None;cleanup_fail=False;before_roles=None;admin_id=None
    try:
        admin_id=identity(admin,ip,ADMIN_USER,APP_DB,admin=True)
        need(admin.execute("SELECT rolsuper FROM pg_roles WHERE rolname=current_user").fetchone()[0] is True,"ROLE")
        def guard_admin():
            within();need(identity(admin,ip,ADMIN_USER,APP_DB,admin=True)==admin_id,"IDENTITY")
        guard_admin()
        need(admin.execute("SELECT pg_try_advisory_lock(%s::bigint)",(OUTER,)).fetchone()[0] is True,"OUTER_LOCK")
        with psycopg.connect(info(ADMIN_USER,pw,MAINTENANCE_DB),autocommit=True) as db0:
            row=identity(db0,ip,ADMIN_USER,MAINTENANCE_DB,admin=True)
            need(row[4:6]==admin_id[4:6] and row[-1]==admin_id[-1] and dormant(db0),"DB_DORMANT")
        guard_admin();need(dormant(admin),"DB_DORMANT")
        before=history(admin,OLD);before_roles=role_snapshot(admin);principals=runtime_roles(admin)
        need(admin.execute("SELECT count(*)=5 AND bool_and(NOT rolcanlogin AND NOT rolsuper) FROM pg_roles WHERE rolname=ANY(%s)",
            (["trade_x_app_runtime","trade_x_app_migrator","trade_x_schema_owner","trade_x_identity_function_owner","trade_x_foundation_function_owner"],)).fetchone()[0] is True,"ROLE")
        emit("LIVE_PREFLIGHT_PASS")
        record=TempRole(deadline); secret=secrets.token_urlsafe(32)
        guard_admin();create_temp_role(admin,sql,record,secret)
        name=record.name
        mig=psycopg.connect(info(name,secret,statement=45000),autocommit=True)
        secret=None;pw=None
        mig_id=identity(mig,ip,name,APP_DB,admin=False)
        need(mig_id[4:7]==admin_id[4:7],"IDENTITY")
        # Same key as app/migrate.py, held for all seven transactions, on the
        # very session doing migration. Blocks all other normal migrators.
        need(mig.execute("SELECT pg_try_advisory_lock(%s::bigint)",(LOCK,)).fetchone()[0] is True,"MIGRATION_LOCK")
        guard_admin();need(history(admin,OLD)==before,"PARTIAL_REFUSED")
        need(role_snapshot(admin,name)==before_roles and runtime_roles(admin)==principals,"ROLE")
        def guard():
            guard_admin();need(identity(mig,ip,name,APP_DB,admin=False)==mig_id,"IDENTITY")
            need(record.committed and role_oid(admin,record,True)==record.oid,"ROLE")
            need(dormant(admin) and role_snapshot(admin,name)==before_roles and runtime_roles(admin)==principals,"ROLE")
        after=migrate_sequence(admin,mig,psycopg,guard,time_left,paths,before,name)
        check_ready(admin,principals,query,signatures)
        guard();need(history(admin,ALL)==after,"HISTORY")
        emit("SEVEN_MIGRATIONS_NOOP_CATALOG_READINESS_PASS")
    finally:
        if mig is not None:
            try:mig.close()
            except BaseException:cleanup_fail=True
        if record is not None:
            try:
                def exact_admin_for_cleanup():
                    need(admin_id is not None and identity(admin,ip,ADMIN_USER,APP_DB,admin=True)==admin_id,"CLEANUP")
                if cleanup_temp_role(admin,sql,record,exact_admin_for_cleanup):
                    need(role_snapshot(admin)==before_roles,"CLEANUP")
                    emit("TEMP_MIGRATION_ROLE_DROPPED")
            except BaseException:
                cleanup_fail=True;emit("TEMP_ROLE_CLEANUP_FAIL");emit_role_remediation(record)
        try:admin.close()
        except BaseException:cleanup_fail=True
        if cleanup_fail:raise Refused("CLEANUP") from None
    emit("LIVE_MIGRATION_PASS")
def main():
    try:run();return 0
    except BaseException as exc:
        tag=exc.args[0] if isinstance(exc,Refused) and exc.args and exc.args[0] in SAFE else "INTERNAL"
        # No exception object, SQL, DSN, role name, IP, tenant data or arbitrary text.
        emit("REFUSED_OR_PARTIAL_STOP "+tag)
        return 2
    finally:signal.alarm(0)
if __name__=="__main__":sys.exit(main())

