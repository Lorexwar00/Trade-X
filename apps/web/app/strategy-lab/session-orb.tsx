'use client';
import {useState} from 'react';
import {SESSION_COLUMNS,SESSION_ORB_BAR_COLUMNS,validateSessionOrb} from './builder-model';
import {normalizedCsv,type CsvRow} from './normalized-csv';
import type {VerifiedVersion} from './version-policy';

type Obj=Record<string,unknown>;
export function SessionOrbEditor({parameters,onChange}:{parameters:Obj;onChange:(value:Obj)=>void}){
 const value=(k:string)=>typeof parameters[k]==='string'?String(parameters[k]):'',change=(k:string,v:string)=>onChange({...parameters,[k]:v});
 const error=validateSessionOrb(parameters);
 return <><div className="sl-form-grid">
   <label>Simbolo radice future<input value={value('symbol')} onChange={e=>change('symbol',e.target.value.toUpperCase())} maxLength={32}/></label>
   <label>Timeframe (minuti)<select value={value('bar_minutes')} onChange={e=>change('bar_minutes',e.target.value)}>{[1,5,15,30,60].map(m=><option key={m} value={m}>{m} min</option>)}</select></label>
   <label>Fuso orario IANA<input value={value('timezone')} onChange={e=>change('timezone',e.target.value)} maxLength={64} placeholder="America/Chicago"/></label>
   <label>Inizio range locale<input type="time" value={value('range_start')} onChange={e=>change('range_start',e.target.value)}/></label>
   <label>Fine range locale<input type="time" value={value('range_end')} onChange={e=>change('range_end',e.target.value)}/></label>
   <label>Massimo ingressi al giorno/seduta<input type="number" min={1} max={4} step={1} value={value('max_entries_per_day')} onChange={e=>change('max_entries_per_day',e.target.value)}/></label>
   <label>Uscita dopo N barre complete<input type="number" min={1} max={64} step={1} value={value('exit_after_bars')} onChange={e=>change('exit_after_bars',e.target.value)}/></label>
   <label>Direzione<input readOnly value="Long · solo simulazione"/></label></div>
   <p className="sl-help">1. Calcola massimo dei massimi e minimo dei minimi delle barre chiuse nella finestra locale (ora legale inclusa). 2. Dopo il range, attendi la prima chiusura strettamente sopra il massimo. 3. Simula l'ingresso all'apertura della barra successiva, solo con evidenza disponibile a posteriori. 4. Conta le barre consecutive complete dall'ingresso (inclusa la barra d'ingresso), quindi simula l'uscita all'apertura successiva; niente riapertura sulla barra di uscita. Il limite si azzera alla successiva seduta dichiarata. Nessun limite orario finale inventato, nessuno stop, target, volume, costo o ordine reale.</p>
   {error&&<p role="status" className="sl-help">{error}</p>}</>;
}
const reasons:Record<string,string>={daily_entry_limit_reached:'Limite ingressi raggiunto',no_trigger:'Nessuna chiusura sopra il range',timed_exit:'Uscita a tempo',local_range_ambiguous:'Confine locale ambiguo / inesistente',range_outside_declared_session:'Range fuori seduta dichiarata',range_not_closed_as_of:'Range non ancora chiuso al cutoff',range_bar_missing_or_late:'Barra del range assente o tardiva',session_not_complete_as_of:'Seduta non completata al cutoff',decision_bar_missing_or_late:'Barra decisionale assente o tardiva',entry_outside_declared_session:'Ingresso successivo fuori seduta',next_entry_open_missing_or_unavailable:'Apertura successiva assente/non verificabile',holding_crosses_declared_session_end:'Barre di mantenimento oltre fine seduta',holding_bar_missing_or_late:'Barra di mantenimento assente o tardiva',timed_exit_next_open_outside_session:'Uscita successiva fuori seduta',timed_exit_next_open_missing_or_unavailable:'Apertura di uscita assente/non verificabile',partial_final_session_bar:'Barra finale parziale'};
const record=(v:unknown):Obj=>typeof v==='object'&&v!==null&&!Array.isArray(v)?v as Obj:{};
const show=(v:unknown)=>typeof v==='string'||typeof v==='number'?String(v):'—';
const reason=(v:unknown)=>reasons[show(v)]??'Stato non determinato';
export function SessionOrbResult({data}:{data:Obj}){
 if(data.valid!==true||data.simulation_only!==true||data.order_execution!==false||data.persisted!==false||!Array.isArray(data.sessions))return <p role="status">Risultato ORB non verificabile.</p>;
 const contract=record(data.contract);
 return <section className="sl-panel" aria-label="Risultato ORB">
 <h3>{data.synthetic===true?'Esempio didattico sintetico':'Simulazione retrospettiva · dati dichiarati'}</h3>
 <p>{data.synthetic===true?'Prezzi e seduta inventati; non sono quotazioni NQ/CME.':'Fonte, diritti, contratto e sedute dichiarati da te; non certificati da Trade-X.'} Nessun salvataggio dei dati, nessun ordine, nessun risultato economico netto.</p>
 <p>Contratto: {show(contract.contract_symbol)} · Cutoff: {show(data.as_of)} (UTC)</p>
 {data.sessions.map((raw,i)=>{const s=record(raw);return <div key={i} className="sl-panel"><h4>Data locale: {show(s.trading_date)}</h4><p>Range UTC: {show(s.range_start)} → {show(s.range_end)} · Massimo {show(s.range_high)} · Minimo {show(s.range_low)}</p><p>Ingressi simulati: {show(s.entries)} · {s.status==='complete'?'Completo':'Non risolto'} · {reason(s.reason)}</p>
 {Array.isArray(s.trades)&&s.trades.map((raw,j)=>{const t=record(raw),entry=record(t.entry),exit=record(t.exit);return <div key={j}><p>Segnale: {show(t.signal_close_at)} · Chiusura {show(t.signal_close)}</p><p>Ingresso ipotetico: {show(entry.at)} · Prezzo {show(entry.price)} · Evidenza disponibile {show(entry.evidence_available_at)}</p><p>Barre complete: {show(t.held_complete_bars)} · Uscita ipotetica: {show(exit.at)} · Prezzo {show(exit.price)} · Evidenza disponibile {show(exit.evidence_available_at)}</p><p>{t.status==='closed'?`Differenza lorda di prezzo: ${show(t.gross_price_points)} punti (non P&L netto)`:reason(t.reason)}</p></div>;})}</div>;})}</section>;
}

