/** A verified version can be displayed even when its schema is no longer editable.
 * This module never migrates or rewrites stored parameters.
 */
export type HistoricalVersion = {
  strategy_id:string; version_id:string; version_number:number; content_hash:string;
  rule:string; engine_version:string; parameters:Record<string,string>
};
type CatalogFamily = {
  rule:string; engine_version:string; required_parameters:string[]; optional_parameters:string[]
};
export type HistoricalFallback = {
  reason:string; version:HistoricalVersion
};
export function versionCompatibility(
  source:HistoricalVersion, family:CatalogFamily|undefined, hydrate:()=>void
):HistoricalFallback|null {
  const snapshot=()=>({...source,parameters:{...source.parameters}});
  const fallback=(reason:string)=>({reason,version:snapshot()});
  if(!family||family.rule!==source.rule)return fallback('Famiglia storica non supportata.');
  if(family.engine_version!==source.engine_version)return fallback('Motore storico diverso dal catalogo corrente.');
  const known=new Set([...family.required_parameters,...family.optional_parameters]);
  const unknown=Object.keys(source.parameters).filter(k=>!known.has(k));
  if(unknown.length)return fallback('Parametri storici non supportati: '+unknown.join(', '));
  if(family.required_parameters.some(k=>!Object.hasOwn(source.parameters,k)))return fallback('Parametri storici obbligatori mancanti.');
  try{hydrate();return null;}catch(e){
    return fallback(e instanceof Error?e.message:'Configurazione storica incompatibile.');
  }
}

export type VersionSelection =
  | {kind:'idle'|'loading'|'ready'}
  | {kind:'error';reason:string}
  | {kind:'readonly';fallback:HistoricalFallback};

export function versionSelectionBlocked(state:VersionSelection):boolean {
  return state.kind!=='idle'&&state.kind!=='ready';
}

/** Keep strategy metadata usable. Everything else with a payload stays blocked
 * until selection resolves or the user explicitly leaves it.
 */
export function versionPayloadAllowed(state:VersionSelection,path:string,root:string,selectedId:string|null):boolean {
  return !versionSelectionBlocked(state) ||
    (state.kind!=='loading' && selectedId!==null &&
      (path===root+'/'+selectedId+'/rename'||path===root+'/'+selectedId+'/archive'));
}

export async function resolveVersionSelection<T extends HistoricalVersion>(
  readVerified:()=>Promise<T>, family:(v:T)=>CatalogFamily|undefined, hydrate:(v:T)=>void
):Promise<{state:VersionSelection;version:T|null}> {
  try {
    const v=await readVerified();
    const fallback=versionCompatibility(v,family(v),()=>hydrate(v));
    return fallback?{state:{kind:'readonly',fallback},version:null}:{state:{kind:'ready'},version:v};
  } catch {
    return {state:{kind:'error',reason:'Impossibile leggere o verificare la versione selezionata.'},version:null};
  }
}
