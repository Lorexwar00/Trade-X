// Presentation model only. The server parser, linter and evaluator stay authoritative.
import type {AdvancedCatalog} from './advanced-builder-model';
const ADVANCED_RULE='filter_pipeline_v2',ADVANCED_ENGINE='filter-pipeline-v2';
export const PIPELINE_RULE='filter_pipeline_v1';
export const SESSION_ORB_RULE='session_orb_v1',SESSION_ORB_ENGINE='session-orb-v1';
export const SESSION_ORB_KEYS=['symbol','bar_minutes','timezone','range_start','range_end','max_entries_per_day','exit_after_bars','direction'];
export const SESSION_ORB_DEFAULTS={symbol:'NQ',bar_minutes:'5',timezone:'America/Chicago',range_start:'08:30',range_end:'09:00',max_entries_per_day:'1',exit_after_bars:'5',direction:'long'};
export const SESSION_COLUMNS=['trading_date','open','close'] as const;
export const SESSION_ORB_BAR_COLUMNS=['symbol','start','end','available_at','open','high','low','close'] as const;
export function validateSessionOrb(p:Record<string,unknown>):string {
 if(!exact(p,SESSION_ORB_KEYS)||Object.values(p).some(x=>typeof x!=='string'))return 'Parametri ORB incompleti.';
 const v=p as Record<string,string>;
 if(!SYMBOL.test(v.symbol)||v.direction!=='long')return 'Indica un simbolo e mantieni la direzione long.';
 if(!/^[A-Za-z0-9_+/-]{1,64}$/.test(v.timezone))return 'Indica un fuso IANA valido.';
 try{new Intl.DateTimeFormat('it-IT',{timeZone:v.timezone});}catch{return 'Fuso IANA non riconosciuto.';}
 const time=/^(?:[01][0-9]|2[0-3]):[0-5][0-9]$/,minute=(s:string)=>Number(s.slice(0,2))*60+Number(s.slice(3)),m=Number(v.bar_minutes);
 const a=minute(v.range_start),b=minute(v.range_end);
 if(!['1','5','15','30','60'].includes(v.bar_minutes)||!time.test(v.range_start)||!time.test(v.range_end)||b<=a||b-a>480||a%m||b%m)return 'Il range locale deve essere crescente, allineato al timeframe e di massimo 8 ore.';
 if(!/^[1-4]$/.test(v.max_entries_per_day)||! /^(?:[1-9]|[1-5][0-9]|6[0-4])$/.test(v.exit_after_bars))return 'Imposta 1–4 ingressi per giornata e 1–64 barre di uscita.';
 return '';
}

