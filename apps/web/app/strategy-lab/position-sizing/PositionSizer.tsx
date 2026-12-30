'use client'
import {useState} from 'react'
import {simulate, type Inputs} from './model'

export function PositionSizer() {
  const [x,set] = useState<Inputs>({unit:'pip',mode:'%'})
  const [result,show] = useState<ReturnType<typeof simulate>>()
  const [error,warn] = useState('')
  function update(key:keyof Inputs, value:string) {
    show(undefined)
    warn('')
    const clear = ['unit','symbol','quote','account'].includes(key)
    set({...x,...(clear ? {rate:'',at:'',contract:'',pip:'',value:'',min:'',notional:'',step:'',margin:'',available:'',
      fees:'',spread:'',slippage:'',stop:''} : {}),[key]:value})
  }
  function field(key:keyof Inputs,label:string,options?:string[]) {
    const props = {name:key,value:x[key] ?? ''}
    return <label style={{display:'grid',gap:4}}>{label}
      {options ? <select {...props} onChange={e=>update(key,e.target.value)}>
        {options.map(o=><option key={o} value={o}>{o==='cash'?'Importo':o}</option>)}
      </select> : <input {...props} style={{minWidth:0}} autoComplete="off"
        onChange={e=>update(key,e.target.value)} />}
    </label>
  }
  const lot = x.unit==='pip'?'lotto':'contratto'
  const currency = x.account || 'conto'
  return <details className="sl-card">
    <summary style={{cursor:'pointer'}}>Dimensionamento posizione · simulazione</summary>
    <p>Nessun ordine o consiglio. Usa dati manuali dello stesso istante UTC. Inserisci 0 per costi nulli.
      Spread, slippage e commissioni possono aumentare la perdita oltre la stima.</p>
    <form onSubmit={e=>{
      e.preventDefault()
      try {show(simulate(x))} catch(err) {warn((err as Error).message)}
    }}>
      <div style={{display:'grid',gap:12,gridTemplateColumns:'repeat(auto-fit,minmax(min(100%,210px),1fr))'}}>
        {field('unit','Unità di distanza',['pip','tick','punto'])}
        {field('symbol','Strumento (FX es. EUR/USD)')}
        {field('account','Valuta conto (ABC)')}
        {field('quote','Valuta quotata (ABC)')}
        {field('at','Dati UTC (AAAA-MM-GGThh:mmZ)')}
        {x.account!==x.quote && field('rate',currency+' per 1 '+(x.quote||'quotata'))}
        {field('capital','Capitale · '+currency)}
        {field('mode','Tipo di rischio',['%','cash'])}
        {field('risk','Rischio · '+(x.mode==='%'?'%':currency))}
        {x.unit==='pip'?<>
          {field('contract','Unità base per lotto')}
          {field('pip','Ampiezza pip in prezzo')}
        </>:field('value','Valore '+x.unit+' per contratto · '+x.quote)}
        {field('stop','Stop · '+x.unit)}
        {field('min','Minimo · '+lot)}
        {field('step','Incremento dal minimo · '+lot)}
        {field('spread','Spread extra · '+x.unit)}
        {field('slippage','Slippage totale · '+x.unit)}
        {field('fees','Commissioni A/R per '+lot+' · '+currency)}
        {field('notional','Nozionale per '+lot+' · '+currency+' (facoltativo)')}
        {field('margin','Margine per '+lot+' · '+currency+' (facoltativo)')}
        {field('available','Margine libero · '+currency+' (con margine)')}
      </div>
      <button type="submit">Calcola simulazione</button>
    </form>
    {error && <p role="alert">{error}</p>}
    {result && <div role="status" style={{overflowWrap:'anywhere'}}>
      <p>{result.symbol} · {result.at} · 1 {result.quote} = {result.rate} {currency}</p>
      <strong>Dimensione ({lot}) · {result.size}</strong>
      <p>Valore {result.unit} per {lot} · {result.perUnit} {currency} | Posizione · {result.positionValue} {currency}</p>
      <p>Budget · {result.budget} {currency} | Costi inclusi · {result.costs} {currency}</p>
      <p>Rischio effettivo · {result.effective} {currency} | Residuo · {result.residual} {currency}</p>
      <p>{result.margin ? 'Margine stimato · '+result.margin+' '+currency : 'Margine non verificato.'}
        {result.capped && ' Dimensione ridotta per il margine.'}</p>
      <p>{result.leverage ? 'Leva effettiva (troncata a 12 decimali) · '+result.leverage+'×' : 'Leva non verificata.'}</p>
    </div>}
  </details>
}
