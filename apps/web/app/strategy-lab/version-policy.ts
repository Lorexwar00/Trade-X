// Display/evaluation policy only: the API remains authoritative for all writes.
const LEGACY_RULES = new Set(['breakout_20_closes','bull_flag','ma20_reclaim','rsi_bounce','orb']);
export type VersionIdentity = {version_id:string;version_number:number;content_hash:string};
export type VerifiedVersion = VersionIdentity & {strategy_id:string;rule:string;engine_version:string;parameters:Record<string,string>};
function record(value:unknown):Record<string,unknown> {
  if(typeof value!=='object'||value===null||Array.isArray(value))throw new Error('Dati versione non validi.');
  return value as Record<string,unknown>;
}
export function verifiedVersion(raw:unknown,strategyId:string,expected:VersionIdentity):VerifiedVersion {
  const row=record(raw),spec=record(row.spec);
  if(row.strategy_id!==strategyId||row.version_id!==expected.version_id||row.version_number!==expected.version_number||
     row.content_hash!==expected.content_hash||spec.strategy_id!==strategyId||spec.version_id!==expected.version_id||
     spec.version_number!==expected.version_number||spec.content_hash!==expected.content_hash||
     !/^[a-f0-9]{64}$/.test(expected.content_hash)||typeof spec.rule!=='string'||
     typeof spec.engine_version!=='string'||!spec.engine_version.trim())throw new Error('Risposta versione incoerente.');
  const params=record(spec.parameters);
  if(Object.values(params).some(x=>typeof x!=='string'))throw new Error('Parametri versione non validi.');
  return {...expected,strategy_id:strategyId,rule:spec.rule,engine_version:spec.engine_version,
    parameters:Object.fromEntries(Object.entries(params)) as Record<string,string>};
}
export function versionBacktestPolicy(version:VerifiedVersion|null,selectedId:string) {
  if(!version||version.version_id!==selectedId)return {allowed:false,reason:'Seleziona e verifica la versione da collaudare.'};
  if(LEGACY_RULES.has(version.rule))return {allowed:true,reason:''};
  if(version.rule==='quant_l1_residual_v1')return {allowed:false,reason:'Per la versione quantitativa usa il pannello L1 + residuo, non il backtest a candele.'};
  if(version.rule==='filter_pipeline_v2')return {allowed:false,reason:'Pipeline avanzata: usa il pannello dedicato Simulazione avanzata di capitale oppure la prova segnali; niente backtest generico o forward.'};
  if(version.rule==='filter_pipeline_v1')return {allowed:false,reason:'Per questa pipeline usa il pannello Test pipeline con i tuoi dati storici; non il backtest generico.'};
  if(version.rule==='session_orb_v1')return {allowed:false,reason:'ORB ricorrente: usa la simulazione retrospettiva dedicata, non il backtest generico o forward.'};
  return {allowed:false,reason:'La famiglia di questa versione non è supportata da questo modulo.'};
}
export function cloneVersionDraft(version:VerifiedVersion) {
  const engine=LEGACY_RULES.has(version.rule)?'engine-v1':version.rule==='quant_l1_residual_v1'?'quant-research-v1':version.rule==='filter_pipeline_v1'?'filter-pipeline-v1':version.rule==='filter_pipeline_v2'?'filter-pipeline-v2':version.rule==='session_orb_v1'?'session-orb-v1':null;
  if(engine===null)throw new Error('Famiglia versione non supportata.');
  return {rule:version.rule,engineVersion:engine,parameters:JSON.stringify(version.parameters,null,2),reason:'',
    base:{strategy_id:version.strategy_id,version_id:version.version_id,version_number:version.version_number,content_hash:version.content_hash,engine_version:version.engine_version}};
}

/** Match every returned portfolio leg to the exact selected immutable IDs/hash. */
export function verifyPortfolioVersions(manifest:unknown,legs:Record<string,unknown>[],hashes:Record<string,string>):void {
 const result=record(manifest),actual=result.versions;
 if(!Array.isArray(actual)||actual.length!==legs.length||new Set(actual.map(x=>record(x).strategy_id)).size!==legs.length||actual.some(x=>{const v=record(x);return !legs.some(l=>l.strategy_id===v.strategy_id&&l.version_id===v.version_id&&typeof l.version_id==='string'&&typeof hashes[l.version_id]==='string'&&hashes[l.version_id]===v.version_hash);}))throw new Error('Versioni del portfolio non corrispondenti.');
}
