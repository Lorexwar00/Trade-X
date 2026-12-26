/** Exact owner backtest visibility metadata. No erasure or backup claim. */
export type RunRetention={revision:number;state:'visible'|'hidden'|'expired';expires_at:string|null;managed:boolean;read_only_reason:'forward_or_checkpoint_read_only'|null;physical_erasure_verified:false};
export function readRunRetention(raw:unknown):RunRetention{
 if(typeof raw!=='object'||raw===null||Array.isArray(raw))throw Error('Metadati visibilità test non validi.');
 const r=raw as Record<string,unknown>,keys=['revision','state','expires_at','managed','read_only_reason','physical_erasure_verified'];
 if(Object.keys(r).length!==keys.length||keys.some(k=>!Object.hasOwn(r,k))||typeof r.revision!=='number'||!Number.isSafeInteger(r.revision)||r.revision<0||r.revision>33||!['visible','hidden','expired'].includes(String(r.state))||typeof r.managed!=='boolean'||r.read_only_reason!==(r.managed?null:'forward_or_checkpoint_read_only')||r.physical_erasure_verified!==false||!(r.expires_at===null||typeof r.expires_at==='string'&&Number.isFinite(Date.parse(r.expires_at)))||r.state==='hidden'&&(r.expires_at!==null||r.revision===0)||r.state==='expired'&&r.expires_at===null||r.revision===0&&(r.expires_at!==null||r.state!=='visible')||!r.managed&&(r.revision!==0||r.state!=='visible'))throw Error('Metadati visibilità test non coerenti.');
 return r as RunRetention;
}
export function runVisible(r:RunRetention,now=Date.now()){return r.state==='visible'&&(r.expires_at===null||Date.parse(r.expires_at)>now);}
export function canShortenRun(r:RunRetention,value:string,now=Date.now()){
 const expiry=Date.parse(value);return r.managed&&runVisible(r,now)&&r.revision<32&&Number.isFinite(expiry)&&expiry>now&&expiry<=now+365*86400000&&(r.expires_at===null||expiry<Date.parse(r.expires_at));
}
export function runDispositionRequest(r:RunRetention,action:string,value:string,confirmed:boolean,now=Date.now()){
 if(!confirmed||!r.managed||!runVisible(r,now)||!['hide','expire_at'].includes(action)||action==='expire_at'&&!canShortenRun(r,value,now))throw Error('Conferma una disposizione valida; la scadenza può solo essere abbreviata.');
 return {expected_revision:r.revision,action,expires_at:action==='hide'?null:new Date(value).toISOString(),confirmed:true};
}
