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

def seed_paginated_history(conn,owner,session_hash):
    """26 valid immutable versions and genuine tiny synthetic backtests.
    Only in the explicitly guarded disposable DB. Use actual runtime EXECUTE
    role/session and the same pure computation/record boundary as the API.
    No direct table INSERT for version/run, no market data or auth bypass.
    """
    from pathlib import Path
    from psycopg.types.json import Jsonb
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
    from test_strategy_lab_filter_pipeline_bridge import parameters,body_for
    from app.strategy_lab.persistence import build_version,version_spec,evaluate_backtest_with_source,manifest_payload,result_payload,backtest_request_hash,pipeline_manifest_binding
    sid=uuid4();name='Disposable realistic pagination';first=None;last=None
    conn.execute('SET LOCAL ROLE trade_x_app_runtime')
    try:
        for i in range(1,27):
            vid=uuid4();spec={'rule':'filter_pipeline_v1','engine_version':'filter-pipeline-v1','parameters':parameters(),'reason':'Disposable pagination synthetic version '+str(i)}
            v=build_version(str(sid),i,spec,version_id=str(vid))
            if i==1:
                created=conn.execute('SELECT * FROM trade_x.create_strategy(%s,%s,%s,%s,%s,%s,%s,%s)',(session_hash,owner,sid,vid,name,i,Jsonb(version_spec(v)),v.content_hash)).fetchone()
            else:
                created=conn.execute('SELECT * FROM trade_x.append_strategy_version(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)',(session_hash,owner,sid,i-1,'paging-version-'+str(vid),vid,i,Jsonb(version_spec(v)),v.content_hash,name)).fetchone()
            assert created is not None
            b=body_for(v);manifest,_,result,source=evaluate_backtest_with_source(v,b['manifest'],b['bars'],b['cost_model'],owner_id=owner);assert source is not None
            binding=pipeline_manifest_binding(manifest,source);m=manifest_payload(manifest);m.update(source);m.update(binding);r=result_payload(result);r.update(binding)
            provenance={'engine_version':v.engine_version,'version_hash':v.content_hash,'dataset_snapshot_hash':manifest.dataset_snapshot_hash,'calendar_version':manifest.calendar_version,'cost_model_hash':manifest.cost_model_hash,'input_kind':'caller_supplied_normalized_bars','simulation_only':True,**source,**binding}
            run=UUID(manifest.run_id);args=(session_hash,owner,run,sid,vid,'paging-run-'+str(vid),backtest_request_hash(v,b['manifest'],b['bars'],b['cost_model']),Jsonb(m),Jsonb(r),Jsonb(provenance))
            saved=conn.execute('SELECT * FROM trade_x.record_my_backtest_run(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)',args).fetchone();assert saved[0]==run and saved[-1] is False
            if i==1:
                replay=conn.execute('SELECT * FROM trade_x.record_my_backtest_run(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)',args).fetchone();assert replay[0]==run and replay[-1] is True
                first={'version_id':str(vid),'version_hash':v.content_hash,'run_id':str(run)}
            last={'version_id':str(vid),'version_hash':v.content_hash,'run_id':str(run)}
    except Exception:raise  # transaction rolls back role and writes; preserve primary SQLSTATE
    else:conn.execute('RESET ROLE')
    return {'id':str(sid),'name':name,'first':first,'last':last}


def seed():
    # Normal schema deliberately enforces exactly one Google issuer owner.
    # B is a different issuer, never an authenticated browser principal.
    a,b,foreign=uuid4(),uuid4(),uuid4();now=datetime.now(timezone.utc)
    untrusted='urn:trade-x:disposable-ci-untrusted'
    with connection() as conn:
        for owner,issuer,name in ((a,GOOGLE_ISSUER,'a'),(b,untrusted,'b')):
            conn.execute('INSERT INTO trade_x.app_user(id,issuer,subject) VALUES(%s,%s,%s)',(owner,issuer,'disposable-browser-e2e-'+name+'-'+str(uuid4())))
        sessions={};a_session_hash=None
        for owner,issuer,name in ((a,GOOGLE_ISSUER,'a'),(a,GOOGLE_ISSUER,'a2'),(b,untrusted,'b')):
            token=secrets.token_bytes(32)
            conn.execute('INSERT INTO trade_x.auth_session(owner_id,issuer,session_id_hash,issued_at,expires_at) VALUES(%s,%s,%s,%s,%s)',(owner,issuer,session_token_hash(token),now,now+timedelta(minutes=30)))
            sessions[name]={'owner_id':str(owner),'cookie':session_cookie_value(token)}
            if name=='a':a_session_hash=session_token_hash(token)
        for i in range(51):conn.execute('INSERT INTO trade_x.strategy(id,owner_id,name) VALUES(%s,%s,%s)',(uuid4(),a,f'Disposable metadata page {i:02}'))
        conn.execute('INSERT INTO trade_x.strategy(id,owner_id,name) VALUES(%s,%s,%s)',(foreign,b,'Disposable foreign protected metadata'))
        sessions['b']['strategy_id']=str(foreign)
        assert a_session_hash is not None
        sessions['a']['pagination']=seed_paginated_history(conn,a,a_session_hash)
    return sessions

