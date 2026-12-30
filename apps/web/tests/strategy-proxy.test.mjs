import test from 'node:test';
import assert from 'node:assert/strict';
import {createServer} from 'node:http';
import {once} from 'node:events';
import {createHash} from 'node:crypto';
import {StrategySessionGate} from '../app/strategy-lab/session-gate.ts';
import {proxyStrategyRequest, MAX_STRATEGY_BODY_BYTES, MAX_STRATEGY_RESPONSE_BYTES} from '../app/api/strategy-lab/proxy.ts';

const publicOrigin = 'https://trade.example.test';
const settings = {upstream: 'https://upstream.example.test', publicOrigin};
const uuid = '11111111-1111-1111-1111-111111111111';
const session = Buffer.alloc(32, 7).toString('base64url');
const generationHeader = 'x-tx-session-generation';
const generation = createHash('sha256').update('trade-x:strategy-web-generation:v1\0', 'ascii').update(session, 'ascii').digest('base64url');
const token = 'v1.1798060000.' + 'A'.repeat(43);
const idem = 'strategy-fixture-request-1234';
const csrfHeaders = {origin: publicOrigin, 'sec-fetch-site': 'same-origin', 'content-type': 'application/json', 'x-csrf-token': token, 'idempotency-key': idem, [generationHeader]: generation};
function request(parts, options = {}) {
  const {query = '', headers = {}, ...init} = options;
  return new Request(`${publicOrigin}/api/strategy-lab/${parts.join('/')}${query}`, {
    ...init, headers: {host: 'trade.example.test', cookie: `other=secret; __Host-tx_session=${session}`, ...headers},
  });
}
function json(status = 200, headers = {}, value = {ok: true}) {
  return Response.json(value, {status, headers});
}
function expectNoSend() { assert.fail('must not contact upstream'); }

 test('closed allowlist and query policy reject arbitrary or ambiguous endpoints', async () => {
  const cases = [
    [['accounts'], {}, 404], [['strategies', '..'], {}, 404],
    [['strategies', uuid, 'runs', 'not-uuid'], {}, 404],
    [['strategies', uuid, 'forward'], {method: 'POST'}, 404],
    [['strategies', uuid, 'runs'], {method: 'DELETE'}, 405],
    [['strategies'], {query: '?limit=1&limit=2'}, 400],
    [['strategies'], {query: '?limit=101'}, 400],
    [['strategies'], {query: '?owner_id=' + uuid}, 400],
    [['strategies', uuid], {query: '?cursor=a.b'}, 400],
    [['strategies', uuid, 'versions'], {query: '?before_version_number=2147483648'}, 400],
  ];
  for (const [parts, options, status] of cases) {
    const response = await proxyStrategyRequest(request(parts, options), parts, settings, expectNoSend);
    assert.equal(response.status, status);
    assert.equal(response.headers.get('cache-control'), 'no-store');
  }
});

 test('unconfigured, wrong host, cross-origin and invalid/missing session fail closed before fetch', async () => {
  const parts = ['strategies'];
  assert.equal((await proxyStrategyRequest(request(parts), parts, {}, expectNoSend)).status, 503);
  assert.equal((await proxyStrategyRequest(request(parts), parts, {...settings, upstream: 'https://user@upstream.example.test'}, expectNoSend)).status, 503);
  for (const headers of [{host: 'other.example.test'}, {origin: 'https://outside.example'}, {'sec-fetch-site': 'cross-site'}]) {
    assert.equal((await proxyStrategyRequest(request(parts, {headers}), parts, settings, expectNoSend)).status, 403);
  }
  for (const cookie of ['', 'other=abc', `__Host-tx_session=${session}; __Host-tx_session=${session}`, '__Host-tx_session=' + 'A'.repeat(42)]) {
    assert.equal((await proxyStrategyRequest(request(parts, {headers: {cookie, 'x-owner-id': uuid, authorization: 'Bearer attacker'}}), parts, settings, expectNoSend)).status, 401);
  }
});

 test('fixed path, minimal headers and response filtering, no redirect or shared cache', async () => {
  const parts = ['strategies', uuid, 'runs'];
  let captured;
  const response = await proxyStrategyRequest(request(parts, {query: '?limit=10&cursor=a.b', headers: {
    authorization: 'Bearer attacker', 'x-owner-id': uuid, forwarded: 'host=attacker.test', 'x-forwarded-host': 'attacker.test', 'x-other-secret': 'never',
  }}), parts, settings, async (url, init) => {
    captured = {url: String(url), init};
    return json(200, {'set-cookie': 'other=leak', 'cache-control': 'public, max-age=1000', 'x-csrf-token': token, 'x-request-id': uuid, 'x-owner-id': 'never'});
  });
  assert.equal(captured.url, `${settings.upstream}/api/v1/me/strategies/${uuid}/runs?limit=10&cursor=a.b`);
  assert.equal(captured.init.redirect, 'manual');
  assert.equal(captured.init.cache, 'no-store');
  assert.deepEqual([...captured.init.headers.entries()], [['accept', 'application/json'], ['cookie', `__Host-tx_session=${session}`], ['host', 'trade.example.test']]);
  assert.equal(response.headers.get('cache-control'), 'no-store');
  assert.equal(response.headers.get('x-csrf-token'), token);
  assert.equal(response.headers.get('x-request-id'), uuid);
  assert.equal(response.headers.get('set-cookie'), null);
  assert.equal(response.headers.get('x-owner-id'), null);
});

 test('writes enforce exact origin, csrf and idempotency per endpoint', async () => {
  const parts = ['strategies', uuid, 'backtests'];
  const body = JSON.stringify({version_id: uuid});
  for (const headers of [{...csrfHeaders, origin: 'https://outside.example'}, {...csrfHeaders, 'x-csrf-token': 'invalid'}]) {
    assert.equal((await proxyStrategyRequest(request(parts, {method: 'POST', headers, body}), parts, settings, expectNoSend)).status, 403);
  }
  assert.equal((await proxyStrategyRequest(request(parts, {method: 'POST', headers: {...csrfHeaders, 'idempotency-key': 'short'}, body}), parts, settings, expectNoSend)).status, 400);
  const sent = await proxyStrategyRequest(request(parts, {method: 'POST', headers: csrfHeaders, body}), parts, settings, async (_url, init) => {
    assert.equal(init.headers.get('origin'), publicOrigin);
    assert.equal(init.headers.get('x-csrf-token'), token);
    assert.equal(init.headers.get('idempotency-key'), idem);
    assert.equal(new TextDecoder().decode(init.body), body);
    return json(201);
  });
  assert.equal(sent.status, 201);
  const promotions = ['strategies', uuid, 'promotions'];
  await proxyStrategyRequest(request(promotions, {method: 'POST', headers: csrfHeaders, body}), promotions, settings, async (_url, init) => {
    assert.equal(init.headers.get('idempotency-key'), null);
    return json(200);
  });
});

 test('bounds declared and actual request/response streams', async () => {
  const parts = ['strategies'];
  const options = {method: 'POST', headers: {...csrfHeaders, 'content-length': String(MAX_STRATEGY_BODY_BYTES + 1)}, body: '{}'};
  assert.equal((await proxyStrategyRequest(request(parts, options), parts, settings, expectNoSend)).status, 413);
  const chunks = new ReadableStream({start(controller) {
    controller.enqueue(new Uint8Array(MAX_STRATEGY_BODY_BYTES)); controller.enqueue(new Uint8Array(1)); controller.close();
  }});
  assert.equal((await proxyStrategyRequest(request(parts, {method: 'POST', headers: csrfHeaders, body: chunks, duplex: 'half'}), parts, settings, expectNoSend)).status, 413);
  const oversized = () => Promise.resolve(new Response(new Uint8Array(MAX_STRATEGY_RESPONSE_BYTES + 1), {headers: {'content-type': 'application/json'}}));
  assert.equal((await proxyStrategyRequest(request(parts), parts, settings, oversized)).status, 502);
  const declared = () => Promise.resolve(json(200, {'content-length': String(MAX_STRATEGY_RESPONSE_BYTES + 1)}));
  assert.equal((await proxyStrategyRequest(request(parts), parts, settings, declared)).status, 502);
});

 test('upstream redirects rejected; real owner-scoped unauthenticated/not-found remain failures', async () => {
  const parts = ['strategies', uuid];
  const redirect = await proxyStrategyRequest(request(parts), parts, settings,
    async () => new Response(null, {status: 302, headers: {location: 'https://evil.example'}}));
  assert.equal(redirect.status, 502);
  assert.equal(redirect.headers.get('location'), null);
  for (const code of [401, 403, 404, 503]) {
    const response = await proxyStrategyRequest(request(parts), parts, settings,
      async () => json(code, {'cache-control': 'public', 'x-csrf-token': token}, {error: {code: 'not_found'}}));
    assert.equal(response.status, code);
    assert.equal(response.headers.get('cache-control'), 'no-store');
    if (code === 401 || code === 403) assert.equal(response.headers.get('x-csrf-token'), null);
    assert.deepEqual(await response.json(), {error: {code: 'not_found'}});
  }
});

 test('actual Node transport keeps trusted Host and never follows upstream Location', async () => {
  const received = [];
  const server = createServer((req, res) => {
    received.push({url: req.url, host: req.headers.host, cookie: req.headers.cookie});
    res.writeHead(302, {location: '/should-not-be-followed'});
    res.end();
  });
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  try {
    const local = {...settings, upstream: `http://127.0.0.1:${server.address().port}`};
    const parts = ['strategies'];
    const response = await proxyStrategyRequest(request(parts), parts, local);
    assert.equal(response.status, 502);
    assert.deepEqual(received, [{url: '/api/v1/me/strategies', host: 'trade.example.test', cookie: `__Host-tx_session=${session}`}]);
  } finally { server.closeAllConnections(); await new Promise(resolve => server.close(resolve)); }
});

 test('actual Node transport streams bounded POST and JSON response without leaking headers', async () => {
  const received = [];
  const server = createServer((req, res) => {
    const chunks = [];
    req.on('data', chunk => chunks.push(chunk));
    req.on('end', () => {
      received.push({host: req.headers.host, origin: req.headers.origin, csrf: req.headers['x-csrf-token'], key: req.headers['idempotency-key'], other: req.headers['x-owner-id'], body: Buffer.concat(chunks).toString()});
      res.writeHead(201, {'content-type': 'application/json', 'x-csrf-token': token, 'set-cookie': 'secret=not-forwarded'});
      res.write('{"created":'); res.end('true}');
    });
  });
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  try {
    const local = {...settings, upstream: `http://127.0.0.1:${server.address().port}`};
    const parts = ['strategies'];
    const body = '{"name":"fixture"}';
    const response = await proxyStrategyRequest(request(parts, {method: 'POST', headers: {...csrfHeaders, 'x-owner-id': uuid}, body}), parts, local);
    assert.equal(response.status, 201);
    assert.deepEqual(await response.json(), {created: true});
    assert.equal(response.headers.get('x-csrf-token'), token);
    assert.equal(response.headers.get('set-cookie'), null);
    assert.equal(response.headers.get('cache-control'), 'no-store');
    assert.deepEqual(received, [{host: 'trade.example.test', origin: publicOrigin, csrf: token, key: idem, other: undefined, body}]);
  } finally { server.closeAllConnections(); await new Promise(resolve => server.close(resolve)); }
});

 test('generation is server-owned, domain-separated and binds later requests before upstream', async () => {
  const parts = ['strategies'];
  const spoof = 'Z'.repeat(43);
  const first = await proxyStrategyRequest(request(parts), parts, settings, async (_url, init) => {
    assert.equal(init.headers.has(generationHeader), false);
    return json(200, {[generationHeader]: spoof, 'x-csrf-token': token});
  });
  assert.equal(first.headers.get(generationHeader), generation);
  assert.notEqual(generation, session);
  assert.notEqual(generation, createHash('sha256').update(Buffer.from(session, 'base64url')).digest('base64url'));
  assert.equal(first.headers.get('cache-control'), 'no-store');
  const nextSession = Buffer.alloc(32, 9).toString('base64url');
  const nextCookie = `__Host-tx_session=${nextSession}`;
  const mismatch = await proxyStrategyRequest(request(parts, {headers: {cookie: nextCookie, [generationHeader]: generation}}), parts, settings, expectNoSend);
  assert.equal(mismatch.status, 409);
  assert.equal((await mismatch.json()).error.code, 'session_changed');
  assert.equal(mismatch.headers.get(generationHeader), null);
  assert.equal((await proxyStrategyRequest(request(parts, {method: 'POST', headers: {...csrfHeaders, cookie: nextCookie}, body: '{}'}), parts, settings, expectNoSend)).status, 409);
  const missing = {...csrfHeaders}; delete missing[generationHeader];
  assert.equal((await proxyStrategyRequest(request(parts, {method: 'POST', headers: missing, body: '{}'}), parts, settings, expectNoSend)).status, 409);
  const fresh = await proxyStrategyRequest(request(parts, {headers: {cookie: nextCookie}}), parts, settings, async () => json());
  assert.notEqual(fresh.headers.get(generationHeader), generation);
  assert.match(fresh.headers.get(generationHeader), /^[A-Za-z0-9_-]{43}$/);
  const retained = await proxyStrategyRequest(request(parts, {headers: {[generationHeader]: generation}}), parts, settings, async (_url, init) => {
    assert.equal(init.headers.has(generationHeader), false);
    return json(200, {[generationHeader]: spoof});
  });
  assert.equal(retained.headers.get(generationHeader), generation);
});

 test('session gate refuses silent transition and invalidates stale in-flight tickets', () => {
  const gate = new StrategySessionGate();
  const first = gate.begin();
  assert.equal(gate.begin(), null);
  assert.equal(gate.observe(null), false);
  assert.equal(gate.observe(generation), true);
  const other = 'B'.repeat(43);
  assert.equal(gate.observe(other), false);
  assert.equal(gate.marker, generation);
  gate.interrupt(false); // focus/visibility shields UI, preserves marker for revalidation
  assert.equal(first.signal.aborted, true);
  assert.equal(gate.isCurrent(first), false);
  assert.equal(gate.marker, generation);
  const next = gate.begin();
  assert.equal(gate.finish(first), false); // stale completion cannot unlock new action
  assert.equal(gate.isCurrent(next), true);
  assert.equal(gate.observe(other), false);
  gate.interrupt(true); // actual mismatch: clear old marker, data, draft and pending in client
  assert.equal(next.signal.aborted, true);
  assert.equal(gate.marker, null);
  const fresh = gate.begin();
  assert.equal(gate.observe(other), true);
  assert.equal(gate.marker, other);
  assert.equal(gate.finish(fresh), true);
});

