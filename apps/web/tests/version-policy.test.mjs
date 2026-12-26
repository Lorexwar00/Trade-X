import test from 'node:test';
import assert from 'node:assert/strict';
import {verifiedVersion,versionBacktestPolicy,cloneVersionDraft,verifyPortfolioVersions} from '../app/strategy-lab/version-policy.ts';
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
 const root='/api/strategy-lab/strategies';for(const leaf of ['validate','calendar-preview','adjustment-preview','builder-preview','advanced-preview','portfolio-preview','screen-preview','news-preview','monitoring-fixture'])assert.equal(isTemporaryPreviewPath(root+'/'+leaf,root),true);
 for(const leaf of ['import-validate','market-preview','capital-preview','research-preview','adaptive-preview'])assert.equal(isTemporaryPreviewPath(root+'/'+id+'/'+leaf,root),true);
 for(const leaf of ['archive','rename','capital-backtest','versions','promotions','backtests','quant-provider-import','quant-import','quant-fixture'])assert.equal(isTemporaryPreviewPath(root+'/'+id+'/'+leaf,root),false);
 for(const leaf of ['watchlist','alert-policy','ack-alert'])assert.equal(isTemporaryPreviewPath(root+'/'+leaf,root),false);
 for(const other of [root+'/x/capital-preview',root+'/'+id+'/other/research-preview',root+'/screen-preview?fake=1','/other/screen-preview',root+'/'+id+'/capital-preview/'])assert.equal(isTemporaryPreviewPath(other,root),false);
});


test('G10 portfolio must return exact one immutable version hash per selected strategy',()=>{
 const legs=[{strategy_id:'a',version_id:'va'},{strategy_id:'b',version_id:'vb'}],hashes={va:'a'.repeat(64),vb:'b'.repeat(64)},a={...legs[0],version_hash:hashes.va},b={...legs[1],version_hash:hashes.vb};
 assert.doesNotThrow(()=>verifyPortfolioVersions({versions:[b,a]},legs,hashes));
 for(const versions of [[a],[a,a],[a,{...b,version_hash:hashes.va}],[a,{...b,strategy_id:'c'}],[a,{...b,version_id:'vc'}],[a,{...b,version_hash:undefined}]])assert.throws(()=>verifyPortfolioVersions({versions},legs,hashes));
});

import {browserChildEnv} from './browser-child-env.mjs';
test('G10 disposable admin, migration and provider credentials never reach runtime children',()=>{
 const inherited={PATH:'/test',TX_TEST_BROWSER_ADMIN_DATABASE_URL:'admin',TX_TEST_BROWSER_E2E:'1',TX_TEST_OTHER:'x',TX_MIGRATOR_DATABASE_URL:'migration',TX_DATABASE_URL:'old',TX_ALPACA_KEY_ID:'opaque',TX_GOOGLE_CLIENT_SECRET:'opaque',TX_FORWARD_WORKER_DATABASE_URL:'worker',TX_OBSERVED_TOKEN:'opaque',TX_CSRF_HMAC_KEY_HEX:'old-secret',TX_CURSOR_HMAC_KEY:'old-secret',PGPASSWORD:'pg-secret',DATABASE_URL:'legacy'};
 const {api,web}=browserChildEnv(inherited,{TX_DATABASE_URL:'runtime'},{TX_STRATEGY_API_ORIGIN:'https://127.0.0.1:49154'});
 assert.deepEqual(api,{PATH:'/test',TX_DATABASE_URL:'runtime'});
 assert.deepEqual(web,{PATH:'/test',TX_STRATEGY_API_ORIGIN:'https://127.0.0.1:49154'});
 assert.equal(inherited.TX_TEST_BROWSER_ADMIN_DATABASE_URL,'admin');
 assert.throws(()=>browserChildEnv(inherited,{TX_TEST_BROWSER_ADMIN_DATABASE_URL:'admin'},{}),/leaked/);
 assert.throws(()=>browserChildEnv(inherited,{}, {TX_DATABASE_URL:'db'}),/must not reach web/);
});
