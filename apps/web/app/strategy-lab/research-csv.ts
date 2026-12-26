/** Exact typed caller metadata envelopes, no provider fetching or inference. */
import type {Obj} from './builder-model';
import type {CsvRow} from './normalized-csv';
import type {VerifiedVersion} from './version-policy';
import type {StreamDoc} from './advanced-builder-model';
export const MEMBERSHIP_COLUMNS=['instrument_id','mic','symbol','currency','country','asset_class','timezone','revision','effective_at','available_at','listed_at','status','watchlisted','blacklisted','reason'] as const;
export const NEWS_SOURCE_COLUMNS=['id','description','rights_reference','rights_asserted','countries','mics'] as const;
export const NEWS_EVENT_COLUMNS=['story_id','item_id','revision','source_id','published_at','available_at','headline','url','market_mics','countries','instrument_ids','categories','event_type','status','scheduled_at','released_at'] as const;
export const NEWS_EVENT_NULLABLE=['url','instrument_ids','scheduled_at','released_at'];
const TOKEN=/^[A-Za-z0-9][A-Za-z0-9._:/-]{0,95}$/;
const MICRO=/^\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|[+-]\d\d:\d\d)$/;
const MARKETS=/^[A-Z0-9][A-Z0-9._:-]{0,31}$/;
const SYMBOL=/^[A-Z0-9][A-Z0-9._:/-]{0,31}$/;
const ASSET_CLASSES=['equity','etf','crypto','forex','commodity','index','future','other'];
const LEGACY=new Set(['breakout_20_closes','bull_flag','ma20_reclaim','rsi_bounce','orb']);
const FRAMES=[60,300,900,1800,3600,14400,86400];
function obj(v:unknown):Obj{if(typeof v!=='object'||v===null||Array.isArray(v))throw Error('Oggetto normalizzato richiesto.');return v as Obj;}
function exact(row:CsvRow,keys:readonly string[]){if(!row||Object.keys(row).length!==keys.length||keys.some(k=>!Object.hasOwn(row,k)))throw Error('Colonne esatte obbligatorie.');}
function text(x:string|null,max:number){if(typeof x!=='string'||!x.trim()||x.length>max||/[\x00-\x1f]/.test(x))throw Error('Testo obbligatorio e limitato.');return x.trim();}
function token(x:string|null){if(typeof x!=='string'||!TOKEN.test(x))throw Error('Identità esplicita non valida.');return x;}
function matches(x:string|null,p:RegExp){if(typeof x!=='string'||!p.test(x))throw Error('Identità/valuta/paese non validi.');return x;}
export function researchInstant(x:string|null){if(typeof x!=='string'||!MICRO.test(x)||!Number.isFinite(Date.parse(x)))throw Error('Timestamp ISO con fuso esplicito, massimo sei decimali.');return x;}
function revision(x:string|null){if(typeof x!=='string'||!/^[1-9]\d{0,6}$/.test(x)||Number(x)>1_000_000)throw Error('Revisione intera positiva richiesta.');return Number(x);}
function boolean(x:string|null){if(x!=='true'&&x!=='false')throw Error('Booleano esplicito true/false richiesto.');return x==='true';}
function choice<T extends string>(x:string|null,allowed:readonly T[]):T{if(x===null||!allowed.includes(x as T))throw Error('Valore enumerato non valido.');return x as T;}
function list(x:string|null,required:boolean){if(x===null){if(required)throw Error('Lista esplicita obbligatoria.');return [];}const xs=x.split('|').map(v=>token(v.trim()));if(xs.length>32||new Set(xs).size!==xs.length||required&&!xs.length)throw Error('Lista con separatore |, valori distinti e limitati.');return xs;}
export type MemberDoc={instrument_id:string;mic:string;symbol:string;currency:string;country:string;asset_class:string;timezone:string;revision:number;effective_at:string;available_at:string;listed_at:string;status:string;watchlisted:boolean;blacklisted:boolean;reason:string};
export type UniverseDoc={id:string;mode:'static'|'dynamic';source_kind:'caller_declared_retrospective';source_description:string;rights_asserted:true;observations:MemberDoc[]};
export function prepareUniverse(id:string,mode:string,description:string,rights:boolean,rows:CsvRow[]):UniverseDoc{
 if(rights!==true||rows.length<1||rows.length>256)throw Error('Diritti espliciti e 1–256 revisioni di membership richiesti.');
 const observations=rows.map(r=>{exact(r,MEMBERSHIP_COLUMNS);return {instrument_id:token(r.instrument_id),mic:matches(r.mic,MARKETS),symbol:matches(r.symbol,SYMBOL),currency:matches(r.currency,/^[A-Z]{3}$/),country:matches(r.country,/^[A-Z]{2}$/),asset_class:choice(r.asset_class,ASSET_CLASSES),timezone:text(r.timezone,64),revision:revision(r.revision),effective_at:researchInstant(r.effective_at),available_at:researchInstant(r.available_at),listed_at:researchInstant(r.listed_at),status:choice(r.status,['active','suspended','delisted','not_member']),watchlisted:boolean(r.watchlisted),blacklisted:boolean(r.blacklisted),reason:text(r.reason,240)};});
 if(new Set(observations.map(x=>x.instrument_id)).size>32)throw Error('Massimo 32 identità strumenti.');
 return {id:token(id),mode:choice(mode,['static','dynamic'] as const),source_kind:'caller_declared_retrospective',source_description:text(description,256),rights_asserted:true,observations};
}
export function prepareNewsPackage(universe:UniverseDoc,sourceRows:CsvRow[],eventRows:CsvRow[],rights:boolean):Obj{
 if(rights!==true||universe.rights_asserted!==true||sourceRows.length<1||sourceRows.length>32||eventRows.length>200)throw Error('Diritti espliciti, 1–32 fonti e massimo 200 eventi.');
 const sources=sourceRows.map(r=>{exact(r,NEWS_SOURCE_COLUMNS);return {id:token(r.id),description:text(r.description,256),rights_reference:text(r.rights_reference,128),rights_asserted:boolean(r.rights_asserted),countries:list(r.countries,true),mics:list(r.mics,true)};});
 if(new Set(sources.map(x=>x.id)).size!==sources.length)throw Error('ID fonte duplicato.');
 const events=eventRows.map(r=>{exact(r,NEWS_EVENT_COLUMNS);return {story_id:token(r.story_id),item_id:token(r.item_id),revision:revision(r.revision),source_id:token(r.source_id),published_at:researchInstant(r.published_at),available_at:researchInstant(r.available_at),headline:text(r.headline,240),url:r.url===null?null:text(r.url,2048),market_mics:list(r.market_mics,true),countries:list(r.countries,true),instrument_ids:list(r.instrument_ids,false),categories:list(r.categories,true),event_type:choice(r.event_type,['news','macro']),status:choice(r.status,['published','scheduled','released','cancelled']),scheduled_at:r.scheduled_at===null?null:researchInstant(r.scheduled_at),released_at:r.released_at===null?null:researchInstant(r.released_at)};});
 // Do not collapse duplicates or infer source authorization. The server
 // resolves all declared rights, cutoff, conflicting revisions and bindings.
 const pack={universe,sources,events};boundResearchPackage(pack);return pack;
}
export function boundResearchPackage(doc:Obj,max=900000){if(new TextEncoder().encode(JSON.stringify(doc)).length>max)throw Error('Pacchetto complessivo oltre limite; suddividi la ricerca.');}
export function screenStreams(version:VerifiedVersion,member:MemberDoc,feed:string,interval:number):StreamDoc[]{
 if(version.rule==='filter_pipeline_v2'){
  const p=obj(JSON.parse(version.parameters.pipeline)),streams=p.streams as StreamDoc[];
  if(!Array.isArray(streams)||!streams.length||streams.length>8)throw Error('Stream versione avanzata mancanti.');
  const primary=streams.find(s=>s.id===p.primary);if(!primary||primary.symbol!==member.symbol||primary.mic!==member.mic||primary.currency!==member.currency)throw Error('Strumento dichiarato diverso dallo scope primario della versione avanzata.');
  return streams;
 }
 if(version.rule==='filter_pipeline_v1'){
  const p=obj(JSON.parse(version.parameters.pipeline)),sim=obj(JSON.parse(version.parameters.simulation));
  if(p.symbol!==member.symbol||sim.market!==member.mic)throw Error('Strumento diverso dalla pipeline immutabile.');
  interval=Number(p.interval_seconds);
 }else if(LEGACY.has(version.rule)){
  if(version.rule==='orb')interval=Number(version.parameters.bar_minutes)*60;
 }else throw Error('Versione non supportata nello scanner a candele.');
 if(!FRAMES.includes(interval)||!/^[A-Za-z0-9][A-Za-z0-9._:-]{0,31}$/.test(feed))throw Error('Feed dichiarato e timeframe fisso supportato richiesti.');
 return [{id:'asset',symbol:member.symbol,mic:member.mic,feed,currency:member.currency,interval_seconds:interval,bar_mode:'fixed'}];
}
export type ScreenBinding={instrument_id:string;strategy_id:string;version_id:string;version_hash:string;membership_revision:number;mic:string;symbol:string;currency:string};
/** Binding is local draft metadata; deliberately absent from the existing wire schema. */
export type ScreenEntry={instrument_id:string;version_id:string;volume_unit:'quantity'|'unknown_or_ticks';dataset:Obj;binding:ScreenBinding};
export type ScannerPackage={data:Obj;bindings:ScreenBinding[]};
/** Reject missing or changed effective as-of identity/revision/version, including watchlist races. */
export function requireScreenBindings(raw:unknown,bindings:readonly ScreenBinding[]){
 if(!Array.isArray(raw))throw Error('Risposta scanner incoerente.');
 for(const b of bindings){
  const found=raw.map(obj).filter(r=>r.instrument_id===b.instrument_id&&r.version_id===b.version_id);
  if(found.length!==1||Object.entries(b).some(([k,v])=>found[0][k]!==v))
   throw Error('Revisione o versione scanner non corrispondente. Ricarica i metadati, seleziona la revisione effettiva e prepara di nuovo.');
 }
}
export function prepareScreenEntry(version:VerifiedVersion,member:MemberDoc,streams:StreamDoc[],unit:string,dataset:Obj):ScreenEntry{
 const volume_unit=choice(unit,['quantity','unknown_or_ticks'] as const);
 if(dataset.rights_asserted!==true||dataset.source_kind!=='caller_declared_retrospective'||!Array.isArray(dataset.streams)||!streams.length)throw Error('Dataset personale normalizzato con diritti richiesti.');
 if(dataset.streams.some(raw=>{const x=obj(raw),s=streams.find(o=>o.id===obj(x.stream).id);return !s||Object.keys(obj(x.stream)).length!==Object.keys(s).length||Object.entries(s).some(([k,v])=>obj(x.stream)[k]!==v);}))throw Error('Stream non corrispondente alla versione e strumento scelto.');
 if(volume_unit==='unknown_or_ticks'&&dataset.streams.some(raw=>{const x=obj(raw);return x.trade_tape!==undefined||x.depth_book!==undefined||!Array.isArray(x.bars)||x.bars.some(b=>obj(b).volume!==null);}))throw Error('Unità scanner ignota/tick: nessun volume numerico, tape o profondità quantità.');
 if(!Number.isSafeInteger(member.revision)||member.revision<1||!/^[a-f0-9]{64}$/.test(version.content_hash))throw Error('Revisione o impronta versione non valida.');
 const binding={instrument_id:member.instrument_id,strategy_id:version.strategy_id,version_id:version.version_id,version_hash:version.content_hash,membership_revision:member.revision,mic:member.mic,symbol:member.symbol,currency:member.currency};
 return {instrument_id:member.instrument_id,version_id:version.version_id,volume_unit,dataset,binding};
}
export function prepareScannerPackage(universe:UniverseDoc|null,useSaved:boolean,entries:ScreenEntry[],selectedIds:string[],rights:boolean):ScannerPackage{
 if(rights!==true||(!useSaved&&(!universe||universe.rights_asserted!==true))||useSaved&&universe!==null||!selectedIds.length||selectedIds.length>8||entries.length>64||new Set(entries.map(e=>e.instrument_id+'\0'+e.version_id)).size!==entries.length||entries.some(e=>!selectedIds.includes(e.version_id)||e.binding.instrument_id!==e.instrument_id||e.binding.version_id!==e.version_id||!useSaved&&!universe!.observations.some(m=>m.instrument_id===e.instrument_id&&m.revision===e.binding.membership_revision&&m.mic===e.binding.mic&&m.symbol===e.binding.symbol&&m.currency===e.binding.currency)))throw Error('Pacchetto scanner con scope, diritti e selezioni coerenti richiesto.');
 let count=0;
 const add=(n:number)=>{count+=n;if(count>5000)throw Error('Massimo 5000 righe evidenza complessive prima delle derivazioni.');};
 for(const entry of entries){
  if(!Array.isArray(entry.dataset.streams))throw Error('Stream scanner mancante.');
  for(const raw of entry.dataset.streams){
   const x=obj(raw);if(!Array.isArray(x.bars)||!Array.isArray(x.quotes))throw Error('Barre e quote scanner richieste.');
   add(x.bars.length+x.quotes.length);
   if(x.trade_tape!==undefined){const t=obj(x.trade_tape);if(!Array.isArray(t.trades)||!Array.isArray(t.complete_intervals))throw Error('Tape scanner non valido.');add(t.trades.length+t.complete_intervals.length);}
   if(x.depth_book!==undefined){
    const d=obj(x.depth_book);if(!Array.isArray(d.snapshots))throw Error('Snapshot profondità scanner non validi.');
    add(d.snapshots.length);
    for(const snap of d.snapshots){const b=obj(snap);if(!Array.isArray(b.bids)||!Array.isArray(b.asks))throw Error('Livelli profondità scanner non validi.');add(b.bids.length+b.asks.length);}
   }
  }
 }
 const data={...(useSaved?{}:{universe}),datasets:entries.map(({binding,...wire})=>wire)};boundResearchPackage(data);
 return {data,bindings:entries.map(e=>e.binding)};
}