test('quant status and fixture paths retain exact method/query/CSRF/idempotency boundaries',async()=>{
 const status=['strategies',uuid,'quant-status'], fixture=['strategies',uuid,'quant-fixture'];
 assert.equal((await proxyStrategyRequest(request(status,{query:'?owner_id='+uuid}),status,settings,expectNoSend)).status,400);
 assert.equal((await proxyStrategyRequest(request(fixture,{method:'POST',headers:{...csrfHeaders,'x-csrf-token':'bad'},body:JSON.stringify({version_id:uuid})}),fixture,settings,expectNoSend)).status,403);
 assert.equal((await proxyStrategyRequest(request(fixture,{method:'POST',headers:{...csrfHeaders,'idempotency-key':'short'},body:'{}'}),fixture,settings,expectNoSend)).status,400);
 const res=await proxyStrategyRequest(request(status,{headers:{[generationHeader]:generation}}),status,settings,async(url)=>{assert.equal(String(url),`${settings.upstream}/api/v1/me/strategies/${uuid}/quant-status`);return json();});
 assert.equal(res.status,200);assert.equal(res.headers.get('cache-control'),'no-store');
 const write=await proxyStrategyRequest(request(fixture,{method:'POST',headers:csrfHeaders,body:JSON.stringify({version_id:uuid})}),fixture,settings,async(url,init)=>{assert.equal(String(url),`${settings.upstream}/api/v1/me/strategies/${uuid}/quant-fixture`);assert.equal(init.headers.get('idempotency-key'),idem);assert.equal(init.headers.get('x-csrf-token'),token);return json(201);});
 assert.equal(write.status,201);
});

