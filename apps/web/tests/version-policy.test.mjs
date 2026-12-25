import test from 'node:test';
import assert from 'node:assert/strict';
import {verifiedVersion,versionBacktestPolicy,cloneVersionDraft} from '../app/strategy-lab/version-policy.ts';
import {makeArchiveIntent,archiveRequest} from '../app/strategy-lab/archive-intent.ts';
const id='22222222-2222-4222-8222-222222222222';
const expected={version_id:'33333333-3333-4333-8333-333333333333',version_number:1,content_hash:'a'.repeat(64)};
function detail(rule='breakout_20_closes',engine='historical-engine'){
  return {...expected,strategy_id:id,spec:{...expected,strategy_id:id,rule,engine_version:engine,parameters:{lookback:'21'}}};
}
test('exact selected immutable version identity is checked before use',()=>{
  const v=verifiedVersion(detail(),id,expected);assert.equal(v.rule,'breakout_20_closes');
  assert.equal(versionBacktestPolicy(v,expected.version_id).allowed,true);
  for(const bad of [{...detail(),strategy_id:'wrong'},{...detail(),content_hash:'b'.repeat(64)},
    {...detail(),spec:{...detail().spec,version_id:'wrong'}},{...detail(),spec:{...detail().spec,parameters:{lookback:21}}}]){
    assert.throws(()=>verifiedVersion(bad,id,expected));
  }
  assert.equal(versionBacktestPolicy(v,'different').allowed,false);
  assert.equal(versionBacktestPolicy(null,expected.version_id).allowed,false);
});
test('generic candle backtest denies quant, pipeline and unknown rules with an explanation',()=>{
  for(const rule of ['quant_l1_residual_v1','filter_pipeline_v1','filter_pipeline_v2','unknown']){
    const v=verifiedVersion(detail(rule),id,expected),policy=versionBacktestPolicy(v,expected.version_id);
    assert.equal(policy.allowed,false);assert.ok(policy.reason.length>0);
  }
});
test('clone uses exact immutable parameters with current canonical engine, preserves historical base',()=>{
  const original=detail(),v=verifiedVersion(original,id,expected);
  const draft=cloneVersionDraft(v);
  assert.deepEqual(JSON.parse(draft.parameters),{lookback:'21'});assert.equal(draft.engineVersion,'engine-v1');assert.equal(draft.base.engine_version,'historical-engine');assert.equal(v.engine_version,'historical-engine');
  assert.equal(draft.base.content_hash,expected.content_hash);assert.equal(draft.reason,'');assert.equal(draft.test_reference,undefined);
  assert.deepEqual(original.spec.parameters,{lookback:'21'});
  assert.throws(()=>cloneVersionDraft(verifiedVersion(detail('unknown'),id,expected)));
  for(const [rule,engine] of [['quant_l1_residual_v1','quant-research-v1'],['filter_pipeline_v1','filter-pipeline-v1'],['filter_pipeline_v2','filter-pipeline-v2']]){
    assert.equal(cloneVersionDraft(verifiedVersion(detail(rule,engine),id,expected)).engineVersion,engine);
  }
});

test('archive intent pins owner generation, selected strategy, state and revision; no automatic replay',()=>{
  const generation='A'.repeat(43), target={id,revision:3,archived_at:null};
  const intent=makeArchiveIntent(target,generation);assert.equal(Object.isFrozen(intent),true);
  assert.deepEqual(archiveRequest(intent,target,generation),{expected_revision:3,archived:true});
  for(const [selection,owner] of [[null,generation],[{...target,id:'other'},generation],[{...target,revision:4},generation],[{...target,archived_at:'timestamp'},generation],[target,'B'.repeat(43)],[target,null]])assert.throws(()=>archiveRequest(intent,selection,owner),/scaduta/);
  assert.throws(()=>makeArchiveIntent(target,null));assert.throws(()=>makeArchiveIntent({...target,revision:0},generation));
  const archived={...target,revision:4,archived_at:'timestamp'},restore=makeArchiveIntent(archived,generation);
  assert.deepEqual(archiveRequest(restore,archived,generation),{expected_revision:4,archived:false});
  assert.throws(()=>archiveRequest(restore,{...archived,archived_at:null},generation));
});

import {isTemporaryPreviewPath} from '../app/strategy-lab/session-gate.ts';
test('temporary preview interruption allowlist remains exact; durable writes remain uncertain',()=>{
 const root='/api/strategy-lab/strategies';for(const leaf of ['validate','calendar-preview','builder-preview','advanced-preview','portfolio-preview','screen-preview','news-preview','monitoring-fixture'])assert.equal(isTemporaryPreviewPath(root+'/'+leaf,root),true);
 for(const leaf of ['import-validate','market-preview','capital-preview','research-preview','adaptive-preview'])assert.equal(isTemporaryPreviewPath(root+'/'+id+'/'+leaf,root),true);
 for(const leaf of ['archive','capital-backtest','versions','promotions','backtests','quant-provider-import','quant-import','quant-fixture'])assert.equal(isTemporaryPreviewPath(root+'/'+id+'/'+leaf,root),false);
 for(const leaf of ['watchlist','alert-policy','ack-alert'])assert.equal(isTemporaryPreviewPath(root+'/'+leaf,root),false);
 for(const other of [root+'/x/capital-preview',root+'/'+id+'/other/research-preview',root+'/screen-preview?fake=1','/other/screen-preview',root+'/'+id+'/capital-preview/'])assert.equal(isTemporaryPreviewPath(other,root),false);
});
