const {spawn}=require('node:child_process');
const phases={'web-old':'7bc0f7f7876464c9bc8d8e68c4c58b00452a1f63','web-new':'874c690184dcc3c904c4626611a4f08705949b7b'};
const e=process.env, phase=e.TX_STAGE1_PHASE, deadline=Number(e.TX_STAGE1_DEADLINE_UTC)*1000;
const originalIds=new Set(['6c4b7967-a7f1-426b-b17b-e586704462c9','11f01b1e-ec65-44fc-b49b-5ee303f3ad1d','29fb1303-d695-4e20-b3b5-20d7dc6f64e0']);
const originalNames=new Set(['Trade-X-Web','Trade-X-API','Postgres']);
const expectedId=e.TX_STAGE1_EXPECTED_RUNNER_ID, expectedName=e.TX_STAGE1_EXPECTED_RUNNER_NAME;
// Shell-only: deliberately no API service/process/clone credentials. Any key matching this policy is a hard refusal, even if set to an empty string.
const forbidden=/(?:CLONE|DATABASE|(?:^|_)DB(?:_|$)|POSTGRES|PGHOST|PGPASSWORD|MIGRATOR|OAUTH|GOOGLE|ALPACA|MARKET|FEED|STRIPE|REVENUECAT|API[_-]?KEY|SECRET|TOKEN|PASSWORD|CREDENTIAL|PRIVATE[_-]?KEY)/i;
const hasForbidden=Object.keys(e).some(k=>forbidden.test(k));
const allowed=e.TX_STAGE1_ATTESTED_SOURCE_SHA===phases[phase] && ['web-old','web-new'].includes(phase) &&
!!expectedId && !!expectedName && e.RAILWAY_SERVICE_ID===expectedId && e.RAILWAY_SERVICE_NAME===expectedName &&
!originalIds.has(expectedId) && !originalNames.has(expectedName) &&
e.RAILWAY_PROJECT_ID==='434527d0-f951-4c77-b9f8-42c4b16b8143' &&
e.RAILWAY_ENVIRONMENT_ID==='90352698-be0d-41c9-b0a8-d59016540a60' &&
Number.isFinite(deadline)&&deadline-Date.now()>15000&&deadline-Date.now()<=7200000 && !hasForbidden;
const log=(s)=>process.stdout.write('TX_STAGE1 '+s+'\n');
if(!allowed){log('WEB_REFUSED_IDENTITY_OR_SECRET');process.exit(2);}
const env={};
for(const k of ['PATH','HOME','LANG','LC_ALL','LD_LIBRARY_PATH','NODE_PATH'])if(e[k])env[k]=e[k];
Object.assign(env,{NODE_ENV:'production',NEXT_TELEMETRY_DISABLED:'1',TX_STRATEGY_API_ORIGIN:'http://127.0.0.1:8187',TX_STRATEGY_PUBLIC_ORIGIN:'https://tx-stage1.invalid'});
const p=spawn('pnpm',['exec','next','start','--hostname','127.0.0.1','--port','8188'],{env,stdio:'ignore'});
let exited=false;
p.on('exit',()=>exited=true);
p.on('error',()=>exited=true);
const sleep=(ms)=>new Promise(resolve=>setTimeout(resolve,ms));
async function get(path){return await fetch('http://127.0.0.1:8188'+path,{signal:AbortSignal.timeout(2000),redirect:'manual'});}
(async()=>{
let pass=false;
try{
const limit=Math.min(deadline-10000,Date.now()+45000);
while(Date.now()<limit&&!exited){
try{const r=await get('/api/health');if(r.status===200&&(await r.json()).status==='ok'){pass=true;break;}}catch{}
await sleep(500);
}
if(!pass||exited)throw new Error('WEB_HEALTH');
for(const route of ['/login','/strategy-lab']){const r=await get(route);if(r.status!==200)throw new Error('WEB_ROUTE');await r.body?.cancel();}
log('WEB_SHELL_ONLY_PASS '+phase);
}catch(err){pass=false;log('WEB_FAIL '+(['WEB_HEALTH','WEB_ROUTE'].includes(err?.message)?err.message:'TRANSPORT'))}
finally{
if(!exited)p.kill('SIGTERM');
const end=Date.now()+5000;while(!exited&&Date.now()<end)await sleep(100);
if(!exited)p.kill('SIGKILL');
const done=Date.now()+3000;while(!exited&&Date.now()<done)await sleep(100);
if(!exited){pass=false;log('WEB_TEARDOWN_FAIL');}
process.exit(pass?0:1);
}
})()