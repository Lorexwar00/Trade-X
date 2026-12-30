/** Fixed, owner-session fail-closed Strategy Lab transport. Never a general proxy. */
import {request as httpRequest} from 'node:http';
import {request as httpsRequest, type RequestOptions as HttpsOptions} from 'node:https';
import {Readable} from 'node:stream';
import {isIP} from 'node:net';
import {checkServerIdentity} from 'node:tls';
import {createHash} from 'node:crypto';
export const MAX_STRATEGY_BODY_BYTES = 2_000_000;
export const MAX_STRATEGY_RESPONSE_BYTES = 2_000_000;
const SESSION_COOKIE = '__Host-tx_session';

const SESSION_GENERATION = 'x-tx-session-generation';
function generationFor(session: string): string {
  return createHash('sha256').update('trade-x:strategy-web-generation:v1\0', 'ascii').update(session, 'ascii').digest('base64url');
}

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const CSRF = /^v1\.[0-9]{1,20}\.[A-Za-z0-9_-]{43}$/;
const KEY = /^[A-Za-z0-9._:-]{16,128}$/;
const JSON_MEDIA = /^application\/json(?:\s*;\s*charset=utf-8)?$/i;
const PREFIX = '/api/strategy-lab/';
const TIMEOUT_MS = 30_000;

type ProxySettings = {upstream?: string; publicOrigin?: string};
type RoutePolicy = {query: 'none' | 'cursor' | 'version'; idempotency: boolean};
class TooLarge extends Error {}

/** Node's fetch overwrites Host with the connection address. Use ordinary
 * HTTP(S) transport to retain the trusted public Host while connecting solely
 * to the fixed, validated API URL. Never follow Location or loosen TLS. */
const nodeStrategyTransport: typeof fetch = (input, init) => {
  return new Promise<Response>((resolve, reject) => {
    if (!(input instanceof URL) || !init || !['http:', 'https:'].includes(input.protocol) ||
        init.redirect !== 'manual' || !['GET', 'POST'].includes(init.method ?? '') ||
        (init.body != null && !(init.body instanceof ArrayBuffer))) {
      reject(new Error('invalid fixed upstream request')); return;
    }
    const source = new Headers(init.headers);
    const headers: Record<string, string> = {};
    for (const name of ['accept', 'cookie', 'host', 'origin', 'sec-fetch-site', 'content-type', 'x-csrf-token', 'idempotency-key']) {
      const value = source.get(name);
      if (value !== null) headers[name] = value;
    }
    if (!headers.host || !headers.cookie) { reject(new Error('invalid upstream headers')); return; }
    headers['accept-encoding'] = 'identity'; // No silent expansion of compressed upstream bodies.
    const body = init.body instanceof ArrayBuffer ? Buffer.from(init.body) : undefined;
    if (body) headers['content-length'] = String(body.byteLength);
    const https = input.protocol === 'https:';
    const tlsName = input.hostname.replace(/^\[|\]$/g, '');
    const options: HttpsOptions = {
      method: init.method, headers, setHost: false, agent: false,
      signal: init.signal ?? undefined,
      ...(https ? {
        rejectUnauthorized: true,
        // TLS identity belongs to the connection origin, not the public Host.
        servername: isIP(tlsName) ? '' : tlsName,
        checkServerIdentity: (_name, certificate) => checkServerIdentity(tlsName, certificate),
      } : {}),
    };
    const req = (https ? httpsRequest : httpRequest)(input, options, incoming => {
      try {
        const status = incoming.statusCode;
        if (typeof status !== 'number' || status < 200 || status > 599) throw new Error('invalid upstream status');
        if (status >= 300 && status < 400) {
          incoming.destroy(); resolve(new Response(null, {status})); return;
        }
        const output = new Headers();
        const safe = new Set(['content-type', 'content-length', 'content-encoding', 'x-csrf-token', 'x-request-id']);
        for (let index = 0; index < incoming.rawHeaders.length; index += 2) {
          const name = incoming.rawHeaders[index].toLowerCase();
          if (!safe.has(name)) continue;
          if (output.has(name)) throw new Error('duplicate upstream header');
          output.set(name, incoming.rawHeaders[index + 1]);
        }
        const encoding = output.get('content-encoding');
        if (encoding !== null && encoding.toLowerCase() !== 'identity') throw new Error('compressed upstream response');
        checkLength(output.get('content-length'), MAX_STRATEGY_RESPONSE_BYTES);
        if (status === 204 || status === 205) {
          incoming.destroy(); resolve(new Response(null, {status, headers: output})); return;
        }
        // Bound stream queue by bytes as well as readBounded's total-byte cap.
        const stream = Readable.toWeb(incoming, {strategy: {
          highWaterMark: 64 * 1024, size: (chunk: Uint8Array) => chunk.byteLength,
        }}) as unknown as ReadableStream<Uint8Array>;
        const abort = () => incoming.destroy(new Error('upstream request aborted'));
        init.signal?.addEventListener('abort', abort, {once: true});
        incoming.once('close', () => init.signal?.removeEventListener('abort', abort));
        if (init.signal?.aborted) abort();
        resolve(new Response(stream, {status, headers: output}));
      } catch (error) { incoming.destroy(); reject(error); }
    });
    req.once('error', reject);
    req.once('upgrade', (_response, socket) => { socket.destroy(); reject(new Error('upstream upgrade rejected')); });
    req.end(body);
  });
};