test('market preview is a fixed read-only upstream action with CSRF',async()=>{
 const parts=['strategies',uuid,'market-preview'],body=JSON.stringify({version_id:uuid,kind:'stock_bars'});
 assert.equal((await proxyStrategyRequest(request(parts,{method:'POST',headers:{...csrfHeaders,'x-csrf-token':'bad'},body}),parts,settings,expectNoSend)).status,403);
 const res=await proxyStrategyRequest(request(parts,{method:'POST',headers:csrfHeaders,body}),parts,settings,async(url,init)=>{assert.equal(String(url),`${settings.upstream}/api/v1/me/strategies/${uuid}/market-preview`);assert.equal(init.headers.get('idempotency-key'),null);return json();});
 assert.equal(res.status,200);assert.equal(res.headers.get('cache-control'),'no-store');
});

test('historical import and provider import require same CSRF/idempotency and fixed paths',async()=>{
 for(const leaf of ['quant-import','quant-provider-import']){const parts=['strategies',uuid,leaf],body=JSON.stringify({version_id:uuid});
  assert.equal((await proxyStrategyRequest(request(parts,{method:'POST',headers:{...csrfHeaders,'x-csrf-token':'bad'},body}),parts,settings,expectNoSend)).status,403);
  assert.equal((await proxyStrategyRequest(request(parts,{method:'POST',headers:{...csrfHeaders,'idempotency-key':'short'},body}),parts,settings,expectNoSend)).status,400);
  const res=await proxyStrategyRequest(request(parts,{method:'POST',headers:csrfHeaders,body}),parts,settings,async(url,init)=>{assert.equal(String(url),`${settings.upstream}/api/v1/me/strategies/${uuid}/${leaf}`);assert.equal(init.headers.get('idempotency-key'),idem);return json(201);});assert.equal(res.status,201);
 }
});

test('catalog and structural lint are exact owner-scoped endpoints without persistence key', async () => {
  const cat=['strategies','catalog'],lint=['strategies','validate'];
  const response=await proxyStrategyRequest(request(cat),cat,settings,async(url,init)=>{
    assert.equal(String(url),settings.upstream+'/api/v1/me/strategies/catalog');
    assert.equal(init.method,'GET');return json();
  });
  assert.equal(response.status,200);
  assert.equal((await proxyStrategyRequest(request(cat,{headers:{cookie:''}}),cat,settings,expectNoSend)).status,401);
  assert.equal((await proxyStrategyRequest(request(cat,{query:'?limit=1'}),cat,settings,expectNoSend)).status,400);
  for(const [parts,opts] of [[cat,{method:'POST'}],[lint,{}],[['strategies','catalog','versions'],{}]]){
    assert.equal((await proxyStrategyRequest(request(parts,opts),parts,settings,expectNoSend)).status,404);
  }
  assert.equal((await proxyStrategyRequest(request(lint,{method:'POST',body:'{}'}),lint,settings,expectNoSend)).status,403);
  const tested=await proxyStrategyRequest(request(lint,{method:'POST',headers:csrfHeaders,body:'{}'}),lint,settings,async(url,init)=>{
    assert.equal(String(url),settings.upstream+'/api/v1/me/strategies/validate');
    assert.equal(init.headers.get('idempotency-key'),null);assert.equal(init.headers.get('x-csrf-token'),token);return json();
  });
  assert.equal(tested.status,200);
});

test('data source registry, fixture calendar and import dryrun are explicit non-persisting endpoints', async () => {
  const paths=[['strategies','data-sources'],['strategies','calendar-preview'],['strategies',uuid,'import-validate']];
  for(const [index,parts] of paths.entries()){
    const post=index!==0;
    const init=post?{method:'POST',headers:csrfHeaders,body:'{}'}:{};
    const response=await proxyStrategyRequest(request(parts,init),parts,settings,async(url,up)=>{
      assert.equal(String(url),settings.upstream+'/api/v1/me/'+parts.join('/'));
      assert.equal(up.headers.get('idempotency-key'),null);return json();
    });
    assert.equal(response.status,200);
    if(post)assert.equal((await proxyStrategyRequest(request(parts,{method:'POST',body:'{}'}),parts,settings,expectNoSend)).status,403);
    assert.equal((await proxyStrategyRequest(request(parts,{...init,query:'?q=1'}),parts,settings,expectNoSend)).status,400);
  }
});

test('builder preview and archive are exact csrf-guarded endpoints, never arbitrary routes',async()=>{
 for(const parts of [['strategies','builder-preview'],['strategies',uuid,'archive']]){
  const init={method:'POST',headers:csrfHeaders,body:'{}'};
  const response=await proxyStrategyRequest(request(parts,init),parts,settings,async(url,up)=>{assert.equal(String(url),settings.upstream+'/api/v1/me/'+parts.join('/'));assert.equal(up.headers.get('idempotency-key'),null);return json();});assert.equal(response.status,200);
  assert.equal((await proxyStrategyRequest(request(parts,{method:'POST',body:'{}'}),parts,settings,expectNoSend)).status,403);
  assert.equal((await proxyStrategyRequest(request(parts,{...init,query:'?owner_id=foreign'}),parts,settings,expectNoSend)).status,400);
 }
});

test('advanced owner preview is exact non-idempotent POST only, no arbitrary route or cross-session fetch', async()=>{
 const parts=['strategies','advanced-preview'],body=JSON.stringify({version:{rule:'filter_pipeline_v2'},dataset:{}});
 assert.equal((await proxyStrategyRequest(request(parts),parts,settings,expectNoSend)).status,404);
 assert.equal((await proxyStrategyRequest(request(parts,{method:'POST',headers:{...csrfHeaders,[generationHeader]:'B'.repeat(43)},body}),parts,settings,expectNoSend)).status,409);
 assert.equal((await proxyStrategyRequest(request(parts,{method:'POST',headers:{...csrfHeaders,'x-csrf-token':'wrong'},body}),parts,settings,expectNoSend)).status,403);
 const res=await proxyStrategyRequest(request(parts,{method:'POST',headers:csrfHeaders,body}),parts,settings,async(url,init)=>{assert.equal(String(url),settings.upstream+'/api/v1/me/strategies/advanced-preview');assert.equal(init.headers.get('idempotency-key'),null);return json(200,{}, {persisted:false});});assert.equal(res.status,200);assert.equal(res.headers.get('cache-control'),'no-store');
});

test('G05 capital/portfolio proxy exact scoped routes and retention-only idempotency',async()=>{
 const strategy='22222222-2222-4222-8222-222222222222';
 for(const [parts,persist] of [[['strategies',strategy,'capital-preview'],false],[['strategies',strategy,'capital-backtest'],true],[['strategies','portfolio-preview'],false]]){
  assert.equal((await proxyStrategyRequest(request(parts),parts,settings,expectNoSend)).status,404);
  const headers={...csrfHeaders,...(persist?{'idempotency-key':'capital-preview-fixture-123'}:{})};
  const res=await proxyStrategyRequest(request(parts,{method:'POST',headers,body:'{}'}),parts,settings,async(url,init)=>{assert.equal(String(url),settings.upstream+'/api/v1/me/'+parts.join('/'));assert.equal(init.headers.get('idempotency-key'),persist?'capital-preview-fixture-123':null);return json(200,{}, {persisted:persist});});
  assert.equal(res.status,200);assert.equal(res.headers.get('cache-control'),'no-store');
  assert.equal((await proxyStrategyRequest(request(parts,{method:'POST',headers:{...headers,[generationHeader]:'B'.repeat(43)},body:'{}'}),parts,settings,expectNoSend)).status,409);
  assert.equal((await proxyStrategyRequest(request(parts,{method:'POST',headers:{...headers,'x-csrf-token':'wrong'},body:'{}'}),parts,settings,expectNoSend)).status,403);
 }
});

test('G06 scanner/news preview owner session and csrf; exact non-persisting POST routes',async()=>{
 for(const leaf of ['screen-preview','news-preview']){
 const parts=['strategies',leaf];assert.equal((await proxyStrategyRequest(request(parts),parts,settings,expectNoSend)).status,404);
 const res=await proxyStrategyRequest(request(parts,{method:'POST',headers:csrfHeaders,body:'{}'}),parts,settings,async(url,init)=>{assert.equal(String(url),settings.upstream+'/api/v1/me/'+parts.join('/'));assert.equal(init.headers.get('idempotency-key'),null);return json(200,{}, {persisted:false});});assert.equal(res.status,200);assert.equal(res.headers.get('cache-control'),'no-store');
 assert.equal((await proxyStrategyRequest(request(parts,{method:'POST',headers:{...csrfHeaders,[generationHeader]:'B'.repeat(43)},body:'{}'}),parts,settings,expectNoSend)).status,409);
 assert.equal((await proxyStrategyRequest(request(parts,{method:'POST',headers:{...csrfHeaders,'x-csrf-token':'wrong'},body:'{}'}),parts,settings,expectNoSend)).status,403);
 }
});