def verify(payload):
    a,b,pipeline,advanced1,advanced2,daily,fx,quant=[UUID(payload[k]) for k in ('owner_a','owner_b','pipeline','advanced1','advanced2','daily','fx','quant')]
    with connection() as conn:
        m10i,m10p,m10op1,m10op2=[UUID(payload[k]) for k in ('m10_instrument','m10_policy','m10_op1','m10_op2')]
        assert conn.execute('SELECT owner_id,id,label FROM trade_x.manual_instrument').fetchall()==[(a,m10i,'G10 synthetic manual alert')]
        rows=conn.execute('SELECT owner_id,policy_id,revision,operation_id,instrument_id,enabled,anchor_date::text,cadence_unit,cadence_every,timezone,wall_time FROM trade_x.manual_alert_policy_revision ORDER BY revision').fetchall()
        assert rows==[(a,m10p,1,m10op1,m10i,True,'2026-01-07','week',2,'Europe/Rome','10:15'),(a,m10p,2,m10op2,m10i,False,'2026-01-07','week',2,'Europe/Rome','10:15')]
        assert conn.execute("SELECT count(*) FROM trade_x.app_user WHERE issuer=%s",(GOOGLE_ISSUER,)).fetchone()[0]==1
        assert conn.execute("SELECT id,name,revision,active_version_id FROM trade_x.strategy WHERE owner_id=%s",(b,)).fetchall()==[(UUID(payload['foreign_strategy']),'Disposable foreign protected metadata',1,None)]
        assert conn.execute('SELECT count(*) FROM trade_x.strategy_version WHERE owner_id=%s',(b,)).fetchone()[0]==0
        assert conn.execute('SELECT count(*) FROM trade_x.strategy_run WHERE owner_id=%s',(b,)).fetchone()[0]==0
        assert conn.execute('SELECT name,archived_at,active_version_id FROM trade_x.strategy WHERE id=%s AND owner_id=%s',(pipeline,a)).fetchone()==('G10 pipeline renamed',None,UUID(payload['pipeline_active']))
        assert conn.execute('SELECT count(*) FROM trade_x.strategy_version WHERE strategy_id=%s AND owner_id=%s',(pipeline,a)).fetchone()[0]==2
        assert conn.execute('SELECT count(*) FROM trade_x.strategy_run WHERE strategy_id=%s AND owner_id=%s',(pipeline,a)).fetchone()[0]==1
        classic=UUID(payload['classic']);classic_rows=conn.execute('SELECT manifest,result,provenance FROM trade_x.strategy_run WHERE strategy_id=%s AND owner_id=%s',(classic,a)).fetchall()
        assert len(classic_rows)==1 and classic_rows[0][0]['manifest_digest_schema']=='legacy-guided-manifest-v1' and classic_rows[0][2]['rights_to_use_and_store_results_asserted'] is True
        assert 'bars' not in classic_rows[0][0] and classic_rows[0][1]['manifest_hash']==classic_rows[0][0]['manifest_hash']
        page_id=UUID(payload['pagination']);assert conn.execute('SELECT name,revision,active_version_id FROM trade_x.strategy WHERE id=%s AND owner_id=%s',(page_id,a)).fetchone()==('Disposable realistic pagination',26,None)
        assert conn.execute('SELECT count(*),count(DISTINCT content_hash) FROM trade_x.strategy_version WHERE strategy_id=%s AND owner_id=%s',(page_id,a)).fetchone()==(26,26)
        assert conn.execute('SELECT count(*),count(DISTINCT version_id),count(DISTINCT idempotency_key) FROM trade_x.strategy_run WHERE strategy_id=%s AND owner_id=%s',(page_id,a)).fetchone()==(26,26,26)
        assert conn.execute("SELECT count(*) FROM trade_x.strategy_run WHERE strategy_id=%s AND owner_id=%s AND provenance->'simulation_only'='true'::jsonb",(page_id,a)).fetchone()[0]==26

        assert conn.execute('SELECT count(*) FROM trade_x.strategy_run WHERE strategy_id IN (%s,%s,%s,%s) AND owner_id=%s',(advanced1,advanced2,daily,fx,a)).fetchone()[0]==0
        assert conn.execute('SELECT count(*) FROM trade_x.strategy_run WHERE strategy_id=%s AND owner_id=%s',(quant,a)).fetchone()[0]==2
        quant_manual=conn.execute("SELECT manifest,result FROM trade_x.strategy_run WHERE strategy_id=%s AND owner_id=%s AND manifest->>'source_kind'='caller_supplied_retrospective'",(quant,a)).fetchall()
        assert len(quant_manual)==1
        from app.strategy_lab.persistence import content_digest
        assert content_digest(quant_manual[0][1]['source_snapshot'])==quant_manual[0][0]['source_snapshot_sha256']
        hidden=UUID(payload['hidden_quant'])
        exact=conn.execute('SELECT request_hash,manifest,result FROM trade_x.strategy_run WHERE id=%s AND owner_id=%s AND strategy_id=%s',(hidden,a,quant)).fetchone()
        assert exact[0]==payload['hidden_quant_request_hash'] and exact[1]['source_snapshot_sha256']==payload['hidden_quant_snapshot_sha']
        assert content_digest(exact[2]['source_snapshot'])==payload['hidden_quant_snapshot_sha']
        disposition=conn.execute('SELECT revision,action,expires_at,confirmed FROM trade_x.strategy_run_disposition WHERE owner_id=%s AND strategy_id=%s AND run_id=%s ORDER BY revision',(a,quant,hidden)).fetchall()
        assert len(disposition)==3 and [(x[0],x[1],x[3]) for x in disposition]==[(1,'expire_at',True),(2,'expire_at',True),(3,'hide',True)]
        assert disposition[1][2]<disposition[0][2] and disposition[2][2] is None
        assert conn.execute('SELECT count(*) FROM trade_x.strategy_run_disposition WHERE owner_id=%s',(a,)).fetchone()[0]==3
        assert conn.execute('SELECT count(*) FROM trade_x.strategy_run_disposition WHERE owner_id=%s',(b,)).fetchone()[0]==0

        records=conn.execute('SELECT kind,strategy_id,summary,holdout_id FROM trade_x.derived_research_record WHERE owner_id=%s ORDER BY kind',(a,)).fetchall()
        assert len(records)==3 and all(r[0:2]==('chronological_study',advanced2) for r in records[:2]) and records[2][0:2]==('offline_model',quant)
        assert all(r[2]['raw_retained'] is False and r[2]['as_observed'] is False and r[2]['promotion_performed'] is False for r in records)
        assert records[2][3] is not None and records[2][2]['model']['model_digest']
        assert conn.execute('SELECT count(*) FROM trade_x.derived_research_record WHERE owner_id=%s',(b,)).fetchone()[0]==0
        portfolios=conn.execute('SELECT summary,summary_digest FROM trade_x.portfolio_research_record WHERE owner_id=%s',(a,)).fetchall()
        assert len(portfolios)==1
        portfolio,digest=portfolios[0];assert portfolio['source_kind']=='mixed_synthetic_caller_declared' and portfolio['raw_retained'] is False and portfolio['as_observed'] is False and portfolio['order_execution'] is False
        assert sorted(x['strategy_id'] for x in portfolio['bindings'])==sorted([str(fx),str(advanced1)]) and portfolio['extension']['fx_observation_count']==1
        assert 'rates' not in portfolio['extension'] and 'fills' not in portfolio['metrics'] and 'ledger' not in portfolio
        from app.strategy_lab.persistence import content_digest
        assert content_digest(portfolio)==digest
        assert conn.execute('SELECT revision,action,confirmed FROM trade_x.portfolio_research_disposition WHERE owner_id=%s',(a,)).fetchall()==[(1,'hide',True)]
        assert conn.execute('SELECT count(*) FROM trade_x.portfolio_research_record WHERE owner_id=%s',(b,)).fetchone()[0]==0
        assert conn.execute('SELECT strategy_id,revision,action,confirmed FROM trade_x.derived_research_disposition WHERE owner_id=%s',(a,)).fetchall()==[(advanced2,1,'hide',True)]
        assert conn.execute('SELECT count(*) FROM trade_x.derived_research_disposition WHERE owner_id=%s',(b,)).fetchone()[0]==0
        assert conn.execute('SELECT count(*) FROM trade_x.strategy_version WHERE strategy_id=%s AND owner_id=%s',(advanced2,a)).fetchone()[0]==2
        assert conn.execute('SELECT active_version_id FROM trade_x.strategy WHERE id=%s AND owner_id=%s',(advanced2,a)).fetchone()[0]==conn.execute('SELECT id FROM trade_x.strategy_version WHERE strategy_id=%s AND owner_id=%s AND version_number=1',(advanced2,a)).fetchone()[0]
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

