"""Packaging-only context creator; exact Git refs, no .git/config/credential files."""
import hashlib,io,json,os,re,shutil,subprocess,sys,tarfile
from pathlib import Path
PINS={"baseline":"2d78cf64fc5fffe7659577611a0402bd875a3427","candidate":"874c690184dcc3c904c4626611a4f08705949b7b","rollback":"2d78cf64fc5fffe7659577611a0402bd875a3427","web-old":"7bc0f7f7876464c9bc8d8e68c4c58b00452a1f63","web-new":"874c690184dcc3c904c4626611a4f08705949b7b"}
LOCKS={"api":"5a01cf6ebb4b58a7ed89058af5cba2aed39120b4","web":"5efe068f680f6dbedfc24f5ec13af6556a278365"}
def check(ok):
    if not ok:raise RuntimeError("PREP_REFUSED")
def git(repo,*args):
    return subprocess.check_output(["git","-C",str(repo),*args],stderr=subprocess.DEVNULL)
def sha(b):return hashlib.sha256(b).hexdigest()
def compact(m):return json.dumps(m,sort_keys=True,separators=(",",":"))
# A high-signal guard on the exact bytes that enter the context. It is not a
# general secret-detection guarantee. Never print data, regex matches or URLs.
SECRET_SIGNATURES=tuple(re.compile(p) for p in (
    rb"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----",
    rb"(?<![A-Za-z0-9_])(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,})(?![A-Za-z0-9_])",
    rb"(?<![A-Za-z0-9_])xox[aboprs]-[A-Za-z0-9-]{15,}",
    rb"(?<![A-Za-z0-9_])(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{16,}",
    rb"(?<![A-Za-z0-9_])AIza[0-9A-Za-z_-]{35}(?![0-9A-Za-z_-])",
    rb"(?<![A-Za-z0-9])(?:AKIA|ASIA)[A-Z0-9]{16}(?![A-Za-z0-9])",
    rb"(?<![A-Za-z0-9_-])eyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}(?![A-Za-z0-9_-])",
    rb"(?<![A-Za-z0-9_])(?:sk-proj-|sk-ant-)[A-Za-z0-9_-]{20,}",
))
DB_AUTH_URI=re.compile(
    rb"(?:postgres(?:ql)?(?:\+[A-Za-z0-9_-]+)?|mysql(?:\+[A-Za-z0-9_-]+)?|mariadb|mongodb(?:\+srv)?|redis(?:s)?|mssql(?:\+[A-Za-z0-9_-]+)?|cockroachdb)://[^/\s\"'<>@]+@[^/\s\"'<>]+(?:/[^ \t\r\n\"'<>]*)?",
    re.IGNORECASE,
)
# Sole authorized fixture: the exact reviewed entrypoint and one synthetic
# self-test URI; changing any byte of that file invalidates the exception.
FIXTURE_PATH="entrypoint.py"
FIXTURE_FILE_SHA256="f85aeb3e23c574a85f53aac9037eb42afa741c7c31998802020739ca354a7f71"
FIXTURE_URI=b"postgresql://test:test-value@temp-clone.railway.internal:5432/railway"
class SecretRefused(RuntimeError):pass
def scan_secret_bytes(b,packaging_path=None):
    if any(p.search(b) for p in SECRET_SIGNATURES):
        raise SecretRefused("PREP_SECRET_REFUSED")
    for m in DB_AUTH_URI.finditer(b):
        if packaging_path==FIXTURE_PATH and sha(b)==FIXTURE_FILE_SHA256 and m.group()==FIXTURE_URI:
            continue
        raise SecretRefused("PREP_SECRET_REFUSED")
def secret_selftest():
    bad=(b"-----BEGIN RSA PRIVATE KEY-----",b"ghp_"+b"A"*36,
         b"github_pat_"+b"B"*60,b"xoxb-"+b"1234-"*4+b"5678",
         b"sk_live_"+b"C"*24,b"AIza"+b"D"*35,b"AKIA"+b"E"*16,
         b"eyJ"+b"F"*12+b".eyJ"+b"G"*12+b"."+b"H"*16,
         b"sk-proj-"+b"I"*30,b"postgresql+psycopg://test:unreviewed@localhost/db",
         b"redis://:unreviewed@localhost:6379/0",FIXTURE_URI)
    for b in bad:
        try:scan_secret_bytes(b)
        except SecretRefused:continue
        raise AssertionError("SECRET_SELFTEST_REFUSED")
    for b in (b"postgresql://localhost/db",b"-----BEGIN PUBLIC KEY-----",b"read config from env",b"JWT validation"):
        scan_secret_bytes(b)
    # Exact fixture path alone is insufficient to escape the check.
    try:scan_secret_bytes(FIXTURE_URI,FIXTURE_PATH)
    except SecretRefused:pass
    else:raise AssertionError("SECRET_SELFTEST_REFUSED")
