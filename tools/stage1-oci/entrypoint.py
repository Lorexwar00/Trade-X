"""Private, prebuilt Stage1 OCI entrypoint. No SSH, no network except verified clone DSN in API phases."""
import datetime as dt, hashlib, json, os, re, sys, time
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT=Path("/opt/tx")
PROJ="434527d0-f951-4c77-b9f8-42c4b16b8143"
ENV="90352698-be0d-41c9-b0a8-d59016540a60"
ORIG_IDS={"6c4b7967-a7f1-426b-b17b-e586704462c9","11f01b1e-ec65-44fc-b49b-5ee303f3ad1d","29fb1303-d695-4e20-b3b5-20d7dc6f64e0"}
ORIG_NAMES={"Trade-X-Web","Trade-X-API","Postgres"}
PINS={"baseline":"2d78cf64fc5fffe7659577611a0402bd875a3427","candidate":"874c690184dcc3c904c4626611a4f08705949b7b","rollback":"2d78cf64fc5fffe7659577611a0402bd875a3427","web-old":"7bc0f7f7876464c9bc8d8e68c4c58b00452a1f63","web-new":"874c690184dcc3c904c4626611a4f08705949b7b"}
DIRS={"baseline":"api-old","candidate":"api-new","rollback":"api-old","web-old":"web-old","web-new":"web-new"}
API_SHA="f5493c99fce7ccbc0713de16b8f06f2458e0a623c6bf0200029443f2185ecdd0"
WEB_SHA="c77b77053337414c14c481ecd82159307e50a6131d522333c0aa17f6d797fa3f"
PACKAGE="ghcr.io/lorexwar00/trade-x-stage1-20261226"
UUID=r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"
SHA=r"[0-9a-f]{64}"
BAD=re.compile(r"(?:CLONE|DATABASE|(?:^|_)DB(?:_|$)|POSTGRES|PGHOST|PGPASSWORD|MIGRATOR|OAUTH|GOOGLE|ALPACA|MARKET|FEED|STRIPE|REVENUECAT|API[_-]?KEY|SECRET|TOKEN|PASSWORD|CREDENTIAL|PRIVATE[_-]?KEY)",re.I)
CLONE_ALLOWED={"TX_STAGE1_CLONE_DATABASE_URL","TX_STAGE1_CLONE_READBACK_JSON","TX_STAGE1_EXPECTED_CLONE_READBACK_SHA256","TX_STAGE1_EXPECTED_CLONE_DB_SERVICE_ID","TX_STAGE1_EXPECTED_CLONE_DB_SERVICE_NAME","TX_STAGE1_EXPECTED_CLONE_VOLUME_ID","TX_STAGE1_EXPECTED_CLONE_VOLUME_NAME"}
COMMON={"TX_STAGE1_PHASE","TX_STAGE1_DEADLINE_UTC","TX_STAGE1_EXPECTED_RUNNER_ID","TX_STAGE1_EXPECTED_RUNNER_NAME","TX_STAGE1_EXPECTED_MANIFEST_SHA256","TX_STAGE1_EXPECTED_IMAGE_REF","TX_STAGE1_IMAGE_READBACK_JSON","TX_STAGE1_IMAGE_READBACK_SHA256"}
API_KEYS=CLONE_ALLOWED|{"TX_STAGE1_EXPECTED_HOST"}
def req(ok):
    if not ok: raise ValueError("REFUSED")
def digest(b):return hashlib.sha256(b).hexdigest()
def compact(x):return json.dumps(x,sort_keys=True,separators=(",",":"))
def utc_age(s):
    t=dt.datetime.fromisoformat(s.replace("Z","+00:00"))
    req(t.tzinfo is not None and t.utcoffset() is not None)
    return (dt.datetime.now(dt.timezone.utc)-t).total_seconds()
def image_readback(e):
    raw=e["TX_STAGE1_IMAGE_READBACK_JSON"]
    req(digest(raw.encode())==e["TX_STAGE1_IMAGE_READBACK_SHA256"])
    r=json.loads(raw)
    req(set(r)=={"project_id","environment_id","runner_service_id","runner_service_name","source_image","observed_at_utc"} and raw==compact(r))
    req(r["project_id"]==PROJ and r["environment_id"]==ENV)
    req(r["runner_service_id"]==e["TX_STAGE1_EXPECTED_RUNNER_ID"]==e["RAILWAY_SERVICE_ID"] and r["runner_service_name"]==e["TX_STAGE1_EXPECTED_RUNNER_NAME"]==e["RAILWAY_SERVICE_NAME"])
    req(r["runner_service_id"] not in ORIG_IDS and r["runner_service_name"] not in ORIG_NAMES and re.fullmatch(UUID,r["runner_service_id"]) is not None)
    req(re.fullmatch(UUID,e["RAILWAY_DEPLOYMENT_ID"]) is not None)
    req(r["source_image"]==e["TX_STAGE1_EXPECTED_IMAGE_REF"] and re.fullmatch(re.escape(PACKAGE)+r"@sha256:"+SHA,r["source_image"]) is not None)
    return r
def verify_image_readback(e):
    r=image_readback(e)
    req(-30<=utc_age(r["observed_at_utc"])<=300)
    return r
