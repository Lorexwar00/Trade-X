'use client';
import {newManualCondition,manualConditionErrors,type ManualConditionDraft} from './manual-condition-draft';
const identities=[['source','Fonte'],['instrument','Strumento manuale (ID)'],['fieldSchema','Schema/versione campo'],['field','Campo (ID)'],['unit','Unità esatta']] as const;
export function ManualConditionEditor({conditions,enabled,onChange}:{conditions:ManualConditionDraft[];enabled:boolean;onChange:(conditions:ManualConditionDraft[])=>void}){
 const update=(id:string,patch:Partial<ManualConditionDraft>)=>onChange(conditions.map(x=>x.id===id?{...x,...patch}:x));
 return <section aria-label="Prerequisiti manuali"><h4>Strumenti manuali · AND obbligatorio</h4>
 <p className="sl-help">Configura le condizioni preliminari: ogni requisito deve essere superato prima dei filtri tecnici dello stadio. Identità inserite a mano, non ancora collegate a un registro verificato. Bozza temporanea: non usare per una strategia salvata o simulata.</p>
 {conditions.map((x,i)=>{const errors=manualConditionErrors(x);return <fieldset key={x.id}><legend>Prerequisito manuale {i+1}</legend>
 <div className="sl-form-grid">{identities.map(([k,label])=><label key={k}>{label}<input value={x[k]} maxLength={128} onChange={e=>update(x.id,{[k]:e.target.value})}/>{errors[k]&&<span role="alert">{errors[k]}</span>}</label>)}
 <label>Tipo campo<input readOnly value="Numerico decimale"/></label>
 <label>Valore<select value={x.selector} onChange={e=>update(x.id,{selector:e.target.value as ManualConditionDraft['selector']})}><option value="current">Attuale</option><option value="previous">Precedente</option><option value="delta">Differenza attuale − precedente</option></select></label>
 <label>Operatore<select value={x.operator} onChange={e=>update(x.id,{operator:e.target.value as ManualConditionDraft['operator']})}><option value="gt">Maggiore</option><option value="ge">Maggiore o uguale</option><option value="lt">Minore</option><option value="le">Minore o uguale</option><option value="eq">Uguale</option><option value="ne">Diverso</option></select></label>
 <label>Soglia ({x.unit||'unità dichiarata'})<input inputMode="decimal" value={x.threshold} onChange={e=>update(x.id,{threshold:e.target.value})}/>{errors.threshold&&<span role="alert">{errors.threshold}</span>}</label>
 <label>Validità massima (secondi)<input type="number" min={1} max={366*86400} step={1} value={x.maxAgeSeconds} onChange={e=>update(x.id,{maxAgeSeconds:Number(e.target.value)})}/>{errors.maxAgeSeconds&&<span role="alert">{errors.maxAgeSeconds}</span>}</label></div>
 <p className="sl-help">Un valore mancante, scaduto o non verificato impedisce il passaggio. Per precedente e differenza sono necessari due riferimenti distinti, entrambi freschi.</p>
 <button type="button" onClick={()=>onChange(conditions.filter(y=>y.id!==x.id))}>Rimuovi prerequisito manuale {i+1}</button></fieldset>;})}
 <button type="button" disabled={!enabled||conditions.length>=4} onClick={()=>onChange([...conditions,newManualCondition()])}>Aggiungi requisito manuale</button></section>;
}
