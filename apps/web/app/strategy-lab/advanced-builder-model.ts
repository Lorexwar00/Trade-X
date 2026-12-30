// Presentation model for advanced v2. Server lint/evaluator remain authoritative.
import {hasManualDraft,requireManualDraftInactive,MANUAL_DRAFT_BLOCK,type ManualConditionDraft} from './manual-condition-draft.ts';
import type {Simulation,SimulationField,Obj} from './builder-model';
export const ADVANCED_RULE='filter_pipeline_v2';export const ADVANCED_ENGINE='filter-pipeline-v2';
export type IndicatorDoc={metric:string;period:number;slow_period?:number;signal_period?:number;multiplier?:string;max_age_seconds?:number;benchmark_stream?:string};
export type WorkflowPolicy={family:'event'|'macd'|'oscillator'|'range'|'level';threshold:string[];series:string[];previous_event:string[];values?:Record<string,number[]>};
export type MetricDoc={workflow_policy?:WorkflowPolicy;workflow_v1?:boolean;unit:string;formula:string;formula_version:string;period_min:number;period_max:number;parameters:string[];input_fields:string[];defaults:IndicatorDoc;recursive:boolean;available_without_feed:boolean};
export type StreamDoc={id:string;symbol:string;mic:string;feed:string;currency:string;interval_seconds:number;bar_mode:'fixed'|'session_day'};
export type RefDoc={stream:string;indicator:IndicatorDoc};
export type RightDoc={kind:'threshold';value:string;upper?:string}|{kind:'series'|'previous_event';ref:RefDoc};
export type FilterDraft={id:string;enabled:boolean;left:RefDoc;operator:string;right:RightDoc;negate:boolean};
export type GroupDraft={mode:string;k?:number;filters:FilterDraft[]};
export type StageDraft={id:string;enabled:boolean;manualConditions?:ManualConditionDraft[];group:GroupDraft;transition:string;repeat:number;window_bars:number;kind:string;max_elapsed_minutes:number|null};
export type AdvancedDraft={primary:string;streams:StreamDoc[];mode:'same_close'|'then'|'workflow_v1';stages:StageDraft[];reset:GroupDraft|null;simulation:Simulation};
export type AdvancedCatalog={workflowOnly?:boolean;schema:string;engine_version:string;metrics:Record<string,MetricDoc>;gated_research:Record<string,{available:boolean;reason:string;engine?:string}>;interval_seconds:number[];bar_modes:string[];modes:string[];operators:string[];group_modes:string[];right_kinds:string[];transitions:string[];stage_kinds:string[];max_streams:number;max_stages:number;max_filters_per_stage:number;max_repeat:number;max_window:number;max_elapsed_minutes:number;simulation_schema:string;simulation_defaults:Simulation;simulation_fields:SimulationField[];templates:{id:string;label:string;pipeline:Obj}[];capital_backtest_available:boolean;capital_simulation_available?:boolean;forward_available:boolean};
const fail=(s:string):never=>{throw new Error(s)};const record=(v:unknown):Obj=>v!==null&&typeof v==='object'&&!Array.isArray(v)?v as Obj:fail('Documento avanzato non valido.');
const exact=(v:Obj,k:readonly string[])=>Object.keys(v).length===k.length&&k.every(x=>Object.hasOwn(v,x));
const copy=<T>(v:T):T=>JSON.parse(JSON.stringify(v)) as T;
const DEC=/^-?(?:0|[1-9][0-9]{0,13})(?:\.[0-9]{1,12})?$/;const TOKEN=/^[A-Za-z0-9][A-Za-z0-9._:-]{0,31}$/;const MARKET=/^[A-Z0-9][A-Z0-9._:-]{0,31}$/;const ID=/^[a-z][a-z0-9_]{0,15}$/;const SYMBOL=/^[A-Z0-9][A-Z0-9._:/-]{0,31}$/;
const integer=(n:number,a:number,b:number)=>Number.isInteger(n)&&n>=a&&n<=b;
function fixed(v:string){if(typeof v!=='string'||!DEC.test(v))return fail('Numero decimale non valido.');const [w,f='']=v.replace(/^-/,'').split('.');const n=BigInt(w)*10n**12n+BigInt(f.padEnd(12,'0'));return v.startsWith('-')?-n:n;}
function bound(v:string,lo:string,hi:string,exclusive=false){try{const x=fixed(v),a=fixed(lo),b=fixed(hi);return (exclusive?x>a:x>=a)&&x<=b;}catch{return false;}}
export function readAdvancedCatalog(raw:unknown):AdvancedCatalog{
 const o=record(raw),c=o as unknown as AdvancedCatalog;
 if(c.schema!==ADVANCED_ENGINE||c.engine_version!==ADVANCED_ENGINE||c.capital_backtest_available!==false||c.forward_available!==false||!Array.isArray(c.interval_seconds)||!c.interval_seconds.every(n=>[60,300,900,1800,3600,14400,86400].includes(n))||!Array.isArray(c.bar_modes)||!c.bar_modes.includes('session_day')||!Array.isArray(c.templates)||!Array.isArray(c.simulation_fields)||!c.simulation_defaults||!integer(c.max_streams,1,8)||!integer(c.max_stages,1,6)||!integer(c.max_filters_per_stage,1,4)||!integer(c.max_repeat,1,16)||!integer(c.max_window,1,32)||!integer(c.max_elapsed_minutes,1,1440))return fail('Catalogo avanzato incoerente.');
 for(const a of [c.modes,c.operators,c.group_modes,c.right_kinds,c.transitions,c.stage_kinds])if(!Array.isArray(a)||!a.every(x=>typeof x==='string'))return fail('Catalogo avanzato incompleto.');
 for(const [key,rawMetric] of Object.entries(record(c.metrics))){const m=record(rawMetric) as unknown as MetricDoc;if(typeof m.unit!=='string'||typeof m.formula!=='string'||!integer(m.period_min,1,200)||!integer(m.period_max,m.period_min,200)||!Array.isArray(m.parameters)||!m.parameters.every(x=>['slow_period','signal_period','multiplier','max_age_seconds','benchmark_stream'].includes(x))||!Array.isArray(m.input_fields)||!m.defaults||m.defaults.metric!==key)return fail('Indicatore non compatibile.');}
 return c;
}
function checkOperand(a:Obj){
 const right=record(a.right);
 if(typeof a.operator!=='string'||!['threshold','series','previous_event'].includes(String(right.kind))||typeof right.kind!=='string')fail('Operando non valido.');
 if(right.kind==='threshold'){
  if(!exact(right,['kind','value',...(a.operator==='between'?['upper']:[])]))fail('Soglia non valida.');
 }else if(!exact(right,['kind','ref']))fail('Serie non valida.');
 for(const raw of [a.left,...(right.kind==='threshold'?[]:[right.ref])]){
  const r=record(raw);
  if(!exact(r,['stream','indicator'])||typeof r.stream!=='string'||typeof record(r.indicator).metric!=='string')fail('Riferimento non valido.');
 }
}
function hydrateGroup(raw:unknown,seed:string):GroupDraft {const g=record(raw);if(typeof g.mode!=='string'||g.mode==='k_of_n'&&typeof g.k!=='number'||!Array.isArray(g.filters)||!exact(g,['mode','filters',...(g.mode==='k_of_n'?['k']:[])]))return fail('Gruppo non compatibile.');return {mode:String(g.mode),...(g.mode==='k_of_n'?{k:Number(g.k)}:{}),filters:g.filters.map((f,i)=>{const a=record(f);checkOperand(a);if(!exact(a,['left','operator','right','negate'])||typeof a.negate!=='boolean')return fail('Filtro non compatibile.');return {id:`${seed}-f${i}`,enabled:true,left:copy(a.left) as RefDoc,operator:String(a.operator),right:copy(a.right) as RightDoc,negate:a.negate};})};}
export function hydrateAdvanced(parameters:Record<string,string>,c:AdvancedCatalog):AdvancedDraft{
 readAdvancedCatalog(c);if(!exact(parameters,['pipeline','simulation']))return fail('Parametri avanzati incompatibili.');const p=record(JSON.parse(parameters.pipeline));if(typeof p.primary!=='string'||typeof p.mode!=='string'||!exact(p,['schema','primary','streams','mode','stages','reset'])||p.schema!==ADVANCED_ENGINE||!Array.isArray(p.streams)||!Array.isArray(p.stages))return fail('Specifica avanzata incompatibile.');
 const d:AdvancedDraft={primary:String(p.primary),mode:p.mode as AdvancedDraft['mode'],streams:copy(p.streams) as StreamDoc[],reset:p.reset===null?null:hydrateGroup(p.reset,'reset'),simulation:JSON.parse(parameters.simulation) as Simulation,stages:p.stages.map((s,i)=>{const a=record(s);if(typeof a.transition!=='string'||typeof a.kind!=='string'||typeof a.repeat!=='number'||typeof a.window_bars!=='number'||(a.max_elapsed_minutes!==null&&typeof a.max_elapsed_minutes!=='number')||!exact(a,['group','transition','repeat','window_bars','kind','max_elapsed_minutes']))return fail('Stadio non compatibile.');return {id:`s${i}`,enabled:true,group:hydrateGroup(a.group,`s${i}`),transition:String(a.transition),repeat:Number(a.repeat),window_bars:Number(a.window_bars),kind:String(a.kind),max_elapsed_minutes:a.max_elapsed_minutes===null?null:Number(a.max_elapsed_minutes)};})};
 if(Object.keys(validateAdvanced(d,c)).length)return fail('Specifica avanzata immutabile incompatibile con il catalogo.');return d;
}
export function advancedTemplate(c:AdvancedCatalog,id?:string):AdvancedDraft{readAdvancedCatalog(c);const x=id?c.templates.find(t=>t.id===id):c.templates[0];if(!x)return fail('Modello avanzato non disponibile.');return hydrateAdvanced({pipeline:JSON.stringify(x.pipeline),simulation:JSON.stringify(c.simulation_defaults)},c);}
export function newAdvancedFilter(c:AdvancedCatalog,stream:string,id=crypto.randomUUID()):FilterDraft{const k=c.metrics.close?'close':Object.keys(c.metrics)[0];return {id,enabled:true,left:{stream,indicator:copy(c.metrics[k].defaults)},operator:'gt',right:{kind:'threshold',value:'0'},negate:false};}
export function newAdvancedGroup(c:AdvancedCatalog,stream:string):GroupDraft{return {mode:'all',filters:[newAdvancedFilter(c,stream)]};}
export function newAdvancedStage(c:AdvancedCatalog,stream:string):StageDraft{return {id:crypto.randomUUID(),enabled:true,group:newAdvancedGroup(c,stream),transition:'start',repeat:1,window_bars:1,kind:'positive',max_elapsed_minutes:null};}
export function changeAdvancedMode(d:AdvancedDraft,mode:AdvancedDraft['mode']):AdvancedDraft{return alignStages({...d,mode,reset:mode==='same_close'?null:d.reset});}
export function alignStages(d:AdvancedDraft):AdvancedDraft {let active=0;return {...d,stages:d.stages.map(s=>{if(d.mode==='same_close')return {...s,transition:'start',repeat:1,window_bars:1,kind:'positive',max_elapsed_minutes:null};if(!s.enabled)return s;const first=active++===0;return first?{...s,transition:'start',window_bars:s.repeat,max_elapsed_minutes:null}:s.transition==='start'?{...s,transition:'strict_next',window_bars:s.repeat}:s;})};}
export function selectPrimary(d:AdvancedDraft,primary:string):AdvancedDraft {const s=d.streams.find(x=>x.id===primary);return s?{...d,primary,simulation:{...d.simulation,market:s.mic}}:d;}
export function validateAdvanced(d:AdvancedDraft,c:AdvancedCatalog):Record<string,string>{
 const e:Record<string,string>={};if(hasManualDraft(d))e.manualDraft=MANUAL_DRAFT_BLOCK;const streams=new Map(d.streams.map(s=>[s.id,s]));if(!d.streams.length||d.streams.length>c.max_streams||streams.size!==d.streams.length||!streams.has(d.primary))e.streams='Seleziona strumenti distinti e primario.';
 for(const s of d.streams){if(!exact(record(s),['id','symbol','mic','feed','currency','interval_seconds','bar_mode'])||!ID.test(s.id)||!SYMBOL.test(s.symbol)||!MARKET.test(s.mic)||!TOKEN.test(s.feed)||!/^[A-Z]{3}$/.test(s.currency)||!c.interval_seconds.includes(s.interval_seconds)||!c.bar_modes.includes(s.bar_mode)||s.bar_mode==='session_day'&&s.interval_seconds!==86400)e['stream-'+s.id]='Simbolo, mercato, feed, valuta e timeframe validi; D1 di seduta distinto da 24h.';}
 const active=d.stages.filter(s=>s.enabled);if(!c.modes.includes(d.mode)||!active.length||d.stages.length>c.max_stages)e.stages='Attiva almeno uno stadio entro il limite.';
 function inspectRef(r:RefDoc,key:string){const m=c.metrics[r.indicator.metric],stream=streams.get(r.stream);if(!stream||!m){e[key]='Strumento/indicatore mancante.';return;}const i=r.indicator;if(!exact(record(i),['metric','period',...m.parameters])||!integer(i.period,m.period_min,m.period_max)||m.parameters.includes('slow_period')&&!integer(i.slow_period??0,i.period+1,200)||m.parameters.includes('signal_period')&&!integer(i.signal_period??0,2,200)||m.parameters.includes('multiplier')&&!bound(i.multiplier??'','0.1','10')||m.parameters.includes('max_age_seconds')&&!integer(i.max_age_seconds??0,1,300))e[key]='Parametri indicatore non validi.';if(m.parameters.includes('benchmark_stream')){const b=streams.get(i.benchmark_stream??'');if(!b||b.id===stream.id||b.interval_seconds!==stream.interval_seconds||b.bar_mode!==stream.bar_mode)e[key]='Benchmark distinto sullo stesso intervallo e modalità barra richiesto.';}if(['session_bar_vwap_proxy','roll_trade_spread'].includes(i.metric)&&stream.bar_mode==='session_day')e[key]='Servono intervalli fissi per VWAP proxy o Roll.';}
 function inspectGroup(g:GroupDraft,key:string,prior:boolean){const fs=g.filters.filter(f=>f.enabled);if(!c.group_modes.includes(g.mode)||!fs.length||g.filters.length>c.max_filters_per_stage||g.mode==='k_of_n'&&!integer(g.k??0,1,fs.length))e[key]='Gruppo/numero filtri non valido.';
  for(const f of fs){inspectRef(f.left,f.id+'-left');const lm=c.metrics[f.left.indicator.metric];if(!(d.mode==='workflow_v1'?lm?.workflow_policy?.threshold:c.operators)?.includes(f.operator))e[f.id]='Operatore non supportato.';
   if(f.right.kind==='threshold'){try{const value=fixed(f.right.value);if(lm?.unit==='oscillator_points'&&(value<(['delta_gt','delta_lt'].includes(f.operator)?-100n*10n**12n:0n)||value>100n*10n**12n))throw Error();if(f.operator==='between'&&(fixed(f.right.upper??'')<=value||lm?.unit==='oscillator_points'&&fixed(f.right.upper??'')>100n*10n**12n))throw Error();}catch{e[f.id]='Soglia/intervallo decimale fuori limite.';}}
   else{inspectRef(f.right.ref,f.id+'-right');const rm=c.metrics[f.right.ref.indicator.metric],ls=streams.get(f.left.stream),rs=streams.get(f.right.ref.stream);if(!lm||!rm||lm.unit!==rm.unit||f.operator==='between'||f.right.kind==='previous_event'&&(!prior||['cross_up','cross_down'].includes(f.operator)))e[f.id]='Operandi incompatibili o evento precedente non disponibile.';else if(ls&&rs&&['price','price_per_second'].includes(lm.unit)&&ls.currency!==rs.currency)e[f.id]='Valute diverse: conversione non supportata.';else if(ls&&rs&&lm.unit==='volume'&&(ls.symbol!==rs.symbol||ls.mic!==rs.mic||ls.feed!==rs.feed||ls.interval_seconds!==rs.interval_seconds||ls.bar_mode!==rs.bar_mode))e[f.id]='Volumi assoluti su scope diversi non confrontabili.';}
  }}
 for(let idx=0;idx<active.length;idx++){const s=active[idx];inspectGroup(s.group,s.id,d.mode!=='same_close'&&idx>0);if(d.mode==='same_close'){if(s.transition!=='start'||s.repeat!==1||s.window_bars!==1||s.kind!=='positive'||s.max_elapsed_minutes!==null)e[s.id]='La stessa chiusura non usa finestre temporali.';}else if((s.kind==='long_retest'&&d.mode!=='workflow_v1')||!c.stage_kinds.includes(s.kind)||!integer(s.repeat,1,c.max_repeat)||!integer(s.window_bars,s.repeat,c.max_window)||(idx===0?s.transition!=='start':!['strict_next','within'].includes(s.transition))||(['start','strict_next'].includes(s.transition)||s.kind==='not_within')&&s.window_bars!==s.repeat||s.max_elapsed_minutes!==null&&(idx===0||!integer(s.max_elapsed_minutes,1,c.max_elapsed_minutes)))e[s.id]='Ripetizioni/finestra/transition non valide.';}
 if(d.reset){if(d.mode==='same_close')e.reset='Reset solo in sequenza.';inspectGroup(d.reset,'reset',false);}
 if(d.mode==='workflow_v1'){
  const base=streams.get(d.primary);
  if(!base||d.streams.some(x=>x.bar_mode!=='fixed'||x.interval_seconds%base.interval_seconds!==0))e.streams='Usa intervalli fissi multipli del primario.';
  let previous:string|undefined;
  for(const s of [...active,...(d.reset?[{id:'reset',kind:'positive',group:d.reset}]:[])]){
   const rules=s.group.filters.filter(f=>f.enabled),key=rules[0]?.left.stream;
   const seconds=(id:string)=>streams.get(id)?.interval_seconds;
   if(s.id==='reset'&&seconds(key)!==base?.interval_seconds)e.reset='Reset sul timeframe primario.';
   if(s.kind==='not_within'||!['all','any'].includes(s.group.mode))e[s.id]='Richiesti presenza e logica AND oppure OR.';
   if(s.kind==='long_retest'){
    const origin=previous?streams.get(previous):undefined;
    const legs=rules.filter(f=>!f.negate&&f.left.stream===d.primary&&f.right.kind==='previous_event'&&f.right.ref.indicator.metric==='high');
    if(!base||!origin||origin.symbol!==base.symbol||origin.mic!==base.mic||origin.feed!==base.feed||origin.currency!==base.currency||
       s.group.mode!=='all'||!legs.some(f=>f.left.indicator.metric==='low'&&['le','lt'].includes(f.operator))||
       !legs.some(f=>f.left.indicator.metric==='close'&&f.operator==='gt'))
     e[s.id]='Ritest long sullo stesso strumento con AND, minimo ≤ massimo precedente e chiusura > massimo precedente.';
   }
   if(s.kind==='long_retest'&&(key!==d.primary||!previous||!rules.some(f=>f.right.kind==='previous_event')))e[s.id]='Ritest long sul primario con riferimento allo stadio precedente.';
   for(const f of rules){
    const r=f.right;
    const policy=c.metrics[f.left.indicator.metric]?.workflow_policy;
    if(!policy||!['threshold','series','previous_event'].includes(r.kind)||!policy[r.kind].includes(f.operator))
     e[f.id]='Operatore incompatibile con il tipo di dato.';
    else if(r.kind==='threshold'){
     try{
      const n=fixed(r.value);
      if(policy.values&&!policy.values[f.operator]?.some(x=>n===BigInt(x)*10n**12n))throw Error();
      if(['level','range'].includes(policy.family)&&n<0n&&!['delta_lt','delta_gt'].includes(f.operator))throw Error();
     }catch{e[f.id]='Soglia incompatibile con il tipo di dato.';}
    }else{
     const i=f.left.indicator,j=r.ref.indicator;
     if(policy.family!==c.metrics[j.metric]?.workflow_policy?.family)e[f.id]='Confronta serie della stessa famiglia.';
     if(r.kind==='series'&&f.left.stream===r.ref.stream&&Object.entries(i).every(([k,v])=>j[k as keyof IndicatorDoc]===v))
      e[f.id]='Scegli una serie o parametri diversi.';
    }
    if(seconds(f.left.stream)!==seconds(key)||!c.metrics[f.left.indicator.metric]?.workflow_v1||
       (r.kind!=='threshold'&&(!c.metrics[r.ref.indicator.metric]?.workflow_v1||(r.kind==='previous_event'?r.ref.stream!==previous:seconds(r.ref.stream)!==seconds(key)))))
     e[f.id]='Usa lo stesso timeframe per lo stadio e metriche F2. Evento precedente richiede il flusso dello stadio prima.';
   }
   previous=key;
  }
 }
 const sim=d.simulation;if(sim.schema!==c.simulation_schema||sim.entry_timing!=='next_open'||sim.market!==streams.get(d.primary)?.mic||!['long','short'].includes(sim.trade_spec.direction)||sim.execution_policy.open_fill_assumption!=='quantity_fully_filled'||!/^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$/.test(sim.cost_model.version))e.simulation='Assunzioni future non valide.';
 for(const f of c.simulation_fields){const group=record(sim[f.group as keyof Simulation]);if(!bound(String(group[f.key]),f.min,f.max,f.exclusive_min))e[f.group+'.'+f.key]='Valore fuori limite.';}
 return e;
}
function groupDoc(g:GroupDraft):Obj{return {mode:g.mode,...(g.mode==='k_of_n'?{k:g.k}:{}),filters:g.filters.filter(f=>f.enabled).map(f=>({left:f.left,operator:f.operator,right:f.right.kind==='threshold'?{kind:'threshold',value:f.right.value,...(f.operator==='between'?{upper:f.right.upper}: {})}:f.right,negate:f.negate}))};}
export function compileAdvanced(d:AdvancedDraft,c:AdvancedCatalog):Record<string,string>{requireManualDraftInactive(d);if(Object.keys(validateAdvanced(d,c)).length)return fail('Correggi i campi avanzati evidenziati.');return {pipeline:JSON.stringify({schema:ADVANCED_ENGINE,primary:d.primary,streams:d.streams,mode:d.mode,stages:d.stages.filter(s=>s.enabled).map(s=>({group:groupDoc(s.group),transition:s.transition,repeat:s.repeat,window_bars:s.window_bars,kind:s.kind,max_elapsed_minutes:s.max_elapsed_minutes})),reset:d.reset?groupDoc(d.reset):null}),simulation:JSON.stringify(d.simulation)};}