function failure(status: number, code: string, message: string): Response {
  const requestId = crypto.randomUUID();
  return Response.json({error: {code, message, field_errors: [], request_id: requestId}}, {
    status, headers: {'cache-control': 'no-store', 'x-request-id': requestId},
  });
}

function origin(raw: string | undefined, upstream: boolean): URL | null {
  if (!raw || raw.includes('*')) return null;
  try {
    const parsed = new URL(raw);
    if (raw !== parsed.origin || parsed.username || parsed.password || parsed.origin === 'null') return null;
    if (parsed.protocol === 'https:') return parsed;
    const host = parsed.hostname;
    const local = ['localhost', '127.0.0.1', '[::1]'].includes(host) && process.env.NODE_ENV !== 'production';
    const railway = upstream && host.endsWith('.railway.internal');
    return parsed.protocol === 'http:' && (local || railway) ? parsed : null;
  } catch { return null; }
}

function routePolicy(method: string, segments: readonly string[]): RoutePolicy | null {
  if (segments[0] !== 'strategies' || segments.length > 5) return null;
  if (segments.length === 1) {
    if (method === 'GET') return {query: 'cursor', idempotency: false};
    if (method === 'POST') return {query: 'none', idempotency: true};
    return null;
  }
  if (segments.length === 2 && ['catalog','data-sources','watchlist','monitoring-status'].includes(segments[1]) && method === 'GET') return {query:'none',idempotency:false};
  if (segments.length === 2 && ['validate','calendar-preview','adjustment-preview','builder-preview','advanced-preview','portfolio-preview','screen-preview','news-preview','monitoring-fixture','watchlist','alert-policy','ack-alert'].includes(segments[1]) && method === 'POST') return {query:'none',idempotency:false};
  if (segments[1] === 'portfolio-history') {
    if (segments.length===2 && ['GET','POST'].includes(method)) return {query:'none',idempotency:method==='POST'};
    if (segments.length===3 && method==='GET' && UUID.test(segments[2])) return {query:'none',idempotency:false};
    if (segments.length===4 && method==='POST' && UUID.test(segments[2]) && segments[3]==='disposition') return {query:'none',idempotency:false};
    return null;
  }
  if(segments[1]==='manual-alert-policies')return segments.length===2&&['GET','POST'].includes(method)?{query:'none',idempotency:false}:null;
  if (segments[1] === 'manual-instruments') {
    if (segments.length === 2 && ['GET','POST'].includes(method)) return {query:'none',idempotency:false};
    if (segments.length === 4 && UUID.test(segments[2]) && ((method === 'POST' && ['observations','alert-preview'].includes(segments[3])) || (method === 'GET' && segments[3] === 'snapshot'))) return {query:'none',idempotency:false};
    return null;
  }
  if (!UUID.test(segments[1] ?? '')) return null;
  if (segments.length === 2) return method === 'GET' ? {query: 'none', idempotency: false} : null;
  if (segments.length === 3) {
    const action = segments[2];
    if (method === 'GET' && action === 'versions') return {query: 'version', idempotency: false};
    if (method === 'GET' && ['runs','runs-visible'].includes(action)) return {query: 'cursor', idempotency: false};
    if (method === 'GET' && ['quant-status','research-history'].includes(action)) return {query:'none',idempotency:false};
    if (method === 'POST' && ['market-preview','import-validate','archive','rename','capital-preview','research-preview','adaptive-preview','context-ranking','quant-import-validate','session-orb-preview'].includes(action)) return {query:'none',idempotency:false};
    if (method === 'POST' && ['versions','promotions','backtests','capital-backtest','quant-fixture','quant-import','quant-provider-import','research-history'].includes(action)) {
      return {query: 'none', idempotency: action !== 'promotions'};
    }
  }
  if (segments.length === 5 && segments[2] === 'runs' && UUID.test(segments[3]) && ((method==='GET' && segments[4]==='retention')||(method==='POST' && segments[4]==='disposition'))) return {query:'none',idempotency:false};
  if (segments.length === 5 && method === 'POST' && segments[2] === 'research-history' && UUID.test(segments[3]) && segments[4] === 'disposition') return {query:'none',idempotency:false};
  if (segments.length === 4 && method === 'GET' && ['versions', 'runs','research-history'].includes(segments[2]) && UUID.test(segments[3])) {
    return {query: 'none', idempotency: false};
  }
  return null;
}