export type Obj=Record<string,unknown>;
export type Metric={unit:string;threshold_min:string;threshold_max:string;requires_volume:boolean;minimum_closed_bars:string};
export type SimulationField={group:string;key:string;label:string;unit:string;min:string;max:string;exclusive_min:boolean};
export type Simulation={schema:string;market:string;entry_timing:string;trade_spec:Record<string,string>;execution_policy:Record<string,string>;cost_model:Record<string,string>};
export type PipelineCatalog={schema:string;interval_seconds:number[];max_stages:number;max_filters_per_stage:number;period_min:number;period_max:number;group_modes:string[];operators:string[];metrics:Record<string,Metric>;execution_mode:string;simulation_schema:string;simulation_defaults:Simulation;simulation_fields:SimulationField[];templates:{id:string;label:string;pipeline:Obj}[]};
export type Family={rule:string;family:string;label:string;engine_version:string;defaults?:Record<string,string>;required_parameters:string[];optional_parameters:string[];pipeline_catalog?:PipelineCatalog;advanced_catalog?:AdvancedCatalog};
export type DraftFilter={id:string;enabled:boolean;metric:string;period:string;operator:string;threshold:string;upper:string};
export type DraftStage={id:string;enabled:boolean;mode:string;filters:DraftFilter[]};
export type PipelineDraft={symbol:string;interval:string;stages:DraftStage[];simulation:Simulation};
const DEC=/^-?(?:0|[1-9][0-9]{0,13})(?:\.[0-9]{1,12})?$/;
const SYMBOL=/^[A-Z0-9][A-Z0-9._:/-]{0,31}$/;
const MARKET=/^[A-Z0-9][A-Z0-9._:-]{0,31}$/;
const COST=/^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$/;
const HASH=/^[a-f0-9]{64}$/;
const fail=(msg:string):never=>{throw new Error(msg)};
function record(v:unknown):Obj{if(typeof v!=='object'||v===null||Array.isArray(v))return fail('Documento non valido.');return v as Obj;}
function texts(v:unknown):v is string[]{return Array.isArray(v)&&v.every(x=>typeof x==='string');}
function exact(v:Obj,keys:string[]){return Object.keys(v).length===keys.length&&keys.every(k=>Object.hasOwn(v,k));}
function text(v:unknown){if(typeof v!=='string')return fail('Campo testuale non valido.');return v;}
function dec(v:string){if(!DEC.test(v))return fail('Usa un numero decimale con punto, senza esponenti (max 12 decimali).');const [whole,fraction='']=v.replace(/^-/,'').split('.');const value=BigInt(whole)*10n**12n+BigInt(fraction.padEnd(12,'0'));return v.startsWith('-')?-value:value;}
function bound(v:string,lo:string,hi:string,exclusive=false){try{const n=dec(v),a=dec(lo),b=dec(hi);return (exclusive?n>a:n>=a)&&n<=b;}catch{return false;}}
function copy<T>(x:T):T{return JSON.parse(JSON.stringify(x)) as T;}
export function readFamilies(raw:unknown):Family[]{
  const doc=record(raw);if(doc.catalog_schema!=='strategy-catalog-v1'||doc.simulation_only!==true||doc.order_execution!==false||!Array.isArray(doc.families)||doc.families.length>16)return fail('Catalogo server non compatibile.');
  const families=doc.families.map(x=>{const f=record(x);if(typeof f.rule!=='string'||typeof f.family!=='string'||typeof f.label!=='string'||typeof f.engine_version!=='string'||!texts(f.required_parameters)||!texts(f.optional_parameters)||f.engine_field_editable!==false)return fail('Catalogo regole incoerente.');return f as unknown as Family;});
  if(new Set(families.map(x=>x.rule)).size!==families.length)return fail('Catalogo duplicato.');
  const c=families.find(x=>x.rule===PIPELINE_RULE)?.pipeline_catalog;
  if(c){if(c.schema!=='filter-pipeline-v1'||c.execution_mode!=='same_closed_decision'||c.simulation_schema!=='filter-simulation-v1'||!Array.isArray(c.interval_seconds)||!c.interval_seconds.every(n=>[60,300,900,3600].includes(n))||!Number.isInteger(c.max_stages)||c.max_stages<1||c.max_stages>6||!Number.isInteger(c.max_filters_per_stage)||c.max_filters_per_stage<1||c.max_filters_per_stage>4||!Number.isInteger(c.period_min)||!Number.isInteger(c.period_max)||c.period_min<2||c.period_max>200||c.period_min>c.period_max||!texts(c.operators)||!texts(c.group_modes)||!Array.isArray(c.templates)||!Array.isArray(c.simulation_fields)||!c.metrics||!c.simulation_defaults)return fail('Catalogo pipeline incoerente.');}
  const advanced=families.find(x=>x.rule===ADVANCED_RULE);if(advanced){if(advanced.engine_version!==ADVANCED_ENGINE||advanced.advanced_catalog?.schema!==ADVANCED_ENGINE)return fail('Catalogo avanzato incoerente.');}
  const orb=families.find(x=>x.rule===SESSION_ORB_RULE);if(orb&&(orb.engine_version!==SESSION_ORB_ENGINE||!orb.defaults||validateSessionOrb(orb.defaults)||orb.required_parameters.length!==SESSION_ORB_KEYS.length||SESSION_ORB_KEYS.some(k=>!orb.required_parameters.includes(k))||orb.optional_parameters.length))return fail('Catalogo ORB incoerente.');
  return families;
}
export function newFilter(c:PipelineCatalog,seed:string=crypto.randomUUID()):DraftFilter{const metric=Object.keys(c.metrics)[0];if(!metric)return fail('Catalogo indicatori vuoto.');return {id:seed,enabled:true,metric,period:String(Math.min(20,c.period_max)),operator:c.operators.includes('gt')?'gt':c.operators[0],threshold:'0',upper:''};}
export function newStage(c:PipelineCatalog,seed:string=crypto.randomUUID()):DraftStage{return {id:seed,enabled:true,mode:'all',filters:[newFilter(c,seed+'-filter')]};}
export function hydratePipeline(parameters:Record<string,string>,c:PipelineCatalog):PipelineDraft{
  if(!exact(parameters,['pipeline','simulation']))return fail('Parametri pipeline incompatibili.');
  const p=record(JSON.parse(parameters.pipeline)),s=record(JSON.parse(parameters.simulation));
  if(!exact(p,['schema','symbol','interval_seconds','stages'])||p.schema!==c.schema||!Array.isArray(p.stages)||!exact(s,['schema','market','entry_timing','trade_spec','execution_policy','cost_model'])||s.schema!==c.simulation_schema||s.entry_timing!=='next_open')return fail('Versione pipeline non compatibile.');
  const stages=p.stages.map((raw,i)=>{const a=record(raw);if(!exact(a,['mode','filters'])||!Array.isArray(a.filters))return fail('Stadio non valido.');return {id:`stage-${i}`,enabled:true,mode:text(a.mode),filters:a.filters.map((raw,j)=>{const f=record(raw),keys=['metric','period','operator','threshold'];if(f.operator==='between')keys.push('upper');if(!exact(f,keys)||typeof f.period!=='number'||!Number.isInteger(f.period))return fail('Filtro non valido.');return {id:`stage-${i}-filter-${j}`,enabled:true,metric:text(f.metric),period:String(f.period),operator:text(f.operator),threshold:text(f.threshold),upper:f.operator==='between'?text(f.upper):''};})};});
  const d={symbol:text(p.symbol),interval:String(p.interval_seconds),stages,simulation:s as unknown as Simulation};const errors=validateDraft(d,c);if(Object.keys(errors).length)return fail('Specifica immutabile incompatibile con il catalogo corrente.');return d;
}
export function templateDraft(c:PipelineCatalog,templateId?:string):PipelineDraft{
  const t=templateId?c.templates.find(x=>x.id===templateId):c.templates[0];if(!t)return fail('Modello non disponibile.');return hydratePipeline({pipeline:JSON.stringify(t.pipeline),simulation:JSON.stringify(c.simulation_defaults)},c);
}
export function validateDraft(d:PipelineDraft,c:PipelineCatalog):Record<string,string>{
  const e:Record<string,string>={};if(!SYMBOL.test(d.symbol))e.symbol='Simbolo maiuscolo, da 1 a 32 caratteri.';
  if(!c.interval_seconds.some(n=>String(n)===d.interval))e.interval='Intervallo non supportato.';
  const active=d.stages.filter(s=>s.enabled);if(!active.length||d.stages.length>c.max_stages)e.stages=`Attiva almeno uno stadio (massimo ${c.max_stages}).`;
  for(const s of active){if(!c.group_modes.includes(s.mode))e[s.id]='Gruppo non supportato.';const fs=s.filters.filter(f=>f.enabled);if(!fs.length||s.filters.length>c.max_filters_per_stage)e[s.id]=`Attiva almeno un filtro (massimo ${c.max_filters_per_stage}).`;
    for(const f of fs){const m=c.metrics[f.metric];if(!m){e[f.id+'.metric']='Indicatore non supportato.';continue;}if(!/^[1-9][0-9]*$/.test(f.period)||Number(f.period)<c.period_min||Number(f.period)>c.period_max)e[f.id+'.period']=`Intero da ${c.period_min} a ${c.period_max}.`;if(!c.operators.includes(f.operator))e[f.id+'.operator']='Operatore non supportato.';
      if(!bound(f.threshold,m.threshold_min,m.threshold_max))e[f.id+'.threshold']=`Da ${m.threshold_min} a ${m.threshold_max} ${m.unit}; max 12 decimali.`;
      if(f.operator==='between'&&(!bound(f.upper,m.threshold_min,m.threshold_max)||e[f.id+'.threshold']||dec(f.upper)<=dec(f.threshold)))e[f.id+'.upper']='Limite superiore valido e maggiore di quello inferiore.';
    }
  }
  const p=d.simulation;if(!exact(record(p),['schema','market','entry_timing','trade_spec','execution_policy','cost_model'])||p.schema!==c.simulation_schema||p.entry_timing!=='next_open')e.simulation='Assunzioni non supportate.';
  if(!MARKET.test(p.market))e.market='Codice mercato maiuscolo, max 32 caratteri.';
  if(!exact(record(p.trade_spec),['direction','quantity','stop_distance','target_distance'])||!['long','short'].includes(p.trade_spec.direction))e.direction='Direzione o parametri non supportati.';
  if(!exact(record(p.execution_policy),['spread_bps','max_volume_participation','max_entry_gap_bps','open_fill_assumption'])||p.execution_policy.open_fill_assumption!=='quantity_fully_filled')e.simulation='Assunzione di esecuzione non supportata.';
  if(!exact(record(p.cost_model),['version','buy_slippage_bps','sell_slippage_bps','commission_per_unit','commission_bps'])||!COST.test(p.cost_model.version))e.cost_version='Versione costi non valida.';
  for(const f of c.simulation_fields){const group=record(p[f.group as keyof Simulation]);const v=group[f.key];if(typeof v!=='string'||!bound(v,f.min,f.max,f.exclusive_min))e[f.group+'.'+f.key]=`${f.exclusive_min?'Maggiore di':'Da'} ${f.min} a ${f.max} (${f.unit}).`;}
  return e;
}
export function compileDraft(d:PipelineDraft,c:PipelineCatalog):Record<string,string>{
  const errs=validateDraft(d,c);if(Object.keys(errs).length)return fail('Correggi i campi evidenziati.');
  return {pipeline:JSON.stringify({schema:c.schema,symbol:d.symbol,interval_seconds:Number(d.interval),stages:d.stages.filter(s=>s.enabled).map(s=>({mode:s.mode,filters:s.filters.filter(f=>f.enabled).map(f=>({metric:f.metric,period:Number(f.period),operator:f.operator,threshold:f.threshold,...(f.operator==='between'?{upper:f.upper}:{})}))}))}),simulation:JSON.stringify(d.simulation)};
}
export function move<T>(items:readonly T[],from:number,to:number):T[]{if(from<0||to<0||from>=items.length||to>=items.length||from===to)return [...items];const a=[...items];const [v]=a.splice(from,1);a.splice(to,0,v);return a;}
export function updateSimulation(d:PipelineDraft,group:string,key:string,value:string):PipelineDraft{const simulation=copy(d.simulation);const fields=record(simulation[group as keyof Simulation]);if(!Object.hasOwn(fields,key))return fail('Campo non supportato.');fields[key]=value;return {...d,simulation};}
export type ExportSpec={schema:'tradex-strategy-spec-v1';rule:string;engine_version:string;parameters:Record<string,string>;semantic_hash:string;origin_content_hash:string|null;licence:'caller-owned-configuration-only';};
export function readExport(textValue:string):ExportSpec{if(new TextEncoder().encode(textValue).length>65536)return fail('File configurazione troppo grande.');const raw=record(JSON.parse(textValue));if(!exact(raw,['schema','rule','engine_version','parameters','semantic_hash','origin_content_hash','licence'])||raw.schema!=='tradex-strategy-spec-v1'||typeof raw.rule!=='string'||![PIPELINE_RULE,ADVANCED_RULE,SESSION_ORB_RULE].includes(raw.rule)||raw.engine_version!==(raw.rule===SESSION_ORB_RULE?SESSION_ORB_ENGINE:raw.rule===ADVANCED_RULE?ADVANCED_ENGINE:'filter-pipeline-v1')||raw.licence!=='caller-owned-configuration-only'||typeof raw.semantic_hash!=='string'||!HASH.test(raw.semantic_hash)||(raw.origin_content_hash!==null&&(typeof raw.origin_content_hash!=='string'||!HASH.test(raw.origin_content_hash))))return fail('File configurazione incompatibile.');const params=record(raw.parameters);if((raw.rule===SESSION_ORB_RULE?Boolean(validateSessionOrb(params)):!exact(params,['pipeline','simulation']))||Object.values(params).some(x=>typeof x!=='string'))return fail('Parametri configurazione non validi.');return raw as unknown as ExportSpec;}
export function makeExport(parameters:Record<string,string>,semantic_hash:string,origin_content_hash:string|null,rule:string=PIPELINE_RULE):ExportSpec{
  if(!HASH.test(semantic_hash)||origin_content_hash!==null&&!HASH.test(origin_content_hash)||![PIPELINE_RULE,ADVANCED_RULE,SESSION_ORB_RULE].includes(rule)||(rule===SESSION_ORB_RULE&&validateSessionOrb(parameters)))return fail('Impronta o famiglia non valida.');return {schema:'tradex-strategy-spec-v1',rule,engine_version:rule===SESSION_ORB_RULE?SESSION_ORB_ENGINE:rule===ADVANCED_RULE?ADVANCED_ENGINE:'filter-pipeline-v1',parameters:copy(parameters),semantic_hash,origin_content_hash,licence:'caller-owned-configuration-only'};
}
