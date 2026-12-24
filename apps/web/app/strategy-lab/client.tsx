'use client';

import Link from 'next/link';
import {useEffect, useRef, useState} from 'react';
import {flushSync} from 'react-dom';
import {SESSION_GENERATION_HEADER, StrategySessionGate} from './session-gate';

type Obj = Record<string, unknown>;
type Strategy = {id: string; name: string; revision: number; active_version_id: string | null};
type Version = {version_id: string; version_number: number; strategy_name: string; content_hash: string; is_active: boolean};
type Run = {run_id: string; version_id: string; run_kind: string; created_at: string};
type Page<T> = {items: T[]; next: string | null};
const ROOT = '/api/strategy-lab/strategies';
const LIMIT = 25;
const MAX_INPUT_BYTES = 2_000_000;
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const RULES = [
  ['breakout_20_closes', 'Breakout delle chiusure', 'lookback (facoltativo)'],
  ['bull_flag', 'Bull flag', 'impulse_bars, flag_bars, min_impulse_pct, max_retrace_pct, max_flag_volume_ratio, breakout_volume_multiple'],
  ['ma20_reclaim', 'Recupero media mobile', 'period (facoltativo)'],
  ['rsi_bounce', 'Rimbalzo RSI', 'period, oversold'],
  ['orb', 'Opening range breakout', 'session_open, session_end (ISO con fuso), range_minutes, bar_minutes, min_volume'],
] as const;

class ApiFault extends Error {
  status: number;
  constructor(status: number, message: string) { super(message); this.status = status; }
}
function object(value: unknown): Obj {
  if (typeof value !== 'object' || value === null || Array.isArray(value)) throw new Error('Dati della risposta non validi.');
  return value as Obj;
}
function string(value: unknown): string {
  if (typeof value !== 'string') throw new Error('Dati della risposta non validi.');
  return value;
}
function id(value: unknown): string {
  const parsed = string(value);
  if (!UUID.test(parsed)) throw new Error('Identificativo non valido.');
  return parsed;
}
function integer(value: unknown): number {
  if (typeof value !== 'number' || !Number.isSafeInteger(value) || value < 1) throw new Error('Revisione non valida.');
  return value;
}
function strategy(value: unknown): Strategy {
  const row = object(value);
  return {id: id(row.id), name: string(row.name), revision: integer(row.revision), active_version_id: row.active_version_id === null ? null : id(row.active_version_id)};
}
function version(value: unknown): Version {
  const row = object(value);
  if (typeof row.is_active !== 'boolean') throw new Error('Stato versione non valido.');
  return {version_id: id(row.version_id), version_number: integer(row.version_number), strategy_name: string(row.strategy_name), content_hash: string(row.content_hash), is_active: row.is_active};
}
function run(value: unknown): Run {
  const row = object(value);
  return {run_id: id(row.run_id), version_id: id(row.version_id), run_kind: string(row.run_kind), created_at: string(row.created_at)};
}
function page<T>(raw: unknown, parse: (value: unknown) => T, method: 'cursor' | 'version'): Page<T> {
  const value = object(raw);
  if (!Array.isArray(value.items) || value.items.length > LIMIT || typeof value.has_more !== 'boolean') throw new Error('Pagina non valida.');
  const next = method === 'cursor' ? value.next_cursor : value.next_before_version_number;
  if (value.has_more !== (next !== null)) throw new Error('Paginazione non valida.');
  return {items: value.items.map(parse), next: next === null ? null : method === 'cursor' ? string(next) : String(integer(next))};
}
function query(next: string | null, kind: 'cursor' | 'version' = 'cursor'): string {
  const params = new URLSearchParams({limit: String(LIMIT)});
  if (next !== null) params.set(kind === 'cursor' ? 'cursor' : 'before_version_number', next);
  return '?' + params.toString();
}
function unique<T>(items: T[], key: (item: T) => string): T[] {
  return Array.from(new Map(items.map(item => [key(item), item])).values());
}
function jsonObject(text: string): Obj {
  if (new TextEncoder().encode(text).length > MAX_INPUT_BYTES) throw new Error('Il JSON supera il limite consentito.');
  try { return object(JSON.parse(text)); }
  catch { throw new Error('Inserisci un oggetto JSON valido.'); }
}
function errorMessage(status: number, raw: unknown): string {
  if (status === 401) return 'Sessione non disponibile o scaduta. È necessario accedere con un account autorizzato; poi aggiorna.';
  if (status === 403) return 'Richiesta non autorizzata. Aggiorna la sessione prima di riprovare.';
  if (status === 404) return 'Risorsa non disponibile per questa sessione.';
  if (status === 412 || status === 409) return 'Conflitto di revisione o richiesta già associata a dati diversi. Aggiorna e verifica prima di riprovare.';
  if (status === 503) return 'Strategy Lab o il sistema di sessione non sono configurati/disponibili.';
  if (status >= 500) return 'Il servizio non è raggiungibile. Se hai appena inviato una richiesta, verificane prima l’esito.';
  try { const message = object(object(raw).error).message; if (typeof message === 'string') return message; }
  catch { /* use safe default */ }
  return `Richiesta non completata (${status}).`;
}

