/** Caller-declared advanced evidence; no clock, source, quantity or gap inference. */
import type {StreamDoc} from './advanced-builder-model';
import type {CsvRow} from './normalized-csv';
import type {Derivation} from './resample-model';
import type {Obj} from './builder-model';
export const ADVANCED_COLUMNS={
 bars:['bar_start','bar_end','available_at','open','high','low','close','volume'],
 quotes:['event_at','available_at','bid','ask','bid_size','ask_size'],
 trades:['event_at','available_at','sequence','price','quantity'],
 complete:['start','end','complete_at']
} as const;
export type AdvancedRowsKind=keyof typeof ADVANCED_COLUMNS;
export const ADVANCED_SESSION_COLUMNS=['open','close','trading_day'] as const;
export const ADVANCED_LIMITS={bars:5000,quotes:5000,trades:2000,complete:512} as const;
export type AdvancedSessionInput={open:string;close:string;trading_day:string};
export type AdvancedFileRows={name:string;rows:CsvRow[]};
export type AdvancedStreamInput={
 id:string;sessions:AdvancedSessionInput[];sessionName:string;
 files:Record<AdvancedRowsKind,AdvancedFileRows>;
 volumeUnit:'quantity'|'unknown_or_ticks';quoteUnit:'quantity'|'unknown';
 quantitiesAsserted:boolean;tapeEnabled:boolean;tapeBasisAsserted:boolean;tick:string;
};
export const blankAdvancedSession=():AdvancedSessionInput=>({open:'',close:'',trading_day:''});
const emptyRows=()=>({name:'',rows:[]});
export function blankAdvancedStream(id:string):AdvancedStreamInput{return {id,sessions:[blankAdvancedSession()],sessionName:'',files:{bars:emptyRows(),quotes:emptyRows(),trades:emptyRows(),complete:emptyRows()},volumeUnit:'unknown_or_ticks',quoteUnit:'unknown',quantitiesAsserted:false,tapeEnabled:false,tapeBasisAsserted:false,tick:''};}
export function nullableAdvancedColumns(kind:AdvancedRowsKind):string[]{return kind==='bars'?['volume']:kind==='quotes'?['bid_size','ask_size']:[];}
const instant=(s:string)=>{if(typeof s!=='string'||!/^\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|[+-]\d\d:\d\d)$/.test(s)||!Number.isFinite(Date.parse(s)))throw Error('Timestamp ISO con fuso esplicito, massimo sei decimali; nessun troncamento.');return s;};
const day=(s:string)=>{if(!/^\d{4}-\d\d-\d\d$/.test(s)||!Number.isFinite(Date.parse(s+'T00:00:00Z')))throw Error('Trading day ISO richiesto.');return s;};
const decimal=(x:string|null,zero=false)=>{if(x===null||!/^\d+(?:\.\d{1,12})?$/.test(x)||x.length>40||(!zero&&!/[1-9]/.test(x)))throw Error('Decimale non negativo/positivo con punto richiesto.');return x;};
const integer=(x:string|null,max:number,minimum=0)=>{if(x===null||!/^\d+$/.test(x)||x.length>15)throw Error('Intero non negativo richiesto.');const n=Number(x);if(!Number.isSafeInteger(n)||n<minimum||n>max)throw Error('Intero oltre limite consentito.');return n;};
const checkRows=(rows:CsvRow[],kind:AdvancedRowsKind)=>{
 if(!Array.isArray(rows)||rows.length>ADVANCED_LIMITS[kind]||rows.some(r=>!r||Object.keys(r).length!==ADVANCED_COLUMNS[kind].length||!ADVANCED_COLUMNS[kind].every(k=>Object.hasOwn(r,k))))throw Error('Righe normalizzate non valide o oltre limite.');return rows;
};
export type AdvancedSourceInput={description:string;start:string;end:string;rights:boolean};
export type AdvancedPreparation={dataset:Obj;coverage:{streams:number;sessions:number;bars:number;quotes:number;trades:number;complete:number;bytes:number}};
export function prepareAdvancedDataset(streams:StreamDoc[],mapping:Derivation[],inputs:AdvancedStreamInput[],source:AdvancedSourceInput):AdvancedPreparation{
 if(source.rights!==true||typeof source.description!=='string'||!source.description.trim()||source.description.length>256||/[\x00-\x1f]/.test(source.description))throw Error('Dichiara fonte e diritto di uso personale.');
 const start=instant(source.start),end=instant(source.end);
 // Exact declaration only; server compares full microsecond-aware chronological instants.
 const targets=new Set(mapping.map(m=>m.target));
 if(!streams.length||streams.length>8||new Set(streams.map(s=>s.id)).size!==streams.length||targets.size!==mapping.length||mapping.length>=streams.length||mapping.some(m=>!streams.some(s=>s.id===m.target)||!streams.some(s=>s.id===m.source)||targets.has(m.source)))throw Error('Mappatura dichiarata non valida.');
 const direct=streams.filter(s=>!targets.has(s.id));
 if(inputs.length!==direct.length||new Set(inputs.map(s=>s.id)).size!==inputs.length||inputs.some(s=>!direct.some(d=>d.id===s.id)))throw Error('Fornisci esattamente ogni stream sorgente originale.');
 const coverage={streams:direct.length,sessions:0,bars:0,quotes:0,trades:0,complete:0,bytes:0};
 const payload=direct.map(stream=>{
  const x=inputs.find(i=>i.id===stream.id)!;
  if(x.quantitiesAsserted!==true||!['quantity','unknown_or_ticks'].includes(x.volumeUnit)||!['quantity','unknown'].includes(x.quoteUnit))throw Error('Dichiara le unità effettive per '+stream.id+'.');
  if(!Array.isArray(x.sessions)||x.sessions.length<1||x.sessions.length>128)throw Error('Sessioni esplicite richieste.');
  const needsDay=stream.bar_mode==='session_day'||mapping.some(m=>m.source===stream.id&&streams.some(t=>t.id===m.target&&t.bar_mode==='session_day'));
  const sessions=x.sessions.map(s=>({open:instant(s.open),close:instant(s.close),...(s.trading_day||needsDay?{trading_day:day(s.trading_day)}:{})}));
  const bars=checkRows(x.files.bars.rows,'bars').map(r=>{
   if(x.volumeUnit==='unknown_or_ticks'&&r.volume!==null)throw Error('Volume tick/ignoto deve essere vuoto/null.');
   return {bar_start:instant(r.bar_start??''),bar_end:instant(r.bar_end??''),available_at:instant(r.available_at??''),open:decimal(r.open),high:decimal(r.high),low:decimal(r.low),close:decimal(r.close),volume:r.volume===null?null:integer(r.volume,10**14)};
  });
  const quotes=checkRows(x.files.quotes.rows,'quotes').map(r=>{
   if(x.quoteUnit==='unknown'&&(r.bid_size!==null||r.ask_size!==null))throw Error('Size BBO ignote devono essere vuote/null.');
   return {event_at:instant(r.event_at??''),available_at:instant(r.available_at??''),bid:decimal(r.bid),ask:decimal(r.ask),bid_size:r.bid_size===null?null:decimal(r.bid_size,true),ask_size:r.ask_size===null?null:decimal(r.ask_size,true)};
  });
  const tr=checkRows(x.files.trades.rows,'trades'),co=checkRows(x.files.complete.rows,'complete');
  let tape:Obj|undefined;
  if(x.tapeEnabled){
   if(x.tapeBasisAsserted!==true||!tr.length)throw Error('Per il tape dichiara quantità e base raw coerenti e fornisci i trade.');
   tape={tick:decimal(x.tick),quantity_unit:'quantity',price_basis:'same_raw_trade_ohlcv',trades:tr.map(r=>({event_at:instant(r.event_at??''),available_at:instant(r.available_at??''),sequence:integer(r.sequence,10**12,1),price:decimal(r.price),quantity:decimal(r.quantity)})),complete_intervals:co.map(r=>({start:instant(r.start??''),end:instant(r.end??''),complete_at:instant(r.complete_at??'')}))};
  }else if(tr.length||co.length)throw Error('Rimuovi le righe tape o dichiara esplicitamente la base raw.');
  coverage.sessions+=sessions.length;coverage.bars+=bars.length;coverage.quotes+=quotes.length;coverage.trades+=tr.length;coverage.complete+=co.length;
  // Stream identity is pinned, never read from a file or guessed.
  return {stream:{...stream},sessions,bars,quotes,...(tape?{trade_tape:tape}:{})};
 });
 if(coverage.bars+coverage.quotes+coverage.trades+coverage.complete>5000)throw Error('Limite complessivo 5000 righe evidenza.');
 const dataset:Obj={source_kind:'caller_declared_retrospective',source_description:source.description.trim(),rights_asserted:true,requested_start:start,requested_end:end,streams:payload,...(mapping.length?{derive_streams:[...mapping].sort((a,b)=>a.target<b.target?-1:a.target>b.target?1:0).map(m=>({target:m.target,source:m.source}))}:{})};
 coverage.bytes=new TextEncoder().encode(JSON.stringify(dataset)).length;if(coverage.bytes>1_000_000)throw Error('Dataset complessivo oltre 1 MB.');
 return {dataset,coverage};
}