test('G07 exact research-preview owner-scoped POST, no persistence key',async()=>{
 const parts=['strategies',uuid,'research-preview'];assert.equal((await proxyStrategyRequest(request(parts),parts,settings,expectNoSend)).status,404);const res=await proxyStrategyRequest(request(parts,{method:'POST',headers:csrfHeaders,body:'{}'}),parts,settings,async(url,up)=>{assert.equal(String(url),settings.upstream+'/api/v1/me/'+parts.join('/'));assert.equal(up.headers.get('idempotency-key'),null);return json(200,{}, {persisted:false});});assert.equal(res.status,200);assert.equal(res.headers.get('cache-control'),'no-store');assert.equal((await proxyStrategyRequest(request(parts,{method:'POST',headers:{...csrfHeaders,[generationHeader]:'B'.repeat(43)},body:'{}'}),parts,settings,expectNoSend)).status,409);assert.equal((await proxyStrategyRequest(request(parts,{method:'POST',headers:{...csrfHeaders,'x-csrf-token':'wrong'},body:'{}'}),parts,settings,expectNoSend)).status,403);
});


test('G08 watchlist/status exact GET and CSRF guarded writes, no arbitrary route',async()=>{
 for(const leaf of ['watchlist','monitoring-status']){const parts=['strategies',leaf];const result=await proxyStrategyRequest(request(parts),parts,settings,async(url,up)=>{assert.equal(String(url),settings.upstream+'/api/v1/me/'+parts.join('/'));assert.equal(up.method,'GET');return json(200,{},{});});assert.equal(result.status,200);assert.equal(result.headers.get('cache-control'),'no-store');}
 for(const leaf of ['watchlist','monitoring-fixture','alert-policy','ack-alert']){const parts=['strategies',leaf];const result=await proxyStrategyRequest(request(parts,{method:'POST',headers:csrfHeaders,body:'{}'}),parts,settings,async(url,up)=>{assert.equal(String(url),settings.upstream+'/api/v1/me/'+parts.join('/'));assert.equal(up.headers.get('idempotency-key'),null);return json(200,{},{});});assert.equal(result.status,200);assert.equal((await proxyStrategyRequest(request(parts,{method:'POST',headers:{...csrfHeaders,'x-csrf-token':'wrong'},body:'{}'}),parts,settings,expectNoSend)).status,403);assert.equal((await proxyStrategyRequest(request(parts,{method:'POST',headers:{...csrfHeaders,[generationHeader]:'B'.repeat(43)},body:'{}'}),parts,settings,expectNoSend)).status,409);}
 for(const parts of [['strategies','monitoring-status','extra'],['strategies','enable-schedule'],['strategies','capture']])assert.equal((await proxyStrategyRequest(request(parts),parts,settings,expectNoSend)).status,404);
});


test('G09 offline adaptive preview is exact owner-scoped CSRF non-persisting POST',async()=>{
 const parts=['strategies',uuid,'adaptive-preview'];assert.equal((await proxyStrategyRequest(request(parts),parts,settings,expectNoSend)).status,404);const res=await proxyStrategyRequest(request(parts,{method:'POST',headers:csrfHeaders,body:'{}'}),parts,settings,async(url,up)=>{assert.equal(String(url),settings.upstream+'/api/v1/me/'+parts.join('/'));assert.equal(up.headers.get('idempotency-key'),null);return json(200,{}, {persisted:false,promotion_performed:false});});assert.equal(res.status,200);assert.equal(res.headers.get('cache-control'),'no-store');assert.equal((await proxyStrategyRequest(request(parts,{method:'POST',headers:{...csrfHeaders,[generationHeader]:'B'.repeat(43)},body:'{}'}),parts,settings,expectNoSend)).status,409);assert.equal((await proxyStrategyRequest(request(parts,{method:'POST',headers:{...csrfHeaders,'x-csrf-token':'wrong'},body:'{}'}),parts,settings,expectNoSend)).status,403);
});


test('G10 rename is an exact owner CSRF guarded write, no automatic idempotent retry',async()=>{
 const parts=['strategies',uuid,'rename'];assert.equal((await proxyStrategyRequest(request(parts),parts,settings,expectNoSend)).status,404);const res=await proxyStrategyRequest(request(parts,{method:'POST',headers:csrfHeaders,body:JSON.stringify({name:'metadata',expected_revision:3})}),parts,settings,async(url,up)=>{assert.equal(String(url),settings.upstream+'/api/v1/me/'+parts.join('/'));assert.equal(up.headers.get('idempotency-key'),null);return json(200,{}, {strategy:{revision:4}});});assert.equal(res.status,200);assert.equal((await proxyStrategyRequest(request(parts,{method:'POST',headers:{...csrfHeaders,[generationHeader]:'B'.repeat(43)},body:'{}'}),parts,settings,expectNoSend)).status,409);assert.equal((await proxyStrategyRequest(request(parts,{method:'POST',headers:{...csrfHeaders,'x-csrf-token':'wrong'},body:'{}'}),parts,settings,expectNoSend)).status,403);
});

test('derived research history exact private paths and write idempotency',async()=>{
 const parts=['strategies',uuid,'research-history'],detail=[...parts,uuid],body=JSON.stringify({kind:'offline_model',rights_to_store_derived:true});
 for(const p of [parts,detail]){
  const r=await proxyStrategyRequest(request(p),p,settings,async(url,init)=>{assert.equal(String(url),settings.upstream+'/api/v1/me/'+p.join('/'));assert.equal(init.method,'GET');return json(200);});assert.equal(r.status,200);assert.equal(r.headers.get('cache-control'),'no-store');
 }
 assert.equal((await proxyStrategyRequest(request(parts,{query:'?owner_id='+uuid}),parts,settings,expectNoSend)).status,400);
 assert.equal((await proxyStrategyRequest(request(parts,{method:'POST',headers:{...csrfHeaders,'idempotency-key':'short'},body}),parts,settings,expectNoSend)).status,400);
 const saved=await proxyStrategyRequest(request(parts,{method:'POST',headers:csrfHeaders,body}),parts,settings,async(url,init)=>{assert.equal(init.headers.get('idempotency-key'),idem);assert.equal(String(url),settings.upstream+'/api/v1/me/'+parts.join('/'));return json(201);});assert.equal(saved.status,201);
 assert.equal((await proxyStrategyRequest(request(detail,{method:'POST',headers:csrfHeaders,body}),detail,settings,expectNoSend)).status,404);
 assert.equal((await proxyStrategyRequest(request(parts,{method:'DELETE',headers:csrfHeaders}),parts,settings,expectNoSend)).status,405);
});


test('logical disposition and contextual ranking exact guarded paths',async()=>{
 for(const parts of [['strategies',uuid,'context-ranking'],['strategies',uuid,'research-history',uuid,'disposition']]){
  const body='{}';const res=await proxyStrategyRequest(request(parts,{method:'POST',headers:csrfHeaders,body}),parts,settings,async(url,up)=>{assert.equal(String(url),settings.upstream+'/api/v1/me/'+parts.join('/'));assert.equal(up.headers.get('idempotency-key'),null);return json(200);});assert.equal(res.status,200);assert.equal(res.headers.get('cache-control'),'no-store');
  assert.equal((await proxyStrategyRequest(request(parts,{method:'POST',headers:{...csrfHeaders,'x-csrf-token':'wrong'},body}),parts,settings,expectNoSend)).status,403);
  assert.equal((await proxyStrategyRequest(request(parts,{method:'POST',headers:csrfHeaders,body,query:'?owner_id='+uuid}),parts,settings,expectNoSend)).status,400);
  assert.equal((await proxyStrategyRequest(request(parts),parts,settings,expectNoSend)).status,404);
 }
});

