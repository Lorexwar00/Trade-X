import test from 'node:test';
import assert from 'node:assert/strict';
import {DEFAULT_WORKSPACE_AREA,WORKSPACE_AREAS,workspacePanelVisible,needsQuantStatus,areaAfterSavedRun} from '../app/strategy-lab/workspace-navigation.ts';
const panels=['strategies','sources','guided','technical-backtest','results','advanced'];
const visible=area=>panels.filter(panel=>workspacePanelVisible(area,panel));
test('default shows strategies only and exactly four primary destinations',()=>{
 assert.equal(DEFAULT_WORKSPACE_AREA,'strategies');
 assert.deepEqual(WORKSPACE_AREAS.map(x=>x.id),['strategies','data','backtest','results']);
 assert.deepEqual(visible(DEFAULT_WORKSPACE_AREA),['strategies']);
});
test('data and backtest share the same validated wizard without mounting advanced panels',()=>{
 assert.deepEqual(visible('data'),['sources','guided']);
 assert.deepEqual(visible('backtest'),['guided','technical-backtest']);
 assert.deepEqual(visible('results'),['results']);
 for(const {id} of WORKSPACE_AREAS)assert.equal(workspacePanelVisible(id,'advanced'),false);
});
test('deliberate complete view preserves every historical workspace panel',()=>{
 assert.deepEqual(visible('advanced'),panels);
});
test('quantitative status requested only for deliberate advanced view with selected strategy and no status',()=>{
 for(const area of WORKSPACE_AREAS.map(x=>x.id)) assert.equal(needsQuantStatus(area,true,false),false);
 assert.equal(needsQuantStatus('advanced',false,false),false);
 assert.equal(needsQuantStatus('advanced',true,true),false);
 assert.equal(needsQuantStatus('advanced',true,false),true);
});
test('saved run opens results in essential mode and respects complete view',()=>{
 for(const {id} of WORKSPACE_AREAS) assert.equal(areaAfterSavedRun(id),'results');
 assert.equal(areaAfterSavedRun('advanced'),'advanced');
});