def parse_clone_url(raw,host):
    req(isinstance(raw,str) and re.search(r"%(?![0-9A-Fa-f]{2})",raw) is None)
    u=urlsplit(raw)
    req(u.scheme in {"postgres","postgresql"} and u.hostname==host and u.port==5432 and not u.query and not u.fragment)
    req(u.username is not None and u.password is not None and u.path.startswith("/") and u.path.count("/")==1)
    user=unquote(u.username,errors="strict")
    pw=unquote(u.password,errors="strict")
    db=unquote(u.path[1:],errors="strict")
    req(all(re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,62}",v) for v in (user,db)))
    req(1<=len(pw)<=512 and all(33<=ord(x)<=126 for x in pw))
    return {"CLONE_HOST":host,"CLONE_USER":user,"CLONE_DB":db,"CLONE_PASSWORD":pw}
def verify_manifest(e,phase):
    raw=(ROOT/"manifest.json").read_bytes()
    req(digest(raw)==e["TX_STAGE1_EXPECTED_MANIFEST_SHA256"])
    m=json.loads(raw)
    req(raw.decode()==compact(m) and m["phase_pins"]==PINS)
    req(m["api_harness_sha256"]==API_SHA and m["web_harness_sha256"]==WEB_SHA)
    req(re.fullmatch(r"docker\.io/library/python@sha256:"+SHA,m["python_base"]) is not None)
    req(re.fullmatch(r"docker\.io/library/node@sha256:"+SHA,m["node_base"]) is not None)
    req(set(m["source_tree_sha256"])==set(DIRS.values()) and all(re.fullmatch(SHA,x) for x in m["source_tree_sha256"].values()))
    h=ROOT/("web_oci.cjs" if phase.startswith("web-") else "api_oci.py")
    req(digest(h.read_bytes())==(WEB_SHA if phase.startswith("web-") else API_SHA))
    return h
def run():
    e=dict(os.environ);phase=e["TX_STAGE1_PHASE"];req(phase in {"api-sequence","web-old","web-new"})
    api=phase=="api-sequence"
    req(15<int(e["TX_STAGE1_DEADLINE_UTC"])-time.time()<=7200)
    req(e.get("RAILWAY_PROJECT_ID")==PROJ and e.get("RAILWAY_ENVIRONMENT_ID")==ENV)
    # No repo metadata spoofing: image deployment has independent staged image digest attestation.
    req(not e.get("RAILWAY_GIT_COMMIT_SHA"))
    allowed=COMMON|(API_KEYS if api else set())
    req(all(k in allowed for k in e if k.startswith("TX_STAGE1_")))
    req(not any(BAD.search(k) and k not in (CLONE_ALLOWED if api else set()) for k in e))
    verify_image_readback(e);h=verify_manifest(e,phase)
    if api:
        req(all((ROOT/d/"app").is_dir() and (ROOT/d/"migrations").is_dir() for d in ("api-old","api-new")))
        os.chdir(ROOT)
        host=e["TX_STAGE1_EXPECTED_HOST"];req(re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}\.railway\.internal",host) is not None and host!="postgres.railway.internal")
        creds=parse_clone_url(e.pop("TX_STAGE1_CLONE_DATABASE_URL"),host)
        e.update(creds)
        os.environ.pop("TX_STAGE1_CLONE_DATABASE_URL",None)
        binary="/opt/tx/venv/bin/python"
        argv=[binary,str(h)]
    else:
        work=ROOT/DIRS[phase];req(work.is_dir());os.chdir(work)
        req((work/".next").is_dir())
        binary="/usr/local/bin/node";argv=[binary,str(h)]
        e["TX_STAGE1_ATTESTED_SOURCE_SHA"]=PINS[phase] # web-only baked manifest pin
    print("TX_STAGE1 OCI_PROVENANCE_PASS",flush=True)
    os.execve(binary,argv,e)
def selftest():
    host="temp-clone.railway.internal";good="postgresql://test:test-value@temp-clone.railway.internal:5432/railway"
    req(parse_clone_url(good,host)=={"CLONE_HOST":host,"CLONE_USER":"test","CLONE_DB":"railway","CLONE_PASSWORD":"test-value"})
    for bad in (good.replace(host,"postgres.railway.internal"),good.replace("5432","1234"),good+"?sslmode=disable",good.replace("test-value",""),good.replace("/railway","/a/b")):
        try:parse_clone_url(bad,host)
        except ValueError:continue
        raise AssertionError()
    e={"RAILWAY_SERVICE_ID":"11111111-2222-3333-4444-555555555555","RAILWAY_SERVICE_NAME":"temp-runner","RAILWAY_DEPLOYMENT_ID":"11111111-2222-3333-4444-666666666666","TX_STAGE1_EXPECTED_RUNNER_ID":"11111111-2222-3333-4444-555555555555","TX_STAGE1_EXPECTED_RUNNER_NAME":"temp-runner","TX_STAGE1_EXPECTED_IMAGE_REF":PACKAGE+"@sha256:"+"a"*64}
    r={"project_id":PROJ,"environment_id":ENV,"runner_service_id":e["RAILWAY_SERVICE_ID"],"runner_service_name":e["RAILWAY_SERVICE_NAME"],"source_image":e["TX_STAGE1_EXPECTED_IMAGE_REF"],"observed_at_utc":dt.datetime.now(dt.timezone.utc).isoformat()}
    e["TX_STAGE1_IMAGE_READBACK_JSON"]=compact(r);e["TX_STAGE1_IMAGE_READBACK_SHA256"]=digest(compact(r).encode())
    verify_image_readback(e)
    for k,v in (("RAILWAY_SERVICE_ID",next(iter(ORIG_IDS))),("TX_STAGE1_EXPECTED_IMAGE_REF",PACKAGE+":latest"),("TX_STAGE1_IMAGE_READBACK_SHA256","b"*64)):
        try:verify_image_readback({**e,k:v})
        except ValueError:continue
        raise AssertionError()
    print("TX_STAGE1_OCI_SELFTEST_PASS")
if __name__=="__main__":
    try:
        if sys.argv[1:]==["--selftest"]:selftest()
        elif len(sys.argv)==1:run()
        else:raise ValueError()
    except BaseException:
        print("TX_STAGE1 OCI_REFUSED",flush=True);sys.exit(2)
