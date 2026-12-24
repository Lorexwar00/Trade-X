from __future__ import annotations

import asyncio
import hashlib
import json
import os
import time
import unittest
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlencode, urlsplit
from unittest.mock import patch
from uuid import uuid4

from starlette.requests import Request
from app import database, google_auth as ga
from app.main import api
from app.session_adapter import TrustedSessionMiddleware, session_cookie_value, session_token_hash, session_csrf_token
from asgi_harness import request

ENV={"TX_GOOGLE_CLIENT_ID":"fixture.apps.googleusercontent.com","TX_GOOGLE_CLIENT_SECRET":"test-only","TX_GOOGLE_ALLOWED_EMAIL":"authorized@example.test","TX_PUBLIC_ORIGIN":"https://trade.example.test","TX_OIDC_STATE_HMAC_KEY_HEX":"ab"*32,"TX_CSRF_HMAC_KEY_HEX":"cd"*32}

def callback_scope(query:dict[str,str],cookie:str):
    return Request({"type":"http","method":"GET","path":"/api/v1/auth/google/callback","query_string":urlencode(query).encode(),"headers":[(b"host",b"trade.example.test"),(b"cookie",cookie.encode())],"state":{}})

class GoogleAuthTests(unittest.TestCase):
    def setUp(self):
        self.env=patch.dict(os.environ,ENV,clear=True); self.env.start(); self.addCleanup(self.env.stop)
        self.settings=ga.google_settings()
        self.state=ga._b64url(b"s"*32); self.nonce=ga._b64url(b"n"*32); self.verifier=ga._b64url(b"v"*32)
        self.signed=ga._state_cookie_value(self.settings,state=self.state,nonce=self.nonce,verifier=self.verifier,issued_at=int(time.time()))
        self.cookie=f"{ga.OAUTH_STATE_COOKIE}={self.signed}"
        self.claims={"iss":ga.GOOGLE_ISSUER,"sub":"fixture-google-subject","aud":self.settings.client_id,"email":self.settings.allowed_email,"email_verified":True,"nonce":self.nonce}

    def test_start_builds_exact_callback_scope_and_pkce_and_secure_state(self):
        reply=asyncio.run(ga.google_start());self.assertEqual(reply.status_code,200)
        u=urlsplit(json.loads(reply.body)["authorization_url"]);self.assertEqual((u.scheme,u.netloc,u.path),("https","accounts.google.com","/o/oauth2/v2/auth"))
        q=parse_qs(u.query);self.assertEqual(q["redirect_uri"],[ENV["TX_PUBLIC_ORIGIN"]+ga.CALLBACK_PATH]);self.assertEqual(q["response_type"],["code"]);self.assertEqual(q["scope"],["openid email"]);self.assertEqual(q["code_challenge_method"],["S256"])
        cookie=reply.headers["set-cookie"];self.assertIn("; Path=/; Max-Age=600; Secure; HttpOnly; SameSite=Lax",cookie);self.assertNotIn("Domain=",cookie)
        signed=cookie.split(";",1)[0].split("=",1)[1];payload=ga._read_state_cookie(self.settings,signed,expected_state=q["state"][0]);self.assertEqual(payload["nonce"],q["nonce"][0]);self.assertEqual(q["code_challenge"],[ga._b64url(hashlib.sha256(payload["verifier"].encode()).digest())]);self.assertEqual(reply.headers["cache-control"],"no-store")

    def test_state_rejects_tamper_mismatch_expired_and_future(self):
        now=int(time.time());valid=ga._read_state_cookie(self.settings,self.signed,expected_state=self.state,now=now);self.assertEqual(valid['verifier'],self.verifier)
        tampered=self.signed[:-1]+('A' if self.signed[-1]!='A' else 'B')
        for cookie,state,at in [(tampered,self.state,now),(self.signed,'x'*43,now),(self.signed,self.state,now+601),(self.signed,self.state,now-61)]:
            with self.subTest(cookie=cookie[-4:],at=at),self.assertRaises(ga.OAuthFlowError):ga._read_state_cookie(self.settings,cookie,expected_state=state,now=at)

    def test_signed_google_claims_require_verified_exact_allowlist_and_audience(self):
        with patch('google.oauth2.id_token.verify_oauth2_token',return_value=self.claims) as verify:
            self.assertEqual(ga._verified_google_claims('fixture-id-token',self.settings),self.claims);self.assertEqual(verify.call_args.kwargs['audience'],self.settings.client_id)
        for changes in [{"iss":"https://evil.test"},{"aud":"other"},{"email":"other@example.test"},{"email_verified":"true"},{"email_verified":False},{"sub":""},{"nonce":None},{"azp":"other"},{"aud":[self.settings.client_id,"other"]}]:
            with self.subTest(changes=changes),patch('google.oauth2.id_token.verify_oauth2_token',return_value={**self.claims,**changes}),self.assertRaises(ga.OAuthFlowError):ga._verified_google_claims('fixture',self.settings)
        with patch('google.oauth2.id_token.verify_oauth2_token',side_effect=ValueError('bad signature')),self.assertRaises(ga.OAuthFlowError):ga._verified_google_claims('fixture',self.settings)
        with patch.dict(os.environ,{"TX_GOOGLE_ALLOWED_SUB":"other-subject"}),patch('google.oauth2.id_token.verify_oauth2_token',return_value=self.claims),self.assertRaises(ga.OAuthFlowError):ga._verified_google_claims('fixture',ga.google_settings())

    def test_callback_issues_only_hash_and_two_secure_cookies(self):
        req=callback_scope({'state':self.state,'code':'fixture-code'},self.cookie)
        with patch.object(ga,'_exchange_code',return_value={'id_token':'fixture-token'}) as exchange,patch.object(ga,'_verified_google_claims',return_value=self.claims),patch.object(database,'issue_google_session',return_value=uuid4()) as issue:
            reply=asyncio.run(ga.google_callback(req))
        self.assertEqual(reply.status_code,303);self.assertEqual(reply.headers['location'],'/strategy-lab');self.assertEqual(reply.headers['cache-control'],'no-store');exchange.assert_called_once_with('fixture-code',self.verifier,self.settings)
        cookies=reply.headers.getlist('set-cookie');self.assertEqual(len(cookies),2);self.assertTrue(cookies[0].startswith(ga.OAUTH_STATE_COOKIE+'=;'));self.assertIn('Max-Age=0',cookies[0]);self.assertTrue(cookies[1].startswith('__Host-tx_session='));self.assertIn('Max-Age=43200; Secure; HttpOnly; SameSite=Lax',cookies[1]);self.assertNotIn('Domain=',cookies[1])
        raw=cookies[1].split(';',1)[0].split('=',1)[1];self.assertEqual(issue.call_args.args[0],session_token_hash(ga._b64url_decode(raw,max_bytes=32)));self.assertEqual(issue.call_args.args[1],self.claims['sub'])
        self.assertEqual(issue.call_args.args[3]-issue.call_args.args[2],timedelta(hours=12))

    def test_callback_no_mint_on_state_nonce_subject_or_provider_failure(self):
        for label,request_value,claims in [('state',callback_scope({'state':'x'*43,'code':'ok'},self.cookie),self.claims),('duplicate',callback_scope({'state':self.state,'code':'ok'},self.cookie+'; '+self.cookie),self.claims),('nonce',callback_scope({'state':self.state,'code':'ok'},self.cookie),{**self.claims,'nonce':'wrong'}),('missingCode',callback_scope({'state':self.state},self.cookie),self.claims)]:
            with self.subTest(label=label),patch.object(ga,'_exchange_code',return_value={'id_token':'fixture'}),patch.object(ga,'_verified_google_claims',return_value=claims),patch.object(database,'issue_google_session') as issue:
                reply=asyncio.run(ga.google_callback(request_value));self.assertEqual(reply.status_code,401);issue.assert_not_called();self.assertNotIn('__Host-tx_session=',reply.headers['set-cookie'])
        req=callback_scope({'state':self.state,'code':'ok'},self.cookie)
        with patch.object(ga,'_exchange_code',return_value={'id_token':'fixture'}),patch.object(ga,'_verified_google_claims',return_value=self.claims),patch.object(database,'issue_google_session',side_effect=database.StoreUnauthenticated):
            self.assertEqual(asyncio.run(ga.google_callback(req)).status_code,401)
        with patch.object(ga,'_exchange_code',side_effect=ga.OAuthFlowError('provider detail')),patch.object(database,'issue_google_session') as issue:
            reply=asyncio.run(ga.google_callback(req));self.assertEqual(reply.status_code,401);issue.assert_not_called();self.assertNotIn(b'provider detail',reply.body)

    def test_missing_config_fails_closed(self):
        with patch.dict(os.environ,{},clear=True):self.assertEqual(asyncio.run(ga.google_start()).status_code,503)

    def test_session_and_logout_require_resolved_cookie_origin_and_csrf(self):
        token=b'x'*32;digest=session_token_hash(token);owner=uuid4();key=bytes.fromhex(ENV['TX_CSRF_HMAC_KEY_HEX']);live={digest:owner}
        trusted=TrustedSessionMiddleware(api,lambda h:live.get(h),csrf_hmac_key=key,public_origin=ENV['TX_PUBLIC_ORIGIN'],trusted_origins={ENV['TX_PUBLIC_ORIGIN']});host={'host':'trade.example.test'};cookie={**host,'cookie':'__Host-tx_session='+session_cookie_value(token)}
        self.assertEqual(request(trusted,'GET','/api/v1/auth/session',headers=host)[0],401)
        status,headers,_=request(trusted,'GET','/api/v1/auth/session',headers=cookie);self.assertEqual(status,200);self.assertIn('x-csrf-token',headers)
        csrf=session_csrf_token(digest,key)
        with patch.object(database,'revoke_google_session',side_effect=lambda p:live.pop(p.session_hash,None) is not None) as revoke:
            self.assertEqual(request(trusted,'POST','/api/v1/auth/logout',headers={**cookie,'origin':'https://evil.test','x-csrf-token':csrf})[0],403)
            self.assertEqual(request(trusted,'POST','/api/v1/auth/logout',headers={**cookie,'origin':ENV['TX_PUBLIC_ORIGIN']})[0],403);revoke.assert_not_called()
            status,headers,_=request(trusted,'POST','/api/v1/auth/logout',headers={**cookie,'origin':ENV['TX_PUBLIC_ORIGIN'],'x-csrf-token':csrf});self.assertEqual(status,204);self.assertIn('Max-Age=0',headers['set-cookie']);self.assertEqual(revoke.call_args.args[0].owner_id,owner)
        self.assertEqual(request(trusted,'GET','/api/v1/auth/session',headers=cookie)[0],401)
