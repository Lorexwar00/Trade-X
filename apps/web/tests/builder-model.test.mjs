import {readFileSync} from 'node:fs';
import test from 'node:test';
import assert from 'node:assert/strict';
import {readFamilies,templateDraft,hydratePipeline,compileDraft,validateDraft,move,newFilter,newStage,makeExport,readExport} from '../app/strategy-lab/builder-model.ts';
const catalog=JSON.parse(readFileSync(new URL('./fixtures/builder-catalog.json',import.meta.url),'utf8'));
const c=readFamilies(catalog).find(f=>f.rule==='filter_pipeline_v1').pipeline_catalog;
test('authoritative template roundtrip and disabled draft controls not execution AST',()=>{
 const draft=templateDraft(c,'synthetic-two-stage');const original=compileDraft(draft,c);assert.deepEqual(compileDraft(hydratePipeline(original,c),c),original);
 draft.stages[1].filters[1].enabled=false;const p=JSON.parse(compileDraft(draft,c).pipeline);assert.equal(p.stages[1].filters.length,1);assert.equal(p.stages[1].filters[0].metric,'rsi_wilder');assert.equal(p.stages[0].mode,'all');
 draft.stages[1].enabled=false;assert.equal(JSON.parse(compileDraft(draft,c).pipeline).stages.length,1);
 draft.stages[0].enabled=false;assert.throws(()=>compileDraft(draft,c),/Correggi/);
});
test('strict ranges/precision and between, distinct metrics and period bounds',()=>{
 const d=templateDraft(c,'synthetic-two-stage'),f=d.stages[1].filters[0];f.period='201';f.threshold='-1';f.upper='100.000000000001';assert.ok(validateDraft(d,c)[f.id+'.period']);assert.ok(validateDraft(d,c)[f.id+'.threshold']);assert.ok(validateDraft(d,c)[f.id+'.upper']);
 f.period='14';f.threshold='80';f.upper='20';assert.ok(validateDraft(d,c)[f.id+'.upper']);f.threshold='30';f.upper='70';assert.deepEqual(validateDraft(d,c),{});
 d.simulation.trade_spec.quantity='0';assert.ok(validateDraft(d,c)['trade_spec.quantity']);d.simulation.trade_spec.quantity='1';d.interval='20';assert.ok(validateDraft(d,c).interval);assert.throws(()=>compileDraft(d,c));
});
test('ordered stages only, no layout/IDs in executable spec, clone preserves values',()=>{
 const d=templateDraft(c,'synthetic-two-stage');const p=compileDraft(d,c);d.stages=move(d.stages,0,1);const next=compileDraft(d,c);assert.notEqual(next.pipeline,p.pipeline);assert.equal(JSON.parse(next.pipeline).stages[0].filters[0].metric,'rsi_wilder');
 d.stages.forEach((s,i)=>{s.id='layout-'+i;s.filters.forEach((f,j)=>f.id='visual-'+i+'-'+j);});assert.deepEqual(compileDraft(d,c),next);
 assert.equal(newFilter(c,'unique').id,'unique');assert.equal(newStage(c,'x').filters[0].id,'x-filter');
});
test('export only configuration, bounded exact import shape and hash field, no raw dataset',()=>{
 const p=compileDraft(templateDraft(c),c);const e=makeExport(p,'a'.repeat(64),null);assert.deepEqual(readExport(JSON.stringify(e)),e);assert.throws(()=>readExport(JSON.stringify({...e,bars:[]})));assert.throws(()=>readExport(JSON.stringify({...e,semantic_hash:'wrong'})));
 assert.throws(()=>readFamilies({...catalog,order_execution:true}));
});