test('logical retention timer rearms beyond native timer cap and retires each deadline',async()=>{
 const {watchRetentionDeadlines,MAX_TIMER_DELAY}=await import('../app/strategy-lab/retention-expiry.ts');
 let now=0,id=0;const work=new Map(),expired=[],clock={now:()=>now,schedule:(cb,d)=>{assert.ok(d>=1&&d<=MAX_TIMER_DELAY);work.set(++id,{cb,at:now+d});return id;},cancel:h=>work.delete(h)};
 function advance(t){while(work.size){const [key,x]=[...work].sort((a,b)=>a[1].at-b[1].at)[0];if(x.at>t)break;now=x.at;work.delete(key);x.cb();}now=t;}
 const stop=watchRetentionDeadlines([{id:'long',at:MAX_TIMER_DELAY*2+10},{id:'early',at:MAX_TIMER_DELAY+5},{id:'early',at:MAX_TIMER_DELAY+20},{id:'late',at:MAX_TIMER_DELAY*2+100}],ids=>expired.push(...ids),clock);
 advance(MAX_TIMER_DELAY);assert.deepEqual(expired,[]);assert.equal(work.size,1,'must rearm before actual expiry');
 advance(MAX_TIMER_DELAY+5);assert.deepEqual(expired,['early']);assert.equal(work.size,1);
 advance(MAX_TIMER_DELAY*2+9);assert.deepEqual(expired,['early']);advance(MAX_TIMER_DELAY*2+10);assert.deepEqual(expired,['early','long']);assert.equal(work.size,1);
 stop();advance(MAX_TIMER_DELAY*2+100);assert.deepEqual(expired,['early','long']);assert.equal(work.size,0);
});


test('compact portfolio history exact owner paths, retention and CAS proxy',async()=>{
 const paths=[[['strategies','portfolio-history'],'GET',false],[['strategies','portfolio-history'],'POST',true],[['strategies','portfolio-history',uuid],'GET',false],[['strategies','portfolio-history',uuid,'disposition'],'POST',false]];
 for(const [parts,method,persist] of paths){const options=method==='GET'?{}:{method,headers:csrfHeaders,body:'{}'};const r=await proxyStrategyRequest(request(parts,options),parts,settings,async(url,up)=>{assert.equal(String(url),settings.upstream+'/api/v1/me/'+parts.join('/'));assert.equal(up.method,method);assert.equal(up.headers.get('idempotency-key'),persist?idem:null);return json(200);});assert.equal(r.status,200);assert.equal(r.headers.get('cache-control'),'no-store');if(method==='POST')assert.equal((await proxyStrategyRequest(request(parts,{...options,headers:{...csrfHeaders,'x-csrf-token':'wrong'}}),parts,settings,expectNoSend)).status,403);}
 const bad=['strategies','portfolio-history','not-uuid'];assert.equal((await proxyStrategyRequest(request(bad),bad,settings,expectNoSend)).status,404);const collection=['strategies','portfolio-history'];assert.equal((await proxyStrategyRequest(request(collection,{query:'?owner_id='+uuid}),collection,settings,expectNoSend)).status,400);
});


test('native stable normalized CSV and quant preflight exact no-write proxy',async()=>{
 const {normalizedCsv,QUANT_COLUMNS}=await import('../app/strategy-lab/normalized-csv.ts');const source='symbol,start,end,open,high,low,close,volume\r\nAAA,2024-01-01T00:00:00Z,2024-01-01T00:01:00Z,1.10,1.20,1.00,1.11,\r\n';const rows=normalizedCsv(source,QUANT_COLUMNS.bars,['volume'],1000);assert.equal(rows.length,1);assert.equal(rows[0].open,'1.10');assert.equal(rows[0].volume,null);
 assert.throws(()=>normalizedCsv(source.replace(',volume',',high'),QUANT_COLUMNS.bars,['volume'],1000));assert.throws(()=>normalizedCsv(source.replace('1.10',''),QUANT_COLUMNS.bars,['volume'],1000));assert.throws(()=>normalizedCsv(source.replace('1.10','"1.10'),QUANT_COLUMNS.bars,['volume'],1000));
 const trade=normalizedCsv('symbol;t;price;size;trade_id\nAAA;2024-01-01T00:00:00.000000001Z;1.10;2;"a;b"',QUANT_COLUMNS.trades,['trade_id'],5000,';');assert.equal(trade[0].trade_id,'a;b');assert.equal(trade[0].t,'2024-01-01T00:00:00.000000001Z');
 const parts=['strategies',uuid,'quant-import-validate'];const r=await proxyStrategyRequest(request(parts,{method:'POST',headers:csrfHeaders,body:'{}'}),parts,settings,async(url,up)=>{assert.equal(String(url),settings.upstream+'/api/v1/me/'+parts.join('/'));assert.equal(up.headers.get('idempotency-key'),null);return json(200,{}, {persisted:false});});assert.equal(r.status,200);assert.equal((await proxyStrategyRequest(request(parts,{method:'POST',headers:{...csrfHeaders,'x-csrf-token':'wrong'},body:'{}'}),parts,settings,expectNoSend)).status,403);
});

