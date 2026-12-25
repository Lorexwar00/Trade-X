import test from 'node:test';
import assert from 'node:assert/strict';
import {createServer} from 'node:http';
import {once} from 'node:events';
import {createHash} from 'node:crypto';
import {proxyAuthRequest} from '../app/api/auth/proxy.ts';
const publicOrigin='https://trade.example.test';const settings={publicOrigin,upstream:'https://private.example.test'};
const session=Buffer.alloc(32,7).toString('base64url');const state='a'.repeat(90)+'.'+'b'.repeat(43);const csrf='v1.1798060000.'+'A'.repeat(43);const generation=createHash('sha256').update('trade-x:strategy-web-generation:v1\0','ascii').update(session,'ascii').digest('base64url');
const stateSet=`__Host-tx_oauth=${state}; Path=/; Max-Age=600; Secure; HttpOnly; SameSite=Lax`;
const stateClear='__Host-tx_oauth=; Path=/; Max-Age=0; Secure; HttpOnly; SameSite=Lax';
const sessionSet=`__Host-tx_session=${session}; Path=/; Max-Age=43200; Secure; HttpOnly; SameSite=Lax`;
const sessionClear='__Host-tx_session=; Path=/; Max-Age=0; Secure; HttpOnly; SameSite=Lax';
const google='https://accounts.google.com/o/oauth2/v2/auth?state=fixture';
const bytes=v=>new TextEncoder().encode(JSON.stringify(v));
function req(route,options={}){const {query='',headers={},...init}=options;return new Request(`${publicOrigin}/api/auth/${route}${query}`,{...init,headers:{host:'trade.example.test',...headers}});}
function reply(status=200,patch={}){return {status,media:'application/json',location:null,cookies:[],csrf:null,body:bytes({authenticated:true}),...patch};}
function forbidden(){assert.fail('unexpected upstream call');}
const startHeaders={'x-tx-auth-start':'1','sec-fetch-site':'same-origin'};
const cbHeaders={cookie:`other=secret; __Host-tx_session=${session}; __Host-tx_oauth=${state}`,'sec-fetch-site':'cross-site'};
const logoutHeaders={cookie:`__Host-tx_session=${session}`,origin:publicOrigin,'sec-fetch-site':'same-origin','x-csrf-token':csrf,'x-tx-session-generation':generation};