import {ADVANCED_RULE,readAdvancedCatalog,advancedTemplate,hydrateAdvanced,compileAdvanced,validateAdvanced,changeAdvancedMode,alignStages} from '../app/strategy-lab/advanced-builder-model.ts';
const ac=readAdvancedCatalog(readFamilies(catalog).find(f=>f.rule===ADVANCED_RULE).advanced_catalog);
test('advanced typed templates roundtrip distinct same-close and temporal flow; no draft IDs',()=>{
 for(const id of ['mtf-ema-rsi-volume','then-ema-rsi-volume']){const d=advancedTemplate(ac,id),p=compileAdvanced(d,ac);assert.deepEqual(compileAdvanced(hydrateAdvanced(p,ac),ac),p);const raw=JSON.parse(p.pipeline);assert.equal(raw.schema,'filter-pipeline-v2');assert.equal(raw.streams[1].interval_seconds,3600);assert.equal(raw.stages[0].group.filters[0].left.indicator.period,50);assert.equal(raw.stages[0].group.filters[0].left.stream,'hour');assert.equal(raw.mode,id.startsWith('then')?'then':'same_close');assert.equal(raw.stages[0].id,undefined);}
 const d=advancedTemplate(ac,'then-ema-rsi-volume');d.stages[1].group.filters[1].enabled=false;const p=JSON.parse(compileAdvanced(d,ac).pipeline);assert.equal(p.stages[1].group.filters.length,1);d.stages[0].enabled=false;const aligned=alignStages(d);assert.equal(JSON.parse(compileAdvanced(aligned,ac).pipeline).stages[0].transition,'start');const stateless=changeAdvancedMode(aligned,'same_close');assert.equal(JSON.parse(compileAdvanced(stateless,ac).pipeline).stages[0].window_bars,1);
});
test('advanced validation rejects incompatible evidence, previous-event in same-close, invalid window and threshold; export roundtrip',()=>{
 const d=advancedTemplate(ac,'then-ema-rsi-volume');d.stages[1].window_bars=0;assert.ok(validateAdvanced(d,ac)[d.stages[1].id]);d.stages[1].window_bars=4;const f=d.stages[0].group.filters[0];f.left.indicator.period=201;assert.ok(validateAdvanced(d,ac)[f.id+'-left']);f.left.indicator.period=50;f.right={kind:'previous_event',ref:structuredClone(f.left)};assert.ok(validateAdvanced(d,ac)[f.id]);f.right={kind:'threshold',value:'0'};d.streams[1].bar_mode='session_day';assert.ok(validateAdvanced(d,ac)['stream-hour']);d.streams[1].interval_seconds=86400;assert.deepEqual(validateAdvanced(d,ac),{});
 const p=compileAdvanced(d,ac),file=makeExport(p,'b'.repeat(64),null,ADVANCED_RULE);assert.equal(file.engine_version,'filter-pipeline-v2');assert.deepEqual(readExport(JSON.stringify(file)),file);assert.throws(()=>readExport(JSON.stringify({...file,engine_version:'filter-pipeline-v1'})));
});

