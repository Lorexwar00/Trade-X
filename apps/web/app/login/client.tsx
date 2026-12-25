'use client';
import {useEffect,useState} from 'react';
export default function LoginClient(){
  const [busy,setBusy]=useState(false);const [error,setError]=useState('');
  useEffect(()=>{if(new URLSearchParams(window.location.search).get('status')==='failed')setError('Accesso non completato o account non autorizzato.');},[]);
  async function begin(){
    if(busy)return;setBusy(true);setError('');
    try{
      const response=await fetch('/api/auth/google/start',{method:'GET',credentials:'same-origin',cache:'no-store',redirect:'error',headers:{accept:'application/json','x-tx-auth-start':'1'}});
      if(!response.ok)throw new Error('Accesso Google non configurato o temporaneamente non disponibile.');
      const result:unknown=await response.json();
      if(!result||typeof result!=='object'||!('authorization_url' in result)||typeof result.authorization_url!=='string')throw new Error('Risposta di accesso non valida.');
      const url=new URL(result.authorization_url);
      if(url.origin!=='https://accounts.google.com'||url.pathname!=='/o/oauth2/v2/auth'||url.username||url.password||url.hash)throw new Error('Destinazione di accesso non valida.');
      window.location.assign(url.href);
    }catch(e){setError(e instanceof Error?e.message:'Accesso non disponibile.');setBusy(false);}
  }
  return <main className="strategy-live"><div className="sl-heading"><div><p className="sl-kicker">TRADE-X · SOLO ANALISI E SIMULAZIONE</p><h1>Accedi al tuo spazio</h1></div></div><section className="sl-panel"><h2>Area privata</h2><p>L'accesso è riservato all'account Google autorizzato. Nessuna password viene gestita da Trade-X.</p><button type="button" disabled={busy} onClick={()=>void begin()}>{busy?'Connessione a Google…':'Accedi con Google'}</button>{error&&<p role="alert" className="sl-error">{error}</p>}</section></main>;
}
