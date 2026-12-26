import {request as httpRequest} from 'node:http';
import {request as httpsRequest, type RequestOptions} from 'node:https';
import {isIP} from 'node:net';
import {checkServerIdentity} from 'node:tls';
import {createHash} from 'node:crypto';

const SESSION = '__Host-tx_session';
const STATE = '__Host-tx_oauth';
const CSRF = /^v1\.[0-9]{1,20}\.[A-Za-z0-9_-]{43}$/;
const MAX = 65_536;
const BASE = '/api/auth/';
const GENERATION = 'x-tx-session-generation';
type Settings = {upstream?: string; publicOrigin?: string};
type Reply = {status: number; media: string | null; location: string | null; cookies: string[]; csrf: string | null; body: Uint8Array};
type Transport = (url: URL, method: 'GET'|'POST', headers: Record<string,string>, signal: AbortSignal) => Promise<Reply>;

function origin(raw: string | undefined, upstream: boolean): URL | null {
  try {
    if (!raw || raw.includes('*')) return null;
    const u = new URL(raw);
    if (u.origin !== raw || u.username || u.password) return null;
    if (u.protocol === 'https:') return u;
    const local = process.env.NODE_ENV !== 'production' && ['localhost','127.0.0.1','[::1]'].includes(u.hostname);
    return upstream && u.protocol === 'http:' && (local || u.hostname.endsWith('.railway.internal')) ? u : null;
  } catch { return null; }
}
function headers(): Headers {return new Headers({'cache-control':'no-store','pragma':'no-cache','referrer-policy':'no-referrer','x-content-type-options':'nosniff'});}
function fail(status: number): Response {
  const h=headers();h.set('content-type','application/json; charset=utf-8');
  return new Response(JSON.stringify({error:{code:'auth_unavailable',message:'Accesso non disponibile o non autorizzato.',field_errors:[]}}),{status,headers:h});
}
function callbackFail(): Response {
  const h=headers();h.set('location','/login?status=failed');
  return new Response(null,{status:303,headers:h});
}
function canonicalSession(v: string): boolean {
  return /^[A-Za-z0-9_-]{43}$/.test(v) && Buffer.from(v,'base64url').length===32 && Buffer.from(v,'base64url').toString('base64url')===v;
}
function stateValue(v: string): boolean {return v.length<=2048 && /^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]{43}$/.test(v);}
function cookie(raw: string|null, name: string): string|null {
  if (!raw || raw.length>8192) return null;
  const values=raw.split(';').map(x=>x.trim()).filter(x=>x.split('=',1)[0].trim()===name);
  if(values.length!==1 || !values[0].includes('=')) return null;
  const v=values[0].slice(values[0].indexOf('=')+1).trim();
  return (name===SESSION?canonicalSession(v):stateValue(v))?v:null;
}
function cookieMatches(raw: string, name: string, age: number): boolean {
  const prefix=name+'=';const suffix=`; Path=/; Max-Age=${age}; Secure; HttpOnly; SameSite=Lax`;
  if(!raw.startsWith(prefix)||!raw.endsWith(suffix)) return false;
  const v=raw.slice(prefix.length,-suffix.length);
  return age===0?v==='':name===SESSION?canonicalSession(v):stateValue(v);
}
function generation(v:string):string {return createHash('sha256').update('trade-x:strategy-web-generation:v1\0','ascii').update(v,'ascii').digest('base64url');}
function validQuery(u: URL, route: string): boolean {
  if(route!=='google/callback') return !u.search;
  if(u.search.length>8192) return false;
  const allowed:Record<string,number>={state:256,code:4096,error:256,error_description:512,error_uri:512,scope:1024,authuser:16,prompt:64,hd:256,iss:256};
  const seen=new Set<string>();
  for(const [k,v] of u.searchParams){if(!Object.hasOwn(allowed,k)||seen.has(k)||!v||v.length>allowed[k]||/[\x00-\x1f\x7f]/.test(v))return false;seen.add(k);}
  return seen.has('state')&&(seen.has('code')!==seen.has('error'));
}
const nodeTransport:Transport=(url,method,outgoing,signal)=>new Promise((resolve,reject)=>{
  const tls=url.protocol==='https:';const hostname=url.hostname.replace(/^\[|\]$/g,'');
  const options:RequestOptions={method,headers:{...outgoing,'accept-encoding':'identity',...(method==='POST'?{'content-length':'0'}:{})},agent:false,setHost:false,signal,...(tls?{rejectUnauthorized:true,servername:isIP(hostname)?'':hostname,checkServerIdentity:(_name,cert)=>checkServerIdentity(hostname,cert)}:{})};
  const req=(tls?httpsRequest:httpRequest)(url,options,res=>{
    const chunks:Buffer[]=[];let total=0;let media:string|null=null,location:string|null=null,csrf:string|null=null;const cookies:string[]=[];
    try{
      const singleton=new Map<string,string>();
      for(let i=0;i<res.rawHeaders.length;i+=2){const n=res.rawHeaders[i].toLowerCase(),v=res.rawHeaders[i+1];if(n==='set-cookie'){if(cookies.length>=2||v.length>2200)throw new Error('cookie');cookies.push(v);}else if(['content-type','content-length','content-encoding','location','x-csrf-token'].includes(n)){if(singleton.has(n))throw new Error('duplicate');singleton.set(n,v);}}
      const encoding=singleton.get('content-encoding');if(encoding&&encoding.toLowerCase()!=='identity')throw new Error('encoding');
      const length=singleton.get('content-length');if(length!==undefined&&(!/^[0-9]{1,10}$/.test(length)||Number(length)>MAX))throw new Error('length');
      if(!res.statusCode||res.statusCode<200||res.statusCode>599)throw new Error('status');
      media=singleton.get('content-type')??null;location=singleton.get('location')??null;csrf=singleton.get('x-csrf-token')??null;
    }catch(error){res.destroy();reject(error);return;}
    res.on('data',(chunk:Buffer)=>{total+=chunk.byteLength;if(total>MAX){res.destroy(new Error('response too large'));return;}chunks.push(chunk);});
    res.on('error',reject);res.on('aborted',()=>reject(new Error('response aborted')));
    res.on('end',()=>resolve({status:res.statusCode!,media,location,cookies,csrf,body:Buffer.concat(chunks,total)}));
  });
  req.on('error',reject);req.on('upgrade',(_r,s)=>{s.destroy();reject(new Error('upgrade denied'));});req.end();
});