import {derivationOptions,normalizeDerivations,datasetWithDerivations} from '../app/strategy-lab/resample-model.ts';
test('explicit resampling never chains, overwrites or crosses source scope',()=>{
 const asset={id:'asset',symbol:'AAA',mic:'SYNTHETIC',feed:'caller',currency:'USD',interval_seconds:60,bar_mode:'fixed'};
 const mid={...asset,id:'mid',interval_seconds:300},daily={...asset,id:'daily',interval_seconds:86400,bar_mode:'session_day'},other={...asset,id:'other',currency:'EUR'};const streams=[asset,mid,daily,other];
 assert.deepEqual(derivationOptions(streams,'daily').map(x=>x.id),['asset','mid']);
 const m=[{target:'daily',source:'asset'},{target:'mid',source:'asset'}];assert.deepEqual(normalizeDerivations(streams,m),m);
 assert.throws(()=>normalizeDerivations(streams,[{target:'daily',source:'mid'},{target:'mid',source:'asset'}]),/catene/);
 assert.throws(()=>normalizeDerivations(streams,[{target:'daily',source:'other'}]),/compatibile/);
 const bare={streams:[{stream:asset}]};assert.deepEqual(datasetWithDerivations(bare,streams,m),{...bare,derive_streams:m});
 assert.throws(()=>datasetWithDerivations({streams:[{stream:asset},{stream:mid}]},streams,m),/omettere/);
 assert.throws(()=>datasetWithDerivations({...bare,derive_streams:[{target:'daily',source:'mid'}]},streams,m),/coincide/);
 assert.throws(()=>datasetWithDerivations({...bare,derive_streams:[{target:'daily',source:'asset'}]},streams,[]),/coincide/);
 assert.deepEqual(datasetWithDerivations({...bare,derive_streams:[]},streams,[]),{...bare,derive_streams:[]});
 assert.equal(datasetWithDerivations(bare,streams,[]),bare);
 assert.deepEqual(datasetWithDerivations({...bare,derive_streams:[...m].reverse()},streams,m),{...bare,derive_streams:m});
});
test('new paired and trade metrics are typed and require exact declared benchmark',()=>{
 const next=structuredClone(ac);
 next.metrics.trade_poc_price={unit:'price',formula:'exact declared trades',formula_version:'advanced-indicators-v1',period_min:1,period_max:64,parameters:[],input_fields:['trade_price','trade_quantity','tick','complete_intervals'],defaults:{metric:'trade_poc_price',period:20},recursive:false,available_without_feed:false};
 next.metrics.benchmark_residual_zscore={unit:'ratio',formula:'paired prior residual',formula_version:'advanced-indicators-v1',period_min:3,period_max:64,parameters:['benchmark_stream'],input_fields:['close','benchmark_close'],defaults:{metric:'benchmark_residual_zscore',period:20,benchmark_stream:'asset'},recursive:false,available_without_feed:false};
 readAdvancedCatalog(next);const d=advancedTemplate(next,'mtf-ema-rsi-volume');const f=d.stages[0].group.filters[0];f.left.indicator={metric:'trade_poc_price',period:1};assert.equal(JSON.parse(compileAdvanced(d,next).pipeline).stages[0].group.filters[0].left.indicator.metric,'trade_poc_price');
 f.left.indicator={metric:'benchmark_residual_zscore',period:3,benchmark_stream:'asset'};assert.ok(validateAdvanced(d,next)[f.id+'-left'],'different timeframe denied');
 d.streams[0].interval_seconds=d.streams[1].interval_seconds;f.right={kind:'threshold',value:'0'};assert.deepEqual(validateAdvanced(d,next),{});const p=compileAdvanced(d,next);assert.deepEqual(compileAdvanced(hydrateAdvanced(p,next),next),p);
 f.left.indicator.benchmark_stream=f.left.stream;assert.ok(validateAdvanced(d,next)[f.id+'-left']);
});

