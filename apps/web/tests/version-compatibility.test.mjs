import test from 'node:test';
import assert from 'node:assert/strict';
import {versionCompatibility,resolveVersionSelection,versionSelectionBlocked,versionPayloadAllowed} from '../app/strategy-lab/version-compatibility.ts';
const base={strategy_id:'s',version_id:'v',version_number:1,content_hash:'a'.repeat(64),rule:'example',engine_version:'engine',parameters:{pipeline:'{"nested":{"future":true}}'}};
const family={rule:'example',engine_version:'engine',required_parameters:['pipeline'],optional_parameters:[]};
test('unknown keys or engine retain exact original without hydrating',()=>{
 let called=0;
 const source={...base,parameters:{...base.parameters,future:'exact raw'}};
 const original=JSON.stringify(source);
 const out=versionCompatibility(source,family,()=>called++);
 assert.equal(called,0); assert.equal(JSON.stringify(source),original);
 assert.deepEqual(out.version,source);assert.notEqual(out.version.parameters,source.parameters);
 assert.match(out.reason,/future/);
 assert.ok(versionCompatibility(base,{...family,engine_version:'next'},()=>called++));
 assert.equal(called,0);
});
test('failed strict hydration is read-only, successful hydration is eligible',()=>{
 const bad=versionCompatibility(base,family,()=>{throw new Error('Chiave interna non supportata');});
 assert.match(bad.reason,/interna/);assert.deepEqual(bad.version,base);
 assert.equal(versionCompatibility(base,family,()=>{}),null);
 assert.ok(versionCompatibility(base,undefined,()=>{throw Error('must not hydrate')}));
});

test('single compatible version resolves; failed verification never hydrates or executes',async()=>{
 let calls=0;
 const ok=await resolveVersionSelection(async()=>base,()=>family,()=>calls++);
 assert.equal(ok.state.kind,'ready');assert.equal(ok.version,base);assert.equal(calls,1);
 const failure=await resolveVersionSelection(async()=>{throw Error('wrong id')},()=>family,()=>calls++);
 assert.equal(failure.state.kind,'error');assert.equal(failure.version,null);assert.equal(calls,1);
 assert.equal(versionSelectionBlocked(failure.state),true);
 assert.equal(versionPayloadAllowed(failure.state,'/api/s/versions/v/backtest','/api','s'),false);
});
test('single unsupported version preserves raw snapshot; metadata remains usable and escape resets guard',async()=>{
 const source={...base,parameters:{...base.parameters,future:'exact raw'}};
 const original=JSON.stringify(source);let calls=0;
 const result=await resolveVersionSelection(async()=>source,()=>family,()=>calls++);
 assert.equal(result.version,null);assert.equal(result.state.kind,'readonly');assert.equal(calls,0);
 assert.equal(JSON.stringify(source),original);assert.deepEqual(result.state.fallback.version,source);
 assert.equal(versionPayloadAllowed(result.state,'/api/s/rename','/api','s'),true);
 assert.equal(versionPayloadAllowed(result.state,'/api/s/archive','/api','s'),true);
 assert.equal(versionPayloadAllowed(result.state,'/api/other/rename','/api','s'),false);
 assert.equal(versionPayloadAllowed(result.state,'/api/s/versions','/api','s'),false);
 assert.equal(versionPayloadAllowed(result.state,'/api/validate','/api','s'),false);
 assert.equal(versionPayloadAllowed({kind:'loading'},'/api/s/rename','/api','s'),false);
 assert.equal(versionPayloadAllowed({kind:'idle'},'/api/validate','/api',null),true);
});
test('client source resets drafts and gates request/draft while selection is unresolved',async()=>{
 const {readFile}=await import('node:fs/promises');
 const source=await readFile(new URL('../app/strategy-lab/client.tsx',import.meta.url),'utf8');
 assert.match(source,/updateVersionSelection\(\{kind:'loading'\}\)/);
 assert.match(source,/updateVersionSelection\(outcome.state\);\s*setSelectedVersionInfo\(outcome.version\)/);
 assert.match(source,/if \(!versionPayloadAllowed\(versionSelectionRef.current,path,ROOT,selected\?\.id\?\?null\)\)/);
 assert.match(source,/if\(versionSelectionBlocked\(versionSelectionRef.current\)\)throw new Error/);
 assert.match(source,/function leaveReadOnlyVersion\(\)[\s\S]*?setPipelineDraft\(null\);setAdvancedDraft\(null\);[\s\S]*?clearSelection\(\)/);
 assert.match(source,/JSON.stringify\(historicalFallback.version,null,2\)/);
});
