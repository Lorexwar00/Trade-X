from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import copy
import hashlib
import json
import os
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from uuid import UUID,uuid4

from app.auth_boundary import AuthenticatedPrincipal
from app.main import app
from app.migrate import apply_migrations
from app.strategy_lab.core import Bar
from app.strategy_lab.evaluation import dataset_snapshot_hash
from asgi_harness import request as asgi_request, response_json


ADMIN_DSN = os.environ.get("TX_TEST_ADMIN_DATABASE_URL")
API_DSN = os.environ.get("TX_TEST_API_DATABASE_URL")
MIGRATOR_DSN = os.environ.get("TX_MIGRATOR_DATABASE_URL")
UTC = timezone.utc
T0 = datetime(2026, 1, 5, 14, 30, tzinfo=UTC)
INTERVAL = timedelta(minutes=5)


@unittest.skipUnless(
    ADMIN_DSN and API_DSN and MIGRATOR_DSN,
    "explicit disposable PostgreSQL DSNs not configured",
)
class StrategyLabPersistencePostgresTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        import psycopg

        cls.psycopg = psycopg
        cls.previous_runtime_dsn = os.environ.get("TX_DATABASE_URL")
        os.environ["TX_DATABASE_URL"] = API_DSN
        cls.owners = [uuid4(), uuid4()]
        cls.sessions = [
            hashlib.sha256(uuid4().bytes + uuid4().bytes).digest()
            for _ in cls.owners
        ]
        now = datetime.now(UTC)
        with psycopg.connect(ADMIN_DSN) as connection:
            for index, (owner_id, session_hash) in enumerate(
                zip(cls.owners, cls.sessions)
            ):
                connection.execute(
                    "INSERT INTO trade_x.app_user (id, issuer, subject) "
                    "VALUES (%s, %s, %s)",
                    (
                        owner_id,
                        "urn:trade-x:strategy-lab-test",
                        f"strategy-lab-{index}-{uuid4()}",
                    ),
                )
                connection.execute(
                    "INSERT INTO trade_x.auth_session "
                    "(owner_id, issuer, session_id_hash, issued_at, expires_at) "
                    "VALUES (%s, %s, %s, %s, %s)",
                    (
                        owner_id,
                        "urn:trade-x:strategy-lab-test",
                        session_hash,
                        now,
                        now + timedelta(hours=1),
                    ),
                )

    @classmethod
    def tearDownClass(cls) -> None:
        # Cleanup is limited to the synthetic owners created above. The explicit
        # admin DSN is the disposable test database used by the foundation tests.
        try:
            with cls.psycopg.connect(ADMIN_DSN) as connection:
                connection.execute("SET LOCAL session_replication_role = 'replica'")
                for table in (
                    "portfolio_research_disposition",
                    "portfolio_research_record",
                    "derived_research_disposition",
                    "derived_research_record",
                    "research_holdout_registration",
                    "user_watchlist_revision",
                    "user_watchlist_state",
                    "strategy_run_disposition",
                    "strategy_run",
                    "strategy_promotion_audit",
                    "strategy_version",
                    "strategy",
                    "auth_session",
                ):
                    connection.execute(
                        f"DELETE FROM trade_x.{table} WHERE owner_id = ANY(%s)",
                        (cls.owners,),
                    )
                connection.execute(
                    "DELETE FROM trade_x.app_user WHERE id = ANY(%s)", (cls.owners,)
                )
        finally:
            if cls.previous_runtime_dsn is None:
                os.environ.pop("TX_DATABASE_URL", None)
            else:
                os.environ["TX_DATABASE_URL"] = cls.previous_runtime_dsn

    def test_owner_watchlist_real_postgres_cas_tombstone_no_backdate(self):
        from test_strategy_lab_monitoring_bridge import MEMBER
        path='/api/v1/me/strategies/watchlist'
        before=datetime.now(UTC)
        principal=self.principal()
        status,_,raw=self.request('POST',path,principal=principal,body=MEMBER)
        self.assertEqual(status,200,raw);doc=response_json(raw);self.assertFalse(doc['provider_verified']);self.assertEqual(doc['revision_count'],1)
        first=doc['current'][0];self.assertEqual(first['revision'],1);self.assertGreaterEqual(datetime.fromisoformat(first['available_at']),before);self.assertEqual(first['effective_at'],first['available_at'])
        status,_,raw=self.request('GET',path,principal=self.principal(1));self.assertEqual(status,200,raw);self.assertEqual(response_json(raw)['history'],[])
        for bad,expected in ((MEMBER,412),({**MEMBER,'expected_revision':1,'currency':'EUR'},400)):
            self.assertEqual(self.request('POST',path,principal=principal,body=bad)[0],expected)
        changed={**MEMBER,'expected_revision':1,'blacklisted':True};status,_,raw=self.request('POST',path,principal=principal,body=changed);self.assertEqual(status,200,raw);self.assertEqual(response_json(raw)['revision_count'],2)
        removed={**MEMBER,'expected_revision':2,'member':False,'watchlisted':False,'blacklisted':False};status,_,raw=self.request('POST',path,principal=principal,body=removed);self.assertEqual(status,200,raw);doc=response_json(raw);self.assertEqual(doc['revision_count'],3);self.assertEqual(doc['history'][0],first);self.assertEqual(doc['current'][0]['status'],'not_member')
        with self.psycopg.connect(API_DSN) as conn:
            with self.assertRaises(self.psycopg.errors.InsufficientPrivilege):conn.execute('SELECT * FROM trade_x.user_watchlist_revision').fetchall()
        status,_,raw=self.request('GET','/api/v1/me/strategies/monitoring-status',principal=principal);self.assertEqual(status,200,raw);self.assertFalse(response_json(raw)['draft_installed'])

    def principal(self, index: int = 0) -> AuthenticatedPrincipal:
        return AuthenticatedPrincipal(
            owner_id=self.owners[index],
            session_hash=self.sessions[index],
        )

    def request(
        self,
        method: str,
        path: str,
        *,
        principal: AuthenticatedPrincipal | None = None,
        csrf_verified: bool = True,
        body: dict[str, object] | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, dict[str, str], bytes]:
        def trusted_context(inner_scope, inner_receive, inner_send):
            state = inner_scope.setdefault("state", {})
            if csrf_verified:
                state["tx_csrf_verified"] = True
            return app(inner_scope, inner_receive, inner_send)

        merged_headers = {"content-type": "application/json"}
        merged_headers.update(headers or {})
        payload = b"" if body is None else json.dumps(body, separators=(",", ":")).encode()
        return asgi_request(
            trusted_context,
            method,
            path,
            principal=principal,
            headers=merged_headers,
            body=payload,
        )

    def version_payload(self, *, lookback: int = 20) -> dict[str, object]:
        return {
            "rule": "breakout_20_closes",
            "parameters": {"lookback": str(lookback)},
            "engine_version": "engine-v1",
            "dataset_hash": None,
            "test_reference": None,
            "decision": "experimental",
            "reason": "synthetic persistence fixture",
            "model_metadata": {},
        }

    def create_strategy_once(
        self,
        *,
        principal: AuthenticatedPrincipal | None = None,
        name: str = "Fixture strategy",
        idempotency_key: str | None = None,
    ) -> tuple[int, dict[str, object]]:
        key = idempotency_key or str(uuid4())
        status, _headers, body = self.request(
            "POST",
            "/api/v1/me/strategies",
            principal=principal or self.principal(),
            body={"name": name, "version": self.version_payload()},
            headers={"Idempotency-Key": key},
        )
        return status, response_json(body)

    def append_version(
        self,
        strategy_id: str,
        *,
        expected_revision: int,
        lookback: int = 21,
        idempotency_key: str | None = None,
    ) -> tuple[int, dict[str, object]]:
        key = idempotency_key or str(uuid4())
        status, _headers, body = self.request(
            "POST",
            f"/api/v1/me/strategies/{strategy_id}/versions",
            principal=self.principal(),
            body={
                "expected_revision": expected_revision,
                "name": "Fixture strategy",
                "version": self.version_payload(lookback=lookback),
            },
            headers={"Idempotency-Key": key},
        )
        return status, response_json(body)

    def promote(
        self,
        strategy_id: str,
        version_id: str,
        *,
        expected_revision: int,
        reason: str = "fixture promotion",
    ) -> tuple[int, dict[str, object]]:
        status, _headers, body = self.request(
            "POST",
            f"/api/v1/me/strategies/{strategy_id}/promotions",
            principal=self.principal(),
            body={
                "expected_revision": expected_revision,
                "version_id": version_id,
                "reason": reason,
            },
        )
        return status, response_json(body)

    def strategy_state(self, strategy_id):
        with self.psycopg.connect(ADMIN_DSN) as connection:
            return connection.execute(
                "SELECT revision, active_version_id FROM trade_x.strategy "
                "WHERE id = %s AND owner_id = %s",
                (strategy_id, self.owners[0]),
            ).fetchone()
    def test_filter_pipeline_real_postgres_roundtrip_source_digest_and_owner_guards(self):
        # Same real ASGI and disposable PG roles as legacy persistence tests.
        from test_strategy_lab_filter_pipeline_bridge import version_input,body_for,parameters
        from app.strategy_lab.persistence import version_from_record,content_digest
        key=str(uuid4()); original={"name":"Synthetic pipeline PG","version":version_input()}
        status,_,raw=self.request("POST","/api/v1/me/strategies",principal=self.principal(),body=original,headers={"Idempotency-Key":key})
        self.assertEqual(status,201,raw)
        strategy=response_json(raw)["strategy"];sid=strategy["id"];first=strategy["versions"][0]
        self.assertIsNone(strategy["active_version_id"]);self.assertEqual(strategy["revision"],1)
        status,_,raw=self.request("POST","/api/v1/me/strategies",principal=self.principal(),body=original,headers={"Idempotency-Key":key})
        self.assertEqual(status,200);self.assertEqual(response_json(raw)["strategy"]["id"],sid)
        changed=parameters();sim=json.loads(changed["simulation"]);sim["trade_spec"]["stop_distance"]="1.5";changed["simulation"]=json.dumps(sim)
        edit={"name":original["name"],"version":version_input(changed),"expected_revision":1};edit_key=str(uuid4())
        endpoint=f"/api/v1/me/strategies/{sid}"
        status,_,raw=self.request("POST",endpoint+"/versions",principal=self.principal(),body=edit,headers={"Idempotency-Key":edit_key})
        self.assertEqual(status,201,raw);updated=response_json(raw)["strategy"]
        self.assertEqual(updated["versions"][0],first);self.assertIsNone(updated["active_version_id"])
        second=updated["versions"][1];self.assertNotEqual(first["content_hash"],second["content_hash"])
        status,_=self.promote(sid,second["id"],expected_revision=2);self.assertEqual(status,200)
        self.assertEqual(str(self.strategy_state(sid)[1]),second["id"])
        stale,_=self.promote(sid,first["id"],expected_revision=2);self.assertEqual(stale,412)
        status,_,raw=self.request("GET",endpoint+"/versions/"+first["id"],principal=self.principal())
        self.assertEqual(status,200,raw);detail=response_json(raw)["version"]
        self.assertEqual(detail["spec"],first["spec"]);self.assertEqual(detail["content_hash"],first["content_hash"])
        v=version_from_record({"version_id":first["id"],"strategy_id":sid,"version_number":1,"version_spec":first["spec"],"created_at":first["created_at"]})
        self.assertEqual(v.content_hash,first["content_hash"])
        body=body_for(v);run_key=str(uuid4())
        # Inactive historical version can still be tested; the promotion is unchanged.
        status,_,raw=self.request("POST",endpoint+"/backtests",principal=self.principal(1),body=body,headers={"Idempotency-Key":run_key})
        self.assertEqual(status,404);self.assertNotIn(sid,raw.decode())
        denied=copy.deepcopy(body);denied["manifest"]["rights_to_use_and_store_results"]=False
        self.assertEqual(self.request("POST",endpoint+"/backtests",principal=self.principal(),body=denied,headers={"Idempotency-Key":run_key})[0],400)
        status,_,raw=self.request("POST",endpoint+"/backtests",principal=self.principal(),body=body,headers={"Idempotency-Key":run_key})
        self.assertEqual(status,201,raw);run=response_json(raw)["run"]
        self.assertEqual(run["result"]["filter_traces"][2]["verdict"],"pass")
        self.assertEqual(Decimal(run["result"]["closed_cycles"][0]["net_pnl"]),Decimal("2"))
        self.assertTrue(run["provenance"]["synthetic"]);self.assertFalse(run["provenance"]["provider_verified"])
        self.assertFalse(run["provenance"]["calendar_verified"]);self.assertNotIn("bars",run["result"]);self.assertNotIn("bars",run["manifest"])
        digest_fields={k:run["result"][k] for k in ("manifest_digest_schema","core_manifest_hash","source_declaration_hash")}
        self.assertEqual(run["result"]["manifest_hash"],content_digest(digest_fields))
        for k in (*digest_fields,"manifest_hash"):
            self.assertEqual(run["manifest"][k],run["result"][k]);self.assertEqual(run["provenance"][k],run["result"][k])
        status,_,raw=self.request("POST",endpoint+"/backtests",principal=self.principal(),body=body,headers={"Idempotency-Key":run_key})
        self.assertEqual(status,200,raw);replay=response_json(raw)["run"];self.assertEqual(replay["run_id"],run["run_id"]);self.assertEqual(replay["result"],run["result"])
        changed_source=copy.deepcopy(body);changed_source["manifest"]["source_description"]="different synthetic source"
        self.assertEqual(self.request("POST",endpoint+"/backtests",principal=self.principal(),body=changed_source,headers={"Idempotency-Key":run_key})[0],412)
        status,_,raw=self.request("GET",endpoint+"/runs/"+run["run_id"],principal=self.principal());self.assertEqual(status,200,raw)
        self.assertEqual(response_json(raw)["run"]["result"],run["result"])
        self.assertEqual(self.request("GET",endpoint+"/runs/"+run["run_id"],principal=self.principal(1))[0],404)
        with self.psycopg.connect(ADMIN_DSN) as conn:
            rows=conn.execute("SELECT version_id,manifest,result,provenance FROM trade_x.strategy_run WHERE strategy_id=%s AND owner_id=%s",(sid,self.owners[0])).fetchall()
            self.assertEqual(len(rows),1);self.assertEqual(str(rows[0][0]),first["id"]);self.assertEqual(rows[0][2],run["result"])
            self.assertEqual(rows[0][1]["manifest_hash"],rows[0][3]["manifest_hash"])
            self.assertEqual(conn.execute("SELECT count(*) FROM trade_x.strategy_version WHERE strategy_id=%s AND owner_id=%s",(sid,self.owners[0])).fetchone()[0],2)
        self.assertEqual(str(self.strategy_state(sid)[1]),second["id"])

    def test_archive_restore_real_postgres_preserves_history(self):
        from test_strategy_lab_filter_pipeline_bridge import version_input,body_for
        from test_strategy_lab_data_contracts import payload
        status,_,raw=self.request('POST','/api/v1/me/strategies',principal=self.principal(),body={'name':'Archive PG','version':version_input()},headers={'Idempotency-Key':str(uuid4())})
        self.assertEqual(status,201,raw);value=response_json(raw)['strategy'];sid=value['id'];vid=value['versions'][0]['id'];original_hash=value['versions'][0]['content_hash'];path=f'/api/v1/me/strategies/{sid}'
        status,_,raw=self.request('POST',path+'/import-validate',principal=self.principal(),body={'version_id':vid,'dataset':payload()});self.assertEqual(status,200,raw)
        test_body={'version_id':vid,**response_json(raw)['backtest_input']};key=str(uuid4())
        status,_,raw=self.request('POST',path+'/backtests',principal=self.principal(),body=test_body,headers={'Idempotency-Key':key});self.assertEqual(status,201,raw);run=response_json(raw)['run'];rid=run['run_id']
        status,_,raw=self.request('GET',path+'/runs/'+rid,principal=self.principal());self.assertEqual(status,200,raw);before=response_json(raw)['run']
        status,_,raw=self.request('POST',path+'/promotions',principal=self.principal(),body={'version_id':vid,'expected_revision':1,'reason':'fixture'});self.assertEqual(status,200,raw)
        archive={'archived':True,'expected_revision':2}
        self.assertEqual(self.request('POST',path+'/archive',principal=self.principal(1),body=archive)[0],404)
        status,_,raw=self.request('POST',path+'/archive',principal=self.principal(),body=archive);self.assertEqual(status,200,raw);value=response_json(raw)['strategy'];self.assertEqual(value['revision'],3);self.assertEqual(value['active_version_id'],vid);self.assertIsNotNone(value['archived_at'])
        self.assertEqual(self.request('POST',path+'/archive',principal=self.principal(),body=archive)[0],412)
        status,_,raw=self.request('GET',path,principal=self.principal());self.assertIsNotNone(response_json(raw)['strategy']['archived_at'])
        status,_,raw=self.request('GET',path+'/versions/'+vid,principal=self.principal());self.assertEqual(response_json(raw)['version']['content_hash'],original_hash)
        status,_,raw=self.request('GET',path+'/runs/'+rid,principal=self.principal());self.assertEqual(status,200,raw);after=response_json(raw)['run']
        for field in ('request_hash','manifest','result','provenance'):self.assertEqual(after[field],before[field])
        self.assertEqual(self.request('POST',path+'/backtests',principal=self.principal(),body=test_body,headers={'Idempotency-Key':str(uuid4())})[0],409)
        self.assertEqual(self.request('POST',path+'/versions',principal=self.principal(),body={'name':'Archive PG','version':version_input(),'expected_revision':3},headers={'Idempotency-Key':str(uuid4())})[0],409)
        status,_,raw=self.request('POST',path+'/archive',principal=self.principal(),body={'archived':False,'expected_revision':3});self.assertEqual(status,200,raw);value=response_json(raw)['strategy'];self.assertIsNone(value['archived_at']);self.assertEqual(value['revision'],4);self.assertEqual(value['active_version_id'],vid)
        status,_,raw=self.request('GET',path+'/versions/'+vid,principal=self.principal());self.assertEqual(response_json(raw)['version']['content_hash'],original_hash)
        status,_,raw=self.request('POST',path+'/backtests',principal=self.principal(),body=test_body,headers={'Idempotency-Key':str(uuid4())});self.assertEqual(status,201,raw)

    def test_backtest_run_disposition_real_postgres_immutable_replay_owner_paging(self):
        from test_strategy_lab_filter_pipeline_bridge import version_input
        from test_strategy_lab_data_contracts import payload
        import time
        p=self.principal();other=self.principal(1);root='/api/v1/me/strategies'
        code,_,raw=self.request('POST',root,principal=p,body={'name':'Run visibility PG fixture','version':version_input()},headers={'Idempotency-Key':str(uuid4())})
        self.assertEqual(code,201,raw);strategy=response_json(raw)['strategy'];sid=strategy['id'];vid=strategy['versions'][0]['id'];path=root+'/'+sid
        code,_,raw=self.request('POST',path+'/import-validate',principal=p,body={'version_id':vid,'dataset':payload()});self.assertEqual(code,200,raw)
        body={'version_id':vid,**response_json(raw)['backtest_input']}
        keys=[str(uuid4()) for _ in range(4)];ids=[];original={}
        for key in keys:
            code,_,raw=self.request('POST',path+'/backtests',principal=p,body=body,headers={'Idempotency-Key':key});self.assertEqual(code,201,raw);rid=response_json(raw)['run']['run_id'];ids.append(rid)
            code,_,raw=self.request('GET',path+'/runs/'+rid,principal=p);self.assertEqual(code,200,raw);original[rid]=response_json(raw)['run']
        oldest,hidden,expiring,newest=ids;url=path+'/runs/'+hidden;disp=url+'/disposition'
        # Exact sibling page adds only retention; legacy summary/detail shape preserved.
        code,_,raw=self.request('GET',path+'/runs',principal=p);self.assertEqual(code,200,raw);legacy=response_json(raw)
        code,_,raw=self.request('GET',path+'/runs-visible',principal=p);self.assertEqual(code,200,raw);native=response_json(raw)
        self.assertEqual([{k:v for k,v in x.items() if k!='retention'} for x in native['items']],legacy['items'])
        self.assertTrue(all(x['retention']=={'revision':0,'state':'visible','expires_at':None,'managed':True,'read_only_reason':None,'physical_erasure_verified':False} for x in native['items']))
        self.assertEqual(self.request('GET',path+'/runs-visible',principal=other)[0],404)
        self.assertEqual(self.request('GET',url+'/retention',principal=other)[0],404)
        self.assertEqual(self.request('GET',url+'/retention')[0],401)
        future=(datetime.now(UTC)+timedelta(days=2)).isoformat();shorter=(datetime.now(UTC)+timedelta(days=1)).isoformat()
        expiry={'expected_revision':0,'action':'expire_at','expires_at':future,'confirmed':True}
        for patch in ({'confirmed':False},{'expected_revision':False},{'expires_at':'infinity'},{'extra':True}):
            self.assertEqual(self.request('POST',disp,principal=p,body={**expiry,**patch})[0],400)
        self.assertEqual(self.request('POST',disp,principal=p,csrf_verified=False,body=expiry)[0],503)
        self.assertEqual(self.request('POST',disp,principal=other,body=expiry)[0],404)
        code,_,raw=self.request('POST',disp,principal=p,body=expiry);self.assertEqual(code,200,raw);self.assertEqual(response_json(raw)['retention']['revision'],1)
        self.assertEqual(self.request('POST',disp,principal=p,body=expiry)[0],412)
        self.assertEqual(self.request('POST',disp,principal=p,body={**expiry,'expected_revision':1})[0],400)
        self.assertEqual(self.request('POST',disp,principal=p,body={**expiry,'expected_revision':1,'expires_at':shorter})[0],200)
        # Re-read exact immutable hash/payload and exact replay before disposition.
        self.assertEqual(response_json(self.request('GET',url,principal=p)[2])['run'],original[hidden])
        code,_,raw=self.request('POST',path+'/backtests',principal=p,body=body,headers={'Idempotency-Key':keys[1]});self.assertEqual(code,200,raw);self.assertEqual(response_json(raw)['run']['run_id'],hidden)
        hide={'expected_revision':2,'action':'hide','expires_at':None,'confirmed':True}
        code,_,raw=self.request('POST',disp,principal=p,body=hide);self.assertEqual(code,200,raw);self.assertEqual(response_json(raw)['retention']['state'],'hidden')
        for leaf in ('','/retention'):self.assertEqual(self.request('GET',url+leaf,principal=p)[0],404)
        self.assertEqual(self.request('POST',disp,principal=p,body=hide)[0],404)
        self.assertEqual(self.request('POST',path+'/backtests',principal=p,body=body,headers={'Idempotency-Key':keys[1]})[0],404)
        changed=copy.deepcopy(body);changed['manifest']['source_description']='other caller description'
        self.assertEqual(self.request('POST',path+'/backtests',principal=p,body=changed,headers={'Idempotency-Key':keys[1]})[0],404)
        # Real elapsed TTL on another run, no sleep based on wallclock assumption
        # beyond waiting until the server-stored bounded expiry.
        soon=datetime.now(UTC)+timedelta(seconds=1)
        code,_,raw=self.request('POST',path+'/runs/'+expiring+'/disposition',principal=p,body={**expiry,'expires_at':soon.isoformat()});self.assertEqual(code,200,raw)
        time.sleep(max(0,(soon-datetime.now(UTC)).total_seconds())+0.075)
        self.assertEqual(self.request('GET',path+'/runs/'+expiring,principal=p)[0],404)
        self.assertEqual(self.request('GET',path+'/runs/'+expiring+'/retention',principal=p)[0],404)
        self.assertEqual(self.request('POST',path+'/backtests',principal=p,body=body,headers={'Idempotency-Key':keys[2]})[0],404)
        from unittest.mock import patch
        # The disposable API CI job has no production cursor signing secret.
        # Supply a scoped, nonsecret fixture key only for these real page calls.
        with patch.dict(os.environ,{'TX_CURSOR_HMAC_KEY':hashlib.sha256(b'disposable-run-visibility-cursor-test').hexdigest()}):
            for route in ('/runs','/runs-visible'):
                code,_,raw=self.request('GET',path+route+'?limit=1',principal=p);self.assertEqual(code,200,raw);page=response_json(raw);self.assertEqual([x['run_id'] for x in page['items']],[newest]);self.assertTrue(page['has_more'])
                code,_,raw=self.request('GET',path+route+'?limit=1&cursor='+page['next_cursor'],principal=p);self.assertEqual(code,200,raw);last=response_json(raw);self.assertEqual([x['run_id'] for x in last['items']],[oldest]);self.assertFalse(last['has_more'])
        # Direct runtime rollback cannot resurrect a hidden key even outside HTTP.
        from psycopg.types.json import Jsonb
        source=original[hidden]
        with self.psycopg.connect(API_DSN) as conn:
            with self.assertRaises(self.psycopg.Error) as denied,conn.transaction():
                conn.execute('SELECT * FROM trade_x.record_my_backtest_run(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)',(self.sessions[0],self.owners[0],UUID(hidden),UUID(sid),UUID(vid),keys[1],source['request_hash'],Jsonb(source['manifest']),Jsonb(source['result']),Jsonb(source['provenance']))).fetchone()
            self.assertEqual(denied.exception.sqlstate,'P0002')
        with self.psycopg.connect(API_DSN) as conn:
            with self.assertRaises(self.psycopg.errors.InsufficientPrivilege),conn.transaction():conn.execute('SELECT * FROM trade_x.strategy_run_disposition').fetchall()
            with self.assertRaises(self.psycopg.errors.InsufficientPrivilege),conn.transaction():conn.execute('SELECT trade_x.run_visible_at(%s,%s,clock_timestamp())',(self.owners[0],UUID(hidden))).fetchone()
        with self.psycopg.connect(ADMIN_DSN) as conn:
            rows=conn.execute('SELECT id,request_hash,manifest,result,provenance FROM trade_x.strategy_run WHERE owner_id=%s AND strategy_id=%s',(self.owners[0],UUID(sid))).fetchall()
            self.assertEqual(len(rows),4)
            self.assertEqual({str(row[0]):list(row[1:]) for row in rows},{rid:[original[rid][field] for field in ('request_hash','manifest','result','provenance')] for rid in ids})
            self.assertEqual(conn.execute('SELECT count(*) FROM trade_x.strategy_run_disposition WHERE owner_id=%s AND strategy_id=%s',(self.owners[0],UUID(sid))).fetchone()[0],4)
            self.assertTrue(conn.execute("SELECT relforcerowsecurity FROM pg_class WHERE oid='trade_x.strategy_run_disposition'::regclass").fetchone()[0])
            conn.execute('SET LOCAL ROLE trade_x_foundation_function_owner')
            conn.execute("SELECT set_config('app.owner_id','',true)")
            self.assertEqual(conn.execute('SELECT count(*) FROM trade_x.strategy_run_disposition').fetchone()[0],0)
            conn.execute("SELECT set_config('app.owner_id',%s,true)",(str(self.owners[1]),))
            self.assertEqual(conn.execute('SELECT count(*) FROM trade_x.strategy_run_disposition WHERE owner_id=%s',(self.owners[0],)).fetchone()[0],0)

        code,_,raw=self.request('POST',path+'/backtests',principal=p,body=body,headers={'Idempotency-Key':str(uuid4())});self.assertEqual(code,201,raw);self.assertNotIn(response_json(raw)['run']['run_id'],ids)
 
    def test_recurring_session_orb_immutable_versions_owner_no_preview_run_real_postgres(self):
        # Same disposable PG DSNs/tenant fixture as the neighbouring tests,
        # exact summary route used by the browser, no provider or live data.
        from test_session_orb import SPEC,fixture
        root='/api/v1/me/strategies';principal=self.principal();name='Synthetic NQ ORB PG'
        create={'name':name,'version':SPEC,'response_mode':'summary'}
        status,_,raw=self.request('POST',root,principal=principal,body=create,headers={'Idempotency-Key':str(uuid4())})
        self.assertEqual(status,201,raw);summary=response_json(raw)['strategy'];sid=summary['id'];path=root+'/'+sid
        status,_,raw=self.request('GET',path+'/versions',principal=principal);self.assertEqual(status,200,raw)
        entry=response_json(raw)['items'][0];vid=entry['version_id'];old_hash=entry['content_hash']
        status,_,raw=self.request('GET',path+'/versions/'+vid,principal=principal);self.assertEqual(status,200,raw)
        old=response_json(raw)['version'];self.assertEqual(old['content_hash'],old_hash);self.assertEqual(old['spec']['parameters'],SPEC['parameters'])
        def run_count():
            with self.psycopg.connect(ADMIN_DSN) as conn:
                return conn.execute('SELECT count(*) FROM trade_x.strategy_run WHERE strategy_id=%s AND owner_id=%s',(sid,self.owners[0])).fetchone()[0]
        self.assertEqual(run_count(),0)
        data={'version_id':vid,'dataset':fixture()}
        status,headers,raw=self.request('POST',path+'/session-orb-preview',principal=principal,body=data)
        self.assertEqual(status,200,raw);self.assertEqual(headers['cache-control'],'no-store')
        out=response_json(raw);self.assertEqual(out['version_hash'],old_hash);self.assertEqual(out['version_id'],vid);self.assertFalse(out['persisted']);self.assertNotIn('bars',out);self.assertEqual(run_count(),0)
        self.assertEqual(self.request('POST',path+'/session-orb-preview',principal=self.principal(1),body=data)[0],404)
        self.assertEqual(self.request('GET',path+'/versions/'+vid,principal=self.principal(1))[0],404)
        updated=copy.deepcopy(SPEC);updated['parameters']['exit_after_bars']='6'
        edit={'name':name,'version':updated,'response_mode':'summary','expected_revision':1}
        status,_,raw=self.request('POST',path+'/versions',principal=principal,body=edit,headers={'Idempotency-Key':str(uuid4())});self.assertEqual(status,201,raw)
        status,_,raw=self.request('GET',path+'/versions',principal=principal);self.assertEqual(status,200,raw)
        newest=next(x for x in response_json(raw)['items'] if x['version_number']==2);self.assertNotEqual(newest['content_hash'],old_hash)
        status,_,raw=self.request('GET',path+'/versions/'+vid,principal=principal);self.assertEqual(status,200,raw);self.assertEqual(response_json(raw)['version'],old)
        self.assertEqual(run_count(),0)
        with self.psycopg.connect(ADMIN_DSN) as conn:
            rows=conn.execute('SELECT content_hash,spec FROM trade_x.strategy_version WHERE strategy_id=%s AND owner_id=%s ORDER BY version_number',(sid,self.owners[0])).fetchall()
        self.assertEqual(len(rows),2);self.assertEqual(rows[0],(old_hash,old['spec']));self.assertEqual(rows[1][1]['parameters']['exit_after_bars'],'6')
        self.assertNotIn('bars',rows[1][1])

    def test_advanced_v2_immutable_versions_and_no_preview_run_real_postgres(self):
        from test_strategy_lab_advanced_bridge import simple_spec,manual_dataset
        spec=simple_spec();status,_,raw=self.request('POST','/api/v1/me/strategies',principal=self.principal(),body={'name':'Advanced PG fixture','version':spec},headers={'Idempotency-Key':str(uuid4())})
        self.assertEqual(status,201,raw);initial=response_json(raw)['strategy'];sid=initial['id'];vid=initial['versions'][0]['id'];old_hash=initial['versions'][0]['content_hash'];path=f'/api/v1/me/strategies/{sid}'
        updated=copy.deepcopy(spec);p=json.loads(updated['parameters']['pipeline']);p['stages'][0]['group']['filters'][0]['right']['value']='101';updated['parameters']['pipeline']=json.dumps(p)
        status,_,raw=self.request('POST',path+'/versions',principal=self.principal(),body={'name':'Advanced PG fixture','version':updated,'expected_revision':1},headers={'Idempotency-Key':str(uuid4())});self.assertEqual(status,201,raw);v2=next(x for x in response_json(raw)['strategy']['versions'] if x['version_number']==2);self.assertNotEqual(v2['content_hash'],old_hash)
        status,_,raw=self.request('GET',path+'/versions/'+vid,principal=self.principal());self.assertEqual(status,200,raw);self.assertEqual(response_json(raw)['version']['content_hash'],old_hash);self.assertEqual(self.request('GET',path+'/versions/'+vid,principal=self.principal(1))[0],404)
        status,_,raw=self.request('POST',path+'/promotions',principal=self.principal(),body={'version_id':v2['id'],'expected_revision':2,'reason':'fixture'});self.assertEqual(status,200,raw)
        status,_,raw=self.request('POST','/api/v1/me/strategies/advanced-preview',principal=self.principal(),body={'version':updated,'dataset':manual_dataset(updated)});self.assertEqual(status,200,raw);self.assertFalse(response_json(raw)['persisted'])
        with self.psycopg.connect(ADMIN_DSN) as conn:self.assertEqual(conn.execute('SELECT count(*) FROM trade_x.strategy_run WHERE strategy_id=%s AND owner_id=%s',(sid,self.owners[0])).fetchone()[0],0)

    def test_capital_result_only_idempotent_owner_real_postgres(self):
        from test_strategy_lab_advanced_bridge import simple_spec,manual_dataset
        from test_strategy_lab_portfolio_simulation import legpolicy,policy
        from app.strategy_lab.persistence import result_payload,content_digest
        spec=simple_spec();status,_,raw=self.request('POST','/api/v1/me/strategies',principal=self.principal(),body={'name':'Capital PG fixture','version':spec},headers={'Idempotency-Key':str(uuid4())})
        self.assertEqual(status,201,raw);strategy=response_json(raw)['strategy'];sid=strategy['id'];vid=strategy['versions'][0]['id'];initial_hash=strategy['versions'][0]['content_hash'];path=f'/api/v1/me/strategies/{sid}'
        data=manual_dataset(spec);data['streams'][0]['bars'][1]['available_at']=data['streams'][0]['bars'][1]['bar_end']
        body={'version_id':vid,'dataset':data,'leg_policy':result_payload(legpolicy('1')),'portfolio_policy':result_payload(policy())}
        status,_,raw=self.request('POST',path+'/capital-preview',principal=self.principal(),body=body);self.assertEqual(status,200,raw);self.assertFalse(response_json(raw)['persisted'])
        with self.psycopg.connect(ADMIN_DSN) as conn:self.assertEqual(conn.execute('SELECT count(*) FROM trade_x.strategy_run WHERE strategy_id=%s AND owner_id=%s',(sid,self.owners[0])).fetchone()[0],0)
        self.assertEqual(self.request('POST',path+'/capital-preview',principal=self.principal(1),body=body)[0],404)
        key=str(uuid4());retained={**body,'rights_to_store_results':True}
        status,_,raw=self.request('POST',path+'/capital-backtest',principal=self.principal(),body=retained,headers={'Idempotency-Key':key});self.assertEqual(status,201,raw);run=response_json(raw)['run'];rid=run['run_id'];self.assertEqual(run['version_id'],vid);self.assertEqual(run['manifest']['versions'][0]['version_hash'],initial_hash);self.assertFalse(run['manifest']['raw_retained']);self.assertEqual(run['manifest']['manifest_hash'],content_digest({k:v for k,v in run['manifest'].items() if k!='manifest_hash'}))
        status,_,raw=self.request('POST',path+'/capital-backtest',principal=self.principal(),body=retained,headers={'Idempotency-Key':key});self.assertEqual(status,200,raw);self.assertEqual(response_json(raw)['run']['run_id'],rid)
        mutated=copy.deepcopy(retained);mutated['dataset']['source_description']='different source'
        self.assertEqual(self.request('POST',path+'/capital-backtest',principal=self.principal(),body=mutated,headers={'Idempotency-Key':key})[0],412)
        status,_,raw=self.request('GET',path+'/runs/'+rid,principal=self.principal());self.assertEqual(status,200,raw);history=response_json(raw)['run'];self.assertEqual(history['manifest'],run['manifest']);self.assertEqual(history['result'],run['result']);self.assertEqual(history['provenance'],run['provenance']);self.assertEqual(self.request('GET',path+'/runs/'+rid,principal=self.principal(1))[0],404)
        with self.psycopg.connect(ADMIN_DSN) as conn:
            rows=conn.execute('SELECT manifest,result,provenance FROM trade_x.strategy_run WHERE strategy_id=%s AND owner_id=%s',(sid,self.owners[0])).fetchall();self.assertEqual(len(rows),1)
            for column in rows[0]:self.assertNotIn('bars',column);self.assertNotIn('quotes',column);self.assertNotIn('dataset',column)
        self.assertEqual(self.request('POST',path+'/archive',principal=self.principal(),body={'expected_revision':1,'archived':True})[0],200)
        self.assertEqual(self.request('POST',path+'/capital-preview',principal=self.principal(),body=body)[0],409)
        multi={'portfolio_policy':body['portfolio_policy'],'legs':[{'strategy_id':sid,**{k:v for k,v in body.items() if k!='portfolio_policy'}}]}
        self.assertEqual(self.request('POST','/api/v1/me/strategies/portfolio-preview',principal=self.principal(),body=multi)[0],409)
        status,_,raw=self.request('POST',path+'/capital-backtest',principal=self.principal(),body=retained,headers={'Idempotency-Key':key});self.assertEqual(status,200,raw);self.assertEqual(response_json(raw)['run']['run_id'],rid)
        self.assertEqual(self.request('POST',path+'/capital-backtest',principal=self.principal(),body=retained,headers={'Idempotency-Key':str(uuid4())})[0],409)

    def test_scanner_news_real_postgres_owner_archive_no_runs(self):
        from test_strategy_lab_advanced_bridge import simple_spec
        from test_strategy_lab_screening_bridge import SCREEN,NEWS
        path='/api/v1/me/strategies';status,_,raw=self.request('POST',path,principal=self.principal(),body={'name':'G06 PG fixture','version':simple_spec()},headers={'Idempotency-Key':str(uuid4())})
        self.assertEqual(status,201,raw);row=response_json(raw)['strategy'];sid=row['id'];vid=row['versions'][0]['id'];p={**SCREEN,'versions':[{'strategy_id':sid,'version_id':vid}]}
        status,headers,raw=self.request('POST',path+'/screen-preview',principal=self.principal(),body=p);self.assertEqual(status,200,raw);self.assertFalse(response_json(raw)['persisted']);self.assertEqual(headers['cache-control'],'no-store');self.assertTrue(all(r['version_id']==vid for r in response_json(raw)['rows']))
        self.assertEqual(self.request('POST',path+'/screen-preview',principal=self.principal(1),body=p)[0],404)
        self.assertEqual(self.request('POST',path+'/news-preview',principal=self.principal(),body=NEWS)[0],200)
        self.assertEqual(self.request('POST',path+'/'+sid+'/archive',principal=self.principal(),body={'expected_revision':1,'archived':True})[0],200)
        self.assertEqual(self.request('POST',path+'/screen-preview',principal=self.principal(),body=p)[0],409)
        with self.psycopg.connect(ADMIN_DSN) as conn:self.assertEqual(conn.execute('SELECT count(*) FROM trade_x.strategy_run WHERE strategy_id=%s AND owner_id=%s',(sid,self.owners[0])).fetchone()[0],0)

    def test_study_real_postgres_immutable_versions_owner_no_write(self):
        from test_strategy_lab_research_study import study_input,grid
        from test_strategy_lab_portfolio_simulation import policy
        from app.strategy_lab.persistence import result_payload
        a,raw,config=study_input(optimizer=grid());spec={'rule':a.version.rule.value,'engine_version':a.version.engine_version,'parameters':dict(a.version.parameters)};root='/api/v1/me/strategies'
        status,_,body=self.request('POST',root,principal=self.principal(),body={'name':'G07 PG fixture','version':spec},headers={'Idempotency-Key':str(uuid4())});self.assertEqual(status,201,body);row=response_json(body)['strategy'];sid=row['id'];vid=row['versions'][0]['id'];h=row['versions'][0]['content_hash'];path=root+'/'+sid;p={'version_ids':[vid],'dataset':raw,'leg_policy':result_payload(a.policy),'portfolio_policy':result_payload(policy()),'config':config}
        status,headers,body=self.request('POST',path+'/research-preview',principal=self.principal(),body=p);self.assertEqual(status,200,body);out=response_json(body);self.assertEqual(out['status'],'completed_research_only');self.assertEqual(out['manifest']['base_version_hash'],h);self.assertFalse(out['persisted']);self.assertFalse(out['promotion_performed']);self.assertEqual(headers['cache-control'],'no-store')
        self.assertEqual(self.request('POST',path+'/research-preview',principal=self.principal(1),body=p)[0],404)
        status,_,body=self.request('GET',path,principal=self.principal());self.assertEqual(status,200,body);after=response_json(body)['strategy'];self.assertEqual(after['revision'],1);self.assertIsNone(after['active_version_id'])
        status,_,body=self.request('GET',path+'/versions/'+vid,principal=self.principal());self.assertEqual(status,200,body);self.assertEqual(response_json(body)['version']['content_hash'],h)
        with self.psycopg.connect(ADMIN_DSN) as conn:self.assertEqual(conn.execute('SELECT count(*) FROM trade_x.strategy_run WHERE strategy_id=%s AND owner_id=%s',(sid,self.owners[0])).fetchone()[0],0)
        self.assertEqual(self.request('POST',path+'/archive',principal=self.principal(),body={'expected_revision':1,'archived':True})[0],200);self.assertEqual(self.request('POST',path+'/research-preview',principal=self.principal(),body=p)[0],409)

    def test_rename_real_postgres_metadata_cas_preserves_replay_and_version(self):
        from test_strategy_lab_filter_pipeline_bridge import version_input
        root='/api/v1/me/strategies';p=self.principal();key=str(uuid4());create={'name':'G10 original metadata','version':version_input()}
        code,_,raw=self.request('POST',root,principal=p,body=create,headers={'Idempotency-Key':key});self.assertEqual(code,201,raw);row=response_json(raw)['strategy'];sid=row['id'];vid=row['versions'][0]['id'];path=root+'/'+sid
        code,_,raw=self.request('GET',path+'/versions/'+vid,principal=p);self.assertEqual(code,200,raw);original=response_json(raw)['version']
        code,_,raw=self.request('POST',path+'/promotions',principal=p,body={'expected_revision':1,'version_id':vid,'reason':'G10 explicit fixture'});self.assertEqual(code,200,raw)
        from test_strategy_lab_filter_pipeline_bridge import body_for
        from app.strategy_lab.persistence import version_from_record
        v=version_from_record({'version_id':vid,'strategy_id':sid,'version_number':1,'version_spec':original['spec'],'created_at':original['created_at']})
        code,_,raw=self.request('POST',path+'/backtests',principal=p,body=body_for(v),headers={'Idempotency-Key':str(uuid4())});self.assertEqual(code,201,raw);rid=response_json(raw)['run']['run_id'];code,_,raw=self.request('GET',path+'/runs/'+rid,principal=p);self.assertEqual(code,200,raw);original_run=response_json(raw)['run']
        rename={'expected_revision':2,'name':' Nuovo metadata G10 '};self.assertEqual(self.request('POST',path+'/rename',principal=self.principal(1),body=rename)[0],404);self.assertEqual(self.request('POST',path+'/rename',principal=p,csrf_verified=False,body=rename)[0],503)
        code,h,raw=self.request('POST',path+'/rename',principal=p,body=rename);self.assertEqual(code,200,raw);after=response_json(raw)['strategy'];self.assertEqual(after['name'],'Nuovo metadata G10');self.assertEqual(after['revision'],3);self.assertEqual(after['active_version_id'],vid);self.assertEqual(h['cache-control'],'no-store')
        self.assertEqual(self.request('POST',path+'/rename',principal=p,body=rename)[0],412);self.assertEqual(self.request('POST',path+'/rename',principal=p,body={'expected_revision':3,'name':' '} )[0],400)
        code,_,raw=self.request('GET',path+'/versions/'+vid,principal=p);self.assertEqual(code,200,raw);same=response_json(raw)['version'];self.assertEqual(same['spec'],original['spec']);self.assertEqual(same['content_hash'],original['content_hash']);self.assertEqual(same['strategy_name'],original['strategy_name']);code,_,raw=self.request('GET',path+'/runs/'+rid,principal=p);self.assertEqual(code,200,raw);self.assertEqual(response_json(raw)['run'],original_run)
        code,_,raw=self.request('POST',root,principal=p,body=create,headers={'Idempotency-Key':key});self.assertEqual(code,200,raw);self.assertEqual(response_json(raw)['strategy']['name'],'Nuovo metadata G10')
        with self.psycopg.connect(ADMIN_DSN) as conn:self.assertEqual(conn.execute('SELECT count(*) FROM trade_x.strategy_version WHERE strategy_id=%s AND owner_id=%s',(sid,self.owners[0])).fetchone()[0],1)

    def test_compact_writes_real_postgres_exact_replay_without_full_history(self):
        from test_strategy_lab_filter_pipeline_bridge import version_input
        from unittest.mock import patch
        root='/api/v1/me/strategies';p=self.principal();key=str(uuid4());create={'name':'G10 compact','version':version_input(),'response_mode':'summary'}
        with patch('app.main._load_strategy',side_effect=AssertionError('full history read forbidden')):
            code,_,raw=self.request('POST',root,principal=p,body=create,headers={'Idempotency-Key':key});self.assertEqual(code,201,raw);summary=response_json(raw)['strategy'];self.assertNotIn('versions',summary);sid=summary['id'];path=root+'/'+sid;self.assertEqual(self.request('POST',root,principal=p,body=create,headers={'Idempotency-Key':key})[0],200)
            edit={'name':'G10 compact','version':version_input(),'response_mode':'summary','expected_revision':1};ek=str(uuid4());code,_,raw=self.request('POST',path+'/versions',principal=p,body=edit,headers={'Idempotency-Key':ek});self.assertEqual(code,201,raw);self.assertNotIn('versions',response_json(raw)['strategy']);self.assertEqual(self.request('POST',path+'/versions',principal=p,body=edit,headers={'Idempotency-Key':ek})[0],200)
            self.assertEqual(self.request('POST',path+'/versions',principal=p,body={**edit,'expected_revision':2},headers={'Idempotency-Key':ek})[0],412);self.assertEqual(self.request('POST',path+'/versions',principal=self.principal(1),body=edit,headers={'Idempotency-Key':ek})[0],404)
            self.assertEqual(self.request('POST',path+'/archive',principal=p,body={'expected_revision':2,'archived':True})[0],200);self.assertEqual(self.request('POST',path+'/versions',principal=p,body=edit,headers={'Idempotency-Key':ek})[0],200)
        with self.psycopg.connect(ADMIN_DSN) as conn:self.assertEqual(conn.execute('SELECT count(*) FROM trade_x.strategy_version WHERE strategy_id=%s AND owner_id=%s',(sid,self.owners[0])).fetchone()[0],2)

    def test_adaptive_model_real_postgres_owner_version_no_write(self):
        from test_strategy_lab_adaptive_model import SETTINGS
        from app.strategy_lab.quant_spec import QUANT_RULE,QUANT_PARAMETERS,QUANT_ENGINE_VERSION
        root='/api/v1/me/strategies';p=self.principal()
        code,_,raw=self.request('POST',root,principal=p,body={'name':'G09 PG fixture','version':{'rule':QUANT_RULE,'parameters':QUANT_PARAMETERS,'engine_version':QUANT_ENGINE_VERSION}},headers={'Idempotency-Key':str(uuid4())});self.assertEqual(code,201,raw)
        row=response_json(raw)['strategy'];sid=row['id'];vid=row['versions'][0]['id'];h=row['versions'][0]['content_hash'];path=root+'/'+sid;body={'version_id':vid,'dataset':None,'settings':SETTINGS}
        self.assertEqual(self.request('POST',path+'/adaptive-preview',principal=p,body=body)[0],409)
        code,_,raw=self.request('POST',path+'/promotions',principal=p,body={'expected_revision':1,'version_id':vid,'reason':'G09 disposable explicit version selection'});self.assertEqual(code,200,raw)
        code,_,raw=self.request('POST',path+'/adaptive-preview',principal=p,body=body);self.assertEqual(code,200,raw);doc=response_json(raw);self.assertEqual(doc['manifest']['version_hash'],h);self.assertFalse(doc['persisted']);self.assertFalse(doc['promotion_eligible']);self.assertFalse(doc['promotion_performed'])
        self.assertEqual(self.request('POST',path+'/adaptive-preview',principal=self.principal(1),body=body)[0],404)
        code,_,raw=self.request('GET',path,principal=p);self.assertEqual(code,200,raw);after=response_json(raw)['strategy'];self.assertEqual(after['revision'],2);self.assertEqual(after['active_version_id'],vid)
        with self.psycopg.connect(ADMIN_DSN) as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM trade_x.strategy_run WHERE strategy_id=%s AND owner_id=%s',(sid,self.owners[0])).fetchone()[0],0)
            self.assertEqual(conn.execute('SELECT count(*) FROM trade_x.strategy_version WHERE strategy_id=%s AND owner_id=%s',(sid,self.owners[0])).fetchone()[0],1)
        self.assertEqual(self.request('POST',path+'/archive',principal=p,body={'expected_revision':2,'archived':True})[0],200);self.assertEqual(self.request('POST',path+'/adaptive-preview',principal=p,body=body)[0],409)

    def test_derived_history_real_postgres_pre_oos_overlap_idempotency_owner_and_archive(self):
        from test_strategy_lab_research_study import study_input,grid
        from test_strategy_lab_portfolio_simulation import policy
        from app.strategy_lab.persistence import result_payload,content_digest,canonical_json
        a,dataset,cfg=study_input(optimizer=grid());spec={'rule':a.version.rule.value,'engine_version':a.version.engine_version,'parameters':dict(a.version.parameters)};root='/api/v1/me/strategies';p=self.principal()
        def make(name):
            code,_,raw=self.request('POST',root,principal=p,body={'name':name,'version':spec},headers={'Idempotency-Key':str(uuid4())});self.assertEqual(code,201,raw);x=response_json(raw)['strategy'];return x['id'],x['versions'][0]['id']
        sid,vid=make('derived history A');sid2,vid2=make('derived history B');path=root+'/'+sid;path2=root+'/'+sid2
        payload={'kind':'chronological_study','expected_revision':1,'rights_to_store_derived':True,'input':{'version_ids':[vid],'dataset':dataset,'leg_policy':result_payload(a.policy),'portfolio_policy':result_payload(policy()),'config':cfg}};h={'Idempotency-Key':str(uuid4())}
        self.assertEqual(self.request('POST',path+'/research-preview',principal=p,body=payload['input'])[0],200)
        self.assertEqual(self.request('POST',path+'/research-history',principal=p,body={**payload,'rights_to_store_derived':False},headers=h)[0],400)
        self.assertEqual(self.request('POST',path+'/research-history',principal=p,csrf_verified=False,body=payload,headers=h)[0],503)
        self.assertEqual(self.request('POST',path+'/research-history',principal=self.principal(1),body=payload,headers=h)[0],404)
        self.assertEqual(response_json(self.request('GET',path+'/research-history',principal=p)[2])['records'],[])
        code,headers,raw=self.request('POST',path+'/research-history',principal=p,body=payload,headers=h);self.assertEqual(code,201,raw);self.assertEqual(headers['cache-control'],'no-store');r=response_json(raw)['record'];self.assertEqual(r['summary_digest'],content_digest(r['summary']));self.assertTrue(r['summary']['oos_opened']);self.assertEqual(r['registered_holdout']['overlap_count'],0);self.assertLessEqual(datetime.fromisoformat(r['registered_holdout']['registered_at']),datetime.fromisoformat(r['recorded_at']));self.assertEqual(r['summary']['lifetime_holdout_freshness'],'not_verified');self.assertNotIn('"bars":',canonical_json(r));self.assertNotIn('"quotes":',canonical_json(r));self.assertNotIn('"oos_ledger":',canonical_json(r))
        self.assertEqual(self.request('GET',path+'/research-history/'+r['id'],principal=self.principal(1))[0],404)
        code,_,raw=self.request('GET',path+'/research-history/'+r['id'],principal=p);self.assertEqual(code,200,raw);self.assertEqual(response_json(raw)['record'],r)
        code,_,raw=self.request('POST',path+'/research-history',principal=p,body=payload,headers=h);self.assertEqual(code,200,raw);self.assertTrue(response_json(raw)['replayed']);self.assertEqual(response_json(raw)['record'],r)
        self.assertEqual(self.request('POST',path+'/research-history',principal=p,body={**payload,'expected_revision':2},headers=h)[0],412)
        p2={**payload,'input':{**payload['input'],'version_ids':[vid2]}};code,_,raw=self.request('POST',path2+'/research-history',principal=p,body=p2,headers={'Idempotency-Key':str(uuid4())});self.assertEqual(code,201,raw);self.assertEqual(response_json(raw)['record']['registered_holdout']['overlap_count'],1)
        # Actual low-privilege EXECUTE with valid session but invalid nested
        # report/rights/digest/scope or reused unfinished registration is denied.
        from psycopg.types.json import Jsonb
        from app.strategy_lab.research_history import ns
        pending=uuid4();digest='a'*64;doc=r['summary'];reg=r['registered_holdout']
        def reserve(identifier,symbols=None):
            with self.psycopg.connect(API_DSN) as conn:
                return conn.execute('SELECT trade_x.reserve_my_research_holdout(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)',(p.session_hash,p.owner_id,UUID(sid),UUID(vid),r['version_hash'],1,identifier,digest,doc['selection_digest'],'chronological_study',doc['source_kind'],symbols or doc['symbols'],int(reg['start_ns']),int(reg['end_ns']),True)).fetchone()[0]
        self.assertEqual(reserve(pending)['overlap_count'],2)
        with self.assertRaises(self.psycopg.Error) as duplicate:reserve(pending)
        self.assertEqual(duplicate.exception.sqlstate,'TX003')
        with self.assertRaises(self.psycopg.Error) as wrong_symbols:reserve(uuid4(),['WRONG'])
        self.assertEqual(wrong_symbols.exception.sqlstate,'22023')
        newer=uuid4();self.assertEqual(reserve(newer)['overlap_count'],3)
        def record(summary,summary_hash=None,rights=True):
            with self.psycopg.connect(API_DSN) as conn:
                return conn.execute('SELECT trade_x.record_my_derived_research(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)',(p.session_hash,p.owner_id,UUID(sid),UUID(vid),r['version_hash'],1,pending,digest,'chronological_study',doc['source_kind'],summary_hash or content_digest(summary),Jsonb(summary),rights)).fetchone()[0]
        for mutate in (lambda x:x['scope'].update(bars=[{'price':'100'}]),lambda x:x['oos_metrics'].update(win_rate_pct=True),lambda x:x.update(calendar_verified=True),lambda x:x.update(lifetime_holdout_freshness='verified'),lambda x:x.update(symbols=['WRONG']),lambda x:x['scope'].update(leg_policy_digest='0'*64)):
            bad=copy.deepcopy(doc);mutate(bad)
            with self.assertRaises(self.psycopg.Error) as denied:record(bad)
            self.assertEqual(denied.exception.sqlstate,'22023')
        for bad_hash,rights in (('0'*64,True),(None,False)):
            with self.assertRaises(self.psycopg.Error) as denied:record(doc,bad_hash,rights)
            self.assertEqual(denied.exception.sqlstate,'22023')
        bad=copy.deepcopy(doc);bad['oos_window']['end_exclusive']=(datetime.fromisoformat(bad['oos_window']['end_exclusive'])+timedelta(seconds=1)).isoformat();bad['oos_metrics']['window']=bad['oos_window']
        with self.assertRaises(self.psycopg.Error) as denied:record(bad)
        self.assertEqual(denied.exception.sqlstate,'40001')
        listed=response_json(self.request('GET',path+'/research-history',principal=p)[2]);self.assertEqual(len(listed['incomplete_registered_attempts']),2);self.assertEqual(len(listed['records']),1)
        self.assertEqual(self.request('POST',path+'/archive',principal=p,body={'expected_revision':1,'archived':True})[0],200)
        self.assertEqual(self.request('POST',path+'/research-history',principal=p,body=payload,headers=h)[0],200)
        self.assertEqual(self.request('POST',path+'/research-history',principal=p,body=payload,headers={'Idempotency-Key':str(uuid4())})[0],409)
        with self.psycopg.connect(ADMIN_DSN) as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM trade_x.derived_research_record WHERE strategy_id=ANY(%s::uuid[])',([sid,sid2],)).fetchone()[0],2)
            self.assertEqual(conn.execute('SELECT count(*) FROM trade_x.research_holdout_registration WHERE strategy_id=ANY(%s::uuid[])',([sid,sid2],)).fetchone()[0],4)
            self.assertEqual(conn.execute('SELECT count(*) FROM trade_x.strategy_run WHERE strategy_id=ANY(%s::uuid[])',([sid,sid2],)).fetchone()[0],0)
        with self.psycopg.connect(API_DSN) as conn:
            with self.assertRaises(self.psycopg.errors.InsufficientPrivilege):conn.execute('SELECT * FROM trade_x.derived_research_record').fetchall()

    def test_native_legacy_and_quant_import_real_postgres(self):
        from test_strategy_lab_native_import import legacy_setup
        from test_quant_import import source_fixture
        from app.strategy_lab.quant_spec import QUANT_RULE,QUANT_ENGINE_VERSION,QUANT_PARAMETERS
        from app.strategy_lab.persistence import content_digest
        def has_raw_bars(value):
            if isinstance(value,dict):return 'bars' in value or any(has_raw_bars(v) for v in value.values())
            if isinstance(value,list):return any(has_raw_bars(v) for v in value)
            return False
        p=self.principal();root='/api/v1/me/strategies';v,raw=legacy_setup()
        code,_,body=self.request('POST',root,principal=p,body={'name':'Native legacy fixture','version':{'rule':v.rule.value,'engine_version':v.engine_version,'parameters':dict(v.parameters)}},headers={'Idempotency-Key':str(uuid4())});self.assertEqual(code,201,body);row=response_json(body)['strategy'];sid=row['id'];vid=row['versions'][0]['id'];path=root+'/'+sid;body={'version_id':vid,'dataset':raw}
        self.assertEqual(self.request('POST',path+'/import-validate',principal=self.principal(1),body=body)[0],404)
        code,_,result=self.request('POST',path+'/import-validate',principal=p,body=body);self.assertEqual(code,200,result);d=response_json(result);self.assertTrue(d['valid']);self.assertFalse(d['persisted']);self.assertEqual(response_json(self.request('GET',path+'/runs',principal=p)[2])['items'],[])
        key={'Idempotency-Key':str(uuid4())};bt={'version_id':vid,**d['backtest_input']};bad=copy.deepcopy(bt);bad['manifest']['rights_to_use_and_store_results']=False;self.assertEqual(self.request('POST',path+'/backtests',principal=p,body=bad,headers=key)[0],400)
        code,_,result=self.request('POST',path+'/backtests',principal=p,body=bt,headers=key);self.assertEqual(code,201,result);run=response_json(result)['run'];self.assertEqual(run['manifest']['manifest_digest_schema'],'legacy-guided-manifest-v1');self.assertEqual(run['provenance']['legacy_scope']['symbol'],'TEST');self.assertEqual(run['result']['manifest_hash'],run['manifest']['manifest_hash']);self.assertEqual(run['manifest']['dataset_coverage'],d['dataset_manifest']['dataset_coverage']);self.assertFalse(has_raw_bars(run));self.assertEqual(self.request('POST',path+'/backtests',principal=p,body=bt,headers=key)[0],200)
        code,_,body=self.request('POST',root,principal=p,body={'name':'Native quant preflight fixture','version':{'rule':QUANT_RULE,'engine_version':QUANT_ENGINE_VERSION,'parameters':dict(QUANT_PARAMETERS)}},headers={'Idempotency-Key':str(uuid4())});self.assertEqual(code,201,body);q=response_json(body)['strategy'];qid=q['id'];qvid=q['versions'][0]['id'];qp=root+'/'+qid
        _,_,data,_=source_fixture();req={'version_id':qvid,'dataset':data};preflight={**req,'quantity_units_asserted':True,'bar_volume_unit':'quantity'};self.assertEqual(self.request('POST',qp+'/quant-import-validate',principal=p,body=preflight)[0],409)
        self.assertEqual(self.request('POST',qp+'/promotions',principal=p,body={'expected_revision':1,'version_id':qvid,'reason':'explicit quant fixture activate'})[0],200)
        self.assertEqual(self.request('POST',qp+'/quant-import-validate',principal=self.principal(1),body=preflight)[0],404);self.assertEqual(self.request('POST',qp+'/quant-import-validate',principal=p,body=preflight,csrf_verified=False)[0],503)
        for invalid in (req,{**preflight,'quantity_units_asserted':False},{**preflight,'bar_volume_unit':'unknown_or_ticks'}):self.assertEqual(self.request('POST',qp+'/quant-import-validate',principal=p,body=invalid)[0],400)
        code,_,body=self.request('POST',qp+'/quant-import-validate',principal=p,body=preflight);self.assertEqual(code,200,body);check=response_json(body);self.assertTrue(check['quantity_units_asserted']);self.assertFalse(check['quantity_units_verified']);self.assertFalse(check['persisted']);self.assertEqual(check['source_snapshot_sha256'],content_digest(data));self.assertEqual(response_json(self.request('GET',qp+'/runs',principal=p)[2])['items'],[])
        code,_,body=self.request('POST',qp+'/quant-import',principal=p,body=req,headers={'Idempotency-Key':str(uuid4())});self.assertEqual(code,201,body);stored=response_json(body)['run'];self.assertEqual(stored['manifest']['source_snapshot_sha256'],check['source_snapshot_sha256']);self.assertEqual(stored['result']['source_snapshot'],data);self.assertFalse(stored['provenance']['provider_verified'])
        with self.psycopg.connect(ADMIN_DSN) as conn:self.assertEqual(conn.execute('SELECT count(*) FROM trade_x.strategy_run WHERE strategy_id=ANY(%s::uuid[])',([sid,qid],)).fetchone()[0],2)

    def test_compact_portfolio_history_real_postgres_owner_cas_replay_disposition(self):
        from test_strategy_lab_portfolio_history import fixture_body
        from app.strategy_lab.portfolio_history import scope_doc
        from app.strategy_lab.persistence import content_digest,canonical_json
        from psycopg.types.json import Jsonb
        from decimal import Decimal as D
        a,b,versions,body=fixture_body();p=self.principal();root='/api/v1/me/strategies';path=root+'/portfolio-history';h={'Idempotency-Key':str(uuid4())};ids=[]
        for v,leg in zip(versions,body['legs']):
            spec={'rule':v.rule.value,'engine_version':v.engine_version,'parameters':dict(v.parameters)}
            code,_,raw=self.request('POST',root,principal=p,body={'name':'compact portfolio disposable '+v.version_id,'version':spec},headers={'Idempotency-Key':str(uuid4())});self.assertEqual(code,201,raw);x=response_json(raw)['strategy'];sid=x['id'];vid=x['versions'][0]['id'];ids.append(sid);leg.update(strategy_id=sid,version_id=vid,expected_revision=2)
            code,_,raw=self.request('POST',root+'/'+sid+'/promotions',principal=p,body={'expected_revision':1,'version_id':vid,'reason':'compact portfolio fixture'});self.assertEqual(code,200,raw)
        preview={'legs':[{k:v for k,v in x.items() if k!='expected_revision'} for x in body['legs']],'portfolio_policy':body['portfolio_policy']}
        self.assertEqual(self.request('POST',root+'/portfolio-preview',principal=p,body=preview)[0],200)
        self.assertEqual(response_json(self.request('GET',path,principal=p)[2])['records'],[])
        self.assertEqual(self.request('POST',path,principal=p,body={**body,'rights_to_store_derived':False},headers=h)[0],400);self.assertEqual(self.request('POST',path,principal=p,body=body,headers=h,csrf_verified=False)[0],503);self.assertEqual(self.request('POST',path,principal=self.principal(1),body=body,headers=h)[0],404)
        stale=copy.deepcopy(body);stale['legs'][0]['expected_revision']=1;self.assertEqual(self.request('POST',path,principal=p,body=stale,headers=h)[0],412)
        code,headers,raw=self.request('POST',path,principal=p,body=body,headers=h);self.assertEqual(code,201,raw);self.assertEqual(headers['cache-control'],'no-store');r=response_json(raw)['record'];doc=r['summary'];url=path+'/'+r['id'];self.assertEqual(D(doc['metrics']['final_cash']),D(1011));self.assertEqual(D(doc['metrics']['fees']),D('4.6'));self.assertEqual(r['summary_digest'],content_digest(doc));self.assertEqual(doc['scope_digest'],content_digest(scope_doc(doc)));self.assertFalse(doc['raw_retained']);self.assertFalse(doc['order_execution']);self.assertEqual([x['strategy_id'] for x in doc['bindings']],sorted(ids));self.assertEqual(r['retention']['revision'],0)
        for k in ('rates','ledger','fills','quotes','bars','trades','source_description','open_positions','decision_trace'):self.assertNotIn('"'+k+'":',canonical_json(doc))
        self.assertEqual(self.request('GET',url,principal=self.principal(1))[0],404);self.assertEqual(response_json(self.request('GET',path,principal=self.principal(1))[2])['records'],[])
        self.assertEqual(response_json(self.request('GET',url,principal=p)[2])['record'],r)
        code,_,raw=self.request('POST',path,principal=p,body=body,headers=h);self.assertEqual(code,200,raw);self.assertEqual(response_json(raw)['record'],r);self.assertTrue(response_json(raw)['replayed'])
        self.assertEqual(self.request('POST',path,principal=p,body=stale,headers=h)[0],412)
        # Direct runtime EXECUTE cannot retain raw nested fields, unknown
        # bindings, malformed digests or mismatched immutable scope/revision.
        def direct(d,rights=True,key='b'*64):
            with self.psycopg.connect(API_DSN) as conn:return conn.execute('SELECT trade_x.record_my_portfolio_research(%s,%s,%s,%s,%s,%s,%s,%s)',(p.session_hash,p.owner_id,uuid4(),key,d['request_hash'],content_digest(d),Jsonb(d),rights)).fetchone()[0]
        for mutate,state in ((lambda x:x['extension'].update(rates=[1]),'22023'),(lambda x:x['metrics'].update(fills=['raw']),'22023'),(lambda x:x.update(source_kind='synthetic'),'22023'),(lambda x:x['bindings'][0].update(symbol='WRONG'),'22023'),(lambda x:x['bindings'][0].update(simulation_digest='0'*64),'22023'),(lambda x:x['bindings'][0].update(version_hash='0'*64),'P0002'),(lambda x:x['bindings'][0].update(revision=1),'40001')):
            bad=copy.deepcopy(doc);mutate(bad);bad['scope_digest']=content_digest(scope_doc(bad))
            with self.assertRaises(self.psycopg.Error) as denied:direct(bad)
            self.assertEqual(denied.exception.sqlstate,state)
        for updates in ({'initial_cash':'0'},{'fees':'-1'},{'short_collateral':'-2'},{'final_gross_exposure':'-5'},{'final_equity':None},{'final_gross_exposure':None},{'final_gross_exposure':'1'},{'short_collateral':'1'},{'final_equity':'1'}):
            bad=copy.deepcopy(doc);bad['metrics'].update(updates)
            with self.assertRaises(self.psycopg.Error) as denied:direct(bad)
            self.assertEqual(denied.exception.sqlstate,'22023')
        # Two actual, different active strategies on the same instrument are
        # not a valid shared-capital portfolio, even with resealed compact scope.
        spec={'rule':a.version.rule.value,'engine_version':a.version.engine_version,'parameters':dict(a.version.parameters)}
        code,_,raw=self.request('POST',root,principal=p,body={'name':'duplicate actual instrument disposable','version':spec},headers={'Idempotency-Key':str(uuid4())});self.assertEqual(code,201,raw);x=response_json(raw)['strategy'];extra=x['id'];ev=x['versions'][0]
        code,_,raw=self.request('POST',root+'/'+extra+'/promotions',principal=p,body={'expected_revision':1,'version_id':ev['id'],'reason':'duplicate actual instrument reject'});self.assertEqual(code,200,raw)
        bad=copy.deepcopy(doc);original=next(b for b in bad['bindings'] if b['strategy_id']==ids[0]);duplicate={**original,'strategy_id':extra,'version_id':ev['id'],'version_hash':ev['content_hash'],'revision':2};bad['bindings']=sorted([original,duplicate],key=lambda b:b['strategy_id']);bad['scope_digest']=content_digest(scope_doc(bad))
        with self.assertRaises(self.psycopg.Error) as denied:direct(bad)
        self.assertEqual(denied.exception.sqlstate,'22023');self.assertIn('duplicate portfolio instrument',str(denied.exception))
        bad=copy.deepcopy(doc);bad['bindings'][0]['leg_policy_digest']='0'*64
        with self.assertRaises(self.psycopg.Error) as denied:direct(bad)
        self.assertEqual(denied.exception.sqlstate,'22023')
        with self.assertRaises(self.psycopg.Error) as denied:direct(doc,False)
        self.assertEqual(denied.exception.sqlstate,'22023')
        key_digest=content_digest({'purpose':'portfolio-derived-history-v1','key':h['Idempotency-Key']})
        with self.assertRaises(self.psycopg.Error) as denied:direct(doc,key=key_digest)
        self.assertEqual(denied.exception.sqlstate,'40001')
        # A separate explicit retry is a different immutable record, not a
        # restoration. Expiry is server-enforced and retains the lifetime cap.
        h2={'Idempotency-Key':str(uuid4())};code,_,raw=self.request('POST',path,principal=p,body=body,headers=h2);self.assertEqual(code,201,raw);r2=response_json(raw)['record'];url2=path+'/'+r2['id'];self.assertNotEqual(r2['id'],r['id'])
        soon=(datetime.now(timezone.utc)+timedelta(seconds=1)).isoformat();self.assertEqual(self.request('POST',url2+'/disposition',principal=p,body={'action':'expire_at','expected_revision':0,'expires_at':soon,'confirmed':True})[0],200)
        with self.psycopg.connect(ADMIN_DSN) as conn:conn.execute('SELECT pg_sleep(1.05)')
        self.assertEqual(self.request('GET',url2,principal=p)[0],404);self.assertEqual(self.request('POST',path,principal=p,body=body,headers=h2)[0],404)
        self.assertEqual(self.request('POST',root+'/'+ids[0]+'/archive',principal=p,body={'expected_revision':2,'archived':True})[0],200)
        with self.assertRaises(self.psycopg.Error) as denied:direct(doc)
        self.assertEqual(denied.exception.sqlstate,'TX002')
        code,_,raw=self.request('POST',path,principal=p,body=body,headers=h);self.assertEqual(code,200,raw);self.assertEqual(response_json(raw)['record'],r)
        self.assertEqual(self.request('POST',path,principal=p,body=body,headers={'Idempotency-Key':str(uuid4())})[0],409)
        d=url+'/disposition';later=(datetime.now(timezone.utc)+timedelta(days=1)).isoformat();expiry={'action':'expire_at','expected_revision':0,'expires_at':later,'confirmed':True}
        self.assertEqual(self.request('POST',d,principal=self.principal(1),body=expiry)[0],404);self.assertEqual(self.request('POST',d,principal=p,body={**expiry,'confirmed':False})[0],400)
        self.assertEqual(self.request('POST',d,principal=p,body=expiry)[0],200);self.assertEqual(self.request('POST',d,principal=p,body=expiry)[0],412);self.assertEqual(self.request('POST',d,principal=p,body={**expiry,'expected_revision':1})[0],400)
        new=response_json(self.request('GET',url,principal=p)[2])['record'];self.assertEqual(new['summary'],doc);self.assertEqual(new['summary_digest'],r['summary_digest']);self.assertEqual(new['retention']['revision'],1)
        hide={'action':'hide','expires_at':None,'expected_revision':1,'confirmed':True};self.assertEqual(self.request('POST',d,principal=p,body=hide)[0],200);self.assertEqual(self.request('GET',url,principal=p)[0],404);self.assertEqual(self.request('POST',path,principal=p,body=body,headers=h)[0],404);self.assertEqual(self.request('POST',d,principal=p,body=hide)[0],404)
        listed=response_json(self.request('GET',path,principal=p)[2]);self.assertEqual(listed['records'],[]);self.assertEqual(listed['hidden_or_expired_count'],2)
        with self.psycopg.connect(ADMIN_DSN) as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM trade_x.portfolio_research_record WHERE owner_id=%s',(p.owner_id,)).fetchone()[0],2);self.assertEqual(conn.execute('SELECT count(*) FROM trade_x.portfolio_research_disposition WHERE owner_id=%s',(p.owner_id,)).fetchone()[0],3);self.assertEqual(conn.execute('SELECT count(*) FROM trade_x.strategy_run WHERE strategy_id=ANY(%s::uuid[])',(ids,)).fetchone()[0],0)
        with self.psycopg.connect(API_DSN) as conn:
            with self.assertRaises(self.psycopg.errors.InsufficientPrivilege):conn.execute('SELECT * FROM trade_x.portfolio_research_record').fetchall()
        with self.psycopg.connect(API_DSN) as conn:
            with self.assertRaises(self.psycopg.errors.InsufficientPrivilege):conn.execute('SELECT * FROM trade_x.portfolio_research_disposition').fetchall()

    def test_context_prior_history_and_logical_disposition_real_postgres(self):
        from test_strategy_lab_research_study import study_input
        from test_strategy_lab_portfolio_simulation import policy
        from app.strategy_lab.persistence import result_payload,content_digest
        a,dataset,cfg=study_input();spec={'rule':a.version.rule.value,'engine_version':a.version.engine_version,'parameters':dict(a.version.parameters)};root='/api/v1/me/strategies';p=self.principal()
        # Distinct synthetic symbol keeps this actual owner-wide OOS overlap test
        # independent of earlier/later historical fixtures; no baseline reset.
        pipe=json.loads(spec['parameters']['pipeline']);pipe['streams'][0]['symbol']='CTXTTL';spec['parameters']['pipeline']=json.dumps(pipe);dataset['streams'][0]['stream']['symbol']='CTXTTL'
        code,_,raw=self.request('POST',root,principal=p,body={'name':'context retention isolated','version':spec},headers={'Idempotency-Key':str(uuid4())});self.assertEqual(code,201,raw);x=response_json(raw)['strategy'];sid=x['id'];vid=x['versions'][0]['id'];path=root+'/'+sid
        updated=copy.deepcopy(spec);pipe=json.loads(updated['parameters']['pipeline']);pipe['stages'][0]['group']['filters'][0]['right']['value']='99';updated['parameters']['pipeline']=json.dumps(pipe)
        code,_,raw=self.request('POST',path+'/versions',principal=p,body={'name':'context retention isolated','version':updated,'expected_revision':1},headers={'Idempotency-Key':str(uuid4())});self.assertEqual(code,201,raw);vid2=next(v['id'] for v in response_json(raw)['strategy']['versions'] if v['version_number']==2)
        body={'kind':'chronological_study','expected_revision':2,'rights_to_store_derived':True,'input':{'version_ids':[vid,vid2],'dataset':dataset,'leg_policy':result_payload(a.policy),'portfolio_policy':result_payload(policy()),'config':cfg}};h={'Idempotency-Key':str(uuid4())}
        code,_,raw=self.request('POST',path+'/research-history',principal=p,body=body,headers=h);self.assertEqual(code,201,raw);r=response_json(raw)['record'];url=path+'/research-history/'+r['id'];disp=url+'/disposition';s=r['summary'];self.assertEqual(r['retention']['revision'],0);self.assertEqual(r['retention']['state'],'visible')
        rank={'version_ids':[vid,vid2],'scope_digest':s['scope_digest'],'source_kind':s['source_kind'],'context':s['context_rows'][0]['context'],'decision_at':datetime.now(timezone.utc).isoformat(),'min_closed_cycles':1,'min_matched_windows':2}
        code,_,raw=self.request('POST',path+'/context-ranking',principal=p,body=rank);self.assertEqual(code,200,raw);out=response_json(raw);self.assertEqual(out['status'],'prior_context_diagnostic',raw);self.assertEqual(len(out['matched_windows']),2);self.assertFalse(out['oos_used']);self.assertFalse(out['promotion_performed'])
        self.assertEqual(self.request('POST',path+'/context-ranking',principal=self.principal(1),body=rank)[0],404)
        past={**rank,'decision_at':r['recorded_at']};code,_,raw=self.request('POST',path+'/context-ranking',principal=p,body=past);self.assertEqual(code,200,raw);self.assertIsNone(response_json(raw)['suggested_version_id'])
        future=(datetime.now(timezone.utc)+timedelta(days=2)).isoformat();shorter=(datetime.now(timezone.utc)+timedelta(days=1)).isoformat();expiry={'action':'expire_at','expected_revision':0,'expires_at':future,'confirmed':True}
        self.assertEqual(self.request('POST',disp,principal=p,body={**expiry,'confirmed':False})[0],400);self.assertEqual(self.request('POST',disp,principal=p,csrf_verified=False,body=expiry)[0],503);self.assertEqual(self.request('POST',disp,principal=self.principal(1),body=expiry)[0],404)
        self.assertEqual(self.request('POST',disp,principal=p,body=expiry)[0],200)
        self.assertEqual(self.request('POST',disp,principal=p,body=expiry)[0],412);self.assertEqual(self.request('POST',disp,principal=p,body={**expiry,'expected_revision':1})[0],400)
        self.assertEqual(self.request('POST',disp,principal=p,body={**expiry,'expected_revision':1,'expires_at':shorter})[0],200)
        code,_,raw=self.request('GET',url,principal=p);self.assertEqual(code,200,raw);changed=response_json(raw)['record'];self.assertEqual(changed['summary_digest'],r['summary_digest']);self.assertEqual(changed['summary'],r['summary']);self.assertEqual(changed['retention']['revision'],2)
        hide={'action':'hide','expires_at':None,'expected_revision':2,'confirmed':True};code,_,raw=self.request('POST',disp,principal=p,body=hide);self.assertEqual(code,200,raw);self.assertEqual(response_json(raw)['retention']['state'],'hidden');self.assertFalse(response_json(raw)['retention']['physical_erasure_verified'])
        self.assertEqual(self.request('GET',url,principal=p)[0],404);self.assertEqual(self.request('POST',path+'/research-history',principal=p,body=body,headers=h)[0],404);self.assertEqual(self.request('POST',disp,principal=p,body=hide)[0],404)
        out=response_json(self.request('GET',path+'/research-history',principal=p)[2]);self.assertEqual(out['records'],[]);self.assertEqual(out['hidden_or_expired_count'],1);self.assertEqual(out['incomplete_registered_attempts'],[])
        code,_,raw=self.request('POST',path+'/context-ranking',principal=p,body=rank);self.assertEqual(code,200,raw);self.assertIsNone(response_json(raw)['suggested_version_id'])
        # The previous holdout remains registered, even if hidden. A new explicit
        # attempt may be recorded and counts the overlap; not a replay resurrection.
        code,_,raw=self.request('POST',path+'/research-history',principal=p,body=body,headers={'Idempotency-Key':str(uuid4())});self.assertEqual(code,201,raw);r2=response_json(raw)['record'];self.assertEqual(r2['registered_holdout']['overlap_count'],1)
        d2=path+'/research-history/'+r2['id']+'/disposition';soon=(datetime.now(timezone.utc)+timedelta(seconds=1)).isoformat();self.assertEqual(self.request('POST',d2,principal=p,body={**expiry,'expires_at':soon})[0],200)
        with self.psycopg.connect(ADMIN_DSN) as conn:
            conn.execute('SELECT pg_sleep(1.05)');self.assertEqual(conn.execute('SELECT count(*) FROM trade_x.derived_research_record WHERE strategy_id=%s',(sid,)).fetchone()[0],2);self.assertEqual(conn.execute('SELECT count(*) FROM trade_x.research_holdout_registration WHERE strategy_id=%s',(sid,)).fetchone()[0],2);self.assertEqual(conn.execute('SELECT count(*) FROM trade_x.derived_research_disposition WHERE strategy_id=%s',(sid,)).fetchone()[0],4)
        self.assertEqual(self.request('GET',path+'/research-history/'+r2['id'],principal=p)[0],404);self.assertEqual(self.request('POST',d2,principal=p,body={**expiry,'expected_revision':1})[0],404)
        self.assertEqual(response_json(self.request('GET',path+'/research-history',principal=p)[2])['hidden_or_expired_count'],2)
        with self.psycopg.connect(API_DSN) as conn:
            with self.assertRaises(self.psycopg.errors.InsufficientPrivilege):conn.execute('SELECT * FROM trade_x.derived_research_disposition').fetchall()
        with self.psycopg.connect(API_DSN) as conn:
            with self.assertRaises(self.psycopg.errors.InsufficientPrivilege):conn.execute('SELECT trade_x.derived_visibility(%s,%s)',(p.owner_id,UUID(r['id']))).fetchone()

    def test_derived_model_real_postgres_no_auto_promotion_and_explicit_retention(self):
        from test_strategy_lab_adaptive_model import SETTINGS
        from app.strategy_lab.quant_spec import QUANT_RULE,QUANT_PARAMETERS,QUANT_ENGINE_VERSION
        from app.strategy_lab.persistence import content_digest
        root='/api/v1/me/strategies';p=self.principal();code,_,raw=self.request('POST',root,principal=p,body={'name':'derived model fixture','version':{'rule':QUANT_RULE,'parameters':QUANT_PARAMETERS,'engine_version':QUANT_ENGINE_VERSION}},headers={'Idempotency-Key':str(uuid4())});self.assertEqual(code,201,raw);r=response_json(raw)['strategy'];sid=r['id'];vid=r['versions'][0]['id'];path=root+'/'+sid;input={'version_id':vid,'dataset':None,'settings':SETTINGS};payload={'kind':'offline_model','expected_revision':2,'rights_to_store_derived':True,'input':input};h={'Idempotency-Key':str(uuid4())}
        self.assertEqual(self.request('POST',path+'/research-history',principal=p,body=payload,headers=h)[0],412)
        self.assertEqual(self.request('POST',path+'/research-history',principal=p,body={**payload,'expected_revision':1},headers=h)[0],409)
        self.assertEqual(self.request('POST',path+'/promotions',principal=p,body={'expected_revision':1,'version_id':vid,'reason':'derived model fixture'})[0],200)
        code,_,raw=self.request('POST',path+'/research-history',principal=p,body=payload,headers=h);self.assertEqual(code,201,raw);rec=response_json(raw)['record'];self.assertEqual(rec['summary_digest'],content_digest(rec['summary']));model=rec['summary']['model'];self.assertEqual(model['model_digest'],content_digest({k:v for k,v in model.items() if k!='model_digest'}));self.assertTrue(rec['summary']['oos_opened']);self.assertFalse(rec['summary']['promotion_performed']);self.assertEqual(rec['kind'],'offline_model')
        with self.psycopg.connect(ADMIN_DSN) as conn:
            self.assertEqual(conn.execute('SELECT revision,active_version_id FROM trade_x.strategy WHERE id=%s',(sid,)).fetchone(),(2,__import__('uuid').UUID(vid)))
            self.assertEqual(conn.execute('SELECT count(*) FROM trade_x.strategy_run WHERE strategy_id=%s',(sid,)).fetchone()[0],0)

    def test_generated_coverage_roundtrip_real_postgres(self):
        # Actual G02 dry-run -> append-only historical run on the disposable
        # integration database. No provider data or production DSN.
        from test_strategy_lab_filter_pipeline_bridge import version_input
        from test_strategy_lab_data_contracts import payload
        key=str(uuid4())
        status,_,raw=self.request('POST','/api/v1/me/strategies',principal=self.principal(),
             body={'name':'Coverage proof PG','version':version_input()},headers={'Idempotency-Key':key})
        self.assertEqual(status,201,raw)
        strategy=response_json(raw)['strategy'];sid=strategy['id'];vid=strategy['versions'][0]['id']
        source=payload();source['rows']=[r for i,r in enumerate(source['rows']) if i not in (0,4)]
        path=f'/api/v1/me/strategies/{sid}'
        status,_,raw=self.request('POST',path+'/import-validate',principal=self.principal(),body={'version_id':vid,'dataset':source})
        self.assertEqual(status,200,raw);dry=response_json(raw);self.assertTrue(dry['valid'])
        proof=dry['dataset_manifest']['dataset_coverage'];self.assertEqual(proof['expected_decisions'],5)
        self.assertEqual(proof['leading_missing_decisions'],1);self.assertEqual(proof['trailing_missing_decisions'],1)
        body={'version_id':vid,**dry['backtest_input']};run_key=str(uuid4())
        status,_,raw=self.request('POST',path+'/backtests',principal=self.principal(),body=body,headers={'Idempotency-Key':run_key})
        self.assertEqual(status,201,raw);run=response_json(raw)['run']
        for field in ('manifest','result','provenance'):
            self.assertEqual(run[field]['dataset_coverage'],proof);self.assertNotIn('bars',run[field])
        status,_,raw=self.request('GET',path+'/runs/'+run['run_id'],principal=self.principal())
        self.assertEqual(status,200,raw);self.assertEqual(response_json(raw)['run']['manifest']['dataset_coverage'],proof)
        self.assertEqual(self.request('GET',path+'/runs/'+run['run_id'],principal=self.principal(1))[0],404)
        with self.psycopg.connect(ADMIN_DSN) as conn:
            rows=conn.execute('SELECT manifest,result,provenance FROM trade_x.strategy_run WHERE strategy_id=%s AND owner_id=%s',(sid,self.owners[0])).fetchall()
            self.assertEqual(len(rows),1)
            for column in rows[0]:self.assertEqual(column['dataset_coverage'],proof)
        bad=copy.deepcopy(body);bad['manifest']['dataset_coverage']['expected_decisions']=0
        self.assertEqual(self.request('POST',path+'/backtests',principal=self.principal(),body=bad,headers={'Idempotency-Key':str(uuid4())})[0],400)

    def test_anonymous_client_owner_and_untrusted_csrf_fail_closed(self):
        status, _headers, body = self.request(
            "POST",
            "/api/v1/me/strategies",
            headers={
                "X-Owner-ID": str(self.owners[0]),
                "X-CSRF-Token": "client-supplied",
                "Idempotency-Key": str(uuid4()),
            },
            body={"name": "must not persist", "version": self.version_payload()},
        )
        self.assertEqual(status, 401)
        self.assertEqual(response_json(body)["error"]["code"], "unauthenticated")

        status, _headers, _body = self.request(
            "POST",
            "/api/v1/me/strategies",
            principal=self.principal(),
            csrf_verified=False,
            headers={
                "X-CSRF-Token": "client-supplied",
                "Idempotency-Key": str(uuid4()),
            },
            body={"name": "must not persist", "version": self.version_payload()},
        )
        self.assertEqual(status, 503)

        invalid_principal = AuthenticatedPrincipal(
            owner_id=self.owners[0],
            session_hash=hashlib.sha256(uuid4().bytes).digest(),
        )
        status, _headers, body = self.request(
            "GET", "/api/v1/me/strategies", principal=invalid_principal
        )
        self.assertEqual(status, 401)
        self.assertEqual(response_json(body)["error"]["code"], "unauthenticated")

    def test_create_append_promote_and_stale_revision_cas(self):
        status, payload = self.create_strategy_once()
        self.assertEqual(status, 201)
        strategy = payload["strategy"]
        strategy_id = strategy["id"]
        versions = strategy["versions"]
        first_version_id = versions[0]["id"]
        first_hash = versions[0]["content_hash"]
        self.assertEqual(strategy["revision"], 1)
        self.assertIsNone(strategy["active_version_id"])

        status, payload = self.append_version(
            strategy_id, expected_revision=strategy["revision"]
        )
        self.assertEqual(status, 201)
        strategy = payload["strategy"]
        self.assertEqual(strategy["revision"], 2)
        self.assertEqual(len(strategy["versions"]), 2)
        self.assertEqual(strategy["active_version_id"], None)
        second_version_id = strategy["versions"][1]["id"]
        self.assertNotEqual(strategy["versions"][1]["content_hash"], first_hash)

        status, promoted = self.promote(
            strategy_id, first_version_id, expected_revision=strategy["revision"]
        )
        self.assertEqual(status, 200)
        self.assertEqual(promoted["active_version_id"], first_version_id)
        current = self.strategy_state(strategy_id)
        self.assertEqual(str(current[1]), first_version_id)
        current_revision = current[0]

        replay_status, replay = self.promote(
            strategy_id, first_version_id, expected_revision=current_revision - 1,
            reason="fixture promotion",
        )
        self.assertEqual(replay_status, 200)
        self.assertEqual(replay["revision"], current_revision)
        conflict_status, _conflict = self.promote(
            strategy_id, first_version_id, expected_revision=current_revision - 1,
            reason="different retry payload",
        )
        self.assertEqual(conflict_status, 412)

        stale_status, _stale_body = self.promote(
            strategy_id, second_version_id, expected_revision=current_revision - 1
        )
        self.assertEqual(stale_status, 412)
        current = self.strategy_state(strategy_id)
        self.assertEqual(str(current[1]), first_version_id)
        self.assertEqual(current[0], current_revision)

        status, promoted = self.promote(
            strategy_id, second_version_id, expected_revision=current_revision
        )
        self.assertEqual(status, 200)
        self.assertEqual(promoted["active_version_id"], second_version_id)
        current = self.strategy_state(strategy_id)
        self.assertEqual(str(current[1]), second_version_id)

        with self.psycopg.connect(ADMIN_DSN) as connection:
            version_count = connection.execute(
                "SELECT count(*) FROM trade_x.strategy_version "
                "WHERE strategy_id = %s AND owner_id = %s",
                (strategy_id, self.owners[0]),
            ).fetchone()[0]
            promotion_count = connection.execute(
                "SELECT count(*) FROM trade_x.strategy_promotion_audit "
                "WHERE strategy_id = %s AND owner_id = %s",
                (strategy_id, self.owners[0]),
            ).fetchone()[0]
        self.assertEqual(version_count, 2)
        self.assertEqual(promotion_count, 2)

    def test_create_and_version_retries_are_idempotent_and_reject_changed_payloads(self):
        create_key = str(uuid4())
        status, created = self.create_strategy_once(idempotency_key=create_key)
        self.assertEqual(status, 201)
        strategy = created["strategy"]

        status, replay = self.create_strategy_once(idempotency_key=create_key)
        self.assertEqual(status, 200)
        self.assertEqual(replay["strategy"]["id"], strategy["id"])

        status, _conflict = self.create_strategy_once(
            idempotency_key=create_key, name="Different fixture strategy"
        )
        self.assertEqual(status, 412)

        edit_key = str(uuid4())
        status, edited = self.append_version(
            strategy["id"], expected_revision=strategy["revision"],
            lookback=21, idempotency_key=edit_key,
        )
        self.assertEqual(status, 201)
        edited_strategy = edited["strategy"]

        status, retry = self.append_version(
            strategy["id"], expected_revision=strategy["revision"],
            lookback=21, idempotency_key=edit_key,
        )
        self.assertEqual(status, 200)
        self.assertEqual(retry["strategy"]["revision"], edited_strategy["revision"])

        status, _conflict = self.append_version(
            strategy["id"], expected_revision=strategy["revision"] + 1,
            lookback=21, idempotency_key=edit_key,
        )
        self.assertEqual(status, 412)

        status, _conflict = self.append_version(
            strategy["id"], expected_revision=strategy["revision"],
            lookback=22, idempotency_key=edit_key,
        )
        self.assertEqual(status, 412)

        with self.psycopg.connect(ADMIN_DSN) as connection:
            strategy_count = connection.execute(
                "SELECT count(*) FROM trade_x.strategy WHERE id = %s AND owner_id = %s",
                (strategy["id"], self.owners[0]),
            ).fetchone()[0]
            version_count = connection.execute(
                "SELECT count(*) FROM trade_x.strategy_version WHERE strategy_id = %s AND owner_id = %s",
                (strategy["id"], self.owners[0]),
            ).fetchone()[0]
        self.assertEqual(strategy_count, 1)
        self.assertEqual(version_count, 2)

    def test_concurrent_promotions_allow_exactly_one_winner(self):
        status, payload = self.create_strategy_once()
        self.assertEqual(status, 201)
        strategy = payload["strategy"]
        strategy_id = strategy["id"]
        first_version_id = strategy["versions"][0]["id"]
        self.assertIsNone(strategy["active_version_id"])

        status, updated = self.append_version(
            strategy_id, expected_revision=strategy["revision"]
        )
        self.assertEqual(status, 201)
        revision = updated["strategy"]["revision"]
        second_version_id = updated["strategy"]["versions"][1]["id"]
        self.assertEqual(revision, 2)
        self.assertIsNone(updated["strategy"]["active_version_id"])

        start_together = Barrier(2)

        def promote_at_same_revision(version_id):
            start_together.wait(timeout=10)
            return self.promote(
                strategy_id,
                version_id,
                expected_revision=revision,
                reason="concurrent synthetic promotion",
            )

        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [
                executor.submit(promote_at_same_revision, first_version_id),
                executor.submit(promote_at_same_revision, second_version_id),
            ]
            results = [future.result(timeout=20) for future in futures]

        statuses = [status for status, _body in results]
        self.assertEqual(sorted(statuses), [200, 412])

        final_revision, active_version_id = self.strategy_state(strategy_id)
        self.assertEqual(final_revision, revision + 1)
        self.assertIn(str(active_version_id), {first_version_id, second_version_id})

        with self.psycopg.connect(ADMIN_DSN) as connection:
            promotion_count = connection.execute(
                "SELECT count(*) FROM trade_x.strategy_promotion_audit "
                "WHERE strategy_id = %s AND owner_id = %s",
                (strategy_id, self.owners[0]),
            ).fetchone()[0]
        self.assertEqual(promotion_count, 1)

    def test_cross_owner_strategy_and_version_paths_return_not_found(self):
        status, payload = self.create_strategy_once()
        self.assertEqual(status, 201)
        strategy_id = payload["strategy"]["id"]
        version_id = payload["strategy"]["versions"][0]["id"]

        status, _headers, body = self.request(
            "GET", "/api/v1/me/strategies", principal=self.principal(1)
        )
        self.assertEqual(status, 200)
        self.assertEqual(response_json(body)["items"], [])

        status, _headers, body = self.request(
            "POST",
            f"/api/v1/me/strategies/{strategy_id}/versions",
            principal=self.principal(1),
            body={
                "expected_revision": 1,
                "name": "foreign edit",
                "version": self.version_payload(lookback=22),
            },
            headers={"Idempotency-Key": str(uuid4())},
        )
        self.assertEqual(status, 404)
        self.assertNotIn(strategy_id, body.decode())

        status, _headers, body = self.request(
            "POST",
            f"/api/v1/me/strategies/{strategy_id}/promotions",
            principal=self.principal(1),
            body={
                "expected_revision": 1,
                "version_id": version_id,
                "reason": "foreign promotion",
            },
        )
        self.assertEqual(status, 404)
        self.assertNotIn(strategy_id, body.decode())
        self.assertNotIn(version_id, body.decode())

    def backtest_payload(self, version_id: str) -> dict[str, object]:
        bars = []
        typed_bars = []
        for index in range(20):
            start = T0 + index * INTERVAL
            end = start + INTERVAL
            item = {
                "symbol": "TEST",
                "bar_start": start.isoformat(),
                "bar_end": end.isoformat(),
                "available_at": end.isoformat(),
                "open": "10",
                "high": "10",
                "low": "10",
                "close": "10",
                "volume": 100,
            }
            bars.append(item)
            typed_bars.append(
                Bar(
                    "TEST",
                    start,
                    end,
                    end,
                    Decimal("10"),
                    Decimal("10"),
                    Decimal("10"),
                    Decimal("10"),
                    100,
                )
            )
        signal_start = T0 + len(bars) * INTERVAL
        signal_end = signal_start + INTERVAL
        signal_item = {
            "symbol": "TEST", "bar_start": signal_start.isoformat(),
            "bar_end": signal_end.isoformat(), "available_at": signal_end.isoformat(),
            "open": "10", "high": "11", "low": "10", "close": "11", "volume": 100,
        }
        bars.append(signal_item)
        typed_bars.append(Bar(
            "TEST", signal_start, signal_end, signal_end,
            Decimal("10"), Decimal("11"), Decimal("10"), Decimal("11"), 100,
        ))
        entry_start = signal_end
        entry_end = entry_start + INTERVAL
        entry_item = {
            "symbol": "TEST", "bar_start": entry_start.isoformat(),
            "bar_end": entry_end.isoformat(), "available_at": entry_end.isoformat(),
            "open": "11", "high": "11.2", "low": "10.8", "close": "11", "volume": 100,
        }
        bars.append(entry_item)
        typed_bars.append(Bar(
            "TEST", entry_start, entry_end, entry_end,
            Decimal("11"), Decimal("11.2"), Decimal("10.8"), Decimal("11"), 100,
        ))
        exit_start = entry_end
        exit_end = exit_start + INTERVAL
        exit_item = {
            "symbol": "TEST", "bar_start": exit_start.isoformat(),
            "bar_end": exit_end.isoformat(), "available_at": exit_end.isoformat(),
            "open": "11", "high": "12.2", "low": "10.6", "close": "10.8", "volume": 100,
        }
        bars.append(exit_item)
        typed_bars.append(Bar(
            "TEST", exit_start, exit_end, exit_end,
            Decimal("11"), Decimal("12.2"), Decimal("10.6"), Decimal("10.8"), 100,
        ))
        as_of = exit_end + timedelta(minutes=1)
        snapshot_hash = dataset_snapshot_hash(
            typed_bars, as_of=as_of, expected_interval=INTERVAL
        )
        manifest = {
            "run_id": str(uuid4()),
            "requested_start": T0.isoformat(),
            "requested_end": as_of.isoformat(),
            "as_of": as_of.isoformat(),
            "expected_interval_seconds": int(INTERVAL.total_seconds()),
            "dataset_revisions": [["TEST", "fixture-revision-1"]],
            "dataset_snapshot_hash": snapshot_hash,
            "calendar_version": "synthetic-calendar-v1",
            "calendar_gaps": [],
            "expected_next_opens": [["TEST", signal_end.isoformat(), entry_start.isoformat()]],
            "trade_spec": {
                "direction": "long",
                "quantity": "1",
                "stop_distance": "0.5",
                "target_distance": "1",
            },
            "execution_policy": {
                "spread_bps": "0",
                "max_volume_participation": "1",
                "max_entry_gap_bps": "1000",
                "open_fill_assumption": "quantity_fully_filled",
            },
        }
        return {
            "version_id": version_id,
            "manifest": manifest,
            "bars": bars,
            "cost_model": {
                "version": "fixture-cost-v1",
                "buy_slippage_bps": "0",
                "sell_slippage_bps": "0",
                "commission_per_unit": "0.5",
                "commission_bps": "0",
            },
        }

    def test_backtest_idempotency_replay_and_divergent_retry_conflict(self):
        status, payload = self.create_strategy_once()
        self.assertEqual(status, 201)
        strategy = payload["strategy"]
        strategy_id = strategy["id"]
        version = strategy["versions"][0]
        status, promoted = self.promote(
            strategy_id, version["id"], expected_revision=strategy["revision"]
        )
        self.assertEqual(status, 200)

        request_body = self.backtest_payload(version["id"])
        headers = {"Idempotency-Key": str(uuid4())}
        status, _headers, body = self.request(
            "POST",
            f"/api/v1/me/strategies/{strategy_id}/backtests",
            principal=self.principal(),
            body=request_body,
            headers=headers,
        )
        self.assertEqual(status, 201)
        first = response_json(body)
        self.assertFalse(first["replayed"])
        self.assertEqual(len(first["run"]["result"]["closed_cycles"]), 1)
        self.assertEqual(first["run"]["result"]["closed_cycles"][0]["exit_reason"], "target")
        self.assertGreater(
            Decimal(first["run"]["result"]["closed_cycles"][0]["entry"]["commission"]),
            Decimal("0"),
        )
        first_run_id = first["run"]["run_id"]

        status, _headers, body = self.request(
            "POST",
            f"/api/v1/me/strategies/{strategy_id}/backtests",
            principal=self.principal(),
            body=request_body,
            headers=headers,
        )
        self.assertEqual(status, 200)
        replay = response_json(body)
        self.assertTrue(replay["replayed"])
        self.assertEqual(replay["run"]["run_id"], first_run_id)
        self.assertEqual(replay["run"], first["run"])

        divergent_body = copy.deepcopy(request_body)
        divergent_body["manifest"]["calendar_version"] = "synthetic-calendar-v2"
        status, _headers, body = self.request(
            "POST",
            f"/api/v1/me/strategies/{strategy_id}/backtests",
            principal=self.principal(),
            body=divergent_body,
            headers=headers,
        )
        self.assertEqual(status, 412)

        with self.psycopg.connect(ADMIN_DSN) as connection:
            stored_runs = connection.execute(
                "SELECT count(*) FROM trade_x.strategy_run "
                "WHERE strategy_id = %s AND owner_id = %s",
                (strategy_id, self.owners[0]),
            ).fetchone()[0]
        self.assertEqual(stored_runs, 1)

    def test_concurrent_backtest_retry_persists_one_run(self):
        status, payload = self.create_strategy_once()
        self.assertEqual(status, 201)
        strategy = payload["strategy"]
        version = strategy["versions"][0]
        status, _promoted = self.promote(
            strategy["id"], version["id"], expected_revision=strategy["revision"]
        )
        self.assertEqual(status, 200)
        request_body = self.backtest_payload(version["id"])
        key = str(uuid4())
        barrier = Barrier(2)

        def submit_same_run():
            barrier.wait(timeout=10)
            return self.request(
                "POST",
                f"/api/v1/me/strategies/{strategy['id']}/backtests",
                principal=self.principal(),
                body=request_body,
                headers={"Idempotency-Key": key},
            )

        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [executor.submit(submit_same_run) for _ in range(2)]
            responses = [future.result(timeout=20) for future in futures]
        statuses = sorted(response[0] for response in responses)
        self.assertEqual(statuses, [200, 201])
        payloads = [response_json(response[2]) for response in responses]
        self.assertEqual(
            len({item["run"]["run_id"] for item in payloads}), 1
        )
        self.assertEqual(sorted(item["replayed"] for item in payloads), [False, True])

        with self.psycopg.connect(ADMIN_DSN) as connection:
            stored_runs = connection.execute(
                "SELECT count(*) FROM trade_x.strategy_run "
                "WHERE strategy_id = %s AND owner_id = %s",
                (strategy["id"], self.owners[0]),
            ).fetchone()[0]
        self.assertEqual(stored_runs, 1)

    def test_version_rows_are_immutable_and_runtime_cannot_access_tables(self):
        status, payload = self.create_strategy_once()
        self.assertEqual(status, 201)
        strategy = payload["strategy"]
        strategy_id = strategy["id"]
        version_id = strategy["versions"][0]["id"]

        # Runtime SQL access is denied regardless of the owner-scoped API
        # functions that are granted to the same role.
        for table in ("strategy", "strategy_version", "strategy_run"):
            with self.assertRaises(self.psycopg.Error) as denied:
                with self.psycopg.connect(API_DSN) as connection:
                    connection.execute(f"SELECT * FROM trade_x.{table} LIMIT 1")
            self.assertEqual(denied.exception.sqlstate, "42501")

        # Exercise database immutability as an administrator, but always roll
        # back even if a missing trigger unexpectedly permits the statement.
        for statement, params in (
            (
                "UPDATE trade_x.strategy_version SET spec = '{}'::jsonb "
                "WHERE id = %s AND owner_id = %s",
                (version_id, self.owners[0]),
            ),
            (
                "DELETE FROM trade_x.strategy_version "
                "WHERE id = %s AND owner_id = %s",
                (version_id, self.owners[0]),
            ),
        ):
            connection = self.psycopg.connect(ADMIN_DSN)
            try:
                with self.assertRaises(self.psycopg.Error) as denied:
                    connection.execute(statement, params)
                self.assertIn(denied.exception.sqlstate, {"42501", "55000"})
            finally:
                connection.rollback()
                connection.close()

    def test_migration_runner_is_idempotent(self):
        migrations = Path(__file__).resolve().parent.parent / "migrations"
        self.assertEqual(apply_migrations(MIGRATOR_DSN, migrations), [])