test('advanced guided normalized CSV preserves pinned data, rights, units and optional tape',async()=>{
 const {prepareAdvancedDataset,blankAdvancedStream,ADVANCED_COLUMNS,ADVANCED_SESSION_COLUMNS}=await import('../app/strategy-lab/advanced-csv.ts');
 const {normalizedCsv}=await import('../app/strategy-lab/normalized-csv.ts');
 const {datasetWithDerivations}=await import('../app/strategy-lab/resample-model.ts');
 const fixture=JSON.parse(await (await import('node:fs/promises')).readFile(new URL('./fixtures/advanced-fixtures.json',import.meta.url),'utf8')).dataset;
 const streams=fixture.streams.map(s=>s.stream);
 function csv(rows,keys){return [keys.join(','),...rows.map(r=>keys.map(k=>r[k]===null||r[k]===undefined?'':String(r[k])).join(','))].join('\n')+'\n';}
 const inputs=fixture.streams.map(s=>{const x=blankAdvancedStream(s.stream.id);x.sessions=normalizedCsv(csv(s.sessions,ADVANCED_SESSION_COLUMNS),ADVANCED_SESSION_COLUMNS,['trading_day'],128).map(r=>({...r,trading_day:r.trading_day??''}));x.volumeUnit='quantity';x.quoteUnit='quantity';x.quantitiesAsserted=true;x.files.bars.rows=normalizedCsv(csv(s.bars,ADVANCED_COLUMNS.bars),ADVANCED_COLUMNS.bars,['volume'],5000);x.files.quotes.rows=normalizedCsv(csv(s.quotes,ADVANCED_COLUMNS.quotes),ADVANCED_COLUMNS.quotes,['bid_size','ask_size'],5000);return x;});
 const source={description:fixture.source_description,start:fixture.requested_start,end:fixture.requested_end,rights:true};
 const p=prepareAdvancedDataset(streams,[],inputs,source);
 assert.deepEqual(p.dataset,fixture,'known normalized input is byte-semantic equivalent to prior compatible JSON');assert.equal(p.coverage.bars,fixture.streams.reduce((n,x)=>n+x.bars.length,0));assert.equal(p.coverage.quotes,fixture.streams.reduce((n,x)=>n+x.quotes.length,0));assert.deepEqual(datasetWithDerivations(p.dataset,streams,[]),fixture);
 const bad=(modify)=>{const copy=structuredClone(inputs);modify(copy);assert.throws(()=>prepareAdvancedDataset(streams,[],copy,source));};
 assert.throws(()=>prepareAdvancedDataset(streams,[],inputs,{...source,rights:false}));
 bad(x=>{x[0].quantitiesAsserted=false;});bad(x=>{x[0].volumeUnit='unknown_or_ticks';});bad(x=>{x[0].files.bars.rows[0].volume='1.5';});bad(x=>{x[0].files.bars.rows[0].available_at='2026-01-01T00:15:00.0000001Z';});bad(x=>{x[0].id='other';});
 const s=streams[0],x=structuredClone(inputs[0]);x.volumeUnit='unknown_or_ticks';x.files.bars.rows=x.files.bars.rows.map(r=>({...r,volume:null}));x.quoteUnit='unknown';x.files.quotes.rows=x.files.quotes.rows.map(r=>({...r,bid_size:null,ask_size:null}));x.tapeEnabled=true;x.tapeBasisAsserted=true;x.tick='0.01';x.files.trades.rows=[{event_at:'2026-01-01T00:00:01Z',available_at:'2026-01-01T00:00:02Z',sequence:'2',price:'100.00',quantity:'1.5'}];x.files.complete.rows=[{start:'2026-01-01T00:00:00Z',end:'2026-01-01T00:15:00Z',complete_at:'2026-01-01T00:15:00Z'}];
 const q=prepareAdvancedDataset([s],[],[x],source);assert.equal(q.dataset.streams[0].bars[0].volume,null);assert.equal(q.dataset.streams[0].trade_tape.trades[0].sequence,2);assert.equal(q.dataset.streams[0].trade_tape.trades[0].quantity,'1.5');assert.equal(q.dataset.streams[0].trade_tape.price_basis,'same_raw_trade_ohlcv');assert.equal(q.coverage.complete,1);assert.throws(()=>prepareAdvancedDataset([s],[],[{...x,tapeBasisAsserted:false}],source));assert.throws(()=>prepareAdvancedDataset([s],[],[{...x,tapeEnabled:false}],source));
 const depthInput=structuredClone(inputs[0]),event=depthInput.files.bars.rows[0].bar_end,available=depthInput.files.bars.rows[0].available_at;depthInput.files.quotes.rows=[{event_at:event,available_at:available,bid:'99.99',ask:'100.01',bid_size:'2',ask_size:'2'}];
 depthInput.depthEnabled=true;depthInput.depthBasisAsserted=true;depthInput.depthTick='0.01';
 depthInput.files.depth.rows=normalizedCsv(csv([{event_at:event,available_at:available,complete:'true',side:'bid',level:'1',price:'99.99',quantity:'2'},{event_at:event,available_at:available,complete:'true',side:'bid',level:'2',price:'99.98',quantity:'7'},{event_at:event,available_at:available,complete:'true',side:'ask',level:'1',price:'100.01',quantity:'2'},{event_at:event,available_at:available,complete:'true',side:'ask',level:'2',price:'100.02',quantity:'1'}],ADVANCED_COLUMNS.depth),ADVANCED_COLUMNS.depth,[],2000);
 const d=prepareAdvancedDataset([s],[],[depthInput],source);assert.equal(d.coverage.depthLevels,4);assert.equal(d.coverage.depthSnapshots,1);assert.deepEqual(d.dataset.streams[0].depth_book,{tick:'0.01',quantity_unit:'quantity',price_basis:'same_bbo_depth',snapshots:[{event_at:event,available_at:available,complete:true,bids:[{price:'99.99',quantity:'2'},{price:'99.98',quantity:'7'}],asks:[{price:'100.01',quantity:'2'},{price:'100.02',quantity:'1'}]}]});
 for(const change of [i=>i.depthBasisAsserted=false,i=>i.depthEnabled=false,i=>i.quoteUnit='unknown',i=>i.files.depth.rows[1].level='3',i=>i.files.depth.rows[1].complete='false',i=>i.files.depth.rows[0].quantity='0']){const i=structuredClone(depthInput);change(i);assert.throws(()=>prepareAdvancedDataset([s],[],[i],source));}
 const day={...s,id:'daily',interval_seconds:86400,bar_mode:'session_day'};const map=[{target:'daily',source:s.id}];assert.throws(()=>prepareAdvancedDataset([s,day],map,[x],source),'daily derivation needs trading day');
 const dated={...x,sessions:x.sessions.map(r=>({...r,trading_day:r.open.slice(0,10)}))};const out=prepareAdvancedDataset([s,day],map,[dated],source);assert.equal(out.dataset.streams.length,1);assert.deepEqual(out.dataset.derive_streams,map);assert.deepEqual(datasetWithDerivations(out.dataset,[s,day],map).derive_streams,map);assert.throws(()=>datasetWithDerivations(out.dataset,[s,day],[]));
});

test('capital transient preview generation rejects late results and preserves retained history',async()=>{
 const {capitalPreviewFence,isTransientCapitalDetails}=await import('../app/strategy-lab/capital-preview-state.ts');
 const fence=capitalPreviewFence(),old=fence.capture();assert.equal(old(),true);fence.invalidate();assert.equal(old(),false);const next=fence.capture();assert.equal(next(),true);fence.invalidate();assert.equal(next(),false);
 for(const title of ['Simulazione di capitale · non salvata','Portfolio simulato · non salvato']){
  assert.equal(isTransientCapitalDetails({title,data:{persisted:false}}),true);
  assert.equal(isTransientCapitalDetails({title,data:{persisted:true}}),false);
  assert.equal(isTransientCapitalDetails({title,data:{}}),false);
 }
 assert.equal(isTransientCapitalDetails({title:'Risultato capitale simulato 123',data:{persisted:false}}),false);
 assert.equal(isTransientCapitalDetails({title:'Dettagli del test',data:{persisted:false}}),false);
 assert.equal(isTransientCapitalDetails(null),false);
});

