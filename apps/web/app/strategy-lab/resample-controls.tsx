'use client';
import {type StreamDoc} from './advanced-builder-model';
import {derivationOptions,type Derivation} from './resample-model';
export function ResampleControls({streams,value,onChange,prefix}:{streams:StreamDoc[];value:Derivation[];onChange:(m:Derivation[])=>void;prefix:string}){
 const options=streams.filter(t=>derivationOptions(streams,t.id).length>0);
 if(!options.length)return null;
 return <fieldset className="sl-form-grid"><legend>{prefix} aggregazione interna facoltativa</legend><p className="sl-help">Puoi omettere dal file uno stream superiore e derivarlo dalle barre inferiori dello stesso simbolo, MIC, feed e valuta. Non viene creato BBO o colmato un buco. Per D1 dichiarare trading_day in ogni segmento di seduta.</p>{options.map(t=>{const current=value.find(x=>x.target===t.id),usedAsSource=value.some(x=>x.source===t.id);return <label key={t.id}>{prefix} aggrega {t.id}<select value={current?.source??''} disabled={usedAsSource} onChange={e=>onChange([...value.filter(x=>x.target!==t.id),...(e.target.value?[{target:t.id,source:e.target.value}]:[])])}><option value="">Fornisco file di questo stream</option>{derivationOptions(streams,t.id).filter(s=>!value.some(m=>m.target===s.id)).map(s=><option key={s.id} value={s.id}>Deriva da {s.id} · {s.interval_seconds}s</option>)}</select></label>})}</fieldset>;
}