export default function StrategyLabClient() {
  const csrf = useRef<string | null>(null);
  const gate = useRef(new StrategySessionGate()).current;
  const needsExplicitLoad = useRef(false);
  const uncertainWrite = useRef(false);
  const verifyPrevious = useRef(false);
  const [sessionVisible, setSessionVisible] = useState(false);
  const [transitionWarning, setTransitionWarning] = useState(false);
  // Keep the exact idempotency key for an ambiguous transport failure, never in persistent storage.
  const pending = useRef<{fingerprint: string; key: string} | null>(null);
  const [canWrite, setCanWrite] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [hasPending, setHasPending] = useState(false);
  const [strategies, setStrategies] = useState<Page<Strategy>>({items: [], next: null});
  const [selected, setSelected] = useState<Strategy | null>(null);
  const [versions, setVersions] = useState<Page<Version>>({items: [], next: null});
  const [runs, setRuns] = useState<Page<Run>>({items: [], next: null});
  const [details, setDetails] = useState<{title: string; data: Obj} | null>(null);
  const [name, setName] = useState('');
  const [rule, setRule] = useState<string>(RULES[0][0]);
  const [parameters, setParameters] = useState('{"lookback":"20"}');
  const [engineVersion, setEngineVersion] = useState('engine-v1');
  const [reason, setReason] = useState('');
  const [versionId, setVersionId] = useState('');
  const [promotionReason, setPromotionReason] = useState('');
  const [backtestInput, setBacktestInput] = useState('');

  function resetPending() { pending.current = null; setHasPending(false); }
  function clearSelection() {
    setSelected(null); setVersions({items: [], next: null}); setRuns({items: [], next: null});
    setVersionId(''); setDetails(null);
  }
  function activeTicket(): AbortController {
    const ticket = gate.current;
    if (!ticket || !gate.isCurrent(ticket)) throw new Error('Operazione interrotta.');
    return ticket;
  }
  function assertCurrent(ticket: AbortController) {
    if (!gate.isCurrent(ticket)) throw new Error('Operazione interrotta.');
  }
  function clearOwnerData(message: string) {
    const previousMayHaveWritten = pending.current !== null || uncertainWrite.current;
    gate.interrupt(true); needsExplicitLoad.current = true;
    csrf.current = null; setCanWrite(false); setSessionVisible(false); setBusy(false);
    setLoaded(false); setStrategies({items: [], next: null}); clearSelection(); resetPending();
    setName(''); setRule(RULES[0][0]); setParameters('{"lookback":"20"}'); setEngineVersion('engine-v1');
    setBacktestInput(''); setReason(''); setPromotionReason(''); setNotice(''); setError(message);
    uncertainWrite.current = false;
    if (previousMayHaveWritten) { verifyPrevious.current = true; setTransitionWarning(true); }
  }
  function shieldOwnerData() {
    // Hide and stop prior operations immediately on visibility/focus changes.
    // Drafts stay in memory ONLY until the old marker is revalidated; a
    // mismatch clears them all, without retrying or leaking them to the new owner.
    gate.interrupt(false); csrf.current = null; setCanWrite(false); setSessionVisible(false); setBusy(false);
    if (!needsExplicitLoad.current) { setNotice(''); setError(''); }
  }

  async function api(path: string, payload?: Obj, idempotent = false): Promise<Obj> {
    const ticket = activeTicket();
    const expected = gate.marker;
    const headers: Record<string, string> = {accept: 'application/json'};
    // A completely fresh session may perform only the initial list read.
    if (expected !== null) headers[SESSION_GENERATION_HEADER] = expected;
    else if (payload !== undefined || path !== ROOT + query(null)) throw new Error('Ricarica prima l’area riservata.');
    let body: string | undefined;
    if (payload !== undefined) {
      if (verifyPrevious.current) throw new Error('Verifica l’eventuale esito precedente prima di scrivere ancora.');
      if (!csrf.current || expected === null) throw new Error('Le scritture non sono abilitate per questa sessione.');
      body = JSON.stringify(payload);
      if (new TextEncoder().encode(body).length > MAX_INPUT_BYTES) throw new Error('Il JSON supera il limite consentito.');
      headers['content-type'] = 'application/json'; headers['x-csrf-token'] = csrf.current;
      if (idempotent) {
        const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(path + '\n' + body));
        assertCurrent(ticket); // focus/session may have changed during digest
        const fingerprint = Array.from(new Uint8Array(digest), byte => byte.toString(16).padStart(2, '0')).join('');
        if (pending.current && pending.current.fingerprint !== fingerprint) throw new Error('Una richiesta precedente ha esito incerto. Verifica prima lo storico, quindi ripeti la stessa richiesta o chiudi il tentativo.');
        if (!pending.current) { pending.current = {fingerprint, key: crypto.randomUUID()}; setHasPending(true); }
        headers['idempotency-key'] = pending.current.key;
      } else if (pending.current) {
        throw new Error('Verifica l’esito della richiesta precedente prima di scrivere ancora.');
      }
    }
    assertCurrent(ticket);
    if (payload !== undefined) uncertainWrite.current = true;
    let response: Response;
    try { response = await fetch(path, {method: payload === undefined ? 'GET' : 'POST', credentials: 'same-origin', cache: 'no-store', redirect: 'error', body, headers, signal: ticket.signal}); }
    catch { assertCurrent(ticket); throw new ApiFault(502, 'Connessione interrotta. Verifica l’esito della richiesta; non viene effettuato alcun reinvio automatico.'); }
    assertCurrent(ticket);
    let data: unknown;
    try { data = await response.json(); }
    catch { assertCurrent(ticket); throw new ApiFault(502, 'Risposta del servizio non valida.'); }
    assertCurrent(ticket);
    let sessionChanged = false;
    if (response.status === 409) {
      try { sessionChanged = object(object(data).error).code === 'session_changed'; } catch { /* ordinary conflict */ }
    }
    if (sessionChanged || (response.ok && !gate.observe(response.headers.get(SESSION_GENERATION_HEADER)))) {
      const message = 'La sessione è cambiata o non è verificabile. I dati precedenti sono stati rimossi. Aggiorna l’elenco per ripartire.';
      clearOwnerData(message); throw new ApiFault(409, message);
    }
    if (response.status === 401 || response.status === 403 || response.status === 404) {
      const message = errorMessage(response.status, data);
      clearOwnerData(message); throw new ApiFault(response.status, message);
    }
    // Only successful responses tagged with the same verified generation may
    // replace CSRF or enable UI writes. No response after interruption applies.
    if (response.ok) {
      csrf.current = response.headers.get('x-csrf-token'); setCanWrite(csrf.current !== null);
    }
    if (payload !== undefined && (response.ok || (response.status < 500 && response.status !== 429))) {
      uncertainWrite.current = false;
      if (idempotent) resetPending();
    }
    if (!response.ok) throw new ApiFault(response.status, errorMessage(response.status, data));
    return object(data);
  }

  async function action(work: () => Promise<void>) {
    const ticket = gate.begin();
    if (!ticket) return;
    setBusy(true); setError(''); setNotice('');
    try { await work(); }
    catch (exception) { if (gate.isCurrent(ticket)) setError(exception instanceof Error ? exception.message : 'Operazione non completata.'); }
    finally { if (gate.finish(ticket)) setBusy(false); }
  }
  async function refreshList() {
    const ticket = activeTicket();
    setSessionVisible(false); setLoaded(false); setStrategies({items: [], next: null}); clearSelection();
    const result = page(await api(ROOT + query(null)), strategy, 'cursor');
    assertCurrent(ticket);
    setStrategies(result); setLoaded(true); setSessionVisible(true);
  }
  async function selectStrategy(strategyId: string) {
    const ticket = activeTicket();
    clearSelection();
    const path = `${ROOT}/${id(strategyId)}`;
    const row = strategy((await api(path)).strategy);
    assertCurrent(ticket);
    if (row.id !== strategyId) throw new Error('Risposta strategia incoerente.');
    const versionPage = page(await api(path + '/versions' + query(null, 'version')), version, 'version');
    assertCurrent(ticket);
    const runPage = page(await api(path + '/runs' + query(null)), run, 'cursor');
    assertCurrent(ticket);
    setSelected(row); setName(row.name); setVersions(versionPage); setRuns(runPage);
    setVersionId(versionPage.items.find(item => item.is_active)?.version_id ?? versionPage.items[0]?.version_id ?? '');
  }
  useEffect(() => {
    let timer: ReturnType<typeof setTimeout> | null = null;
    function cancelTimer() { if (timer !== null) clearTimeout(timer); timer = null; }
    function hide() {
      cancelTimer();
      flushSync(shieldOwnerData);
    }
    function verify() {
      if (document.visibilityState === 'hidden' || needsExplicitLoad.current) return;
      hide();
      // Coalesce focus + visibility + BFCache restoration into one scoped read.
      timer = setTimeout(() => {
        timer = null;
        if (document.visibilityState === 'hidden' || needsExplicitLoad.current) return;
        void action(async () => {
          const ticket = activeTicket();
          const result = page(await api(ROOT + query(null)), strategy, 'cursor');
          assertCurrent(ticket);
          setStrategies(result); setLoaded(true); setSessionVisible(true);
        });
      }, 0);
    }
    function visibility() { if (document.visibilityState === 'hidden') hide(); else verify(); }
    function pageShow(event: PageTransitionEvent) { if (event.persisted) verify(); }
    document.addEventListener('visibilitychange', visibility);
    window.addEventListener('focus', verify);
    window.addEventListener('pagehide', hide);
    window.addEventListener('pageshow', pageShow);
    if (document.visibilityState !== 'hidden') void action(refreshList);
    return () => {
      cancelTimer(); gate.interrupt(false);
      document.removeEventListener('visibilitychange', visibility);
      window.removeEventListener('focus', verify);
      window.removeEventListener('pagehide', hide);
      window.removeEventListener('pageshow', pageShow);
    };
  }, []);

  async function moreStrategies() {
    const ticket = activeTicket();
    if (!strategies.next) return;
    const result = page(await api(ROOT + query(strategies.next)), strategy, 'cursor');
    assertCurrent(ticket);
    setStrategies({items: unique([...strategies.items, ...result.items], row => row.id), next: result.next});
  }
  async function moreVersions() {
    const ticket = activeTicket();
    if (!selected || !versions.next) return;
    const result = page(await api(`${ROOT}/${selected.id}/versions` + query(versions.next, 'version')), version, 'version');
    assertCurrent(ticket);
    setVersions({items: unique([...versions.items, ...result.items], row => row.version_id), next: result.next});
  }
  async function moreRuns() {
    const ticket = activeTicket();
    if (!selected || !runs.next) return;
    const result = page(await api(`${ROOT}/${selected.id}/runs` + query(runs.next)), run, 'cursor');
    assertCurrent(ticket);
    setRuns({items: unique([...runs.items, ...result.items], row => row.run_id), next: result.next});
  }
  function versionPayload(): Obj {
    if (!name.trim() || !engineVersion.trim()) throw new Error('Nome e versione motore sono obbligatori.');
    const values = jsonObject(parameters);
    if (Object.values(values).some(value => typeof value !== 'string')) throw new Error('I parametri devono essere coppie nome/valore testuali (anche i numeri come stringhe).');
    return {name: name.trim(), version: {rule, parameters: values, engine_version: engineVersion.trim(), decision: 'experimental', reason}};
  }
  async function saveStrategy(append: boolean) {
    const ticket = activeTicket();
    const payload = versionPayload();
    if (append && !selected) throw new Error('Seleziona prima una strategia.');
    const path = append && selected ? `${ROOT}/${selected.id}/versions` : ROOT;
    if (append && selected) payload.expected_revision = selected.revision;
    const saved = strategy((await api(path, payload, true)).strategy);
    assertCurrent(ticket);
    setNotice('Versione salvata. Nessuna nuova versione viene attivata automaticamente.');
    await refreshList(); assertCurrent(ticket); await selectStrategy(saved.id); assertCurrent(ticket);
  }
  async function promote() {
    const ticket = activeTicket();
    if (!selected || !versionId || !promotionReason.trim()) throw new Error('Seleziona una versione e indica una motivazione.');
    const strategyId = selected.id;
    await api(`${ROOT}/${strategyId}/promotions`, {expected_revision: selected.revision, version_id: id(versionId), reason: promotionReason.trim()});
    assertCurrent(ticket);
    setPromotionReason(''); setNotice('Promozione confermata dal servizio.');
    await refreshList(); assertCurrent(ticket); await selectStrategy(strategyId); assertCurrent(ticket);
  }
  async function showVersion(item: Version) {
    const ticket = activeTicket();
    if (!selected) return;
    const value = object((await api(`${ROOT}/${selected.id}/versions/${item.version_id}`)).version);
    assertCurrent(ticket);
    if (value.version_id !== item.version_id || value.strategy_id !== selected.id) throw new Error('Risposta versione incoerente.');
    setDetails({title: `Versione ${item.version_number}`, data: value});
  }
  async function showRun(item: Run) {
    const ticket = activeTicket();
    if (!selected) return;
    const value = object((await api(`${ROOT}/${selected.id}/runs/${item.run_id}`)).run);
    assertCurrent(ticket);
    if (value.run_id !== item.run_id || value.strategy_id !== selected.id) throw new Error('Risposta test incoerente.');
    setDetails({title: 'Dettagli del test', data: value});
  }
  async function executeBacktest() {
    const ticket = activeTicket();
    if (!selected || !versionId) throw new Error('Seleziona la versione da collaudare.');
    const input = jsonObject(backtestInput);
    if (Object.keys(input).some(key => !['manifest','bars','cost_model'].includes(key)) || !Array.isArray(input.bars)) throw new Error('Il file deve contenere soltanto manifest, bars e cost_model.');
    const payload = {version_id: id(versionId), manifest: object(input.manifest), bars: input.bars, cost_model: object(input.cost_model)};
    const strategyId = selected.id;
    const saved = object((await api(`${ROOT}/${strategyId}/backtests`, payload, true)).run);
    assertCurrent(ticket);
    const savedId = id(saved.run_id);
    setNotice('Backtest simulato registrato dal servizio.');
    const history = page(await api(`${ROOT}/${strategyId}/runs` + query(null)), run, 'cursor');
    assertCurrent(ticket);
    setRuns(history); setDetails({title: `Esito backtest ${savedId}`, data: saved});
  }
  async function logout() {
    const ticket=activeTicket();
    if(!csrf.current||!gate.marker)throw new Error('Aggiorna la sessione prima di uscire.');
    const response=await fetch('/api/auth/logout',{method:'POST',credentials:'same-origin',cache:'no-store',redirect:'error',signal:ticket.signal,headers:{'x-csrf-token':csrf.current,[SESSION_GENERATION_HEADER]:gate.marker}});
    assertCurrent(ticket);
    if(response.status!==204){if(response.status===401){clearOwnerData('Sessione non disponibile.');window.location.replace('/login');return;}throw new Error('Disconnessione non completata. Aggiorna la sessione e riprova.');}
    clearOwnerData('');window.location.replace('/login');
  }
  const selectedVersion = versions.items.find(item => item.version_id === versionId);
  return (
    <main className="strategy-live" aria-busy={busy}>
      <div className="sl-heading">
        <div><p className="sl-kicker">TRADE-X · SOLO ANALISI E SIMULAZIONE</p><h1>Strategy Lab</h1><p>Le tue strategie, versioni e risultati effettivamente registrati. Nessun ordine o feed live.</p></div>
      </div>
      <div className="sl-toolbar">
        <button type="button" disabled={busy} onClick={() => { needsExplicitLoad.current = false; void action(refreshList); }}>Aggiorna elenco e sessione</button>
        {loaded&&sessionVisible&&<button type="button" disabled={busy||!canWrite} onClick={()=>void action(logout)}>Esci</button>}
        <span aria-live="polite">{busy ? 'Operazione in corso…' : loaded && sessionVisible ? (canWrite ? 'Sessione autorizzata' : 'Sola lettura · scritture non abilitate') : 'Nessun dato caricato'}</span>
      </div>
      {error && <p className="sl-error" role="alert">{error}</p>}
      {notice && <p className="sl-notice" role="status">{notice}</p>}
      {transitionWarning && <section className="sl-panel sl-warning" role="alert"><p>Una richiesta precedente potrebbe essere stata eseguita. Verifica l’esito prima di effettuare nuove scritture; nessun dato, chiave o richiesta precedente è stato mantenuto.</p><button type="button" disabled={busy} onClick={() => { verifyPrevious.current = false; setTransitionWarning(false); }}>Ho verificato, continua</button></section>}

      {hasPending && sessionVisible && !busy && <section className="sl-panel sl-warning">
        <p>Una richiesta potrebbe essere già stata eseguita. La stessa richiesta riutilizza la sua chiave, senza invii automatici. Controlla prima lo storico.</p>
        <button type="button" onClick={() => { if (window.confirm('Hai verificato l’esito nello storico? Chiudere il tentativo potrebbe consentire un nuovo inserimento.')) { resetPending(); uncertainWrite.current = false; } }}>Chiudi tentativo dopo verifica</button>
      </section>}
      {(!loaded || !sessionVisible) && !busy && <section className="sl-panel"><h2>Area riservata</h2><p>Accedi con l’account Google autorizzato. I tuoi dati non verranno mostrati prima che la sessione sia verificata.</p><Link href="/login">Accedi con Google →</Link></section>}
      {loaded && sessionVisible && <>
        <div className="sl-columns">
          <section className="sl-panel" aria-labelledby="sl-list-title">
            <h2 id="sl-list-title">Le mie strategie</h2>
            {strategies.items.length === 0 && <p>Nessuna strategia registrata.</p>}
            <ul className="sl-list">{strategies.items.map(item => <li key={item.id}>
              <button type="button" disabled={busy} aria-pressed={selected?.id === item.id} onClick={() => void action(() => selectStrategy(item.id))}>
                <strong>{item.name}</strong><small>Revisione {item.revision} · {item.active_version_id ? 'Ha una versione attiva' : 'Inattiva'}</small>
              </button>
            </li>)}</ul>
            {strategies.next && <button type="button" disabled={busy} onClick={() => void action(moreStrategies)}>Carica altre strategie</button>}
          </section>
          <section className="sl-panel" aria-labelledby="sl-create-title">
            <h2 id="sl-create-title">Crea strategia o nuova versione</h2>
            <fieldset disabled={busy || !canWrite || transitionWarning}>
              <label>Nome della strategia<input value={name} onChange={event => setName(event.target.value)} maxLength={160} /></label>
              <label>Regola<select value={rule} onChange={event => { setRule(event.target.value); setParameters(event.target.value === 'breakout_20_closes' ? '{"lookback":"20"}' : '{}'); }}>
                {RULES.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
              </select></label>
              <label>Parametri JSON (valori testuali)<textarea value={parameters} onChange={event => setParameters(event.target.value)} rows={4} maxLength={50000} /></label>
              <p className="sl-help">Parametri previsti: {RULES.find(entry => entry[0] === rule)?.[2]}. I parametri sono verificati dal motore.</p>
              <label>Versione motore<input value={engineVersion} onChange={event => setEngineVersion(event.target.value)} maxLength={80} /></label>
              <label>Motivazione della versione<input value={reason} onChange={event => setReason(event.target.value)} maxLength={1000} /></label>
              <div className="sl-actions"><button type="button" onClick={() => void action(() => saveStrategy(false))}>Crea nuova strategia</button>
                <button type="button" disabled={!selected} onClick={() => void action(() => saveStrategy(true))}>Aggiungi versione alla selezionata</button></div>
            </fieldset>
          </section>
        </div>
        {selected && <>
          <section className="sl-panel">
            <h2>{selected.name}</h2><p>Revisione {selected.revision} · Versione attiva: {selected.active_version_id ?? 'nessuna'}</p>
            <h3>Versioni immutabili</h3>
            {!versions.items.length && <p>Nessuna versione disponibile.</p>}
            <ul className="sl-list">{versions.items.map(item => <li key={item.version_id}>
              <button type="button" disabled={busy} onClick={() => void action(() => showVersion(item))}>
                Versione {item.version_number} · {item.is_active ? 'Attiva' : 'Non attiva'}<small>{item.strategy_name} · {item.content_hash.slice(0, 12)}</small>
              </button>
            </li>)}</ul>
            {versions.next && <button type="button" disabled={busy} onClick={() => void action(moreVersions)}>Carica altre versioni</button>}
            <label>Versione da utilizzare<select disabled={busy || !versions.items.length} value={versionId} onChange={event => setVersionId(event.target.value)}>
              <option value="" disabled>Seleziona una versione</option>
              {versions.items.map(item => <option value={item.version_id} key={item.version_id}>v{item.version_number} {item.is_active ? '· Attiva' : ''}</option>)}
            </select></label>
            <fieldset disabled={busy || !canWrite || transitionWarning}>
              <label>Motivo della promozione<input value={promotionReason} onChange={event => setPromotionReason(event.target.value)} maxLength={1000} /></label>
              <button type="button" disabled={!selectedVersion || selectedVersion.is_active || !promotionReason.trim()} onClick={() => void action(promote)}>Attiva versione selezionata</button>
            </fieldset>
          </section>
          <div className="sl-columns">
            <section className="sl-panel" aria-labelledby="sl-backtest-title">
              <h2 id="sl-backtest-title">Backtest simulato</h2>
              <p>Versione selezionata: {selectedVersion ? `v${selectedVersion.version_number}` : 'nessuna'}. Importa i dati normalizzati di cui disponi; nessun dato esterno viene scaricato.</p>
              <p className="sl-help">Il JSON contiene tre sezioni: <code>manifest</code> (intervallo, as_of, expected_interval_seconds, dataset_snapshot_hash SHA-256, calendar_version, trade_spec ed execution_policy), <code>bars</code> (array symbol, bar_start, bar_end, available_at, open, high, low, close, volume), <code>cost_model</code> (versione e costi). I prezzi e costi decimali vanno come stringhe; hash e disponibilità temporale sono verificati dal motore. Non è una previsione finanziaria.</p>
              <fieldset disabled={busy || !canWrite || transitionWarning}>
                <label>Importa file JSON<input type="file" accept="application/json,.json" onChange={event => {
                  const file = event.target.files?.[0]; if (!file) return;
                  void action(async () => { if (file.size > MAX_INPUT_BYTES) throw new Error('Il file supera il limite consentito.'); const ticket = activeTicket(); const text = await file.text(); assertCurrent(ticket); setBacktestInput(text); });
                }} /></label>
                <label>Dati JSON del test<textarea rows={10} value={backtestInput} onChange={event => setBacktestInput(event.target.value)} placeholder={'{"manifest": {...}, "bars": [...], "cost_model": {...}}'} /></label>
                <button type="button" disabled={!selectedVersion || !backtestInput.trim()} onClick={() => void action(executeBacktest)}>Esegui backtest</button>
              </fieldset>
            </section>
            <section className="sl-panel" aria-labelledby="sl-history-title">
              <h2 id="sl-history-title">Storico dei test</h2>
              {!runs.items.length && <p>Nessun test registrato.</p>}
              <ul className="sl-list">{runs.items.map(item => <li key={item.run_id}><button type="button" disabled={busy} onClick={() => void action(() => showRun(item))}>
                {item.run_kind === 'backtest' ? 'Backtest' : item.run_kind === 'forward' ? 'Forward test' : item.run_kind}<small>{item.created_at} · {item.run_id.slice(0, 8)}</small>
              </button></li>)}</ul>
              {runs.next && <button type="button" disabled={busy} onClick={() => void action(moreRuns)}>Carica altri test</button>}
              <p className="sl-help">I forward test registrati appaiono qui; questa pagina non avvia un processo automatico.</p>
            </section>
          </div>
          {details && <section className="sl-panel"><div className="sl-toolbar"><h2>{details.title}</h2><button type="button" onClick={() => setDetails(null)}>Chiudi dettagli</button></div><pre className="sl-json">{JSON.stringify(details.data, null, 2)}</pre></section>}
        </>}
      </>}
    </main>
  );
}