test('typed research CSV metadata retains exact revisions, rights and identity-bound scanner scope',async()=>{
 const {prepareUniverse,prepareNewsPackage,prepareScannerPackage,prepareScreenEntry,requireScreenBindings,screenStreams,MEMBERSHIP_COLUMNS,NEWS_SOURCE_COLUMNS,NEWS_EVENT_COLUMNS,NEWS_EVENT_NULLABLE}=await import('../app/strategy-lab/research-csv.ts');
 const {normalizedCsv}=await import('../app/strategy-lab/normalized-csv.ts');
 const {guidedQuantUsable}=await import('../app/strategy-lab/guided-quant-source.ts');
 const f=JSON.parse(await (await import('node:fs/promises')).readFile(new URL('./fixtures/research-fixtures.json',import.meta.url),'utf8')).news_manual_package;
 const csv=(keys,rows)=>[keys.join(','),...rows.map(r=>keys.map(k=>r[k]===null||r[k]===undefined?'':'"'+(Array.isArray(r[k])?r[k].join('|'):String(r[k])).replaceAll('"','""')+'"').join(','))].join('\n')+'\n';
 const ms=normalizedCsv(csv(MEMBERSHIP_COLUMNS,f.universe.observations),MEMBERSHIP_COLUMNS,[],256),ss=normalizedCsv(csv(NEWS_SOURCE_COLUMNS,f.sources),NEWS_SOURCE_COLUMNS,[],32),es=normalizedCsv(csv(NEWS_EVENT_COLUMNS,f.events),NEWS_EVENT_COLUMNS,NEWS_EVENT_NULLABLE,200);
 const u=prepareUniverse(f.universe.id,f.universe.mode,f.universe.source_description,true,ms);assert.deepEqual(u,f.universe);assert.deepEqual(prepareNewsPackage(u,ss,es,true),f);
 assert.throws(()=>prepareUniverse(f.universe.id,f.universe.mode,f.universe.source_description,false,ms));assert.throws(()=>prepareUniverse(f.universe.id,f.universe.mode,f.universe.source_description,true,[{...ms[0],watchlisted:'1'}]));assert.throws(()=>prepareNewsPackage(u,ss,es,false));assert.throws(()=>prepareNewsPackage(u,[{...ss[0],rights_asserted:'1'}],es,true));assert.throws(()=>prepareNewsPackage(u,ss,[{...es[0],available_at:'2026-01-01T00:00:00.0000001Z'}],true));
 const member=u.observations[0],version={strategy_id:'strategy',version_id:'legacy',version_number:1,content_hash:'a'.repeat(64),rule:'breakout_20_closes',engine_version:'engine-v1',parameters:{lookback:'2'}};
 const streams=screenStreams(version,member,'caller',300);assert.equal(streams[0].symbol,member.symbol);assert.equal(streams[0].mic,member.mic);assert.throws(()=>screenStreams({...version,rule:'quant_l1_residual_v1'},member,'caller',300));assert.equal(screenStreams({...version,rule:'orb',parameters:{bar_minutes:'5'}},member,'caller',60)[0].interval_seconds,300);
 const pipeline={...version,version_id:'pipeline',rule:'filter_pipeline_v1',parameters:{pipeline:JSON.stringify({symbol:member.symbol,interval_seconds:900}),simulation:JSON.stringify({market:member.mic})}};assert.equal(screenStreams(pipeline,member,'caller',60)[0].interval_seconds,900);assert.throws(()=>screenStreams(pipeline,{...member,symbol:'WRONG'},'caller',900));
 const sp={...streams[0],id:'asset'},advanced={...version,version_id:'advanced',rule:'filter_pipeline_v2',parameters:{pipeline:JSON.stringify({primary:'asset',streams:[sp]})}};assert.deepEqual(screenStreams(advanced,member,'',60),[sp]);assert.throws(()=>screenStreams(advanced,{...member,currency:'EUR'},'',60));
 const data={source_kind:'caller_declared_retrospective',source_description:'caller synthetic fixture',rights_asserted:true,requested_start:'2026-01-01T00:00:00Z',requested_end:'2026-01-01T00:05:00Z',streams:[{stream:sp,sessions:[],bars:[{volume:null}],quotes:[]}]};const row=prepareScreenEntry(advanced,member,[sp],'unknown_or_ticks',data);assert.equal(row.instrument_id,member.instrument_id);assert.equal(row.version_id,'advanced');assert.throws(()=>prepareScreenEntry(advanced,member,[sp],'unknown_or_ticks',{...data,streams:[{...data.streams[0],bars:[{volume:1}]}]}));assert.throws(()=>prepareScreenEntry(advanced,member,[sp],'quantity',{...data,streams:[{...data.streams[0],stream:{...sp,symbol:'WRONG'}}]}));
 const {binding,...wire}=row,packageDoc=prepareScannerPackage(u,false,[row],['advanced'],true),savedDoc=prepareScannerPackage(null,true,[row],['advanced'],true);
 assert.deepEqual(packageDoc,{data:{universe:u,datasets:[wire]},bindings:[binding]});assert.deepEqual(savedDoc,{data:{datasets:[wire]},bindings:[binding]});assert.equal(Object.hasOwn(packageDoc.data.datasets[0],'binding'),false);
 // L2 budget matches server: one snapshot itself + each bid/ask level,
 // plus each BBO row. Distinct immutable versions of a declared member.
 const makeDepthEntry=(id,count,barCount=0)=>{
  const at=i=>new Date(Date.UTC(2026,0,1,0,0,i+1)).toISOString(),bids=Array.from({length:20},(_,i)=>({price:String((9999-i)/100),quantity:'2'})),asks=Array.from({length:20},(_,i)=>({price:String((10001+i)/100),quantity:'2'}));
  const snapshots=Array.from({length:count},(_,i)=>({event_at:at(i),available_at:at(i),complete:true,bids,asks})),quotes=snapshots.map(x=>({event_at:x.event_at,available_at:x.available_at,bid:'99.99',ask:'100.01',bid_size:'2',ask_size:'2'}));
  const d={...data,streams:[{stream:sp,sessions:[{open:'2026-01-01T00:00:00Z',close:'2026-01-01T01:00:00Z'}],bars:Array.from({length:barCount},(_,i)=>({bar_start:new Date(Date.UTC(2026,0,1,0,i*5)).toISOString(),bar_end:new Date(Date.UTC(2026,0,1,0,(i+1)*5)).toISOString(),available_at:new Date(Date.UTC(2026,0,1,0,(i+1)*5)).toISOString(),open:'100',high:'100',low:'100',close:'100',volume:null})),quotes,depth_book:{tick:'0.01',quantity_unit:'quantity',price_basis:'same_bbo_depth',snapshots}}]};
  const v={...advanced,version_id:id,version_number:Number(id.slice(-1))};return {entry:prepareScreenEntry(v,member,[sp],'quantity',d),v,d};
 };
 const da=makeDepthEntry('depth1',45),db=makeDepthEntry('depth2',45),dc=makeDepthEntry('depth3',45),ids=[da.v.version_id,db.v.version_id,dc.v.version_id];
 assert.equal(prepareScannerPackage(u,false,[da.entry,db.entry],ids,true).data.datasets.length,2);
 assert.throws(()=>prepareScannerPackage(u,false,[da.entry,db.entry,dc.entry],ids,true),/Massimo 5000 righe/);
 const boundary=makeDepthEntry('depth3',29,2);assert.equal(prepareScannerPackage(u,false,[da.entry,db.entry,boundary.entry],ids,true).data.datasets.length,3);assert.throws(()=>prepareScannerPackage(u,false,[da.entry,db.entry,makeDepthEntry('depth3',29,3).entry],ids,true),/Massimo 5000 righe/);
 assert.throws(()=>prepareScreenEntry(da.v,member,[sp],'unknown_or_ticks',da.d),/profondità quantità/);
 const malformed=structuredClone(da.entry);malformed.dataset.streams[0].depth_book.snapshots[0].bids=null;assert.throws(()=>prepareScannerPackage(u,false,[malformed],ids,true),/Livelli profondità scanner non validi/);
 assert.equal(binding.membership_revision,member.revision);assert.equal(binding.version_hash,advanced.content_hash);
 const resolved={...binding,outcome:'candidate'};
 requireScreenBindings([resolved],packageDoc.bindings);requireScreenBindings([resolved],savedDoc.bindings);
 assert.throws(()=>requireScreenBindings([{...resolved,membership_revision:member.revision+1}],packageDoc.bindings),/Revisione o versione scanner non corrispondente/);
 assert.throws(()=>requireScreenBindings([{...resolved,membership_revision:member.revision+1}],savedDoc.bindings));
 for(const patch of [{version_hash:'0'.repeat(64)},{strategy_id:'foreign'},{mic:'OTHER'},{symbol:'WRONG'},{currency:'EUR'===member.currency?'USD':'EUR'},{instrument_id:'other'},{membership_revision:undefined}])assert.throws(()=>requireScreenBindings([{...resolved,...patch}],packageDoc.bindings));
 assert.throws(()=>requireScreenBindings([],packageDoc.bindings));assert.throws(()=>requireScreenBindings([resolved,resolved],packageDoc.bindings));assert.throws(()=>requireScreenBindings(null,[]));
 assert.throws(()=>prepareScannerPackage(u,false,[{...row,binding:{...binding,membership_revision:999999}}],['advanced'],true));
 const fence=(await import('../app/strategy-lab/capital-preview-state.ts')).capitalPreviewFence(),old=fence.capture();fence.invalidate();assert.equal(old(),false);assert.equal(fence.capture()(),true);assert.throws(()=>prepareScannerPackage(u,false,[row,row],['advanced'],true));assert.throws(()=>prepareScannerPackage(u,false,[row],['other'],true));assert.throws(()=>prepareScannerPackage(u,false,[{...row,instrument_id:'unknown'}],['advanced'],true));
 const q={...version,rule:'quant_l1_residual_v1'};const snapshot={versionId:q.version_id,versionHash:q.content_hash,sourceSnapshotSha256:'b'.repeat(64),dataset:{rights_to_store:true,bars:[]}};assert.equal(guidedQuantUsable(snapshot,q),true);assert.equal(guidedQuantUsable({...snapshot,versionHash:'0'.repeat(64)},q),false);assert.equal(guidedQuantUsable({...snapshot,dataset:{rights_to_store:false}},q),false);assert.equal(guidedQuantUsable(null,q),false);
});