def emit_source(repo,pin,kind,dest):
    check(git(repo,"rev-parse","HEAD").decode().strip()==pin)
    lock="requirements.lock" if kind=="api" else "pnpm-lock.yaml"
    check(git(repo,"rev-parse",f"HEAD:apps/{kind}/{lock}").decode().strip()==LOCKS[kind])
    if kind=="web":check(git(repo,"rev-parse","HEAD:apps/web/package.json").decode().strip()=="93afee27c284c7665211e0d09f7fe570710b12d6")
    data=git(repo,"archive","--format=tar",f"HEAD:apps/{kind}")
    dest.mkdir(parents=True,exist_ok=False)
    members=[]
    with tarfile.open(fileobj=io.BytesIO(data),mode="r:") as t:
        for m in t:
            q=Path(m.name)
            check(not q.is_absolute() and ".." not in q.parts and (m.isfile() or m.isdir()))
            if kind=="api" and (not q.parts or q.parts[0] not in {"app","migrations","requirements.lock"}):continue
            if kind=="web" and q.parts and q.parts[0] in {"tests","node_modules",".next",".git"}:continue
            if any(x.startswith(".env") or x in {".npmrc",".netrc",".git","credentials.json","secrets.json"} for x in q.parts):continue
            check(not any(x.lower().endswith((".pem",".key",".p12",".pfx")) or x in {"id_rsa","id_ed25519","id_ecdsa","id_dsa"} for x in q.parts))
            if m.isdir():continue
            b=t.extractfile(m).read()
            scan_secret_bytes(b)
            out=dest/q;out.parent.mkdir(parents=True,exist_ok=True);out.write_bytes(b);members.append((q.as_posix(),sha(b)))
    check((dest/lock).is_file() and (dest/("app" if kind=="api" else "package.json")).exists())
    return sha(compact(sorted(members)).encode())
def main():
    check(len(sys.argv)==6)
    secret_selftest()
    old_api,old_web,new,context,review=map(Path,sys.argv[1:])
    context.mkdir(parents=True,exist_ok=False)
    source=context/"sources"
    mapping={"api-old":(old_api,PINS["baseline"],"api"),"api-new":(new,PINS["candidate"],"api"),"web-old":(old_web,PINS["web-old"],"web"),"web-new":(new,PINS["web-new"],"web")}
    refs={k:emit_source(repo,pin,kind,source/k) for k,(repo,pin,kind) in mapping.items()}
    py=os.environ["TX_PIN_PY"];node=os.environ["TX_PIN_NODE"]
    check(re.fullmatch(r"docker\.io/library/python@sha256:[0-9a-f]{64}",py) is not None and re.fullmatch(r"docker\.io/library/node@sha256:[0-9a-f]{64}",node) is not None)
    for f in ("entrypoint.py","api_oci.py","web_oci.cjs","Dockerfile"):
        b=(review/f).read_bytes()
        scan_secret_bytes(b,packaging_path=f)
        (context/f).write_bytes(b)
    m={"phase_pins":PINS,"source_tree_sha256":refs,"api_harness_sha256":sha((context/"api_oci.py").read_bytes()),"web_harness_sha256":sha((context/"web_oci.cjs").read_bytes()),"python_base":py,"node_base":node}
    check(m["api_harness_sha256"]=="f5493c99fce7ccbc0713de16b8f06f2458e0a623c6bf0200029443f2185ecdd0" and m["web_harness_sha256"]=="c77b77053337414c14c481ecd82159307e50a6131d522333c0aa17f6d797fa3f")
    (context/"manifest.json").write_text(compact(m))
    print("TX_STAGE1_MANIFEST_SHA256 "+sha((context/"manifest.json").read_bytes()))
    print("TX_STAGE1_SOURCE_MANIFEST "+compact(m))
if __name__=="__main__":
    try:
        if sys.argv[1:]==["--selftest"]:
            secret_selftest();print("TX_STAGE1_PREP_SECRET_SELFTEST_PASS")
        else:main()
    except SecretRefused:print("TX_STAGE1_PREP_SECRET_REFUSED");sys.exit(2)
    except BaseException:print("TX_STAGE1_PREP_REFUSED");sys.exit(2)