export function SessionOrbHistorical({version,blocked,run,readFile,submit}:{version:VerifiedVersion;blocked:string;run:(work:()=>Promise<void>)=>void;readFile:(file:File,max?:number)=>Promise<string>;submit:(dataset:Obj)=>Promise<Obj>}){
 const [fields,setFields]=useState({contract_symbol:'',currency:'',tick_size:'',quantity:'',point_value:'',as_of:'',source_description:''});
 const [sessions,setSessions]=useState<CsvRow[]|null>(null),[bars,setBars]=useState<CsvRow[]|null>(null),[rights,setRights]=useState(false),[result,setResult]=useState<Obj|null>(null);
 const field=(k:keyof typeof fields,value:string)=>{setFields(p=>({...p,[k]:value}));setRights(false);setResult(null);};
 const valid=Object.values(fields).every(x=>x.trim())&&fields.contract_symbol!==version.parameters.symbol&&rights&&sessions!==null&&sessions.length>0&&bars!==null&&bars.length>0;
 return <section className="sl-panel" aria-label="Simulazione ORB con dati storici tuoi"><h2>Simulazione ORB con dati storici tuoi</h2>
  <p>Versione v{version.version_number} · {version.content_hash.slice(0,12)} · {version.parameters.symbol}, {version.parameters.bar_minutes}m, {version.parameters.timezone}. Dichiara un singolo contratto effettivo (non il simbolo continuo), senza rollover implicito. Nessuna fonte/diritto/calendario certificato.</p>
  <fieldset disabled={Boolean(blocked)}>
  <div className="sl-form-grid">
  <label>Contratto specifico<input value={fields.contract_symbol} maxLength={32} onChange={e=>field('contract_symbol',e.target.value.toUpperCase())}/></label>
  <label>Valuta (ISO 3 lettere)<input value={fields.currency} maxLength={3} onChange={e=>field('currency',e.target.value.toUpperCase())}/></label>
  <label>Tick minimo dichiarato<input inputMode="decimal" value={fields.tick_size} onChange={e=>field('tick_size',e.target.value)}/></label>
  <label>Quantità simulata<input type="number" min={1} max={999} step={1} value={fields.quantity} onChange={e=>field('quantity',e.target.value)}/></label>
  <label>Valore del punto dichiarato<input inputMode="decimal" value={fields.point_value} onChange={e=>field('point_value',e.target.value)}/></label>
  <label>Cutoff ISO con fuso/UTC<input value={fields.as_of} placeholder="2026-03-10T23:00:00Z" maxLength={40} onChange={e=>field('as_of',e.target.value)}/></label>
  <label>Fonte e descrizione dei dati<input value={fields.source_description} maxLength={256} onChange={e=>field('source_description',e.target.value)}/></label></div>
  <p className="sl-help">Due CSV con virgola, decimali con punto, timestamp ISO con fuso. La data seduta è locale e le date/orari devono descrivere la seduta effettiva del contratto. Una sola seduta per data. Non inferiamo festività, chiusure, rollover o volumi. Disponibilità di ogni barra almeno pari alla chiusura: eventuali ritardi/mancanze rendono la prima opportunità non risolta, non saltata.</p>
  <label>Calendario CSV (max 16 sedute)<input data-orb-file="sessions" type="file" accept=".csv,text/csv" onChange={e=>{const f=e.target.files?.[0];setSessions(null);setRights(false);setResult(null);if(f)run(async()=>setSessions(normalizedCsv(await readFile(f),SESSION_COLUMNS,[],16)));e.target.value='';}}/></label><p className="sl-help">Intestazioni: {SESSION_COLUMNS.join(', ')} · {sessions?.length??0} righe.</p>
  <label>Barre OHLC CSV (max 4096)<input data-orb-file="bars" type="file" accept=".csv,text/csv" onChange={e=>{const f=e.target.files?.[0];setBars(null);setRights(false);setResult(null);if(f)run(async()=>setBars(normalizedCsv(await readFile(f),SESSION_ORB_BAR_COLUMNS,[],4096)));e.target.value='';}}/></label><p className="sl-help">Intestazioni: {SESSION_ORB_BAR_COLUMNS.join(', ')} · {bars?.length??0} righe.</p>
  <label className="sl-check"><input type="checkbox" checked={rights} onChange={e=>{setRights(e.target.checked);setResult(null);}}/> Confermo di poter usare temporaneamente questi dati. Nessuna conservazione prevista.</label>
  <button type="button" disabled={!valid} onClick={()=>{setResult(null);run(async()=>{if(!valid||!sessions||!bars)throw new Error('Dati e diritti mancanti.');const {as_of,source_description,...instrument}=fields;setResult(await submit({source_kind:'caller_declared_retrospective',source_description,rights_asserted:true,as_of,instrument:{...instrument,root_symbol:version.parameters.symbol,rollover:'single_contract_no_roll'},sessions,bars}));});}}>Esegui simulazione ORB non salvata</button>
  </fieldset>{blocked&&<p role="status">{blocked}</p>}{result&&<SessionOrbResult data={result}/>}</section>;
}
