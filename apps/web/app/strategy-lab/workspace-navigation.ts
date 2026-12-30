export type WorkspaceArea = 'strategies'|'data'|'backtest'|'results'|'advanced'|'manual'|'alerts';
export const DEFAULT_WORKSPACE_AREA:WorkspaceArea='strategies';
export const WORKSPACE_AREAS: ReadonlyArray<{id:Exclude<WorkspaceArea,'advanced'|'manual'|'alerts'>;label:string}> = [
  {id:'strategies',label:'1. Strategie'},
  {id:'data',label:'2. Dati'},
  {id:'backtest',label:'3. Backtest'},
  {id:'results',label:'4. Risultati'},
];
export type WorkspacePanel = 'strategies'|'sources'|'guided'|'technical-backtest'|'results'|'advanced';
export function workspacePanelVisible(area:WorkspaceArea,panel:WorkspacePanel):boolean {
  if(area==='advanced')return true;
  switch(panel){
    case 'strategies':return area==='strategies';
    case 'sources':return area==='data';
    case 'guided':return area==='data'||area==='backtest';
    case 'technical-backtest':return area==='backtest';
    case 'results':return area==='results';
    case 'advanced':return false;
  }
}
export function needsQuantStatus(area:WorkspaceArea,hasSelected:boolean,hasStatus:boolean):boolean {
  return area==='advanced'&&hasSelected&&!hasStatus;
}
export function areaAfterSavedRun(area:WorkspaceArea):WorkspaceArea {
  return area==='advanced'?'advanced':'results';
}