import {SESSION_ORB_RULE,SESSION_ORB_ENGINE,SESSION_ORB_DEFAULTS,SESSION_ORB_KEYS,validateSessionOrb} from '../app/strategy-lab/builder-model.ts';
import {cloneVersionDraft,versionBacktestPolicy} from '../app/strategy-lab/version-policy.ts';
test('recurring ORB typed defaults and canonical spec-only roundtrip, legacy export intact',()=>{
 const f=readFamilies(catalog).find(f=>f.rule===SESSION_ORB_RULE);
 assert.equal(f.engine_version,SESSION_ORB_ENGINE);assert.deepEqual(f.defaults,SESSION_ORB_DEFAULTS);assert.deepEqual(f.required_parameters,SESSION_ORB_KEYS);
 assert.equal(validateSessionOrb(SESSION_ORB_DEFAULTS),'');
 for(const change of [{bar_minutes:'7'},{timeZone:'UTC'},{timezone:'invalid/zone'},{range_end:'08:34'},{max_entries_per_day:'5'},{exit_after_bars:'0'},{direction:'short'}])assert.ok(validateSessionOrb({...SESSION_ORB_DEFAULTS,...change}));
 const p={...SESSION_ORB_DEFAULTS,exit_after_bars:'6',max_entries_per_day:'2'};
 const e=makeExport(p,'a'.repeat(64),null,SESSION_ORB_RULE);assert.deepEqual(readExport(JSON.stringify(e)),e);assert.throws(()=>readExport(JSON.stringify({...e,engine_version:'engine-v1'})));assert.throws(()=>readExport(JSON.stringify({...e,parameters:{...p,stop:'10'}})));
 const version={rule:SESSION_ORB_RULE,engine_version:SESSION_ORB_ENGINE,version_id:'x',version_number:1,strategy_id:'s',content_hash:'a'.repeat(64),parameters:p};
 assert.deepEqual(JSON.parse(cloneVersionDraft(version).parameters),p);assert.equal(versionBacktestPolicy(version,'x').allowed,false);
});
test('F2 template roundtrip and mixed timeframe rejected',()=>{
 const d=advancedTemplate(ac,'workflow-zone'),p=compileAdvanced(d,ac);
 assert.deepEqual(compileAdvanced(hydrateAdvanced(p,ac),ac),p);
 assert.equal(d.stages[3].group.filters.length,4);
 d.stages[3].group.filters[1].left.stream='hour';
 assert.throws(()=>compileAdvanced(d,ac));
});
test('F2C rejects malformed wire fields, invalid retest and contrary flags',()=>{
 const params=compileAdvanced(advancedTemplate(ac,'workflow-zone'),ac);
 for(const mutate of [
  p=>p.stages[0].repeat='1',p=>p.stages[0].window_bars=true,p=>p.stages[0].kind=['positive'],
  p=>p.stages[0].group.filters[0].right.spare=1,p=>p.stages[0].group.filters[0].left.extra=true,
  p=>p.stages[1].group.filters[0].right.value='2',p=>p.stages[1].group.filters[0].right.value=1,
  p=>p.stages[1].group.filters[0].operator='cross_up',p=>p.stages[3].group.mode='any',
  p=>p.stages[3].group.filters[3].negate=true,p=>p.streams[0].symbol='OTHER',
  p=>p.stages[1].max_elapsed_minutes=1441,p=>p.stages[2].repeat=17,
  p=>p.stages[3].group.filters[1].left.stream='hour',
  p=>p.stages[3].group.filters[3].right.ref.stream='bias'
 ]){
  const p=JSON.parse(params.pipeline);mutate(p);
  assert.throws(()=>hydrateAdvanced({...params,pipeline:JSON.stringify(p)},ac));
 }
});
test('F2C enabled fields min, max, type and MACD dependencies',()=>{
 for(const [metric,m] of Object.entries(ac.metrics).filter(([,x])=>x.workflow_v1)){
  const d=advancedTemplate(ac,'workflow-zone');
  d.stages=d.stages.slice(0,1);
  const f=d.stages[0].group.filters[0];
  f.right={kind:'threshold',value:'0'};
  for(const period of [m.period_min,m.period_max,m.period_min-1,m.period_max+1,1.5,'2',true]){
   f.left.indicator={...m.defaults,period};
   if(m.parameters.includes('slow_period'))f.left.indicator.slow_period=200;
   const valid=Number.isInteger(period)&&period>=m.period_min&&period<=m.period_max;
   assert.equal(Object.keys(validateAdvanced(d,ac)).length===0,valid,metric+' '+period);
  }
  if(metric.startsWith('macd_')){
   f.left.indicator={...m.defaults,slow_period:m.defaults.period};
   assert.throws(()=>compileAdvanced(d,ac));
   if(metric!=='macd_line'){
    f.left.indicator={...m.defaults,signal_period:201};
    assert.throws(()=>compileAdvanced(d,ac));
   }
  }
 }
});
