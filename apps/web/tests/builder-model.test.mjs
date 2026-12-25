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
