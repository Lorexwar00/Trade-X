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
    owners=[];now=datetime.now(timezone.utc)
    with connection() as conn:
        for name in ('a','b'):
            owner=uuid4();token=secrets.token_bytes(32)
            conn.execute('INSERT INTO trade_x.app_user(id,issuer,subject) VALUES(%s,%s,%s)',(owner,GOOGLE_ISSUER,'disposable-browser-e2e-'+name+'-'+str(uuid4())))
            conn.execute('INSERT INTO trade_x.auth_session(owner_id,issuer,session_id_hash,issued_at,expires_at) VALUES(%s,%s,%s,%s,%s)',(owner,GOOGLE_ISSUER,session_token_hash(token),now,now+timedelta(minutes=30)))
            owners.append({'owner_id':str(owner),'cookie':session_cookie_value(token)})
        # Bounded deterministic dummy metadata ONLY to prove real paginated list.
        for i in range(51):conn.execute('INSERT INTO trade_x.strategy(id,owner_id,name) VALUES(%s,%s,%s)',(uuid4(),UUID(owners[0]['owner_id']),f'Disposable metadata page {i:02}'))
    return {'a':owners[0],'b':owners[1]}

def verify(payload):
    a,b,pipeline,advanced1,advanced2,quant=[UUID(payload[k]) for k in ('owner_a','owner_b','pipeline','advanced1','advanced2','quant')]
    with connection() as conn:
        assert conn.execute("SELECT count(*) FROM trade_x.strategy WHERE owner_id=%s",(b,)).fetchone()[0]==0
        assert conn.execute('SELECT name,archived_at,active_version_id FROM trade_x.strategy WHERE id=%s AND owner_id=%s',(pipeline,a)).fetchone()==('G10 pipeline renamed',None,UUID(payload['pipeline_active']))
        assert conn.execute('SELECT count(*) FROM trade_x.strategy_version WHERE strategy_id=%s AND owner_id=%s',(pipeline,a)).fetchone()[0]==2
        assert conn.execute('SELECT count(*) FROM trade_x.strategy_run WHERE strategy_id=%s AND owner_id=%s',(pipeline,a)).fetchone()[0]==1
        assert conn.execute('SELECT count(*) FROM trade_x.strategy_run WHERE strategy_id IN (%s,%s) AND owner_id=%s',(advanced1,advanced2,a)).fetchone()[0]==0
        assert conn.execute('SELECT count(*) FROM trade_x.strategy_run WHERE strategy_id=%s AND owner_id=%s',(quant,a)).fetchone()[0]==2
        assert conn.execute('SELECT count(*) FROM trade_x.user_watchlist_revision WHERE owner_id=%s',(a,)).fetchone()[0]==1
        assert conn.execute('SELECT count(*) FROM trade_x.user_watchlist_revision WHERE owner_id=%s',(b,)).fetchone()[0]==0
        assert conn.execute("SELECT count(*) FROM trade_x.auth_session WHERE owner_id=%s AND revoked_at IS NOT NULL",(a,)).fetchone()[0]==1
        assert conn.execute("SELECT to_regclass('trade_x.forward_schedule'),to_regclass('trade_x.forward_internal_alert')").fetchone()==(None,None)
    return {'verified':True,'isolated':True,'no_observed_or_provider_data':True}

if __name__=='__main__':
    if sys.argv[1:] == ['seed']:print(json.dumps(seed()))
    elif sys.argv[1:] == ['verify']:print(json.dumps(verify(json.load(sys.stdin))))
    else:raise SystemExit('seed or verify only')