test('owner run retention proxy is exact write-gated and logical TTL remains monotone',async()=>{
 const sibling=['strategies',uuid,'runs-visible'],metadata=['strategies',uuid,'runs',uuid,'retention'],disposition=['strategies',uuid,'runs',uuid,'disposition'];
 for(const [parts,q] of [[sibling,'?limit=1'],[metadata,'']]){
  assert.equal((await proxyStrategyRequest(request(parts,{query:q}),parts,settings,async(url,up)=>{assert.equal(String(url),settings.upstream+'/api/v1/me/'+parts.join('/')+q);assert.equal(up.method,'GET');return json();})).status,200);
  assert.equal((await proxyStrategyRequest(request(parts,{query:'?owner_id=other'}),parts,settings,expectNoSend)).status,400);
  assert.equal((await proxyStrategyRequest(request(parts,{method:'POST',headers:csrfHeaders,body:'{}'}),parts,settings,expectNoSend)).status,404);
 }
 assert.equal((await proxyStrategyRequest(request(disposition,{method:'POST',body:'{}'}),disposition,settings,expectNoSend)).status,403);
 assert.equal((await proxyStrategyRequest(request(disposition,{method:'POST',headers:csrfHeaders,body:'{}'}),disposition,settings,async(url,up)=>{assert.equal(String(url),settings.upstream+'/api/v1/me/'+disposition.join('/'));assert.equal(up.headers.get('idempotency-key'),null);return json();})).status,200);
 assert.equal((await proxyStrategyRequest(request(disposition),disposition,settings,expectNoSend)).status,404);
 const {isTemporaryPreviewPath}=await import('../app/strategy-lab/session-gate.ts');assert.equal(isTemporaryPreviewPath('/api/strategy-lab/'+disposition.join('/')),false,'disposition remains guarded as a write');
 const {readRunRetention,runVisible,canShortenRun,runDispositionRequest}=await import('../app/strategy-lab/run-retention-model.ts');
 const now=Date.parse('2026-03-01T00:00:00Z'),future='2026-03-03T00:00:00Z',shorter='2026-03-02T00:00:00Z';
 const initial={revision:0,state:'visible',expires_at:null,managed:true,read_only_reason:null,physical_erasure_verified:false};
 assert.deepEqual(readRunRetention(initial),initial);assert.equal(runVisible(initial,now),true);
 const chosen=readRunRetention({...initial,revision:1,expires_at:future});
 assert.equal(canShortenRun(chosen,shorter,now),true);assert.equal(canShortenRun(chosen,future,now),false);assert.equal(canShortenRun(chosen,'2026-03-04T00:00:00Z',now),false);
 assert.equal(runVisible(chosen,Date.parse(future)),false);assert.throws(()=>runDispositionRequest(chosen,'hide','',true,Date.parse(future)));
 assert.deepEqual(runDispositionRequest(chosen,'expire_at',shorter,true,now),{expected_revision:1,action:'expire_at',expires_at:new Date(shorter).toISOString(),confirmed:true});
 assert.throws(()=>runDispositionRequest(chosen,'hide','',false,now));assert.throws(()=>runDispositionRequest(chosen,'expire_at',future,true,now));
 const forwarded=readRunRetention({...initial,managed:false,read_only_reason:'forward_or_checkpoint_read_only'});assert.throws(()=>runDispositionRequest(forwarded,'hide','',true,now));
 assert.throws(()=>readRunRetention({...initial,physical_erasure_verified:true}));assert.throws(()=>readRunRetention({...initial,managed:false}));assert.throws(()=>readRunRetention({...initial,state:'expired'}));
});

test('recurring ORB preview only exact owner-scoped transient POST route, no idempotence',async()=>{
 const parts=['strategies',uuid,'session-orb-preview'],body=JSON.stringify({version_id:uuid,dataset:{}});
 const headers={...csrfHeaders};delete headers['idempotency-key'];
 const result=await proxyStrategyRequest(request(parts,{method:'POST',headers,body}),parts,settings,async(url,init)=>{assert.equal(String(url),settings.upstream+'/api/v1/me/'+parts.join('/'));assert.equal(init.headers.has('idempotency-key'),false);return json();});
 assert.equal(result.status,200);assert.equal(result.headers.get('cache-control'),'no-store');
 assert.equal((await proxyStrategyRequest(request(parts,{method:'POST',headers:{...headers,'x-csrf-token':'bad'},body}),parts,settings,expectNoSend)).status,403);
 assert.equal((await proxyStrategyRequest(request(parts),parts,settings,expectNoSend)).status,404);
 assert.equal((await proxyStrategyRequest(request([...parts,'orders'],{method:'POST',headers,body}),[...parts,'orders'],settings,expectNoSend)).status,404);
 const {isTemporaryPreviewPath}=await import('../app/strategy-lab/session-gate.ts');
 assert.equal(isTemporaryPreviewPath('/api/strategy-lab/'+parts.join('/'),'/api/strategy-lab/strategies'),true);
});

test('manual registry: five explicit routes, session/CSRF gates, no history query or identity forwarding', async () => {
  const prefix=['strategies','manual-instruments'];
  const routes=[[prefix,'GET'],[prefix,'POST'],[[...prefix,uuid,'observations'],'POST'],[[...prefix,uuid,'snapshot'],'GET'],[[...prefix,uuid,'alert-preview'],'POST']];
  for (const [parts,method] of routes){
    const headers={...(method==='POST'?csrfHeaders:{}),'x-owner-id':uuid};
    const res=await proxyStrategyRequest(request(parts,{method,headers,...(method==='POST'?{body:'{}'}:{})}),parts,settings,async(url,init)=>{
      assert.equal(String(url),settings.upstream+'/api/v1/me/'+parts.join('/'));
      assert.equal(init.headers.get('x-owner-id'),null);
      assert.equal(init.headers.get('idempotency-key'),null);
      assert.equal(init.cache,'no-store');
      return json();
    });
    assert.equal(res.status,200);assert.equal(res.headers.get('cache-control'),'no-store');
    for (const query of ['?cutoff=2026-07-18T19%3A30%3A00Z','?owner_id='+uuid,'?x=1&x=2']) {
      const bad=await proxyStrategyRequest(request(parts,{method,headers,query,...(method==='POST'?{body:'{}'}:{})}),parts,settings,expectNoSend);
      assert.equal(bad.status,400);
    }
    const missing=await proxyStrategyRequest(request(parts,{method,headers:{...headers,cookie:''},...(method==='POST'?{body:'{}'}:{})}),parts,settings,expectNoSend);
    assert.equal(missing.status,401);
  }
  for(const parts of [[...prefix,'bad','snapshot'],[...prefix,uuid,'history'],[...prefix,uuid,'alert-preview'],[...prefix,uuid]]){
    assert.equal((await proxyStrategyRequest(request(parts),parts,settings,expectNoSend)).status,404);
  }
  const writes=[prefix,[...prefix,uuid,'observations'],[...prefix,uuid,'alert-preview']];
  for(const parts of writes){
    const { [generationHeader]:_gen,...noGeneration }=csrfHeaders;
    assert.equal((await proxyStrategyRequest(request(parts,{method:'POST',headers:noGeneration,body:'{}'}),parts,settings,expectNoSend)).status,409);
    const {'x-csrf-token':_csrf,...noCsrf}=csrfHeaders;
    assert.equal((await proxyStrategyRequest(request(parts,{method:'POST',headers:noCsrf,body:'{}'}),parts,settings,expectNoSend)).status,403);
    assert.equal((await proxyStrategyRequest(request(parts,{method:'POST',headers:{...csrfHeaders,origin:'https://outside.example'},body:'{}'}),parts,settings,expectNoSend)).status,403);
  }
});

test('manual alert policies: exact GET/POST, durable write CSRF and no caller owner/query', async () => {
  const parts=['strategies','manual-alert-policies'];
  const {isTemporaryPreviewPath}=await import('../app/strategy-lab/session-gate.ts');
  assert.equal(isTemporaryPreviewPath('/api/strategy-lab/'+parts.join('/')),false);
  for(const method of ['GET','POST']) {
    const headers={...(method==='POST'?csrfHeaders:{}),'x-owner-id':uuid};
    const options={method,headers,...(method==='POST'?{body:'{}'}:{})};
    const res=await proxyStrategyRequest(request(parts,options),parts,settings,async(url,init)=>{
      assert.equal(String(url),settings.upstream+'/api/v1/me/'+parts.join('/'));
      assert.equal(init.headers.get('x-owner-id'),null);assert.equal(init.headers.get('idempotency-key'),null);
      assert.equal(init.cache,'no-store');return json();
    });
    assert.equal(res.status,200);assert.equal(res.headers.get('cache-control'),'no-store');
    assert.equal((await proxyStrategyRequest(request(parts,{...options,query:'?owner_id='+uuid}),parts,settings,expectNoSend)).status,400);
    assert.equal((await proxyStrategyRequest(request(parts,{...options,headers:{...headers,cookie:''}}),parts,settings,expectNoSend)).status,401);
  }
  for(const path of [[...parts,uuid],[...parts,'ack'],[...parts,'dispatch']]){
    assert.equal((await proxyStrategyRequest(request(path),path,settings,expectNoSend)).status,404);
  }
  for(const [headers,status] of [[{...csrfHeaders,'x-csrf-token':'bad'},403],[{...csrfHeaders,origin:'https://outside.example'},403]]) {
    assert.equal((await proxyStrategyRequest(request(parts,{method:'POST',headers,body:'{}'}),parts,settings,expectNoSend)).status,status);
  }
  const { [generationHeader]:_gen,...noGeneration }=csrfHeaders;
  assert.equal((await proxyStrategyRequest(request(parts,{method:'POST',headers:noGeneration,body:'{}'}),parts,settings,expectNoSend)).status,409);
});
