"""Disposable CI-only real-session and database assertions. Not a runtime route.
Never accepts a non-loopback or non-test DB. No real OAuth exchange/account.
"""
import json,os,secrets,sys
from datetime import datetime,timedelta,timezone
from uuid import uuid4,UUID
import psycopg
from psycopg.conninfo import conninfo_to_dict
from app.session_adapter import session_cookie_value,session_token_hash
from app.google_auth import GOOGLE_ISSUER

def connection():
    if os.environ.get('TX_TEST_BROWSER_E2E')!='1' or os.environ.get('CI')!='true':raise RuntimeError('explicit disposable CI only')
    dsn=os.environ['TX_TEST_BROWSER_ADMIN_DATABASE_URL'];d=conninfo_to_dict(dsn)
    if d.get('host') not in ('localhost','127.0.0.1') or d.get('dbname')!='trade_x_browser_e2e' or d.get('user')!='postgres' or d.get('port')!='5432' or set(d)-{'host','dbname','user','port','password'}:raise RuntimeError('non-test DSN forbidden')
    return psycopg.connect(dsn)

def seed():
    # Normal schema deliberately enforces exactly one Google issuer owner.
    # B is a different issuer, never an authenticated browser principal.
    a,b,foreign=uuid4(),uuid4(),uuid4();now=datetime.now(timezone.utc)
    untrusted='urn:trade-x:disposable-ci-untrusted'
    with connection() as conn:
        for owner,issuer,name in ((a,GOOGLE_ISSUER,'a'),(b,untrusted,'b')):
            conn.execute('INSERT INTO trade_x.app_user(id,issuer,subject) VALUES(%s,%s,%s)',(owner,issuer,'disposable-browser-e2e-'+name+'-'+str(uuid4())))
        sessions={}
        for owner,issuer,name in ((a,GOOGLE_ISSUER,'a'),(a,GOOGLE_ISSUER,'a2'),(b,untrusted,'b')):
            token=secrets.token_bytes(32)
            conn.execute('INSERT INTO trade_x.auth_session(owner_id,issuer,session_id_hash,issued_at,expires_at) VALUES(%s,%s,%s,%s,%s)',(owner,issuer,session_token_hash(token),now,now+timedelta(minutes=30)))
            sessions[name]={'owner_id':str(owner),'cookie':session_cookie_value(token)}
        for i in range(51):conn.execute('INSERT INTO trade_x.strategy(id,owner_id,name) VALUES(%s,%s,%s)',(uuid4(),a,f'Disposable metadata page {i:02}'))
        conn.execute('INSERT INTO trade_x.strategy(id,owner_id,name) VALUES(%s,%s,%s)',(foreign,b,'Disposable foreign protected metadata'))
        sessions['b']['strategy_id']=str(foreign)
    return sessions

def verify(payload):
    a,b,pipeline,advanced1,advanced2,daily,quant=[UUID(payload[k]) for k in ('owner_a','owner_b','pipeline','advanced1','advanced2','daily','quant')]
    with connection() as conn:
        assert conn.execute("SELECT count(*) FROM trade_x.app_user WHERE issuer=%s",(GOOGLE_ISSUER,)).fetchone()[0]==1
        assert conn.execute("SELECT id,name,revision,active_version_id FROM trade_x.strategy WHERE owner_id=%s",(b,)).fetchall()==[(UUID(payload['foreign_strategy']),'Disposable foreign protected metadata',1,None)]
        assert conn.execute('SELECT count(*) FROM trade_x.strategy_version WHERE owner_id=%s',(b,)).fetchone()[0]==0
        assert conn.execute('SELECT count(*) FROM trade_x.strategy_run WHERE owner_id=%s',(b,)).fetchone()[0]==0
        assert conn.execute('SELECT name,archived_at,active_version_id FROM trade_x.strategy WHERE id=%s AND owner_id=%s',(pipeline,a)).fetchone()==('G10 pipeline renamed',None,UUID(payload['pipeline_active']))
        assert conn.execute('SELECT count(*) FROM trade_x.strategy_version WHERE strategy_id=%s AND owner_id=%s',(pipeline,a)).fetchone()[0]==2
        assert conn.execute('SELECT count(*) FROM trade_x.strategy_run WHERE strategy_id=%s AND owner_id=%s',(pipeline,a)).fetchone()[0]==1
        assert conn.execute('SELECT count(*) FROM trade_x.strategy_run WHERE strategy_id IN (%s,%s,%s) AND owner_id=%s',(advanced1,advanced2,daily,a)).fetchone()[0]==0
        assert conn.execute('SELECT count(*) FROM trade_x.strategy_run WHERE strategy_id=%s AND owner_id=%s',(quant,a)).fetchone()[0]==2
        records=conn.execute('SELECT kind,strategy_id,summary,holdout_id FROM trade_x.derived_research_record WHERE owner_id=%s ORDER BY kind',(a,)).fetchall()
        assert len(records)==3 and all(r[0:2]==('chronological_study',advanced2) for r in records[:2]) and records[2][0:2]==('offline_model',quant)
        assert all(r[2]['raw_retained'] is False and r[2]['as_observed'] is False and r[2]['promotion_performed'] is False for r in records)
        assert records[2][3] is not None and records[2][2]['model']['model_digest']
        assert conn.execute('SELECT count(*) FROM trade_x.derived_research_record WHERE owner_id=%s',(b,)).fetchone()[0]==0
        assert conn.execute('SELECT count(*) FROM trade_x.user_watchlist_revision WHERE owner_id=%s',(a,)).fetchone()[0]==1
        assert conn.execute('SELECT count(*) FROM trade_x.user_watchlist_revision WHERE owner_id=%s',(b,)).fetchone()[0]==0
        assert conn.execute("SELECT count(*) FROM trade_x.auth_session WHERE owner_id=%s AND revoked_at IS NOT NULL",(a,)).fetchone()[0]==1
        assert conn.execute("SELECT to_regclass('trade_x.forward_schedule'),to_regclass('trade_x.forward_internal_alert')").fetchone()==(None,None)
    return {'verified':True,'isolated':True,'no_observed_or_provider_data':True}

if __name__=='__main__':
    mode=sys.argv[1:]
    try:
        if mode == ['seed']:print(json.dumps(seed()))
        elif mode == ['verify']:print(json.dumps(verify(json.load(sys.stdin))))
        else:raise SystemExit('seed or verify only')
    except Exception as exc:
        # Bounded diagnostic; never print DSN, cookie, SQL params or exception message.
        print(f'disposable {mode[0] if mode in (["seed"],["verify"]) else "invalid"} failure: {type(exc).__name__} SQLSTATE {getattr(exc,"sqlstate",None) or "none"}',file=sys.stderr)
        raise SystemExit(1) from None

