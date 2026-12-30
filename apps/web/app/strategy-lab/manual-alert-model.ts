import {strictTradingDay} from './strict-instant.ts';
import {explicitInstant,readSnapshot,type Obj,type Instrument,type Cadence,type Snapshot} from './manual-registry-model.ts';
export type AlertDraft={target_id:string;cadence_unit:Cadence;cadence_every:number;timezone:string;wall_time:string;anchor_date:string};
export type AlertStatus='not_due_yet'|'receipt_since_slot'|'pending_update';
export type AlertPreview={snapshot:Snapshot;previous_due_at:string|null;next_due_at:string;cutoff:string;status:AlertStatus};
const units=['day','week','month','year'];
function fail():never{throw Error('Bozza alert o anteprima non valida.');}
function record(v:unknown):Obj{if(typeof v!=='object'||!v||Array.isArray(v))return fail();return v as Obj;}
function micros(v:unknown):bigint{const checked=explicitInstant(v),ms=Date.parse(checked);if(!Number.isSafeInteger(ms))return fail();const f=/\.(\d{1,6})/.exec(checked)?.[1]??'';return BigInt(ms)*1000n+BigInt(f.padEnd(6,'0').slice(3)||'0');}
export function prepareAlertDraft(d:AlertDraft,rows:readonly Instrument[]):Obj{
 if(!rows.some(i=>i.id===d.target_id)||!units.includes(d.cadence_unit)||!Number.isSafeInteger(d.cadence_every)||d.cadence_every<1||d.cadence_every>366||!/^([01][0-9]|2[0-3]):[0-5][0-9]$/.test(d.wall_time)||typeof d.timezone!=='string'||!d.timezone||d.timezone.length>64||d.timezone.trim()!==d.timezone)return fail();
 const anchor=strictTradingDay(d.anchor_date),[,month,day]=anchor.split('-').map(Number),weekday=new Date(anchor+'T00:00:00Z').getUTCDay()||7;
 if((d.cadence_unit==='month'||d.cadence_unit==='year')&&day>28)throw Error('Per la ricorrenza mensile o annuale scegli un giorno dal 1 al 28.');
 return {anchor_date:anchor,draft:{target_kind:'manual_instrument',target_id:d.target_id,cadence_unit:d.cadence_unit,cadence_every:d.cadence_every,timezone:d.timezone,wall_time:d.wall_time,local_weekday:d.cadence_unit==='week'?weekday:null,local_day:d.cadence_unit==='month'||d.cadence_unit==='year'?day:null,local_month:d.cadence_unit==='year'?month:null}};
}
export function readAlertPreview(v:Obj,input:Obj):AlertPreview{
 const p=record(v.alert_preview),d=record(input.draft),schedule=record(p.schedule);
 if(p.target_kind!=='manual_instrument'||typeof d.target_id!=='string'||p.target_id!==d.target_id||p.anchor_date!==input.anchor_date||p.persisted!==false||p.dispatch_enabled!==false||p.actual_alerts_enabled!==false||Object.keys(schedule).length!==Object.keys(d).length||Object.keys(d).some(k=>schedule[k]!==d[k]))return fail();
 const snapshot=readSnapshot(v,d.target_id),cutoff=explicitInstant(p.cutoff),next=explicitInstant(p.next_due_at),prev=p.previous_due_at===null?null:explicitInstant(p.previous_due_at);
 if(micros(cutoff)!==micros(snapshot.cutoff)||micros(next)<=micros(cutoff)||prev!==null&&micros(prev)>micros(cutoff))return fail();
 const status:AlertStatus=prev===null?'not_due_yet':snapshot.current&&micros(snapshot.current.recorded_at)>=micros(prev)?'receipt_since_slot':'pending_update';
 if(p.status!==status)return fail();return {snapshot,cutoff,previous_due_at:prev,next_due_at:next,status};
}
