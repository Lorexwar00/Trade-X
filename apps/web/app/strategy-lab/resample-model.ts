import type {Obj} from './builder-model';
import type {StreamDoc} from './advanced-builder-model';
export type Derivation={target:string;source:string};
export function derivationOptions(streams:StreamDoc[],target:string):StreamDoc[]{
 const t=streams.find(s=>s.id===target);if(!t)return [];
 return streams.filter(s=>s.id!==t.id&&s.bar_mode==='fixed'&&s.symbol===t.symbol&&s.mic===t.mic&&s.feed===t.feed&&s.currency===t.currency&&s.interval_seconds<t.interval_seconds&&(t.bar_mode==='session_day'||t.interval_seconds%s.interval_seconds===0));
}
export function normalizeDerivations(streams:StreamDoc[],m:Derivation[]):Derivation[]{
 if(!Array.isArray(m)||m.length>7||m.some(x=>!x||typeof x.target!=='string'||typeof x.source!=='string'||Object.keys(x).sort().join(',')!=='source,target'))throw Error('Mappatura aggregazione non valida.');
 const targets=new Set(m.map(x=>x.target));if(targets.size!==m.length||m.some(x=>targets.has(x.source)||!derivationOptions(streams,x.target).some(s=>s.id===x.source)))throw Error('Aggregazione richiede stream sorgente originale compatibile, senza catene.');
 return m.map(x=>({target:x.target,source:x.source})).sort((a,b)=>a.target<b.target?-1:a.target>b.target?1:0);
}
export function datasetWithDerivations(raw:Obj,streams:StreamDoc[],m:Derivation[]):Obj{
 const selected=normalizeDerivations(streams,m);
 if(raw.derive_streams!==undefined){const persisted=normalizeDerivations(streams,raw.derive_streams as Derivation[]);if(JSON.stringify(persisted)!==JSON.stringify(selected))throw Error('La mappatura nel file non coincide con quella selezionata.');}
 if(!selected.length)return raw;
 if(!Array.isArray(raw.streams)||raw.streams.some(x=>{
  if(typeof x!=='object'||x===null||!('stream' in x))return false;
  const stream=x.stream;if(typeof stream!=='object'||stream===null||!('id' in stream))return false;
  const id=stream.id;return selected.some(s=>s.target===id);
 }))throw Error('Il file deve omettere gli stream da aggregare: non si sovrascrivono dati già forniti.');
 return {...raw,derive_streams:selected};
}
