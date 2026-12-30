// Real Chromium DOM of built Next page; isolated synthetic API interception.
// No auth credentials, external network, provider requests or live database.
import assert from 'node:assert/strict';
import {spawn,spawnSync} from 'node:child_process';
import {mkdtemp,readFile,writeFile,rm} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {readFileSync} from 'node:fs';
const catalog=JSON.parse(readFileSync(new URL('./fixtures/builder-catalog.json',import.meta.url),'utf8'));
const preview=JSON.parse(readFileSync(new URL('./fixtures/builder-preview.json',import.meta.url),'utf8'));
const orbFixture=JSON.parse(readFileSync(new URL('./fixtures/session-orb-fixtures.json',import.meta.url),'utf8'));
const advancedFixtures=JSON.parse(readFileSync(new URL('./fixtures/advanced-fixtures.json',import.meta.url),'utf8'));
const capitalFixtures=JSON.parse(readFileSync(new URL('./fixtures/capital-fixtures.json',import.meta.url),'utf8'));
const researchFixtures=JSON.parse(readFileSync(new URL('./fixtures/research-fixtures.json',import.meta.url),'utf8'));
const monitoringFixtures=JSON.parse(readFileSync(new URL('./fixtures/monitoring-fixtures.json',import.meta.url),'utf8'));
const adaptiveFixtures=JSON.parse(readFileSync(new URL('./fixtures/adaptive-fixtures.json',import.meta.url),'utf8'));
let watchlist=null;
const studyFixtures=JSON.parse(readFileSync(new URL('./fixtures/study-fixtures.json',import.meta.url),'utf8'));
const temp=await mkdtemp(join(tmpdir(),'tx-g03-browser-'));const port=49152,origin=`http://127.0.0.1:${port}`;
const root='/api/strategy-lab/strategies',sid='22222222-2222-4222-8222-222222222222',vid='33333333-3333-4333-8333-333333333333',vid2='33333333-3333-4333-8333-333333333334',rid='44444444-4444-4444-8444-444444444444';
const hash='a'.repeat(64),now='2026-01-05T14:30:00Z';let saved=null,version=null,versions=[],run=null,calls=[],lastDataset=null;
const server=spawn('pnpm',['exec','next','start','--hostname','127.0.0.1','--port',String(port)],{stdio:['ignore','pipe','pipe'],env:{...process.env,NEXT_TELEMETRY_DISABLED:'1'}});
let serverOutput='';for(const stream of [server.stdout,server.stderr])stream.on('data',x=>{serverOutput=(serverOutput+x).slice(-6000);});
const delay=ms=>new Promise(r=>setTimeout(r,ms));
async function until(fn,label,timeout=20000){const stop=Date.now()+timeout;let last;while(Date.now()<stop){try{const result=await fn();if(result)return result;}catch(e){last=e;}await delay(100);}throw new Error(`Timeout: ${label}${last?' ('+last.message+')':''}`);}
// Wait for the actual process exit, not an arbitrary short delay. Chromium
// may still flush the profile when its parent is signalled.
function childExited(child){return !child||child.exitCode!==null||child.signalCode!==null;}
function waitChildExit(child,timeout){
 if(childExited(child))return Promise.resolve(true);
 return new Promise(resolve=>{let timer;const done=exited=>{clearTimeout(timer);child.removeListener('exit',onExit);resolve(exited);};const onExit=()=>done(true);child.once('exit',onExit);timer=setTimeout(()=>done(false),timeout);if(childExited(child))done(true);});
}
async function stopChild(child,label){
 if(childExited(child))return;
 child.kill('SIGTERM');if(await waitChildExit(child,3000))return;
 child.kill('SIGKILL');if(!await waitChildExit(child,3000))throw Error(label+' did not exit after bounded termination');
}
let chrome,ws,diagnostic,closeBrowser,primaryFailure;
try{
 await until(async()=>{const r=await fetch(origin+'/strategy-lab');return r.ok;},'Next built server');
 const executable=[process.env.CHROME_BIN,'google-chrome','chromium','chromium-browser'].filter(Boolean).find(name=>spawnSync('which',[name],{stdio:'ignore'}).status===0);assert.ok(executable,'CI must provide Chromium; no silent skip or download');
 chrome=spawn(executable,['--headless=new','--no-sandbox','--disable-dev-shm-usage','--disable-background-networking','--disable-sync','--no-first-run','--disable-default-apps','--remote-debugging-port=0',`--user-data-dir=${temp}`,'about:blank'],{stdio:'ignore'});
 const debugPort=await until(async()=>Number((await readFile(join(temp,'DevToolsActivePort'),'utf8')).split('\n')[0]),'Chrome DevTools port');
 const target=(await (await fetch(`http://127.0.0.1:${debugPort}/json/list`)).json()).find(x=>x.type==='page');assert.ok(target);ws=new WebSocket(target.webSocketDebuggerUrl);await new Promise((ok,no)=>{ws.addEventListener('open',ok,{once:true});ws.addEventListener('error',no,{once:true});});
 let counter=0;const awaiting=new Map();let interceptionError,mockGeneration='A'.repeat(43),holdNextArchive=null,holdNextStudy=null;const dialogs=[];
 function cdp(method,params={}){return new Promise((resolve,reject)=>{const id=++counter;const timer=setTimeout(()=>{awaiting.delete(id);reject(new Error(`CDP timeout: ${method}`));},10000);awaiting.set(id,{resolve,reject,timer});ws.send(JSON.stringify({id,method,params}));});}
 closeBrowser=()=>cdp('Browser.close');
 ws.addEventListener('close',()=>{for(const pending of awaiting.values()){clearTimeout(pending.timer);pending.reject(Error('CDP connection closed'));}awaiting.clear();});
 function response(path,method,payload){
  calls.push({path,method,payload});
  if(method==='GET'&&path===root)return {items:saved?[saved]:[],next_cursor:null,has_more:false};
  if(path===root+'/catalog')return catalog;if(path===root+'/data-sources')return {sources:[],markets:[],instruments:[],research_preview:{screening:true,news_context:true,chronological_study:true,watchlist_manager:true,monitoring_dashboard:true,adaptive_model:true,persisted:false,provider_verified:false}};
  if(path===root+'/monitoring-status'){assert.equal(method,'GET');return monitoringFixtures.status;}
  if(path===root+'/monitoring-fixture'){assert.equal(method,'POST');assert.deepEqual(payload,{});return monitoringFixtures.fixture;}
  if(path===root+'/watchlist'){if(method==='GET')return watchlist??monitoringFixtures.empty;assert.equal(method,'POST');if(watchlist===null){assert.deepEqual(payload,monitoringFixtures.member);watchlist=monitoringFixtures.created;}else{assert.deepEqual(payload,{...monitoringFixtures.member,listed_at:monitoringFixtures.created.current[0].listed_at,expected_revision:1,member:false,watchlisted:false,blacklisted:false});watchlist=monitoringFixtures.removed;}return watchlist;}
  if(path===root+'/screen-preview'){assert.deepEqual(payload.versions,[{strategy_id:sid,version_id:vid2}]);assert.equal(payload.mode,'synthetic');assert.equal(payload.universe,null);assert.deepEqual(payload.datasets,[]);return researchFixtures.screen;}
  if(path===root+'/news-preview'){if(payload.mode==='caller_declared'){assert.deepEqual(payload.package,researchFixtures.news_manual_package);assert.equal(payload.as_of,researchFixtures.news_manual_cutoff);return researchFixtures.news_manual;}assert.equal(payload.package,null);return researchFixtures.news;}
  if(path===root+'/builder-preview'&&payload.rule==='filter_pipeline_v2'&&JSON.parse(payload.parameters.pipeline).mode==='workflow_v1'){
   const result=spawnSync('python',['-c','import json,sys; from app.strategy_lab.builder_preview import preview_document; print(json.dumps(preview_document(json.load(sys.stdin))))'],{cwd:'../api',input:JSON.stringify(payload),encoding:'utf8',maxBuffer:2000000});
   assert.equal(result.status,0,result.stderr);return JSON.parse(result.stdout);
  }
  if(path===root+'/builder-preview')return payload.rule==='session_orb_v1'?orbFixture.synthetic:payload.rule==='filter_pipeline_v2'?advancedFixtures.synthetic:preview;
  if(path===root+'/advanced-preview'){assert.equal(payload.version.rule,'filter_pipeline_v2');assert.equal(payload.dataset.rights_asserted,true);return advancedFixtures.manual;}
  if(path===root+'/validate')return {valid:true,rule:payload.rule,engine_version:payload.engine_version,normalized_parameters:payload.parameters,semantic_hash:payload.rule==='session_orb_v1'?orbFixture.synthetic.semantic_hash:payload.rule==='filter_pipeline_v2'?advancedFixtures.synthetic.semantic_hash:preview.semantic_hash,data_readiness:'not_evaluated'};
  if(path===root&&method==='POST'){saved={id:sid,name:payload.name,revision:1,active_version_id:null,archived_at:null};const versionHash=payload.version.rule==='quant_l1_residual_v1'?adaptiveFixtures.version_hash:hash;version={strategy_id:sid,version_id:vid,version_number:1,strategy_name:saved.name,content_hash:versionHash,is_active:false,spec:{strategy_id:sid,version_id:vid,version_number:1,content_hash:versionHash,...payload.version}};versions=[version];return {strategy:saved};}
  if(path===root+'/'+sid)return {strategy:saved};
  if(path===root+'/'+sid+'/versions'&&method==='POST'){assert.equal(payload.expected_revision,saved.revision);saved={...saved,revision:saved.revision+1};version={strategy_id:sid,version_id:vid2,version_number:2,strategy_name:saved.name,content_hash:payload.version.rule==='filter_pipeline_v2'?capitalFixtures.version_hash:'b'.repeat(64),is_active:false,spec:{strategy_id:sid,version_id:vid2,version_number:2,content_hash:payload.version.rule==='filter_pipeline_v2'?capitalFixtures.version_hash:'b'.repeat(64),...payload.version}};versions=[version,...versions];return {strategy:saved};}
  if(path===root+'/'+sid+'/versions')return {items:versions,has_more:false,next_before_version_number:null};
  if(path.startsWith(root+'/'+sid+'/versions/'))return {version:versions.find(v=>path.endsWith('/'+v.version_id))};
  if(path===root+'/'+sid+'/promotions'){assert.equal(payload.expected_revision,saved.revision);saved={...saved,revision:saved.revision+1,active_version_id:payload.version_id};versions=versions.map(v=>({...v,is_active:v.version_id===payload.version_id}));return {active_version_id:payload.version_id,revision:saved.revision};}
  if(path===root+'/'+sid+'/runs')return {items:run?[run]:[],has_more:false,next_cursor:null};
  if(path===root+'/'+sid+'/session-orb-preview'){assert.equal(method,'POST');assert.equal(payload.version_id,vid);assert.deepEqual(payload.dataset,orbFixture.dataset);return {...orbFixture.manual,version_id:vid,version_hash:versions.find(v=>v.version_id===vid).content_hash};}
  if(path===root+'/'+sid+'/adaptive-preview'){assert.equal(method,'POST');assert.equal(payload.version_id,vid);assert.equal(saved.active_version_id,vid);assert.deepEqual(payload.settings,adaptiveFixtures.settings);if(payload.dataset!==null){assert.deepEqual(payload.dataset,adaptiveFixtures.manual_data);return adaptiveFixtures.manual;}return adaptiveFixtures.synthetic;}
  if(path===root+'/'+sid+'/quant-status')return {fixture_available:saved?.active_version_id===vid&&version?.spec.rule==='quant_l1_residual_v1',active_quant_version:saved?.active_version_id===vid&&version?.spec.rule==='quant_l1_residual_v1'?{version_id:vid,content_hash:adaptiveFixtures.version_hash}:null,provider:{compatible_entitlement_kinds:[],live_read_enabled:false,crypto_research_import_enabled:false,credentials_configured:false}};
  if(path===root+'/'+sid+'/archive'){assert.equal(method,'POST');assert.equal(payload.expected_revision,saved.revision,'archive CAS');assert.equal(payload.archived,saved.archived_at===null,'archive transition must toggle existing state');saved={...saved,revision:saved.revision+1,archived_at:payload.archived?now:null};return {strategy:saved};}
  if(path===root+'/'+sid+'/import-validate'){lastDataset=payload.dataset;return {valid:true,persisted:false,simulation_only:true,backtest_input:{manifest:{fixture:true},bars:[{symbol:'DEMO'}],cost_model:{version:'fixture'}},dataset_manifest:{version_hash:versions.find(v=>v.version_id===payload.version_id).content_hash,bar_count:1,normalized_digest:'b'.repeat(64),dataset_coverage:{expected_decisions:1,available_decisions:1,missing_decisions:0,late_decisions:0}},warnings:['calendar_and_availability_caller_declared']};}
  if(path===root+'/'+sid+'/research-preview'){assert.deepEqual(payload.version_ids,[vid2]);assert.equal(payload.dataset,null);assert.deepEqual(payload.leg_policy,capitalFixtures.leg_policy);assert.deepEqual(payload.portfolio_policy,capitalFixtures.portfolio_policy);assert.deepEqual(payload.config,studyFixtures.config);return studyFixtures.study;}
  if(path===root+'/'+sid+'/capital-preview'){assert.equal(payload.version_id,vid2);assert.deepEqual(payload.portfolio_policy,capitalFixtures.portfolio_policy);assert.deepEqual(payload.leg_policy,capitalFixtures.leg_policy);if(payload.dataset!==null){assert.equal(payload.dataset.rights_asserted,true);return capitalFixtures.manual;}return capitalFixtures.synthetic;}
  if(path===root+'/'+sid+'/capital-backtest'){assert.equal(payload.version_id,vid2);assert.equal(payload.rights_to_store_results,true);assert.equal(payload.dataset,null);assert.deepEqual(payload.portfolio_policy,capitalFixtures.portfolio_policy);assert.deepEqual(payload.leg_policy,capitalFixtures.leg_policy);run={run_id:rid,version_id:vid2,run_kind:'backtest',created_at:now,...capitalFixtures.saved};return {run,replayed:false};}
  if(path===root+'/'+sid+'/backtests'){assert.equal(payload.version_id,vid2,'backtest requested the explicitly selected v2');assert.equal(saved.active_version_id,vid2,'v2 is the promoted version in this fixture');run={run_id:rid,version_id:payload.version_id,run_kind:'backtest',created_at:now,manifest:{synthetic:true,manifest_hash:'c'.repeat(64)},result:{filter_traces:[preview.trace],closed_cycles:[],open_cycles:[],skipped:[],dataset_coverage:{expected_decisions:1,available_decisions:1,missing_decisions:0,late_decisions:0}}};return {run};}
  throw new Error('Unexpected mocked API path '+method+' '+path);
 }
 ws.addEventListener('message',async event=>{const msg=JSON.parse(event.data);if(msg.id){const p=awaiting.get(msg.id);if(p){clearTimeout(p.timer);awaiting.delete(msg.id);msg.error?p.reject(Error(msg.error.message)):p.resolve(msg.result);}return;}
  if(msg.method==='Fetch.requestPaused'){
   const {requestId,request}=msg.params;let held=null;
   try{
    const path=new URL(request.url).pathname,generation=mockGeneration;
    if(path===root+'/'+sid+'/archive'){
     const headers=Object.fromEntries(Object.entries(request.headers).map(([k,v])=>[k.toLowerCase(),v]));assert.equal(headers['x-tx-session-generation'],generation);assert.equal(headers['x-csrf-token'],'fixture-csrf');
    }
    const body=response(path,request.method,request.postData?JSON.parse(request.postData):null);
    if(path===root+'/'+sid+'/archive'&&holdNextArchive){held=holdNextArchive;holdNextArchive=null;await new Promise(resolve=>{held.release=resolve;});}
    if(path===root+'/'+sid+'/research-preview'&&holdNextStudy){held=holdNextStudy;holdNextStudy=null;await new Promise(resolve=>{held.release=resolve;});}
    await cdp('Fetch.fulfillRequest',{requestId,responseCode:request.method==='POST'&&(path===root||path.endsWith('/backtests'))?201:200,responseHeaders:[{name:'Content-Type',value:'application/json'},{name:'Cache-Control',value:'no-store'},{name:'x-tx-session-generation',value:generation},{name:'x-csrf-token',value:'fixture-csrf'}],body:Buffer.from(JSON.stringify(body)).toString('base64')});
   }catch(e){
    // The test intentionally aborts one held fetch after mock persistence.
    // Only the CDP cancellation error for that exact request is expected; all
    // other errors still fail the test and cannot turn an operation into PASS.
    if(held?.allowAbort&&/Invalid InterceptionId|Invalid requestId/i.test(e.message))held.abortError=e.message;
    else{interceptionError=e;try{await cdp('Fetch.failRequest',{requestId,errorReason:'Failed'});}catch{}}
   }finally{if(held)held.done=true;}
  }
  if(msg.method==='Page.javascriptDialogOpening'){
   dialogs.push({type:msg.params.type,message:msg.params.message});interceptionError=Error('Unexpected native dialog: '+msg.params.message);
   try{await cdp('Page.handleJavaScriptDialog',{accept:false});}catch(e){interceptionError=e;}
  }
 });
 await cdp('Page.enable');await cdp('Runtime.enable');await cdp('DOM.enable');await cdp('Fetch.enable',{patterns:[{urlPattern:origin+'/api/strategy-lab/*',requestStage:'Request'}]});
 await cdp('Page.addScriptToEvaluateOnNewDocument',{source:`(()=>{window.__g03FocusEvents=[];for(const type of ['focus','blur','visibilitychange','pagehide','pageshow']){const target=type==='visibilitychange'?document:window;target.addEventListener(type,()=>{const events=window.__g03FocusEvents;events.push({type,visibility:document.visibilityState,focus:document.hasFocus(),ms:Math.round(performance.now())});if(events.length>20)events.shift();});}})();`});
 await cdp('Emulation.setDeviceMetricsOverride',{width:1280,height:900,deviceScaleFactor:1,mobile:false});await cdp('Page.navigate',{url:origin+'/strategy-lab'});
 diagnostic=async()=>{const observed=await cdp('Runtime.evaluate',{expression:`(()=>({busy:document.querySelector('main')?.getAttribute('aria-busy'),visibility:document.visibilityState,focus:document.hasFocus(),focusEvents:window.__g03FocusEvents,alerts:[...document.querySelectorAll('[role=alert],.sl-notice,.sl-toolbar [aria-live]')].map(e=>e.innerText),buttons:[...document.querySelectorAll('button')].filter(e=>/Archivia strategia|Ripristina strategia/.test(e.textContent)).map(e=>({label:e.textContent,disabled:e.matches(':disabled')}))}))()`,returnByValue:true});return {dom:observed.result.value,dialogs,mockGeneration:mockGeneration===('A'.repeat(43))?'fixture-A':'fixture-B',archiveCalls:calls.filter(x=>x.path===root+'/'+sid+'/archive'),saved,interceptionError:interceptionError?.message};};
 const evaluate=async(expression)=>{if(interceptionError)throw interceptionError;const result=await cdp('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true});if(result.exceptionDetails)throw Error(result.exceptionDetails.text);return result.result.value;};
 const visible=text=>evaluate(`document.body.innerText.includes(${JSON.stringify(text)})`);
 const buttonQuery=label=>`[...document.querySelectorAll('button')].find(x=>x.textContent.trim()===${JSON.stringify(label)}||x.getAttribute('aria-label')===${JSON.stringify(label)})`;
 const click=label=>evaluate(`(()=>{const b=${buttonQuery(label)};if(!b||b.matches(':disabled'))return false;b.click();return true;})()`);
 // Wait only before the single positive click, never retry a click/write. Negative
 // assertions below still use the instantaneous click check in a known UI state.
 async function clickReady(label){await until(()=>evaluate(`(()=>{const b=${buttonQuery(label)};return !!b&&!b.matches(':disabled');})()`),'enabled button '+label);assert.equal(await click(label),true,'click '+label);return true;}
 // Use a real trusted browser gesture for the inline confirmation controls.
 async function physicalClick(label){
  await until(()=>evaluate(`(()=>{const b=${buttonQuery(label)};return !!b&&!b.matches(':disabled');})()`),'enabled button '+label);
  await evaluate(`(()=>{const b=${buttonQuery(label)};b.scrollIntoView({block:'center',inline:'center',behavior:'instant'});})()`);
  const point=await until(()=>evaluate(`(()=>{const b=${buttonQuery(label)};if(!b||b.matches(':disabled'))return null;const r=b.getBoundingClientRect(),x=r.left+r.width/2,y=r.top+r.height/2;const top=document.elementFromPoint(x,y);return r.width>0&&r.height>0&&(top===b||b.contains(top))?{x,y}:null;})()`),'visible button hit target '+label);
  await cdp('Input.dispatchMouseEvent',{type:'mousePressed',button:'left',buttons:1,clickCount:1,...point});
  await cdp('Input.dispatchMouseEvent',{type:'mouseReleased',button:'left',buttons:0,clickCount:1,...point});
 }
 // React splits interpolated label text into several direct text nodes and
 // appends an error span. Ignore descendant descriptive/error text, not the
 // field itself; this preserves the exact label across inline validation.
 const fieldQuery=(label,scope='')=>`[...document.querySelectorAll(${JSON.stringify(scope ? scope+' label' : 'label')})].find(x=>Array.from(x.childNodes).filter(n=>n.nodeType===3).map(n=>n.textContent).join('').trim()===${JSON.stringify(label)}||x.textContent.trim()===${JSON.stringify(label)})?.querySelector('input,select,textarea')`;
 const field=async(label,value)=>{
  try{await until(()=>evaluate(`(()=>{const e=${fieldQuery(label)};return !!e&&!e.matches(':disabled');})()`),'enabled field '+label);}catch(e){const state=await evaluate(`(()=>{const e=${fieldQuery(label)};return {found:!!e,disabled:e?.matches(':disabled')??null,busy:document.querySelector('main')?.getAttribute('aria-busy'),labels:[...document.querySelectorAll('label')].slice(0,40).map(x=>Array.from(x.childNodes).filter(n=>n.nodeType===3).map(n=>n.textContent).join('').trim())};})()`);throw Error(`${e.message}; DOM ${JSON.stringify(state)}`);}
  const ok=await evaluate(`(()=>{const e=${fieldQuery(label)};if(!e||e.matches(':disabled'))return false;const v=${JSON.stringify(value)};if(e.type==='checkbox'){if(e.checked!==v)e.click();return e.checked===v;}const setter=Object.getOwnPropertyDescriptor(e.tagName==='SELECT'?HTMLSelectElement.prototype:HTMLInputElement.prototype,'value').set;setter.call(e,v);e.dispatchEvent(new Event(e.tagName==='SELECT'?'change':'input',{bubbles:true}));if(e.tagName!=='SELECT')e.dispatchEvent(new Event('change',{bubbles:true}));return e.value===v;})()`);assert.equal(ok,true,'field '+label);
 };
 await until(()=>visible('Configuratore') .then(x=>x||visible('Flusso visuale')),'builder hydration');assert.equal(await evaluate(`document.querySelector('[aria-labelledby=sl-create-title]').querySelectorAll('textarea').length`),0);
 // F1: default essential workspace, four areas and no mounted research panel.
 assert.equal(await evaluate("document.querySelector('.sl-workflow button[aria-pressed=true]').textContent"),'1. Strategie');
 assert.equal(await visible('Fonti e disponibilità dati'),false);
 assert.equal(await evaluate("document.querySelector('[aria-label=\"Strumenti avanzati\"]')!==null"),false);
 const beforeNav=calls.length;
 await clickReady('2. Dati');await until(()=>visible('Dati storici autorizzati'),'data area');assert.equal(await visible('Crea strategia o nuova versione'),false);
 await clickReady('3. Backtest');await until(()=>visible('Seleziona prima una strategia nell’area Strategie.'),'empty backtest');
 await evaluate(`document.querySelector('[aria-label="Calcolatore manuale"] summary').click()`);
 for(const [key,value] of Object.entries({'Strumento (FX es. EUR/USD)':'EUR/USD','Valuta conto (ABC)':'USD','Valuta quotata (ABC)':'USD','Dati UTC (AAAA-MM-GGThh:mmZ)':'2025-01-01T10:00Z','Capitale · USD':'10000','Rischio · %':'1','Unità base per lotto':'100000','Ampiezza pip in prezzo':'0,0001','Stop · pip':'20','Minimo · lotto':'0.01','Incremento dal minimo · lotto':'0.01','Spread extra · pip':'0','Slippage totale · pip':'0','Commissioni A/R per lotto · USD':'0'}))await field(key,value);
 await clickReady('Calcola simulazione');await until(()=>visible('Dimensione (lotto) · 0.5'),'pip size');
 assert.ok(await visible('Rischio effettivo · 100 USD'));
 await field('Stop · pip','0');await until(async()=>!await visible('Dimensione (lotto) · 0.5'),'stale size cleared');
 await clickReady('Calcola simulazione');assert.ok(await evaluate(`!!document.querySelector('[aria-label="Calcolatore manuale"] [role=alert]')`));
 console.log('Pip DOM PASS');
 await clickReady('4. Risultati');await until(()=>evaluate("document.querySelector('.sl-workflow button[aria-pressed=true]').textContent==='4. Risultati'"),'results navigation');
 await clickReady('1. Strategie');await until(()=>visible('Crea strategia o nuova versione'),'return strategy form');
 assert.equal(calls.length,beforeNav,'essential navigation must send no API request');
 await field('Nome della strategia','Synthetic G03 browser');assert.ok(await clickReady('Prova filtri su esempio sintetico'));await until(()=>visible('Scenario sintetico · non salvato'),'synthetic trace');assert.equal(saved,null);
 // Actual spec-only user download and file import through the built UI.
 await cdp('Page.setDownloadBehavior',{behavior:'allow',downloadPath:temp});assert.ok(await clickReady('Esporta configurazione'));
 const exportedFile=join(temp,'Trade-X-configurazione-pipeline.json');const exported=await until(async()=>JSON.parse(await readFile(exportedFile,'utf8')),'spec download');assert.equal(exported.schema,'tradex-strategy-spec-v1');assert.equal(exported.semantic_hash,preview.semantic_hash);assert.deepEqual(Object.keys(exported.parameters).sort(),['pipeline','simulation']);assert.equal(saved,null);
 async function putFile(selector,file){await until(()=>evaluate(`(()=>{const e=document.querySelector(${JSON.stringify(selector)});return !!e&&!e.matches(':disabled');})()`),'enabled file input '+selector);const doc=await cdp('DOM.getDocument');const q=await cdp('DOM.querySelector',{nodeId:doc.root.nodeId,selector});assert.ok(q.nodeId,selector);await cdp('DOM.setFileInputFiles',{nodeId:q.nodeId,files:[file]});}
 const configInput='section[aria-labelledby="sl-create-title"] input[type=file]';await putFile(configInput,exportedFile);await until(()=>visible('Specifica importata in bozza'),'spec import via lint');assert.equal(saved,null);
 const tampered=join(temp,'tamper.json');await writeFile(tampered,JSON.stringify({...exported,semantic_hash:'f'.repeat(64)}));await putFile(configInput,tampered);await until(()=>visible('Impronta semantica del file non corrispondente.'),'tampered import blocked');assert.equal(saved,null);

 await field('Periodo 1.1 (barre chiuse)','999');await until(()=>visible('Intero da 2 a 200.'),'inline validation');assert.equal(await click('Crea nuova strategia'),false);await field('Periodo 1.1 (barre chiuse)','20');
 assert.ok(await clickReady('Aggiungi stadio'));await field('Periodo 2.1 (barre chiuse)','3');assert.ok(await clickReady('Aggiungi filtro allo stadio 2'));await field('Filtro 2.2 attivo',false);assert.ok(await clickReady('Flusso visuale'));assert.ok(await clickReady('Aumenta zoom flusso'));assert.ok(await clickReady('Sposta stadio 2 prima'));await until(()=>visible('125%'),'canvas zoom');
 assert.ok(await clickReady('Crea nuova strategia'));await until(()=>visible('Versione salvata.'),'create version');assert.equal(JSON.parse(version.spec.parameters.pipeline).stages[0].filters.length,1);assert.equal(JSON.parse(version.spec.parameters.pipeline).stages[0].filters[0].period,3);
 assert.equal(calls.filter(x=>x.path.endsWith('/quant-status')).length,0,'no quantitative request in default workflow');await clickReady('2. Dati');await until(()=>visible('Test pipeline con i tuoi dati storici'),'selected pipeline wizard');await clickReady('1. Strategie');assert.ok(await clickReady('Duplica questa versione e modifica'));await until(()=>visible('Base verificata v1'),'explicit immutable clone');
 // Actual mobile viewport and same keyboard-operable controls.
 await cdp('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:true});await delay(150);assert.ok(await evaluate('document.documentElement.scrollWidth <= window.innerWidth+3'),'mobile no page overflow');await evaluate(`document.querySelector('[aria-label="Anticipa stadio 2"]').focus()`);assert.equal(await evaluate(`document.activeElement.getAttribute('aria-label')`),'Anticipa stadio 2');
 await cdp('Input.dispatchKeyEvent',{type:'keyDown',key:'Enter',code:'Enter',windowsVirtualKeyCode:13});await cdp('Input.dispatchKeyEvent',{type:'keyUp',key:'Enter',code:'Enter',windowsVirtualKeyCode:13});
 const immutable=structuredClone(versions.find(v=>v.version_id===vid));await field('Periodo 1.1 (barre chiuse)','15');assert.ok(await clickReady('Aggiungi versione alla selezionata'));await until(()=>visible('Specifica selezionata v2'),'append new immutable version');assert.deepEqual(versions.find(v=>v.version_id===vid),immutable);assert.equal(JSON.parse(version.spec.parameters.pipeline).stages[0].filters[0].period,15);await field('Motivo della promozione','fixture');assert.ok(await clickReady('Attiva versione selezionata'));await until(()=>visible('Promozione confermata dal servizio.'),'promotion');assert.equal(saved.active_version_id,vid2);

 // Wizard: local synthetic file selection, mapped columns and explicit rights/save.
 const csv=join(temp,'synthetic.csv');await writeFile(csv,'symbol,start,open,high,low,close\nDEMO,2026-01-05T14:30:00Z,100,101,99,100\n');
 await clickReady('2. Dati');await putFile('section[aria-labelledby="sl-import-title"] input[type=file]',csv);await until(()=>visible('synthetic.csv'),'historical file loaded');await clickReady('3. Backtest');await until(()=>visible('synthetic.csv'),'data preserved in backtest area');
 assert.equal(await evaluate(`Array.from(document.querySelectorAll('option')).find(x=>x.textContent==='Tabulazione')?.value`),'\t');
 await field('Tipo fonte','caller_supplied_synthetic');await field('Descrizione fonte','synthetic browser fixture');await field('Fonte orari calendario','synthetic fixture');await field('Sessione 1 apertura UTC','2026-01-05T14:30');await field('Sessione 1 chiusura UTC','2026-01-05T14:35');await field('Inizio valutazione UTC','2026-01-05T14:34');await field('Fine esclusiva valutazione UTC','2026-01-05T14:36');await field('Istante recupero storico UTC','2026-01-05T14:36');
 assert.equal(await click('Valida dati senza salvare'),false);await field('Dichiaro di avere diritto a usare i dati e conservare i risultati derivati. Non costituisce una licenza del provider.',true);assert.ok(await clickReady('Valida dati senza salvare'));await until(()=>visible('Validazione completata · nessun salvataggio'),'dry run');assert.equal(lastDataset.format,'csv');assert.equal(lastDataset.rights_to_use_and_store_results,true);assert.equal(run,null);assert.equal(await click('Esegui e registra backtest pipeline'),false);await field('Confermo il salvataggio del risultato di simulazione (non delle barre raw), con questi dati e assunzioni.',true);assert.ok(await clickReady('Esegui e registra backtest pipeline'));await until(()=>visible('Risultato simulato registrato'),'explicit backtest save');assert.equal(run.version_id,vid2);assert.equal(calls.find(x=>x.path.endsWith('/backtests')).payload.version_id,vid2);
 const historyBefore={versions:structuredClone(versions),run:structuredClone(run)},revisionBefore=saved.revision;
 await until(()=>evaluate("document.querySelector('.sl-workflow button[aria-pressed=true]').textContent==='4. Risultati'"),'saved run opens results');
 assert.equal(await visible('Storico dei test'),true);
 assert.equal(await visible('Crea strategia o nuova versione'),false);
 await clickReady('Vista completa · avanzate');await until(()=>visible('Strumenti avanzati'),'explicit compatibility workspace');
 const archiveCalls=()=>calls.filter(x=>x.path===root+'/'+sid+'/archive');
 const containsButton=label=>evaluate(`!!(${buttonQuery(label)})`);
 async function openArchiveIntent(label,prompt,count){await physicalClick(label);await until(()=>visible(prompt),'inline confirm '+label);assert.equal(archiveCalls().length,count,'opening confirmation is not a write');assert.equal(dialogs.length,0,'no native confirm; no focus interruption from dialog');}
 await openArchiveIntent('Archivia strategia','Archiviare la strategia senza cancellare versioni e test?',0);
 await physicalClick('Annulla conferma');await until(async()=>!await containsButton('Conferma archiviazione'),'cancel confirmation');assert.equal(archiveCalls().length,0);
 await openArchiveIntent('Archivia strategia','Archiviare la strategia senza cancellare versioni e test?',0);
 await physicalClick('Conferma archiviazione');await until(()=>archiveCalls().length===1,'exact archive request');assert.deepEqual(archiveCalls()[0].payload,{expected_revision:revisionBefore,archived:true});
 await until(()=>visible('Strategia archiviata: versioni e test rimangono leggibili'),'archive');assert.equal(saved.archived_at,now);assert.equal(saved.revision,revisionBefore+1);assert.equal(saved.active_version_id,vid2);assert.equal(await click('Valida dati senza salvare'),false);
 await openArchiveIntent('Ripristina strategia','Ripristinare questa strategia?',1);
 await physicalClick('Conferma ripristino');await until(()=>archiveCalls().length===2,'exact restore request');assert.deepEqual(archiveCalls()[1].payload,{expected_revision:revisionBefore+1,archived:false});
 await until(()=>visible('Strategia ripristinata; versioni e storico invariati.'),'restore');assert.equal(saved.archived_at,null);assert.equal(saved.revision,revisionBefore+2);assert.equal(saved.active_version_id,vid2);assert.deepEqual({versions,run},historyBefore);
 await until(()=>evaluate(`(()=>{const b=${buttonQuery('Archivia strategia')},v=document.querySelector('[aria-labelledby=sl-history-title]');return !!b&&!b.matches(':disabled')&&!!v&&v.innerText.includes(${JSON.stringify(rid.slice(0,8))})&&document.body.innerText.includes('Specifica selezionata v2');})()`),'restored controls and actual history');assert.equal(archiveCalls().length,2);
 // Revalidation invalidates the inline intent even with the same owner. The
 // fixture dispatches the same window focus event observed in failed CI.
 await openArchiveIntent('Archivia strategia','Archiviare la strategia senza cancellare versioni e test?',2);
 await evaluate(`window.dispatchEvent(new Event('focus'))`);await until(async()=>await visible('Sessione autorizzata')&&!await containsButton('Conferma archiviazione')&&await containsButton('Archivia strategia'),'same-owner focus invalidates unsubmitted intent');assert.equal(archiveCalls().length,2);
 // Persist exactly one synthetic archive at the mock server, but intentionally
 // hold its response. Focus interrupts the in-flight ticket. The stale UI
 // must not show old selection, silently retry, or permit another write.
 await openArchiveIntent('Archivia strategia','Archiviare la strategia senza cancellare versioni e test?',2);
 const held={release:null,allowAbort:false,done:false};holdNextArchive=held;
 await physicalClick('Conferma archiviazione');await until(()=>archiveCalls().length===3&&typeof held.release==='function','held archive committed to fixture');
 assert.deepEqual(archiveCalls()[2].payload,{expected_revision:revisionBefore+2,archived:true});assert.equal(saved.archived_at,now);assert.equal(saved.revision,revisionBefore+3);
 held.allowAbort=true;await evaluate(`window.dispatchEvent(new Event('focus'))`);
 await until(()=>visible('Una richiesta precedente potrebbe essere stata eseguita.'),'interrupted archive requires verification');held.release();await until(()=>held.done,'stale response resolved or aborted');
 await until(async()=>await visible('Sessione autorizzata')&&!await containsButton('Archivia strategia')&&!await containsButton('Ripristina strategia'),'no stale selected row after revalidation');assert.equal(archiveCalls().length,3,'no automatic replay');
 await field('Mostra archiviate (tra le strategie caricate)',true);
 await until(()=>evaluate(`(()=>{const b=document.querySelector('[aria-labelledby=sl-list-title] button[aria-pressed]');return !!b&&!b.matches(':disabled');})()`),'archived strategy available for explicit inspection');
 assert.equal(await evaluate(`(()=>{const b=document.querySelector('[aria-labelledby=sl-list-title] button[aria-pressed]');if(!b||b.matches(':disabled'))return false;b.click();return true;})()`),true);
 await until(()=>evaluate(`(()=>{const v=document.querySelector('[aria-labelledby=sl-history-title]');return document.body.innerText.includes('Archiviata · ultima versione attiva conservata:')&&document.body.innerText.includes('Specifica selezionata v2')&&!!v&&v.innerText.includes(${JSON.stringify(rid.slice(0,8))});})()`),'explicit archived state and immutable history after uncertain response');
 assert.equal(await click('Ripristina strategia'),false,'writes remain blocked until explicit verification');assert.deepEqual({versions,run},historyBefore);
 await clickReady('Ho verificato, continua');await openArchiveIntent('Ripristina strategia','Ripristinare questa strategia?',3);
 // A different session generation must discard all selected owner data and
 // the unsubmitted intent; no archive payload may cross that boundary.
 mockGeneration='B'.repeat(43);await evaluate(`window.dispatchEvent(new Event('focus'))`);
 await until(()=>visible('La sessione è cambiata o non è verificabile.'),'owner generation change');assert.equal(await containsButton('Conferma ripristino'),false);assert.equal(await visible('Synthetic G03 browser'),false);assert.equal(archiveCalls().length,3);assert.equal(dialogs.length,0);
 assert.equal(calls.filter(x=>x.path.endsWith('/backtests')).length,1);assert.equal(calls.filter(x=>x.path===root&&x.method==='POST').length,1);
 console.log('G03 Chromium actual DOM PASS: desktop/mobile, fields, stage order/zoom/keyboard, synthetic preview, create/clone/append/promote, spec export/import/tamper, wizard rights/save, inline archive/restore, CAS, cancel/focus/owner generation, interrupted archive no replay and explicit history verification. Mocked API; real PG and API separately tested.');
 // A new synthetic owner session, no old-owner objects reused, then the actual
 // advanced-v2 visual builder. Backend pure/ASGI/PG gates are separate.
 saved=null;version=null;versions=[];run=null;await clickReady('Aggiorna elenco e sessione');await until(()=>visible('Sessione autorizzata'),'fresh synthetic owner');assert.equal(await evaluate("document.querySelector('.sl-workflow button[aria-pressed=true]').textContent"),'1. Strategie','owner reset returns to essential workspace');await clickReady('Vista completa · avanzate');
 await field('Regola','filter_pipeline_v2');await until(()=>visible('Strategia avanzata · strumenti, timeframe e sequenze'),'advanced family hydration');
 assert.equal(await evaluate(`document.querySelector('[aria-labelledby=sl-create-title]').querySelectorAll('textarea').length`),0,'no JSON strategy editor for advanced family');
 assert.equal(await evaluate(`(${fieldQuery('Timeframe avanzato 1')}).value`),'900');assert.equal(await evaluate(`(${fieldQuery('Timeframe avanzato 2')}).value`),'3600');
 assert.ok(await clickReady('Prova filtri avanzati su esempio sintetico'));await until(()=>visible('Scenario avanzato sintetico · non salvato'),'advanced synthetic preview');assert.equal(saved,null);assert.equal(calls.filter(x=>x.path===root+'/builder-preview'&&x.payload.rule==='filter_pipeline_v2').length,1);
 const traceDetails='section[aria-label="Traccia avanzata"] details';assert.equal(await evaluate(`(()=>{const d=document.querySelector(${JSON.stringify(traceDetails)});if(!d)return false;d.open=true;return true})()`),true);
 assert.equal(await visible('periodo 50'),true,'canonical indicator period visible');assert.equal(await visible('soglia 0'),true,'configured threshold visible');assert.equal(await visible('intervallo 30 – 70'),true,'configured range visible');assert.equal(await visible('AND · tutti'),true,'configured group mode visible');assert.equal(await visible('cutoff 2026-03-10T15:15:00+00:00'),true,'actual observation cutoff visible');
 const chooseTemplate=id=>evaluate(`(()=>{const e=${fieldQuery('Modello avanzato')};e.value=${JSON.stringify(id)};e.dispatchEvent(new Event('change',{bubbles:true}));})()`);
 await clickReady('1. Strategie');
 await clickReady('Configura filtri multi-timeframe');
 await until(()=>visible('Ogni stadio è un filtro obbligatorio'),'workflow in Strategie');
 const f2c='Stadio avanzato 1 filtro 1 ';
 const opts=caption=>evaluate(`Array.from((${fieldQuery(f2c+caption)}).options).filter(x=>!x.disabled).map(x=>x.value)`);
 const f2metrics=catalog.families.find(f=>f.advanced_catalog).advanced_catalog.metrics;
 const enabled=Object.keys(f2metrics).filter(k=>f2metrics[k].workflow_v1);
 assert.equal(enabled.length,23);
 assert.deepEqual((await opts('sinistra indicatore')).sort(),enabled.sort());
 for(const key of enabled){
   await field(f2c+'sinistra indicatore',key);
   const policy=f2metrics[key].workflow_policy;
   assert.deepEqual(await opts('confronto'),policy.threshold);
   if(policy.family==='event')assert.deepEqual(await opts('operando destro'),['threshold']);
 }
 await field(f2c+'sinistra indicatore','close');
 await field(f2c+'confronto','delta_gt');
 assert.deepEqual(await opts('operando destro'),['threshold']);
 await clickReady('Prova filtri avanzati su esempio sintetico');
 await until(()=>visible('Filtro 1 · fast'),'delta preview');
 await field(f2c+'confronto','gt');
 await field(f2c+'operando destro','series');
 assert.ok(await visible('Scegli una serie o parametri diversi.'));
 assert.equal(await click('Prova filtri avanzati su esempio sintetico'),false);
 assert.deepEqual((await opts('destra indicatore')).sort(),enabled.filter(x=>f2metrics[x].workflow_policy.family==='level'));
 console.log('F2C DOM 23 menus, delta, invalid self comparison blocked PASS');
 await field('Stadio avanzato 1 filtro 1 destra indicatore','ema');
 await field('Stadio avanzato 1 filtro 1 destra periodo (barre chiuse)','3');
 await clickReady('Prova filtri avanzati su esempio sintetico');
 await until(()=>visible('Filtro 1 · fast'),'free F2 preview');
 assert.equal(await visible('Filtro 2 · hour'),false);
 console.log('F2B DOM Strategie custom close > EMA3 PASS');
 await field('Nome della strategia','Synthetic F2B custom EMA');
 await clickReady('Crea nuova strategia');await until(()=>visible('Specifica selezionata v1'),'F2B saved');
 const initial=structuredClone(versions[0]);
 await clickReady('Duplica questa versione e modifica');await until(()=>visible('Base verificata v1'),'F2B duplicate');
 await field('Stadio avanzato 1 filtro 1 destra periodo (barre chiuse)','5');
 await clickReady('Aggiungi versione alla selezionata');await until(()=>visible('Specifica selezionata v2'),'F2B version');
 assert.deepEqual(versions[1],initial);
 assert.equal(JSON.parse(version.spec.parameters.pipeline).stages[0].group.filters[0].right.ref.indicator.period,5);
 console.log('F2B create, clone, edit EMA3 to EMA5 and append with simulated session PASS');
 saved=null;version=null;versions=[];run=null;
 await clickReady('Aggiorna elenco e sessione');await until(()=>visible('Sessione autorizzata'),'F2B fresh session');
 await clickReady('Esempio 4h → 1h → 15m → 5m');await until(()=>visible('Ogni stadio è un filtro obbligatorio'),'F2 template');
 await clickReady('Prova filtri avanzati su esempio sintetico');await until(()=>visible('Filtro 4 · fast — 1 completati'),'F2 funnel');
 assert.equal(saved,null);console.log('F2 DOM + Python preview PASS');
 await clickReady('Vista completa · avanzate');await chooseTemplate('mtf-ema-rsi-volume');await until(async()=>!await visible('Funnel per filtro'),'return to legacy');
 const advancedFile=join(temp,'advanced-personal-fixture.json');await writeFile(advancedFile,JSON.stringify({...advancedFixtures.dataset,rights_asserted:false}));await putFile('section[aria-label="Prova avanzata con dati personali"] input[type=file]',advancedFile);await until(()=>visible('advanced-personal-fixture.json'),'advanced file loaded');assert.equal(await click('Valuta storico avanzato senza salvare'),false);
 await field('Dichiaro di avere diritto a usare questi dati; nessun dato raw o risultato viene conservato.',true);assert.ok(await clickReady('Valuta storico avanzato senza salvare'));await until(()=>visible('Storico avanzato dichiarato · non salvato'),'advanced manual trace');assert.equal(saved,null);assert.equal(calls.filter(x=>x.path===root+'/advanced-preview').length,1);assert.equal(run,null);
 await field('Modalità flusso avanzato','then');await field('Stadio avanzato 2 transizione','within');await field('Stadio avanzato 2 finestra barre','4');await field('Stadio avanzato 2 limite minuti (facoltativo)','90');await field('Stadio avanzato 1 filtro 1 sinistra periodo (barre chiuse)','40');await field('Stadio avanzato 1 filtro 1 soglia (percent)','0.5');await field('Nome della strategia','Synthetic G04 advanced');
 assert.ok(await clickReady('Crea nuova strategia'));await until(()=>visible('Versione salvata.'),'advanced immutable create');await until(()=>visible('Specifica selezionata v1'),'advanced selection hydrate');assert.equal(version.spec.rule,'filter_pipeline_v2');assert.equal(version.spec.engine_version,'filter-pipeline-v2');let adv=JSON.parse(version.spec.parameters.pipeline);assert.equal(adv.mode,'then');assert.equal(adv.stages[0].group.filters[0].left.indicator.period,40);assert.equal(adv.stages[0].group.filters[0].right.value,'0.5');assert.equal(adv.stages[1].window_bars,4);assert.equal(adv.stages[1].max_elapsed_minutes,90);assert.equal(saved.active_version_id,null);assert.equal(await click('Esegui backtest'),false);
 const oldAdvanced=structuredClone(versions[0]);assert.ok(await clickReady('Duplica questa versione e modifica'));await until(()=>visible('Base verificata v1'),'advanced clone');await field('Stadio avanzato 2 finestra barre','3');assert.ok(await clickReady('Aggiungi versione alla selezionata'));await until(()=>visible('Specifica selezionata v2'),'advanced append');assert.deepEqual(versions.find(v=>v.version_id===vid),oldAdvanced);adv=JSON.parse(version.spec.parameters.pipeline);assert.equal(adv.stages[1].window_bars,3);assert.equal(saved.active_version_id,null);await field('Motivo della promozione','advanced fixture');assert.ok(await clickReady('Attiva versione selezionata'));await until(()=>visible('Promozione confermata dal servizio.'),'advanced promotion');assert.equal(saved.active_version_id,vid2);assert.equal(calls.filter(x=>x.path.endsWith('/backtests')).length,1,'no advanced capital backtest');
 console.log('G04 Chromium actual DOM PASS: advanced typed MTF/THEN, synthetic/manual non-persisting previews, rights gate, exact version creation/clone/append/promote, no generic capital backtest. Mocked API; real PG and API separately tested.');
 await until(()=>visible('Simulazione avanzata di capitale e rischio'),'G05 capital panel');
 await field('Capitale iniziale simulato','1000');await field('Gamba 1 volume barre','quantity');await field('Gamba 1 sizing','risk_cash');await field('Gamba 1 quantità/budget/%','50');await field('Gamba 1 scenario costi','prudent');
 assert.equal(await click('Simula e registra risultato di capitale'),false,'explicit retention required');
 await clickReady('Simula capitale senza salvare');await until(()=>visible('Simulazione di capitale · non salvata'),'G05 synthetic result');assert.equal(run,null);assert.equal(await visible('Capitale iniziale'),true);
 await field('Gamba 1 fonte','manual');await field('Gamba 1 formato dati personali','json');await putFile('section[aria-label="Gamba 1"] input[type=file]',advancedFile);assert.equal(await click('Simula capitale senza salvare'),false);await field('Gamba 1 dichiaro il diritto di usare questi dati personali',true);await clickReady('Simula capitale senza salvare');await until(()=>visible('Storico personale dichiarato · ledger simulato'),'G05 manual result');assert.equal(run,null);
 await field('Gamba 1 fonte','synthetic');assert.equal(await click('Simula e registra risultato di capitale'),false);await field('Confermo di avere diritto a conservare i risultati derivati e voglio registrare questo test (non le barre/quote raw).',true);await clickReady('Simula e registra risultato di capitale');await until(()=>visible('Risultato di capitale simulato registrato'),'G05 persisted result');assert.equal(run.version_id,vid2);assert.equal(calls.filter(x=>x.path.endsWith('/capital-backtest')).length,1);assert.equal(calls.filter(x=>x.path.endsWith('/backtests')).length,1,'generic backtest remains separate');
 console.log('G05 Chromium actual DOM PASS: typed capital/sizing/cost controls, synthetic and manual rights-gated preview, no-save, explicit result retention and exact immutable selected version. Mocked API; real PG separately tested.');
 await until(()=>visible('Scanner di ricerca · universo e watchlist'),'G06 scanner panel');assert.equal(await click('Esegui scanner (senza salvare)'),false);await field('Scanner versione Synthetic G04 advanced · attiva',true);
 const retainedBefore=structuredClone(run);await clickReady('Esegui scanner (senza salvare)');await until(()=>visible('Risultato scanner · nessun candidato abilitato al rischio'),'G06 scanner result');assert.equal(calls.filter(x=>x.path===root+'/screen-preview').length,1);assert.deepEqual(run,retainedBefore);assert.equal(await visible(vid2),true);
 await clickReady('Analizza news (senza salvare)');await until(()=>visible('Risultato news e macro · esempio sintetico'),'G06 synthetic news');assert.equal(await visible('Annuncio futuro (non rilascio)'),true);
 await field('News fonte','caller_declared');await field('News formato dati personali','json');await field('News istante UTC',researchFixtures.news_manual_cutoff);const newsFile=join(temp,'declared-news-fixture.json');await writeFile(newsFile,JSON.stringify(researchFixtures.news_manual_package));await putFile('section[aria-label="News e calendario macro"] input[type=file]',newsFile);await until(()=>visible('declared-news-fixture.json'),'G06 metadata package');assert.equal(await click('Analizza news (senza salvare)'),false);await field('Dichiaro i diritti per l’uso transitorio del pacchetto news (nessun salvataggio).',true);await clickReady('Analizza news (senza salvare)');await until(()=>visible('Risultato news e macro · fonte dichiarata'),'G06 manual news');assert.equal(await visible('Synthetic note'),true);assert.equal(calls.filter(x=>x.path===root+'/news-preview').length,2);assert.deepEqual(run,retainedBefore);
 console.log('G06 Chromium actual DOM PASS: scanner immutable version selection, no-save and fixture labels; news synthetic/manual rights-gated metadata, scheduled vs release, no-save. Mocked API; ASGI and PG separately tested.');
 await until(()=>visible('Wizard studio cronologico · ottimizzazione e OOS'),'G07 study wizard');await field('Studio split','expanding');await field('Studio split','rolling');await field('Studio barre train','7');await field('Studio barre train','6');await field('Studio ottimizzatore','grid');assert.equal(await click('Esegui studio cronologico senza salvare'),false,'requires explicit optimizer threshold path');await field('Studio ottimizzatore','none');
 const priorRun=structuredClone(run);await clickReady('Esegui studio cronologico senza salvare');await until(()=>visible('Risultato studio cronologico · INCONCLUDENTE'),'G07 actual fixture result');assert.equal(await visible('Nessun OOS aperto'),true);assert.equal(await visible('Contesto OOS non aperto: nessun candidato ammissibile.'),true);assert.equal(calls.filter(x=>x.path===root+'/'+sid+'/research-preview').length,1);assert.deepEqual(run,priorRun);assert.equal(await click('Scarica report studio derivato'),false,'derived report export requires rights');
 const stopped={allowAbort:true};holdNextStudy=stopped;await clickReady('Esegui studio cronologico senza salvare');await until(()=>!!stopped.release,'held transient study request');await clickReady('Interrompi attesa studio');await until(()=>visible('Anteprima interrotta.'),'study abort visible');stopped.release();await until(()=>stopped.done,'transient study abort resolved');assert.equal(await visible('Una richiesta precedente potrebbe essere stata eseguita.'),false,'read-only study interruption must not pretend to be an uncertain write');assert.equal(calls.filter(x=>x.path===root+'/'+sid+'/research-preview').length,2,'no automatic replay');assert.deepEqual(run,priorRun);
 console.log('G07 Chromium actual DOM PASS: typed study split and optimizer gate, exact selected immutable version, truthful inconclusive/no OOS, export rights gate, explicit transient interruption without false write warning or replay. Mocked API; ASGI/PG separately tested.');
 await clickReady('Aggiorna stato forward');await until(()=>visible('Registro scheduler dormiente non installato'),'G08 truthful actual status unavailable');assert.equal(await visible('Policy alert e conferme non disponibili'),true);await clickReady('Prova verifica sintetica (senza salvare)');await until(()=>visible('Risultato verifica sintetica · non osservata, non salvata'),'G08 no-save synthetic contract');assert.equal(await visible('Nessuna notifica reale generata.'),true);assert.equal(calls.filter(x=>x.path===root+'/monitoring-fixture').length,1);assert.deepEqual(run,priorRun);
 await clickReady('Carica watchlist personale');await until(()=>visible('Nessun metadato registrato.'),'G08 empty watchlist');await field('Watchlist MIC','SYNTHETIC');await field('Watchlist simbolo','DEMO');await field('Watchlist valuta','USD');await field('Watchlist paese ISO2','ZZ');await field('Watchlist classe','other');await field('Watchlist fuso IANA','UTC');await field('Watchlist data listing dichiarata UTC','2025-01-01T00:00:00Z');await clickReady('Salva revisione watchlist');await until(()=>visible('SYNTHETIC:DEMO · Incluso'),'G08 created owner metadata');await clickReady('Modifica appartenenza SYNTHETIC:DEMO');await field('Incluso nell’universo personale',false);await clickReady('Salva revisione watchlist');await until(()=>visible('SYNTHETIC:DEMO · Rimosso'),'G08 tombstone');assert.equal(calls.filter(x=>x.path===root+'/watchlist'&&x.method==='POST').length,2);assert.deepEqual(run,priorRun);
 console.log('G08 Chromium actual DOM PASS: truthful dormant status, synthetic no-save/real-forward denial, native owner watchlist create/revision/tombstone, unchanged strategy run. Mocked API; actual ASGI and PG tested separately.');
 // Next synthetic isolated strategy, explicit promotion; never activate a model.
 saved=null;version=null;versions=[];run=null;await clickReady('Aggiorna elenco e sessione');await until(()=>visible('Nessuna strategia registrata.'),'G09 fixture reset');await field('Regola','quant_l1_residual_v1');await field('Nome della strategia','Synthetic G09 quant');await clickReady('Crea nuova strategia');await until(()=>visible('Studio modello adattivo · offline'),'G09 native model form');assert.equal(await click('Esegui studio modello offline (senza salvare)'),false,'active version required');await field('Motivo della promozione','G09 explicit fixture version selection');await clickReady('Attiva versione selezionata');await until(()=>visible('Promozione confermata dal servizio.'),'G09 explicit strategy version');assert.equal(saved.active_version_id,vid);
 await field('Modello opportunità OOS','1');assert.equal(await click('Esegui studio modello offline (senza salvare)'),false);await field('Modello opportunità OOS','8');await field('Seleziona un contesto esatto prima dello studio',true);await field('Seleziona un contesto esatto prima dello studio',false);await clickReady('Esegui studio modello offline (senza salvare)');await until(()=>visible('Risultato modello offline · INCONCLUDENTE'),'G09 actual synthetic report');assert.equal(await visible('OOS unica (modello congelato)'),true);assert.equal(await visible('Brier non migliore del benchmark costante calcolato sul train'),true);assert.equal(await visible('Nessuna promozione modello consentita.'),true);assert.equal(run,null);
 await field('Modello fonte','caller_declared');const modelFile=join(temp,'model-declared-fixture.json');await writeFile(modelFile,JSON.stringify(adaptiveFixtures.manual_data));await putFile('section[aria-label="Studio modello offline"] input[type=file]',modelFile);assert.equal(await click('Esegui studio modello offline (senza salvare)'),false);await field('Dichiaro i diritti sull’uso dei dati personali per questo studio offline (non salvato)',true);await clickReady('Esegui studio modello offline (senza salvare)');await until(()=>visible('Fonte personale retrospettiva dichiarata'),'G09 actual manual report');assert.equal(await visible('Nessuna promozione modello consentita.'),true);assert.equal(run,null);assert.equal(calls.filter(x=>x.path===root+'/'+sid+'/adaptive-preview').length,2);
 console.log('G09 Chromium actual DOM PASS: explicit active immutable quant version, native chronological settings, invalid OOS count blocked, synthetic result and sealed OOS, personal data rights gate, no model promotion or save. Mocked API; real ASGI and PG separately tested.');
 // Recurring ORB: a fresh isolated fixture strategy, typed config and CSV evidence.
 saved=null;version=null;versions=[];run=null;await clickReady('Aggiorna elenco e sessione');await until(()=>visible('Nessuna strategia registrata.'),'ORB fixture reset');
 await clickReady('Imposta tesi NQ ORB 5m');await until(()=>visible('Massimo ingressi al giorno/seduta'),'ORB typed editor');
 assert.equal(await evaluate(`document.querySelector('[aria-labelledby=sl-create-title]').querySelectorAll('textarea').length`),0);
 assert.equal(await evaluate(`(${fieldQuery('Fuso orario IANA','[aria-labelledby=sl-create-title]')}).value`),'America/Chicago');
 assert.equal(await evaluate(`(${fieldQuery('Inizio range locale','[aria-labelledby=sl-create-title]')}).value`),'08:30');
 assert.equal(await evaluate(`(${fieldQuery('Fine range locale','[aria-labelledby=sl-create-title]')}).value`),'09:00');
 await field('Uscita dopo N barre complete','0');assert.equal(await click('Crea nuova strategia'),false);await field('Uscita dopo N barre complete','5');
 await clickReady('Prova ORB su esempio sintetico');await until(()=>visible('Esempio didattico sintetico'),'ORB fixture result');assert.equal(saved,null);
 await clickReady('Esporta configurazione ORB');const orbExport=join(temp,'Trade-X-configurazione-ORB.json');
 const orbSpec=await until(async()=>JSON.parse(await readFile(orbExport,'utf8')),'ORB export');assert.deepEqual(orbSpec.parameters,orbFixture.parameters);
 await putFile(configInput,orbExport);await until(()=>visible('Specifica importata in bozza'),'ORB import');
 await field('Nome della strategia','Synthetic NQ ORB');await clickReady('Crea nuova strategia');await until(()=>visible('Simulazione ORB con dati storici tuoi'),'ORB saved version');
 assert.equal(version.spec.rule,'session_orb_v1');assert.deepEqual(version.spec.parameters,orbFixture.parameters);assert.equal(saved.active_version_id,null);assert.equal(await click('Esegui backtest'),false);
 const orbBefore=structuredClone(versions[0]),od=orbFixture.dataset;
 await field('Contratto specifico',od.instrument.contract_symbol);await field('Valuta (ISO 3 lettere)',od.instrument.currency);await field('Tick minimo dichiarato',od.instrument.tick_size);await field('Quantità simulata',od.instrument.quantity);await field('Valore del punto dichiarato',od.instrument.point_value);await field('Cutoff ISO con fuso/UTC',od.as_of);await field('Fonte e descrizione dei dati',od.source_description);
 const sessionCsv=join(temp,'orb-sessions.csv'),barCsv=join(temp,'orb-bars.csv');
 const csvText=(rows,columns)=>[columns.join(','),...rows.map(r=>columns.map(k=>r[k]).join(','))].join('\n')+'\n';
 await writeFile(sessionCsv,csvText(od.sessions,['trading_date','open','close']));await writeFile(barCsv,csvText(od.bars,['symbol','start','end','available_at','open','high','low','close']));
 await putFile('section[aria-label="Simulazione ORB con dati storici tuoi"] input[data-orb-file="sessions"]',sessionCsv);
 // The second file input lives in another label, therefore use the specific
 // DOM selector rather than CSS sibling position.
 await until(()=>visible('1 righe.'),'ORB sessions CSV parsed');
 await putFile('section[aria-label="Simulazione ORB con dati storici tuoi"] input[data-orb-file="bars"]',barCsv);
 await until(()=>visible(`${od.bars.length} righe.`),'ORB bars CSV parsed');
 assert.equal(await click('Esegui simulazione ORB non salvata'),false);await field('Confermo di poter usare temporaneamente questi dati. Nessuna conservazione prevista.',true);await clickReady('Esegui simulazione ORB non salvata');
 await until(()=>visible('Simulazione retrospettiva · dati dichiarati'),'ORB no-save historical result');assert.equal(run,null);assert.equal(calls.filter(x=>x.path.endsWith('/session-orb-preview')).length,1);
 await clickReady('Duplica questa versione e modifica');await until(()=>visible('Base verificata v1'),'ORB exact clone');await field('Uscita dopo N barre complete','6');await clickReady('Aggiungi versione alla selezionata');await until(()=>visible('Specifica selezionata v2'),'ORB exact append');
 assert.deepEqual(versions.find(v=>v.version_id===vid),orbBefore);assert.equal(version.spec.parameters.exit_after_bars,'6');assert.equal(run,null);
 console.log('Recurring ORB Chromium DOM PASS: typed preset, validation, synthetic and actual CSV no-save flow, rights, immutable create/clone/append, legacy backtest denied. Mocked API.');




}catch(e){primaryFailure=e;console.error(serverOutput);if(diagnostic)try{console.error("G03 synthetic DOM diagnostics",JSON.stringify(await diagnostic()));}catch(d){console.error("G03 diagnostic unavailable",d.message);}throw e;}finally{
 // A successful functional assertion must not be hidden by a profile-removal
 // race, but a genuinely failed teardown is still a CI failure. Preserve the
 // primary error if both the browser test and the teardown fail.
 const teardownErrors=[];
 try{
  if(!childExited(chrome)){
   const exited=waitChildExit(chrome,5000);
   if(closeBrowser)await Promise.race([closeBrowser().catch(()=>{/* CDP can close before replying; verify process exit below. */}),exited]);
   if(!await exited)await stopChild(chrome,'Chromium');
  }
 }catch(e){teardownErrors.push(e);}finally{try{ws?.close();}catch(e){teardownErrors.push(e);}}
 try{await stopChild(server,'Next server');}catch(e){teardownErrors.push(e);}
 try{await rm(temp,{recursive:true,force:true,maxRetries:5,retryDelay:200});}catch(e){teardownErrors.push(e);}
 if(teardownErrors.length){const error=new AggregateError(teardownErrors,'G03 browser teardown failed');console.error(error);if(!primaryFailure)throw error;}
 else console.log('G03 browser teardown PASS: process exit and temporary profile removal.');
}