// Next's Node adapter can represent a genuinely bodyless POST as an
// empty ReadableStream. Never forward bytes; require actual completion with
// exactly zero bytes, bounded empty chunks and time, after session/CSRF gates.
async function emptyLogoutBody(request:Request):Promise<boolean>{
  const length=request.headers.get('content-length');
  if(length!==null&&length!=='0')return false;
  if(request.body===null)return true;
  if(request.bodyUsed||request.signal.aborted)return false;
  let reader:ReadableStreamDefaultReader<Uint8Array>;
  try{reader=request.body.getReader();}catch{return false;}
  let complete=false,timer:ReturnType<typeof setTimeout>|undefined;
  let stop=()=>{};
  const stopped=new Promise<null>(resolve=>{stop=()=>resolve(null);timer=setTimeout(stop,1000);request.signal.addEventListener('abort',stop,{once:true});if(request.signal.aborted)stop();});
  try{
    for(let i=0;i<4;i++){
      const part=await Promise.race([reader.read(),stopped]);
      if(part===null)return false;
      if(part.done){complete=true;return true;}
      if(!(part.value instanceof Uint8Array)||part.value.byteLength!==0)return false;
    }
    return false;
  }catch{return false;}
  finally{
    if(timer!==undefined)clearTimeout(timer);
    request.signal.removeEventListener('abort',stop);
    if(!complete)void reader.cancel().catch(()=>undefined);
    try{reader.releaseLock();}catch{/* already canceled */}
  }
}
export async function proxyAuthRequest(request:Request,segments:readonly string[],settings:Settings={upstream:process.env.TX_STRATEGY_API_ORIGIN,publicOrigin:process.env.TX_STRATEGY_PUBLIC_ORIGIN},send:Transport=nodeTransport):Promise<Response>{
  const route=segments.join('/'), incoming=new URL(request.url), method=request.method;
  if(!['google/start','google/callback','session','logout'].includes(route)||incoming.pathname!==BASE+route)return fail(404);
  const isCallback=route==='google/callback', isStart=route==='google/start', isLogout=route==='logout';
  if(method!==(isLogout?'POST':'GET'))return fail(405);
  if(!validQuery(incoming,route))return isCallback?callbackFail():fail(400);
  const upstream=origin(settings.upstream,true), publicOrigin=origin(settings.publicOrigin,false);
  if(!upstream||!publicOrigin||upstream.origin===publicOrigin.origin)return isCallback?callbackFail():fail(503);
  const reqOrigin=request.headers.get('origin'),site=request.headers.get('sec-fetch-site');
  if(request.headers.get('host')?.toLowerCase()!==publicOrigin.host.toLowerCase() || (reqOrigin!==null&&reqOrigin!==publicOrigin.origin) || (!isCallback&&site!==null&&site.toLowerCase()!=='same-origin'))return fail(403);
  const outgoing:Record<string,string>={accept:'application/json',host:publicOrigin.host};
  if(isStart){if(request.headers.get('x-tx-auth-start')!=='1')return fail(403);}
  else {
    const name=isCallback?STATE:SESSION;const v=cookie(request.headers.get('cookie'),name);
    if(!v)return isCallback?callbackFail():fail(401);outgoing.cookie=`${name}=${v}`;
    if(isLogout){const csrf=request.headers.get('x-csrf-token');if(reqOrigin!==publicOrigin.origin||!csrf||!CSRF.test(csrf)||request.headers.get(GENERATION)!==generation(v))return fail(403);if(!await emptyLogoutBody(request))return fail(403);outgoing.origin=publicOrigin.origin;outgoing['x-csrf-token']=csrf;outgoing['sec-fetch-site']='same-origin';}
  }
  if(!isCallback&&reqOrigin!==null)outgoing.origin=publicOrigin.origin;
  if(!isCallback&&site!==null)outgoing['sec-fetch-site']='same-origin';
  const target=new URL('/api/v1/auth/'+route,upstream);target.search=incoming.searchParams.toString();
  try{
    const response=await send(target,method as 'GET'|'POST',outgoing,AbortSignal.any([request.signal,AbortSignal.timeout(30_000)]));
    const h=headers();
    if(response.body.byteLength>MAX||response.cookies.length>2)return isCallback?callbackFail():fail(502);
    if(isCallback){
      const clear=response.cookies.filter(c=>cookieMatches(c,STATE,0));const issued=response.cookies.filter(c=>cookieMatches(c,SESSION,43200));
      if(response.status===303&&response.location==='/strategy-lab'&&clear.length===1&&issued.length===1&&response.cookies.length===2){h.set('location','/strategy-lab');h.append('set-cookie',clear[0]);h.append('set-cookie',issued[0]);return new Response(null,{status:303,headers:h});}
      h.set('location','/login?status=failed');if(clear.length===1&&response.cookies.length===1)h.append('set-cookie',clear[0]);return new Response(null,{status:303,headers:h});
    }
    if(response.location!==null||(response.status>=300&&response.status<400))return fail(502);
    if(isLogout&&response.status===204){if(response.cookies.length!==1||!cookieMatches(response.cookies[0],SESSION,0)||response.body.byteLength!==0)return fail(502);h.append('set-cookie',response.cookies[0]);return new Response(null,{status:204,headers:h});}
    if(response.status!==200)return fail(response.status>=400&&response.status<=599?response.status:502);
    if(!response.media||!/^application\/json(?:\s*;\s*charset=utf-8)?$/i.test(response.media))return fail(502);
    const parsed:unknown=JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(response.body));
    if(!parsed||typeof parsed!=='object'||Array.isArray(parsed))return fail(502);
    if(isStart){const url=(parsed as Record<string,unknown>).authorization_url;if(typeof url!=='string')return fail(502);const google=new URL(url);if(google.origin!=='https://accounts.google.com'||google.pathname!=='/o/oauth2/v2/auth'||google.username||google.password||google.hash||response.cookies.length!==1||!cookieMatches(response.cookies[0],STATE,600))return fail(502);h.append('set-cookie',response.cookies[0]);h.set('content-type','application/json; charset=utf-8');return new Response(JSON.stringify({authorization_url:url}),{status:200,headers:h});}
    if(route!=='session'||response.cookies.length!==0||(parsed as Record<string,unknown>).authenticated!==true)return fail(502);
    if(response.csrf&&CSRF.test(response.csrf))h.set('x-csrf-token',response.csrf);
    h.set('content-type','application/json; charset=utf-8');return new Response('{"authenticated":true}',{status:200,headers:h});
  }catch{return isCallback?callbackFail():fail(502);}
}