function validQuery(url: URL, policy: RoutePolicy): boolean {
  if (url.search.length > 4096) return false;
  const seen = new Set<string>();
  for (const [key, value] of url.searchParams) {
    if (seen.has(key) || policy.query === 'none') return false;
    seen.add(key);
    if (key === 'limit') {
      if (!/^[1-9][0-9]{0,2}$/.test(value) || Number(value) > 100) return false;
    } else if (policy.query === 'cursor' && key === 'cursor') {
      if (value.length > 2048 || !/^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$/.test(value)) return false;
    } else if (policy.query === 'version' && key === 'before_version_number') {
      if (!/^[1-9][0-9]{0,9}$/.test(value) || Number(value) > 2147483647) return false;
    } else return false;
  }
  return true;
}

function readSession(cookie: string | null): string | null {
  if (!cookie || cookie.length > 8192) return null;
  const values: string[] = [];
  for (const item of cookie.split(';')) {
    const index = item.indexOf('=');
    const name = (index < 0 ? item : item.slice(0, index)).trim();
    if (name !== SESSION_COOKIE) continue;
    if (index < 0) return null;
    values.push(item.slice(index + 1).trim());
  }
  if (values.length !== 1 || !/^[A-Za-z0-9_-]{43}$/.test(values[0])) return null;
  const raw = Buffer.from(values[0], 'base64url');
  return raw.length === 32 && raw.toString('base64url') === values[0] ? values[0] : null;
}

function checkLength(header: string | null, maximum: number): void {
  if (header === null) return;
  if (!/^[0-9]{1,12}$/.test(header)) throw new Error('invalid content length');
  if (Number(header) > maximum) throw new TooLarge();
}

async function readBounded(stream: ReadableStream<Uint8Array> | null, maximum: number, signal: AbortSignal): Promise<ArrayBuffer> {
  if (!stream) return new ArrayBuffer(0);
  const reader = stream.getReader();
  const bytes = new Uint8Array(maximum);
  let length = 0;
  let complete = false;
  try {
    while (true) {
      if (signal.aborted) throw new Error('request aborted');
      let abort: () => void = () => {};
      const stopped = new Promise<never>((_, reject) => {
        abort = () => reject(new Error('request aborted'));
        signal.addEventListener('abort', abort, {once: true});
        if (signal.aborted) abort();
      });
      let next: ReadableStreamReadResult<Uint8Array>;
      try { next = await Promise.race([reader.read(), stopped]); }
      finally { signal.removeEventListener('abort', abort); }
      if (next.done) { complete = true; break; }
      const chunk = next.value;
      if (chunk.byteLength > maximum - length) throw new TooLarge();
      if (chunk.byteLength) { bytes.set(chunk, length); length += chunk.byteLength; }
    }
    return bytes.buffer.slice(0, length);
  } finally {
    if (!complete) { void reader.cancel().catch(() => undefined); }
    try { reader.releaseLock(); } catch { /* already canceled */ }
  }
}