test('closed path, method, query, host and start CSRF gates',async()=>{
 for(const [route,parts,options,status] of [['unknown',['unknown'],{},404],['google/start',['google','start'],{method:'POST'},405],['google/start',['google','start'],{query:'?owner=bad',headers:startHeaders},400],['google/start',['google','start'],{},403],['google/start',['google','start'],{headers:{...startHeaders,host:'evil.test'}},403],['google/start',['google','start'],{headers:{...startHeaders,'sec-fetch-site':'cross-site'}},403],['google/start',['google','start'],{headers:{...startHeaders,origin:'https://evil.test'}},403]]){
  const response=await proxyAuthRequest(req(route,options),parts,settings,forbidden);assert.equal(response.status,status);assert.equal(response.headers.get('cache-control'),'no-store');
 }
 assert.equal((await proxyAuthRequest(req('google/start',{headers:startHeaders}),['google','start'],{},forbidden)).status,503);
});
test('start sends fixed target and only trusted host; provider redirect and cookie constrained',async()=>{
 const good=await proxyAuthRequest(req('google/start',{headers:{...startHeaders,cookie:'hidden=secret',authorization:'Bearer secret','x-owner-id':'attacker','x-forwarded-host':'evil'}}),['google','start'],settings,async(url,method,h)=>{assert.equal(String(url),settings.upstream+'/api/v1/auth/google/start');assert.equal(method,'GET');assert.deepEqual(h,{accept:'application/json',host:'trade.example.test','sec-fetch-site':'same-origin'});return reply(200,{cookies:[stateSet],body:bytes({authorization_url:google,secret:'never'})});});
 assert.equal(good.status,200);assert.deepEqual(await good.json(),{authorization_url:google});assert.deepEqual(good.headers.getSetCookie(),[stateSet]);
 for(const bad of [{body:bytes({authorization_url:'https://evil.test/o/oauth2/v2/auth'})},{cookies:[stateSet+'; Domain=evil.test']},{cookies:[stateSet,sessionSet]},{status:302,location:'https://evil.test'}])assert.equal((await proxyAuthRequest(req('google/start',{headers:startHeaders}),['google','start'],settings,async()=>reply(200,{cookies:[stateSet],body:bytes({authorization_url:google}),...bad}))).status,502);
});
test('callback accepts top-level cross-site return only with unique state cookie and known query; no other cookies/headers',async()=>{
 const route='google/callback',parts=['google','callback']; const q='?state=fixture&code=fixture&scope=openid+email&authuser=0&prompt=consent';
 const response=await proxyAuthRequest(req(route,{query:q,headers:{...cbHeaders,authorization:'Bearer secret','x-owner-id':'fake'}}),parts,settings,async(url,method,h)=>{assert.equal(String(url),settings.upstream+'/api/v1/auth/google/callback'+q);assert.equal(method,'GET');assert.deepEqual(h,{accept:'application/json',host:'trade.example.test',cookie:`__Host-tx_oauth=${state}`});return reply(303,{location:'/strategy-lab',cookies:[stateClear,sessionSet],body:new Uint8Array()});});
 assert.equal(response.status,303);assert.equal(response.headers.get('location'),'/strategy-lab');assert.deepEqual(response.headers.getSetCookie(),[stateClear,sessionSet]);assert.equal(response.headers.get('referrer-policy'),'no-referrer');
 for(const [query,cookie] of [['?state=x&state=y&code=z',cbHeaders.cookie],['?state=x&code=y&owner_id=z',cbHeaders.cookie],['?state=x&code=y',`__Host-tx_oauth=${state};__Host-tx_oauth=${state}`],['?state=x&code=y','none=x']]){const r=await proxyAuthRequest(req(route,{query,headers:{...cbHeaders,cookie}}),parts,settings,forbidden);assert.equal(r.status,303);assert.equal(r.headers.get('location'),'/login?status=failed');}
 for(const bad of [{location:'https://evil.test'},{cookies:[sessionSet]},{cookies:[stateClear,sessionSet+'; Domain=evil.test']},{cookies:[stateClear,'evil=value']},{status:401,location:null,cookies:[stateClear]}]){const r=await proxyAuthRequest(req(route,{query:q,headers:cbHeaders}),parts,settings,async()=>reply(303,{location:'/strategy-lab',cookies:[stateClear,sessionSet],...bad}));assert.equal(r.headers.get('location'),'/login?status=failed');assert.ok(r.headers.getSetCookie().every(c=>c===stateClear));}
});
test('session and logout enforce session cookie, exact origin, csrf, generation and empty body',async()=>{
 assert.equal((await proxyAuthRequest(req('session'),['session'],settings,forbidden)).status,401);
 const status=await proxyAuthRequest(req('session',{headers:logoutHeaders}),['session'],settings,async(_url,_method,h)=>{assert.equal(h.cookie,`__Host-tx_session=${session}`);assert.equal(h['x-csrf-token'],undefined);return reply(200,{csrf});});assert.equal(status.status,200);assert.equal(status.headers.get('x-csrf-token'),csrf);
 for(const headers of [{...logoutHeaders,origin:'https://evil.test'},{...logoutHeaders,'x-csrf-token':'bad'},{...logoutHeaders,'x-tx-session-generation':'Z'.repeat(43)}])assert.equal((await proxyAuthRequest(req('logout',{method:'POST',headers}),['logout'],settings,forbidden)).status,403);
 assert.equal((await proxyAuthRequest(req('logout',{method:'POST',headers:logoutHeaders,body:'{}'}),['logout'],settings,forbidden)).status,403);
 const out=await proxyAuthRequest(req('logout',{method:'POST',headers:logoutHeaders}),['logout'],settings,async(url,method,h)=>{assert.equal(String(url),settings.upstream+'/api/v1/auth/logout');assert.equal(method,'POST');assert.equal(h.origin,publicOrigin);assert.equal(h['x-csrf-token'],csrf);assert.equal(h['x-tx-session-generation'],undefined);return reply(204,{cookies:[sessionClear],body:new Uint8Array()});});assert.equal(out.status,204);assert.deepEqual(out.headers.getSetCookie(),[sessionClear]);
});
test('actual Node transport preserves fixed Host and separate Set-Cookie without following Location',async()=>{
 const seen=[];const server=createServer((req,res)=>{seen.push({path:req.url,host:req.headers.host,cookie:req.headers.cookie});res.writeHead(303,{location:'/strategy-lab','set-cookie':[stateClear,sessionSet]});res.end();});server.listen(0,'127.0.0.1');await once(server,'listening');
 try{const local={...settings,upstream:`http://127.0.0.1:${server.address().port}`};const response=await proxyAuthRequest(req('google/callback',{query:'?state=fixture&code=fixture',headers:cbHeaders}),['google','callback'],local);assert.equal(response.status,303);assert.equal(response.headers.get('location'),'/strategy-lab');assert.deepEqual(response.headers.getSetCookie(),[stateClear,sessionSet]);assert.deepEqual(seen,[{path:'/api/v1/auth/google/callback?state=fixture&code=fixture',host:'trade.example.test',cookie:`__Host-tx_oauth=${state}`}]);}
 finally{server.closeAllConnections();await new Promise(resolve=>server.close(resolve));}
});
