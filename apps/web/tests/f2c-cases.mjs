// Emit exact client-side drafts for cross-runtime parity. Run via tests/f2c_matrix.py.
import {readFileSync} from 'node:fs';
import assert from 'node:assert/strict';
import {hydrateAdvanced,compileAdvanced} from '../app/strategy-lab/advanced-builder-model.ts';
const c=JSON.parse(readFileSync(new URL('./fixtures/builder-catalog.json',import.meta.url),'utf8')).families.find(x=>x.advanced_catalog).advanced_catalog;
const enabled=Object.keys(c.metrics).filter(k=>c.metrics[k].workflow_v1).sort();
assert.equal(enabled.length,23);
const base=structuredClone(c.templates.find(x=>x.id==='workflow-zone').pipeline);
base.primary='asset';
base.streams[0].interval_seconds=60;
base.streams=[base.streams[0],{...base.streams[0],id:'peer',symbol:'PEER'}];
base.stages=base.stages.slice(0,2);
const ref=(stream,key)=>({stream,indicator:c.metrics[key].defaults});
base.stages[0].group.filters=[{left:ref('peer','close'),operator:'gt',right:{kind:'threshold',value:'0'},negate:false}];
const simulation=JSON.stringify(c.simulation_defaults);
function emit(rule){
 base.stages[1].group.filters=[rule];
 const pipeline=JSON.stringify(base);
 let draft;
 try{draft=hydrateAdvanced({pipeline,simulation},c);}catch{}
 if(draft){
  const wire=compileAdvanced(draft,c);
  assert.deepEqual(JSON.parse(wire.pipeline),base);
  assert.equal(wire.simulation,simulation);
 }
 process.stdout.write(JSON.stringify([!!draft,base])+'\n');
}
for(const key of enabled){
 const left=ref('asset',key);
 for(const operator of ['gt','ge','lt','le','eq','between','cross_up','cross_down','delta_gt','delta_lt']){
  for(const value of ['-1','0','1','50','101']){
   emit({left,operator,negate:false,right:{kind:'threshold',value,...(operator==='between'?{upper:'100'}:{})}});
  }
  for(const kind of ['series','previous_event'])for(const other of enabled)
   emit({left,operator,negate:false,right:{kind,ref:ref('peer',other)}});
 }
}
