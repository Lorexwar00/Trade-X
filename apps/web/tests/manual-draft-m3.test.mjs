import {readFileSync} from 'node:fs';
import {test} from 'node:test';
import assert from 'node:assert/strict';
import {advancedTemplate,hydrateAdvanced,compileAdvanced,validateAdvanced,alignStages} from '../app/strategy-lab/advanced-builder-model.ts';
import {hasManualDraft,newManualCondition,manualConditionErrors,requireManualDraftInactive,manualNavigationTransition,MANUAL_DRAFT_BLOCK} from '../app/strategy-lab/manual-condition-draft.ts';
const c=JSON.parse(readFileSync(new URL('./fixtures/builder-catalog.json',import.meta.url),'utf8')).families.find(x=>x.advanced_catalog).advanced_catalog;
const m=()=>({...newManualCondition('a'),source:'manual',instrument:'COT',fieldSchema:'v1',field:'net_position',unit:'contracts'});
test('old version roundtrip is exact and new manual draft is fail closed',()=>{
 const d=advancedTemplate(c,'workflow-zone');
 const wire=compileAdvanced(d,c);
 assert.deepEqual(compileAdvanced(hydrateAdvanced(wire,c),c),wire);
 d.stages[0].manualConditions=[m()];
 assert.equal(validateAdvanced(d,c).manualDraft,MANUAL_DRAFT_BLOCK);
 assert.throws(()=>compileAdvanced(d,c),/Filtri manuali in bozza/);
 d.stages[0].enabled=false;
 assert.throws(()=>compileAdvanced(d,c),/Filtri manuali in bozza/);
 d.stages[0].enabled=true;d.stages[0].manualConditions=[];
 assert.deepEqual(compileAdvanced(d,c),wire);
 const incompatible=JSON.parse(wire.pipeline);incompatible.stages[0].manualConditions=[m()];
 assert.throws(()=>hydrateAdvanced({...wire,pipeline:JSON.stringify(incompatible)},c));
});
test('multiple prerequisites survive reorder/mode alignment, including disabled stages',()=>{
 const d=advancedTemplate(c,'workflow-zone');
 d.stages[0].manualConditions=[m(),{...m(),id:'b',selector:'delta'}];
 const next=alignStages({...d,stages:[...d.stages.slice(1),d.stages[0]]});
 assert.equal(next.stages.at(-1).manualConditions.length,2);
 assert.ok(hasManualDraft(next));assert.throws(()=>requireManualDraftInactive(next));
 assert.ok(hasManualDraft({stages:[{manualConditions:[m()]}]}));
});
test('numeric field validation matches bounded manual engine draft types',()=>{
 const valid=m();assert.deepEqual(manualConditionErrors(valid),{});
 for(const v of ['NaN','1e9','1.1234567890123','10000000000000000000'])assert.ok(manualConditionErrors({...valid,threshold:v}).threshold);
 assert.ok(manualConditionErrors({...valid,maxAgeSeconds:0}).maxAgeSeconds);
 assert.ok(manualConditionErrors({...valid,unit:''}).unit);
 assert.ok(manualConditionErrors({...valid,selector:'future'}).condition);
});
test('actual builder and operation boundaries use draft gating',()=>{
 const client=readFileSync(new URL('../app/strategy-lab/client.tsx',import.meta.url),'utf8');
 const editor=readFileSync(new URL('../app/strategy-lab/advanced-builder.tsx',import.meta.url),'utf8');
 assert.match(client,/if \(payload !== undefined\) \{\s*if\(manualDraftBlocked.current\)throw Error\(MANUAL_DRAFT_BLOCK\)/);
 assert.match(client,/function changeAdvancedDraft\(d:AdvancedDraft\)\{[^\n]*manualDraftBlocked.current=hasManualDraft\(d\)/);
 assert.match(client,/function versionSpec\(\):Obj\{\s*if\(manualDraftBlocked.current\)/);
 assert.match(editor,/<ManualConditionEditor conditions=\{s.manualConditions\?\?\[\]\}/);
 assert.match(editor,/disabled=\{d.stages.length===1\|\|Boolean\(s.manualConditions\?\.length\)\}/);
});

test('blocked strategy/version navigation and readonly exit preserve selections and manual draft; explicit discard enables transition',()=>{
 const state={strategy:'s1',version:'v1',selection:'ready',draft:{stages:[{manualConditions:[m()]}]}};
 const original=structuredClone(state);
 const selectStrategy=()=>manualNavigationTransition(hasManualDraft(state.draft),()=>{state.strategy='s2';state.version='';state.selection='loading';});
 const chooseVersion=()=>manualNavigationTransition(hasManualDraft(state.draft),()=>{state.version='v2';state.selection='loading';});
 const leaveReadOnly=()=>manualNavigationTransition(hasManualDraft(state.draft),()=>{state.draft=null;state.selection='idle';});
 assert.throws(selectStrategy,/Filtri manuali in bozza/);assert.deepEqual(state,original);
 assert.throws(chooseVersion,/Filtri manuali in bozza/);assert.deepEqual(state,original);
 state.selection='readonly';const readonly=structuredClone(state);
 assert.throws(leaveReadOnly,/Filtri manuali in bozza/);assert.deepEqual(state,readonly);
 state.draft.stages[0].manualConditions=[];
 assert.doesNotThrow(leaveReadOnly);assert.equal(state.selection,'idle');
 assert.doesNotThrow(selectStrategy);assert.equal(state.strategy,'s2');
 assert.doesNotThrow(chooseVersion);assert.equal(state.version,'v2');
});
test('navigation entry points guard state mutation and hydrate has only schema checks',()=>{
 const client=readFileSync(new URL('../app/strategy-lab/client.tsx',import.meta.url),'utf8');
 assert.match(client,/async function selectStrategy[^]*?manualNavigationTransition\(manualDraftBlocked.current,\(\)=>clearSelection\(\)\)/);
 assert.match(client,/async function chooseVersion[^]*?manualNavigationTransition\(manualDraftBlocked.current,\(\)=>\{setArchiveIntent/);
 assert.match(client,/function leaveReadOnlyVersion[^]*?manualNavigationTransition\(manualDraftBlocked.current,\(\)=>\{\s*setPipelineDraft/);
 assert.doesNotMatch(client,/function loadVersionDraft[^\n]*?MANUAL_DRAFT_BLOCK/);
 assert.match(client,/disabled=\{busy \|\| !versions.items.length \|\| hasManualDraft\(advancedDraft\)\}/);
});
