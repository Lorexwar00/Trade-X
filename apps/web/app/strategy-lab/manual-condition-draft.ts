/** Draft schema only. No persisted strategy or executable API accepts this yet. */
export const MANUAL_DRAFT_SCHEMA='manual-filter-draft-v1' as const;
export const MANUAL_DRAFT_BLOCK='Filtri manuali in bozza: salvataggio, anteprima e backtest bloccati fino al collegamento verificato degli strumenti manuali.';
export type ManualConditionDraft={schema:typeof MANUAL_DRAFT_SCHEMA;id:string;source:string;instrument:string;fieldSchema:string;field:string;fieldType:'decimal';unit:string;selector:'current'|'previous'|'delta';operator:'gt'|'ge'|'lt'|'le'|'eq'|'ne';threshold:string;maxAgeSeconds:number};
export function newManualCondition(id=crypto.randomUUID()):ManualConditionDraft{return {schema:MANUAL_DRAFT_SCHEMA,id,source:'',instrument:'',fieldSchema:'',field:'',fieldType:'decimal',unit:'',selector:'current',operator:'gt',threshold:'0',maxAgeSeconds:604800};}
type StageLike={manualConditions?:ManualConditionDraft[]};
export function hasManualDraft(draft:{stages:readonly StageLike[]}|null):boolean{return Boolean(draft?.stages.some(s=>s.manualConditions!==undefined&&(!Array.isArray(s.manualConditions)||s.manualConditions.length>0)));}
export function requireManualDraftInactive(draft:{stages:readonly StageLike[]}|null):void{if(hasManualDraft(draft))throw Error(MANUAL_DRAFT_BLOCK);}
const ident=(v:unknown)=>typeof v==='string'&&v.length<=128&&Boolean(v.trim())&&!/[\x00-\x1f]/.test(v);
export function manualConditionErrors(c:ManualConditionDraft):Record<string,string>{
 const errors:Record<string,string>={};
 for(const k of ['source','instrument','fieldSchema','field','unit'] as const)if(!ident(c[k]))errors[k]='Identità obbligatoria (max 128 caratteri).';
 if(c.schema!==MANUAL_DRAFT_SCHEMA||c.fieldType!=='decimal'||!['current','previous','delta'].includes(c.selector)||!['gt','ge','lt','le','eq','ne'].includes(c.operator))errors.condition='Tipo o operatore non supportato.';
 if(typeof c.threshold!=='string'||! /^-?(?:0|[1-9][0-9]{0,18})(?:\.[0-9]{1,12})?$/.test(c.threshold))errors.threshold='Decimale esatto, max 19 cifre intere e 12 decimali.';
 if(!Number.isSafeInteger(c.maxAgeSeconds)||c.maxAgeSeconds<1||c.maxAgeSeconds>366*86400)errors.maxAgeSeconds='Età massima tra 1 secondo e 366 giorni.';
 return errors;
}
/** Use before changing any selection state. A blocked navigation never invokes its transition. */
export function manualNavigationTransition<T>(blocked:boolean,transition:()=>T):T{
 if(blocked)throw Error(MANUAL_DRAFT_BLOCK);
 return transition();
}