export async function proxyStrategyRequest(
  request: Request, segments: readonly string[],
  settings: ProxySettings = {upstream: process.env.TX_STRATEGY_API_ORIGIN, publicOrigin: process.env.TX_STRATEGY_PUBLIC_ORIGIN},
  send: typeof fetch = nodeStrategyTransport,
): Promise<Response> {
  if (request.method !== 'GET' && request.method !== 'POST') return failure(405, 'method_not_allowed', 'Metodo non disponibile.');
  const policy = routePolicy(request.method, segments);
  const incoming = new URL(request.url);
  if (!policy || incoming.pathname !== PREFIX + segments.join('/')) return failure(404, 'not_found', 'Risorsa non disponibile.');
  if (!validQuery(incoming, policy)) return failure(400, 'invalid_query', 'Parametri non validi.');
  const upstream = origin(settings.upstream, true);
  const publicOrigin = origin(settings.publicOrigin, false);
  if (!upstream || !publicOrigin || upstream.origin === publicOrigin.origin) {
    return failure(503, 'dependency_unavailable', 'Strategy Lab non è configurato.');
  }
  const host = request.headers.get('host');
  const incomingOrigin = request.headers.get('origin');
  const fetchSite = request.headers.get('sec-fetch-site');
  if (host?.toLowerCase() !== publicOrigin.host.toLowerCase() ||
      (incomingOrigin !== null && incomingOrigin !== publicOrigin.origin) ||
      (request.method === 'POST' && incomingOrigin !== publicOrigin.origin) ||
      (fetchSite !== null && fetchSite.toLowerCase() !== 'same-origin')) {
    return failure(403, 'csrf_failed', 'La richiesta non è autorizzata.');
  }
  const session = readSession(request.headers.get('cookie'));
  if (!session) return failure(401, 'unauthenticated', 'È richiesta una sessione valida.');
  const generation = generationFor(session);
  const expectedGeneration = request.headers.get(SESSION_GENERATION);
  // Initial read may lack a marker; every write must have the previously
  // observed owner generation. Mismatch is rejected BEFORE contacting API.
  if ((expectedGeneration !== null && expectedGeneration !== generation) ||
      (request.method === 'POST' && expectedGeneration === null)) {
    return failure(409, 'session_changed', 'La sessione è cambiata. Ricarica l’area riservata prima di riprovare.');
  }

  const headers = new Headers({
    accept: 'application/json', cookie: `${SESSION_COOKIE}=${session}`,
    // Set only this trusted configured public Host; never forward a client Host/Forwarded.
    host: publicOrigin.host,
  });
  if (incomingOrigin !== null) headers.set('origin', publicOrigin.origin);
  if (fetchSite !== null) headers.set('sec-fetch-site', 'same-origin');
  const signal = AbortSignal.any([request.signal, AbortSignal.timeout(segments.length===3 && segments[2]==='quant-provider-import' ? 60_000 : TIMEOUT_MS)]);
  let body: ArrayBuffer | undefined;
  if (request.method === 'POST') {
    const csrf = request.headers.get('x-csrf-token');
    const key = request.headers.get('idempotency-key');
    if (!csrf || !CSRF.test(csrf)) return failure(403, 'csrf_failed', 'Token di richiesta non disponibile o non valido.');
    if (policy.idempotency && (!key || !KEY.test(key))) return failure(400, 'validation_error', 'Chiave di richiesta non valida.');
    const media = request.headers.get('content-type');
    if (!media || !JSON_MEDIA.test(media) || request.headers.has('content-encoding')) {
      return failure(415, 'validation_error', 'È richiesto un corpo JSON non compresso.');
    }
    headers.set('content-type', 'application/json');
    headers.set('x-csrf-token', csrf);
    if (policy.idempotency && key) headers.set('idempotency-key', key);
    try {
      checkLength(request.headers.get('content-length'), MAX_STRATEGY_BODY_BYTES);
      body = await readBounded(request.body, MAX_STRATEGY_BODY_BYTES, signal);
      if (!body.byteLength) return failure(400, 'validation_error', 'Corpo JSON mancante.');
    } catch (error) {
      return error instanceof TooLarge
        ? failure(413, 'request_too_large', 'Il corpo supera il limite consentito.')
        : failure(400, 'validation_error', 'Corpo della richiesta non valido.');
    }
  }
  // Reconstruct from the closed route policy; never reuse incoming origin/host/URL.
  const target = new URL(`/api/v1/me/${segments.join('/')}`, upstream);
  target.search = incoming.searchParams.toString();
  try {
    const response = await send(target, {method: request.method, headers, body, redirect: 'manual', cache: 'no-store', signal});
    if (response.redirected || (response.status >= 300 && response.status < 400)) {
      void response.body?.cancel().catch(() => undefined);
      return failure(502, 'dependency_unavailable', 'Risposta del servizio non consentita.');
    }
    const media = response.headers.get('content-type');
    if (!media || !JSON_MEDIA.test(media)) {
      void response.body?.cancel().catch(() => undefined);
      return failure(502, 'dependency_unavailable', 'Risposta del servizio non valida.');
    }
    try { checkLength(response.headers.get('content-length'), MAX_STRATEGY_RESPONSE_BYTES); } catch (error) { void response.body?.cancel().catch(() => undefined); throw error; }
    const data = await readBounded(response.body, MAX_STRATEGY_RESPONSE_BYTES, signal);
    const parsed: unknown = JSON.parse(new TextDecoder('utf-8', {fatal: true}).decode(data));
    if (typeof parsed !== 'object' || parsed === null || Array.isArray(parsed)) throw new Error('non-object response');
    const output = new Headers({'content-type': 'application/json; charset=utf-8', 'cache-control': 'no-store'});
    if (response.ok) output.set(SESSION_GENERATION, generation);
    const refreshedCsrf = response.headers.get('x-csrf-token');
    if (refreshedCsrf && CSRF.test(refreshedCsrf) && response.status !== 401 && response.status !== 403) output.set('x-csrf-token', refreshedCsrf);
    const requestId = response.headers.get('x-request-id');
    if (requestId && UUID.test(requestId)) output.set('x-request-id', requestId);
    return new Response(data, {status: response.status, headers: output});
  } catch (error) {
    if (error instanceof TooLarge) return failure(502, 'response_too_large', 'Risposta troppo grande; riduci il perimetro del test.');
    return failure(502, 'dependency_unavailable', 'Strategy Lab non è raggiungibile.');
  }
}
