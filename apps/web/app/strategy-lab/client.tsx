'use client';
import {ManualRegistryPanel} from './manual-registry-panel';
import {ManualAlertPanel} from './manual-alert-panel';
import {alertAttemptAllows} from './manual-alert-policy-model';
import {datasetWithDerivations,type Derivation} from './resample-model';

import Link from 'next/link';
import {useEffect, useRef, useState} from 'react';
import {flushSync} from 'react-dom';
import {SESSION_GENERATION_HEADER, StrategySessionGate, isTemporaryPreviewPath} from './session-gate';
import {resolveVersionSelection,versionSelectionBlocked,versionPayloadAllowed,type VersionSelection} from './version-compatibility';
import {verifiedVersion, versionBacktestPolicy, cloneVersionDraft, verifyPortfolioVersions, type VerifiedVersion} from './version-policy';
import {PIPELINE_RULE,readFamilies,templateDraft,hydratePipeline,compileDraft,validateDraft,readExport,makeExport,type Family,type PipelineDraft} from './builder-model';
import {BuilderEditor,BuilderPreview,PipelineRunSummary} from './builder';
import {SESSION_ORB_RULE,validateSessionOrb} from './builder-model';
import {PositionSizer} from './position-sizing/PositionSizer';
import {SessionOrbEditor,SessionOrbResult,SessionOrbHistorical} from './session-orb';
import {HistoricalWizard} from './historical-wizard';
import {QuantImportWizard} from './quant-import-wizard';
import type {GuidedQuantSource} from './guided-quant-source';
import {ADVANCED_RULE,advancedTemplate,hydrateAdvanced,validateAdvanced,compileAdvanced,type AdvancedDraft} from './advanced-builder-model';
import {AdvancedBuilder,AdvancedPreview} from './advanced-builder';
import {hasManualDraft,MANUAL_DRAFT_BLOCK,manualNavigationTransition} from './manual-condition-draft';
import {CapitalPanel,CapitalSummary} from './capital-panel';
import {isTransientCapitalDetails} from './capital-preview-state';
import {ResearchPanel} from './research-panel';
import type {MemberDoc} from './research-csv';
import {WatchlistPanel,MonitoringPanel,type MonitoringPath} from './monitoring-panel';
import {AdaptivePanel} from './adaptive-panel';
import {ResearchHistoryPanel} from './research-history-panel';
import {PortfolioHistoryPanel} from './portfolio-history-panel';
import {AdjustmentPanel} from './adjustment-panel';
import {makeArchiveIntent, archiveRequest, type ArchiveIntent} from './archive-intent';
import {RunDispositionPanel} from './run-disposition-panel';
import {readRunRetention,runVisible,type RunRetention,type runDispositionRequest} from './run-retention-model';
import {watchRetentionDeadlines,type RetentionDeadline} from './retention-expiry';
import {DEFAULT_WORKSPACE_AREA, WORKSPACE_AREAS, workspacePanelVisible, needsQuantStatus, areaAfterSavedRun, type WorkspaceArea} from './workspace-navigation';

type Obj = Record<string, unknown>;
type Strategy = {id: string; name: string; revision: number; active_version_id: string | null; archived_at:string|null};
type Version = {version_id: string; version_number: number; strategy_name: string; content_hash: string; is_active: boolean};
type Run = {run_id: string; version_id: string; run_kind: string; created_at: string; retention?:RunRetention};
type RunVisibility = {strategyId:string;runId:string;retention:RunRetention};
type Page<T> = {items: T[]; next: string | null};
const ROOT = '/api/strategy-lab/strategies';
const LIMIT = 25;
const MAX_INPUT_BYTES = 2_000_000;
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const QUANT_RULE = 'quant_l1_residual_v1';
const PARAMETER_LABELS:Record<string,string>={lookback:'Lookback (barre chiuse)',period:'Periodo indicatore (barre)',oversold:'Soglia ipervenduto RSI (0–100)',range_minutes:'Durata range apertura (minuti)',bar_minutes:'Intervallo barra ORB (minuti)',min_volume:'Volume negoziato minimo (unità)',session_open:'Apertura seduta ORB (ISO con fuso)',session_end:'Chiusura seduta ORB (ISO con fuso)',impulse_bars:'Barre impulso',flag_bars:'Barre consolidamento',min_impulse_pct:'Impulso minimo (%)',max_retrace_pct:'Ritracciamento massimo (%)',max_flag_volume_ratio:'Rapporto volume flag/impulso',breakout_volume_multiple:'Moltiplicatore volume breakout',asset_symbol:'Simbolo asset',benchmark_symbol:'Simbolo benchmark',timeframe:'Intervallo decisionale',horizon_seconds:'Orizzonte (secondi)',confirmation_timeframe:'Intervallo superiore di conferma',max_quote_age_seconds:'Età massima quote (secondi)',queue_weight:'Peso sbilanciamento coda',residual_weight:'Peso residuo',probability_threshold:'Soglia probabilità ipotetica (0–1)',target_acceptance:'Accettazione obiettivo (0–1)',threshold_learning_rate:'Tasso adattamento soglia',threshold_min:'Soglia adattiva minima (0–1)',threshold_max:'Soglia adattiva massima (0–1)',risk_cap:'Limite rischio (frazione)',min_calibration_labels:'Minimo etichette calibrazione',latency_seconds:'Latenza simulata (secondi)',quantity:'Quantità simulata',fee_bps_per_side:'Commissione per lato (bps)',slippage_bps_per_side:'Slippage per lato (bps)'};
const PARAMETER_INTS=new Set(['lookback','period','range_minutes','bar_minutes','min_volume','impulse_bars','flag_bars','horizon_seconds','max_quote_age_seconds','min_calibration_labels','latency_seconds']);
const PARAMETER_TEXT=new Set(['session_open','session_end','asset_symbol','benchmark_symbol']);
const QUANT_FRAMES=['20s','1m','5m','15m','1h','4h','1D'];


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
  return {id: id(row.id), name: string(row.name), revision: integer(row.revision), active_version_id: row.active_version_id === null ? null : id(row.active_version_id),archived_at:row.archived_at==null?null:string(row.archived_at)};
}
function version(value: unknown): Version {
  const row = object(value);
  if (typeof row.is_active !== 'boolean') throw new Error('Stato versione non valido.');
  return {version_id: id(row.version_id), version_number: integer(row.version_number), strategy_name: string(row.strategy_name), content_hash: string(row.content_hash), is_active: row.is_active};
}
function run(value: unknown): Run {
  const row = object(value);
  return {run_id: id(row.run_id), version_id: id(row.version_id), run_kind: string(row.run_kind), created_at: string(row.created_at),...(row.retention===undefined?{}:{retention:readRunRetention(row.retention)})};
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
  if(status===409){try{if(object(object(raw).error).code==='strategy_archived')return 'Strategia archiviata: ripristinala prima di nuove attività.';}catch{/* ordinary conflict */}}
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
  const manualAttemptPending=useRef(false);
  const [manualAttemptVisible,setManualAttemptVisible]=useState(false);
  function markManualAttempt(value:boolean){manualAttemptPending.current=value;setManualAttemptVisible(value);}
  const alertAttemptBody=useRef<string|null>(null); const [alertAttemptVisible,setAlertAttemptVisible]=useState(false); function markAlertAttempt(body:Obj|null){alertAttemptBody.current=body===null?null:JSON.stringify(body);setAlertAttemptVisible(body!==null);}
  const verifyPrevious = useRef(false);
  const archiveAttempt = useRef<ArchiveIntent|null>(null);
  const renameAttempt=useRef(false);
  const runAttempt=useRef<RunVisibility|null>(null);
  const [archiveIntent,setArchiveIntent] = useState<ArchiveIntent|null>(null);
  const [sessionVisible, setSessionVisible] = useState(false);
  const [transitionWarning, setTransitionWarning] = useState(false);
  // Keep the exact idempotency key for an ambiguous transport failure, never in persistent storage.
  const pending = useRef<{fingerprint: string; key: string} | null>(null);
  const [canWrite, setCanWrite] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const [workspaceArea,setWorkspaceArea]=useState<WorkspaceArea>(DEFAULT_WORKSPACE_AREA);
  const [advancedVisited,setAdvancedVisited]=useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [hasPending, setHasPending] = useState(false);
  const [strategies, setStrategies] = useState<Page<Strategy>>({items: [], next: null});
  const [selected, setSelected] = useState<Strategy | null>(null);
  const [versions, setVersions] = useState<Page<Version>>({items: [], next: null});
  const [runs, setRuns] = useState<Page<Run>>({items: [], next: null});
  const [details, setDetails] = useState<{title: string; data: Obj} | null>(null);
  const runVisibilityEnabled=useRef(false);
  const [runIntent,setRunIntent]=useState<RunVisibility|null>(null),[viewedRun,setViewedRun]=useState<RunVisibility|null>(null);
  const [runHistoryNeedsRead,setRunHistoryNeedsRead]=useState(false);
  const [quantStatus, setQuantStatus] = useState<Obj | null>(null);
  const [guidedQuant,setGuidedQuant]=useState<GuidedQuantSource|null>(null);const [quantImportInput,setQuantImportInput]=useState(''); const [quantImportRights,setQuantImportRights]=useState(false);
  const [providerImportInput,setProviderImportInput]=useState('');
  const [previewKind,setPreviewKind]=useState('stock_bars');
  const [previewStart,setPreviewStart]=useState('');
  const [previewEnd,setPreviewEnd]=useState('');
  const [name, setName] = useState('');
  const [renameName,setRenameName]=useState('');
  const [rule, setRule] = useState<string>(PIPELINE_RULE);
  const [parameters, setParameters] = useState('{}');
  const [engineVersion, setEngineVersion] = useState('filter-pipeline-v1');
  const [families,setFamilies]=useState<Family[]>([]);
  const [pipelineDraft,setPipelineDraft]=useState<PipelineDraft|null>(null);
  const [advancedDraft,setAdvancedDraft]=useState<AdvancedDraft|null>(null);
  const manualDraftBlocked=useRef(false);
  const manualSelectionDepth=useRef(0);
  const [builderPreview,setBuilderPreview]=useState<Obj|null>(null);
  const [lintFeedback,setLintFeedback]=useState('');
  const [search,setSearch]=useState('');
  const [showArchived,setShowArchived]=useState(false);
  const [sourceInfo,setSourceInfo]=useState<Obj|null>(null);
  const [reason, setReason] = useState('');
  const [versionId, setVersionId] = useState('');
  const [selectedVersionInfo,setSelectedVersionInfo]=useState<VerifiedVersion|null>(null);
  const [versionSelection,setVersionSelection]=useState<VersionSelection>({kind:'idle'});
  const versionSelectionRef=useRef<VersionSelection>({kind:'idle'});
  function updateVersionSelection(next:VersionSelection){versionSelectionRef.current=next;setVersionSelection(next);}
  const historicalFallback=versionSelection.kind==='readonly'?versionSelection.fallback:null;
  const selectionBlocked=versionSelectionBlocked(versionSelection);
  const [cloneBase,setCloneBase]=useState<ReturnType<typeof cloneVersionDraft>['base']|null>(null);
  const [promotionReason, setPromotionReason] = useState('');
  const [backtestInput, setBacktestInput] = useState('');

  function resetPending() { pending.current = null; setHasPending(false); }
  function clearSelection() {
    setArchiveIntent(null);setRenameName('');setRunIntent(null);setViewedRun(null);setRunHistoryNeedsRead(false);
    setSelected(null); setVersions({items: [], next: null}); setRuns({items: [], next: null});
    setVersionId(''); setSelectedVersionInfo(null); updateVersionSelection({kind:'idle'}); setCloneBase(null); setDetails(null); setQuantStatus(null); setGuidedQuant(null); setQuantImportInput(''); setQuantImportRights(false); setProviderImportInput(''); setPreviewKind('stock_bars'); setPreviewStart(''); setPreviewEnd('');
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
    const previousMayHaveWritten = pending.current !== null || uncertainWrite.current || archiveAttempt.current !== null||renameAttempt.current||runAttempt.current!==null||manualAttemptPending.current||alertAttemptBody.current!==null;
    markManualAttempt(false);markAlertAttempt(null);
    archiveAttempt.current=null;renameAttempt.current=false;runAttempt.current=null;
    gate.interrupt(true); needsExplicitLoad.current = true;
    csrf.current = null; setCanWrite(false); setSessionVisible(false); setBusy(false);
    setLoaded(false); setWorkspaceArea(DEFAULT_WORKSPACE_AREA); setAdvancedVisited(false); setStrategies({items: [], next: null}); clearSelection(); resetPending();
    setName(''); setRule(PIPELINE_RULE); setParameters('{}'); setEngineVersion('filter-pipeline-v1');
    setFamilies([]);setPipelineDraft(null);setAdvancedDraft(null);manualDraftBlocked.current=false;setBuilderPreview(null);setLintFeedback('');setSearch('');setShowArchived(false);setSourceInfo(null);runVisibilityEnabled.current=false;
    setBacktestInput(''); setReason(''); setPromotionReason(''); setNotice(''); setError(message);
    uncertainWrite.current = false;
    if (previousMayHaveWritten) { verifyPrevious.current = true; setTransitionWarning(true); }
  }
  function requireArchiveVerification() {
    // Never let an interrupted archive transition leave a stale selected row.
    // Re-read is allowed; another write requires explicit operator verification.
    verifyPrevious.current=true;setTransitionWarning(true);uncertainWrite.current=false;clearSelection();
  }
  function shieldOwnerData() {
    setArchiveIntent(null);setRunIntent(null);
    if(archiveAttempt.current||renameAttempt.current||runAttempt.current||manualAttemptPending.current||alertAttemptBody.current!==null){
      markManualAttempt(false);markAlertAttempt(null);
      archiveAttempt.current=null;renameAttempt.current=false;runAttempt.current=null;requireArchiveVerification();
    }else if(runVisibilityEnabled.current){
      // Another same-owner client can shorten/hide visibility while this tab
      // is away. Session revalidation alone cannot revalidate retained results.
      // Keep other strategy drafts, but never redisplay cached run rows/payloads.
      setRuns({items:[],next:null});setViewedRun(null);setRunHistoryNeedsRead(true);
      setDetails(old=>old&&typeof old.data.run_id==='string'?null:old);
    }
    // Hide and stop prior operations immediately on visibility/focus changes.
    // Drafts stay in memory ONLY until the old marker is revalidated; a
    // mismatch clears them all, without retrying or leaking them to the new owner.
    gate.interrupt(false); csrf.current = null; setCanWrite(false); setSessionVisible(false); setBusy(false);
    if (!needsExplicitLoad.current) { setNotice(''); setError(''); }
  }

  async function api(path: string, payload?: Obj, idempotent = false, previewSignal?:AbortSignal): Promise<Obj> {
    const ticket = activeTicket();
    const expected = gate.marker;
    const headers: Record<string, string> = {accept: 'application/json'};
    // A completely fresh session may perform only the initial list read.
    if (expected !== null) headers[SESSION_GENERATION_HEADER] = expected;
    else if (payload !== undefined || path !== ROOT + query(null)) throw new Error('Ricarica prima l’area riservata.');
    let body: string | undefined;
    if (payload !== undefined) {
      if(manualDraftBlocked.current)throw Error(MANUAL_DRAFT_BLOCK);
      if(!alertAttemptAllows(alertAttemptBody.current,path,ROOT,payload))throw Error('Verifica prima il tentativo di salvataggio Alert.');
      if(manualAttemptPending.current && !(path===ROOT+'/manual-instruments'||/^\/[^/]+\/observations$/.test(path.slice((ROOT+'/manual-instruments').length))&&path.startsWith(ROOT+'/manual-instruments/')))throw Error('Verifica prima il tentativo nel registro manuale.');
      if (!versionPayloadAllowed(versionSelectionRef.current,path,ROOT,selected?.id??null)) throw new Error('Versione non verificata o in sola lettura: richieste operative bloccate.');
      if (verifyPrevious.current) throw new Error('Verifica l’eventuale esito precedente prima di scrivere ancora.');
      if (!csrf.current || expected === null) throw new Error('Le scritture non sono abilitate per questa sessione.');
      body = JSON.stringify(payload);
      if (new TextEncoder().encode(body).length > MAX_INPUT_BYTES) throw new Error('Il JSON supera il limite consentito.');
      headers['content-type'] = 'application/json'; headers['x-csrf-token'] = csrf.current;
      if (idempotent) {
        const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(path + '\n' + body));
        assertCurrent(ticket); // focus/session may have changed during digest
        if(manualDraftBlocked.current)throw Error(MANUAL_DRAFT_BLOCK);
        const fingerprint = Array.from(new Uint8Array(digest), byte => byte.toString(16).padStart(2, '0')).join('');
        if (pending.current && pending.current.fingerprint !== fingerprint) throw new Error('Una richiesta precedente ha esito incerto. Verifica prima lo storico, quindi ripeti la stessa richiesta o chiudi il tentativo.');
        if (!pending.current) { pending.current = {fingerprint, key: crypto.randomUUID()}; setHasPending(true); }
        headers['idempotency-key'] = pending.current.key;
      } else if (pending.current) {
        throw new Error('Verifica l’esito della richiesta precedente prima di scrivere ancora.');
      }
    }
    assertCurrent(ticket);
    const temporary=payload!==undefined&&isTemporaryPreviewPath(path,ROOT);
    if(previewSignal&&!temporary)throw new Error('Interruzione esplicita solo per anteprime transitorie.');
    if (payload !== undefined&&!temporary) uncertainWrite.current = true;
    let response: Response;
    try { response = await fetch(path, {method: payload === undefined ? 'GET' : 'POST', credentials: 'same-origin', cache: 'no-store', redirect: 'error', body, headers, signal: previewSignal?AbortSignal.any([ticket.signal,previewSignal]):ticket.signal}); }
    catch { assertCurrent(ticket); throw new ApiFault(502, temporary?'Anteprima interrotta. Nessuna scrittura prevista e nessun reinvio automatico.':'Connessione interrotta. Verifica l’esito della richiesta; non viene effettuato alcun reinvio automatico.'); }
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
    if (payload !== undefined && !temporary && (response.ok || (response.status < 500 && response.status !== 429))) {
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
    if(manualAttemptPending.current||alertAttemptBody.current!==null){markManualAttempt(false);markAlertAttempt(null);requireArchiveVerification();}
    setSessionVisible(false); setLoaded(false); setStrategies({items: [], next: null}); clearSelection();
    const result = page(await api(ROOT + query(null)), strategy, 'cursor');
    assertCurrent(ticket);
    const catalogue=readFamilies(await api(ROOT+'/catalog'));assertCurrent(ticket);setFamilies(catalogue);
    const source=await api(ROOT+'/data-sources');assertCurrent(ticket);setSourceInfo(source);runVisibilityEnabled.current=object(source.run_disposition??{}).available===true;
    const c=catalogue.find(f=>f.rule===PIPELINE_RULE)?.pipeline_catalog;
    if(c)setPipelineDraft(old=>old??templateDraft(c));
    const advanced=catalogue.find(f=>f.rule===ADVANCED_RULE)?.advanced_catalog;if(advanced)setAdvancedDraft(old=>old??advancedTemplate(advanced));
    setStrategies(result); setLoaded(true); setSessionVisible(true);
  }
  async function selectStrategy(strategyId: string) {
    const ticket = activeTicket();
    manualNavigationTransition(manualDraftBlocked.current,()=>clearSelection());
    manualSelectionDepth.current++;
    try {
    const path = `${ROOT}/${id(strategyId)}`;
    const row = strategy((await api(path)).strategy);
    assertCurrent(ticket);
    if (row.id !== strategyId) throw new Error('Risposta strategia incoerente.');
    const versionPage = page(await api(path + '/versions' + query(null, 'version')), version, 'version');
    assertCurrent(ticket);
    const runPage = await loadRunPage(row.id,null);
    assertCurrent(ticket);
    if(needsQuantStatus(workspaceArea,true,false)) await loadQuantStatus(row.id);
    setSelected(row); setName(row.name);setRenameName(row.name); setVersions(versionPage); setRuns({...runPage,items:runPage.items.filter(x=>!x.retention||runVisible(x.retention))});setRunHistoryNeedsRead(false);
    const initial=versionPage.items.find(item => item.is_active) ?? versionPage.items[0];
    if(initial) await chooseVersion(row.id,initial);
    } finally {manualSelectionDepth.current--;}
  }
  async function loadQuantStatus(strategyId:string) {
    const ticket=activeTicket();
    const quantitative=await api(`${ROOT}/${id(strategyId)}/quant-status`);
    assertCurrent(ticket);
    setQuantStatus(quantitative);
    const compatible=object(quantitative.provider).compatible_entitlement_kinds;
    setPreviewKind(Array.isArray(compatible)&&typeof compatible[0]==='string'?compatible[0]:'');
  }
  function openArea(area:WorkspaceArea){
    if(busy||!loaded||!sessionVisible)return;
    setArchiveIntent(null);setRunIntent(null);setWorkspaceArea(area);
    if(area==='advanced'){
      setAdvancedVisited(true);
      if(selected&&needsQuantStatus(area,true,quantStatus!==null))void action(()=>loadQuantStatus(selected.id));
    }
  }
  async function chooseVersion(strategyId:string,item:Version) {
    const ticket=activeTicket();
    manualNavigationTransition(manualDraftBlocked.current,()=>{setArchiveIntent(null);setRunIntent(null);setViewedRun(null);setVersionId(item.version_id);setGuidedQuant(null);setSelectedVersionInfo(null);updateVersionSelection({kind:'loading'});setCloneBase(null);setBuilderPreview(null);setLintFeedback('');setDetails(null);setBacktestInput('');});
    manualSelectionDepth.current++;
    try {
    const outcome=await resolveVersionSelection(async()=>{
      const raw=(await api(`${ROOT}/${strategyId}/versions/${item.version_id}`)).version;
      assertCurrent(ticket);return verifiedVersion(raw,strategyId,item);
    },v=>families.find(f=>f.rule===v.rule),v=>loadVersionDraft(v,false));
    assertCurrent(ticket);
    updateVersionSelection(outcome.state);
    setSelectedVersionInfo(outcome.version);
    } finally {manualSelectionDepth.current--;}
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
  async function loadRunPage(strategyId:string,next:string|null):Promise<Page<Run>>{
    const visible=runVisibilityEnabled.current,route=visible?'runs-visible':'runs';
    const raw=await api(`${ROOT}/${strategyId}/${route}`+query(next));
    const parsed=page(raw,run,'cursor');
    if(visible&&Array.isArray(raw.items)&&raw.items.some(x=>object(x).strategy_id!==strategyId))throw Error('Strategia storico non coerente.');
    if(visible&&parsed.items.some(x=>!x.retention||x.retention.state!=='visible'||x.run_kind!=='backtest'&&x.retention.managed))throw Error('Pagina visibilità test incoerente.');
    return {items:parsed.items.filter(x=>!x.retention||runVisible(x.retention)),next:parsed.next};
  }
  function forgetRuns(ids:readonly string[]){
    const gone=new Set(ids);
    setRuns(old=>{const left=old.items.filter(x=>!gone.has(x.run_id));return left.length===old.items.length?old:{...old,items:left};});
    setDetails(old=>old&&typeof old.data.run_id==='string'&&gone.has(old.data.run_id)?null:old);
    setRunIntent(old=>old&&gone.has(old.runId)?null:old);setViewedRun(old=>old&&gone.has(old.runId)?null:old);
  }
  function updateRunRetention(v:RunVisibility){
    if(!runVisible(v.retention)){forgetRuns([v.runId]);return;}
    setRuns(old=>({...old,items:old.items.map(x=>x.run_id===v.runId?{...x,retention:v.retention}:x)}));
    setViewedRun(old=>old?.runId===v.runId?v:old);
  }
  useEffect(()=>{
    const deadlines:RetentionDeadline[]=runs.items.flatMap(x=>x.retention?.expires_at?[{id:x.run_id,at:Date.parse(x.retention.expires_at)}]:[]);
    for(const v of [runIntent,viewedRun])if(v?.retention.expires_at)deadlines.push({id:v.runId,at:Date.parse(v.retention.expires_at)});
    return watchRetentionDeadlines(deadlines,forgetRuns,{now:Date.now,schedule:(cb,d)=>setTimeout(cb,d),cancel:h=>clearTimeout(h)});
  },[runs.items,runIntent,viewedRun]);
  async function getRunVisibility(strategyId:string,runId:string):Promise<RunVisibility>{
    const ticket=activeTicket();
    try{
      const data=await api(`${ROOT}/${strategyId}/runs/${runId}/retention`);assertCurrent(ticket);
      if(data.strategy_id!==strategyId||data.run_id!==runId)throw Error('Identità test non coerente.');
      const retention=readRunRetention(data.retention);const value={strategyId,runId,retention};updateRunRetention(value);
      if(!runVisible(retention))throw Error('Test non più visibile.');
      return value;
    }catch(e){if(gate.isCurrent(ticket)&&e instanceof ApiFault&&e.status===404)forgetRuns([runId]);throw e;}
  }
  async function manageRun(item:Run){
    if(!selected||!runVisibilityEnabled.current||runHistoryNeedsRead)throw Error('Rileggi lo storico per verificare la visibilità del test.');
    setRunIntent(null);const v=await getRunVisibility(selected.id,item.run_id);setRunIntent(v);
  }
  async function applyRunDisposition(body:ReturnType<typeof runDispositionRequest>){
    const ticket=activeTicket(),v=runIntent;
    if(!selected||!v||v.strategyId!==selected.id||!v.retention.managed||body.expected_revision!==v.retention.revision||!runVisible(v.retention)||runHistoryNeedsRead||!sessionVisible||!canWrite||verifyPrevious.current||pending.current!==null||!csrf.current)throw Error('Rileggi la visibilità del test prima di confermare.');
    runAttempt.current=v;
    try{
      const result=await api(`${ROOT}/${v.strategyId}/runs/${v.runId}/disposition`,body);assertCurrent(ticket);
      if(result.strategy_id!==v.strategyId||result.run_id!==v.runId)throw Error('Identità test non coerente.');
      const retention=readRunRetention(result.retention);
      if(!retention.managed||retention.revision!==v.retention.revision+1||retention.state!==(body.action==='hide'?'hidden':'visible')||(body.expires_at===null?retention.expires_at!==null:retention.expires_at===null||Date.parse(retention.expires_at)!==Date.parse(body.expires_at)))throw Error('Esito disposizione non coerente.');
      setRunIntent(null);updateRunRetention({...v,retention});setNotice(body.action==='hide'?'Test nascosto definitivamente nella cronologia; nessuna cancellazione fisica attestata.':'Scadenza logica del test aggiornata; nessuna cancellazione fisica attestata.');
    }catch(e){
      if(gate.isCurrent(ticket)){
        setRunIntent(null);
        // A definitive validation/CAS rejection still requires a fresh read of
        // this run before another intent. A transport/response ambiguity may
        // have committed: clear selection and block writes until verified.
        if(e instanceof ApiFault&&[400,412].includes(e.status)&&!uncertainWrite.current){
          setDetails(old=>old?.data.run_id===v.runId?null:old);setViewedRun(old=>old?.runId===v.runId?null:old);
        }else requireArchiveVerification();
      }
      throw e;
    }finally{if(runAttempt.current===v)runAttempt.current=null;}
  }
  async function presentSavedRun(history:Page<Run>,strategyId:string,savedId:string,saved:Obj,title:string,ticket:AbortController){
    assertCurrent(ticket);setRuns({...history,items:history.items.filter(x=>!x.retention||runVisible(x.retention))});setRunHistoryNeedsRead(false);
    if(runVisibilityEnabled.current){
      const inPage=history.items.find(x=>x.run_id===savedId)?.retention;
      const v=inPage?{strategyId,runId:savedId,retention:inPage}:await getRunVisibility(strategyId,savedId);
      assertCurrent(ticket);if(!runVisible(v.retention)){forgetRuns([savedId]);throw Error('Test non più visibile.');}setViewedRun(v);
    }
    setDetails({title,data:saved}); setWorkspaceArea(areaAfterSavedRun(workspaceArea));
  }
  async function reloadRunHistory(){
    const ticket=activeTicket(),sid=selected?.id;
    if(!sid||!runVisibilityEnabled.current)return;
    const history=await loadRunPage(sid,null);assertCurrent(ticket);
    setRuns({...history,items:history.items.filter(x=>!x.retention||runVisible(x.retention))});
    setRunIntent(null);setViewedRun(null);setRunHistoryNeedsRead(false);
    setDetails(old=>old&&typeof old.data.run_id==='string'?null:old);
  }
  async function moreRuns() {
    const ticket = activeTicket();
    if (!selected || !runs.next) return;
    const result = await loadRunPage(selected.id,runs.next);
    assertCurrent(ticket);
    setRuns(old=>({items:unique([...old.items,...result.items],row=>row.run_id).filter(x=>!x.retention||runVisible(x.retention)),next:result.next}));
  }
  const family=families.find(f=>f.rule===rule),pipelineCatalog=family?.pipeline_catalog,advancedCatalog=family?.advanced_catalog;
  function changeDraft(d:PipelineDraft){setPipelineDraft(d);setBuilderPreview(null);setLintFeedback('');}
  function changeAdvancedDraft(d:AdvancedDraft){if(manualSelectionDepth.current>0&&hasManualDraft(d))throw Error('Attendi il completamento della selezione.');manualDraftBlocked.current=hasManualDraft(d);setAdvancedDraft(d);setBuilderPreview(null);setLintFeedback('');}
  const workflowCatalog=families.find(f=>f.rule===ADVANCED_RULE)?.advanced_catalog;
  function startWorkflow(example:boolean){
    if(!workflowCatalog)return;
    const draft=advancedTemplate(workflowCatalog,'workflow-zone');
    if(!example){
      draft.streams=draft.streams.filter(x=>x.id===draft.primary);
      draft.stages=draft.stages.slice(0,1);
      const first=draft.stages[0].group.filters[0];
      first.left.stream=draft.primary;
      if(first.right.kind!=='threshold')first.right.ref.stream=draft.primary;
    }
    changeRule(ADVANCED_RULE);
    changeAdvancedDraft(draft);
  }
  function changeRule(next:string){if(manualDraftBlocked.current)throw Error(MANUAL_DRAFT_BLOCK);const f=families.find(x=>x.rule===next);if(!f)throw new Error('Regola non disponibile nel catalogo.');setRule(next);setEngineVersion(f.engine_version);setParameters(JSON.stringify(f.defaults??{}));setCloneBase(null);setBuilderPreview(null);setLintFeedback('');if(f.pipeline_catalog)setPipelineDraft(templateDraft(f.pipeline_catalog));if(f.advanced_catalog)setAdvancedDraft(advancedTemplate(f.advanced_catalog));}
  function versionSpec():Obj{
    if(manualDraftBlocked.current)throw Error(MANUAL_DRAFT_BLOCK);
    if(versionSelectionBlocked(versionSelectionRef.current))throw new Error('Versione non verificata o in sola lettura. Seleziona una versione compatibile.');
    if(!family||engineVersion!==family.engine_version)throw new Error('Motore o famiglia non disponibili nel catalogo.');
    const values=rule===PIPELINE_RULE&&pipelineDraft&&pipelineCatalog?compileDraft(pipelineDraft,pipelineCatalog):rule===ADVANCED_RULE&&advancedDraft&&advancedCatalog?compileAdvanced(advancedDraft,advancedCatalog):jsonObject(parameters);
    if(Object.values(values).some(value=>typeof value!=='string'))throw new Error('Parametri non validi.');
    return {rule,parameters:values,engine_version:engineVersion,decision:'experimental',reason};
  }
  function versionPayload():Obj{if(!name.trim())throw new Error('Nome della strategia obbligatorio.');return {name:name.trim(),version:versionSpec(),response_mode:'summary'};}
  async function lintSpec(spec:Obj):Promise<Obj>{const result=await api(ROOT+'/validate',spec);if(result.valid!==true){const items=Array.isArray(result.errors)?result.errors.map(x=>{const e=object(x);return `${String(e.path)}: ${String(e.message)}`;}):['Configurazione rifiutata.'];setLintFeedback(items.join(' · '));throw new Error('Configurazione non valida. Controlla i campi.');}if(typeof result.semantic_hash!=='string'||result.rule!==spec.rule||result.engine_version!==spec.engine_version)throw new Error('Validazione server incoerente.');setLintFeedback('Configurazione valida; la disponibilità dei dati non è verificata.');return result;}
  async function previewDraft(){const spec=versionSpec();const result=await api(ROOT+'/builder-preview',spec);if(result.valid!==true){const msg=Array.isArray(result.errors)?result.errors.map(x=>String(object(x).message)).join(' · '):'Configurazione non valida.';setLintFeedback(msg);throw new Error(msg);}setBuilderPreview(result);}
  async function previewAdvancedFile(file:File,derivations:Derivation[]){const spec=versionSpec();if(spec.rule!==ADVANCED_RULE||!advancedDraft)throw new Error('Seleziona la famiglia avanzata.');const text=await readLocalFile(file);const dataset=datasetWithDerivations(object(JSON.parse(text)),advancedDraft.streams,derivations);const result=await api(ROOT+'/advanced-preview',{version:spec,dataset:{...dataset,rights_asserted:true}});if(result.valid!==true||result.persisted!==false)throw new Error('Prova avanzata non valida.');setBuilderPreview(result);}
  async function readLocalFile(file:File,max=1_000_000){const ticket=activeTicket();if(file.size>max)throw new Error('File oltre il limite consentito.');const text=await file.text();assertCurrent(ticket);return text;}
  async function importSpec(file:File){const raw=readExport(await readLocalFile(file,65536));const f=families.find(x=>x.rule===raw.rule);if(!f||(!f.pipeline_catalog&&!f.advanced_catalog&&f.rule!==SESSION_ORB_RULE))throw new Error('Motore di importazione non disponibile.');const result=await lintSpec({rule:raw.rule,engine_version:raw.engine_version,parameters:raw.parameters,decision:'experimental',reason:''});if(result.semantic_hash!==raw.semantic_hash)throw new Error('Impronta semantica del file non corrispondente.');const normalized=object(result.normalized_parameters) as Record<string,string>;if(f.advanced_catalog)setAdvancedDraft(hydrateAdvanced(normalized,f.advanced_catalog));else if(f.pipeline_catalog)setPipelineDraft(hydratePipeline(normalized,f.pipeline_catalog));else if(f.rule===SESSION_ORB_RULE)setParameters(JSON.stringify(normalized));else throw new Error('Catalogo non disponibile.');setRule(raw.rule);setEngineVersion(f.engine_version);setCloneBase(null);setReason('');setBuilderPreview(null);setNotice('Specifica importata in bozza, senza nuove versioni o dati di mercato.');}
  async function exportSpec(){const spec=versionSpec();if(spec.rule!==PIPELINE_RULE&&spec.rule!==ADVANCED_RULE&&spec.rule!==SESSION_ORB_RULE)throw new Error('Export non disponibile per questa famiglia.');const result=await lintSpec(spec);const normalized=object(result.normalized_parameters) as Record<string,string>;const original=selectedVersionInfo!==null&&selectedVersionInfo.rule===spec.rule&&selectedVersionInfo.engine_version===spec.engine_version&&Object.keys(normalized).every(k=>selectedVersionInfo.parameters[k]===normalized[k])?selectedVersionInfo.content_hash:null;
    const file=makeExport(normalized,String(result.semantic_hash),original,String(spec.rule));const url=URL.createObjectURL(new Blob([JSON.stringify(file,null,2)],{type:'application/json'}));const a=document.createElement('a');a.href=url;a.download=spec.rule===SESSION_ORB_RULE?'Trade-X-configurazione-ORB.json':'Trade-X-configurazione-pipeline.json';a.click();URL.revokeObjectURL(url);setNotice('Esportata solo la configurazione, senza barre, fonti o risultati. Una nuova versione avrà una diversa identità/hash di versione.');}
  function loadVersionDraft(v:VerifiedVersion,clone:boolean){const f=families.find(x=>x.rule===v.rule);if(!f)throw new Error('Versione leggibile ma famiglia non disponibile nel catalogo.');const draft=cloneVersionDraft(v);if(v.rule===PIPELINE_RULE){if(!f.pipeline_catalog)throw new Error('Catalogo pipeline mancante.');setPipelineDraft(hydratePipeline(v.parameters,f.pipeline_catalog));}else if(v.rule===ADVANCED_RULE){if(!f.advanced_catalog)throw new Error('Catalogo avanzato mancante.');setAdvancedDraft(hydrateAdvanced(v.parameters,f.advanced_catalog));}setRule(v.rule);setEngineVersion(f.engine_version);setParameters(draft.parameters);setReason('');setBuilderPreview(null);setLintFeedback('');setCloneBase(clone?draft.base:null);}
  const draftErrors=rule===PIPELINE_RULE&&pipelineDraft&&pipelineCatalog?validateDraft(pipelineDraft,pipelineCatalog):{};
  const writeBlock=hasManualDraft(advancedDraft)?MANUAL_DRAFT_BLOCK:busy?'Operazione in corso.':!canWrite?'Sessione in sola lettura; aggiorna e accedi.':transitionWarning?'Verifica l’esito precedente.':'';
  const draftBlock=hasManualDraft(advancedDraft)?MANUAL_DRAFT_BLOCK:selectionBlocked?'Versione storica in sola lettura.':!family?'Catalogo server non disponibile.':rule===PIPELINE_RULE&&(!pipelineDraft||!pipelineCatalog||Object.keys(draftErrors).length>0)?'Completa o correggi i filtri e le assunzioni della pipeline.':rule===ADVANCED_RULE&&(!advancedDraft||!advancedCatalog||Object.keys(validateAdvanced(advancedDraft,advancedCatalog)).length>0)?'Completa o correggi i campi della pipeline avanzata.':rule===SESSION_ORB_RULE?validateSessionOrb(jsonObject(parameters)):'';
  const saveBlock=writeBlock||draftBlock||(!name.trim()?'Indica il nome della strategia.':'');
  async function saveStrategy(append: boolean) {
    const ticket = activeTicket();
    const payload = versionPayload();
    if (append && (!selected || !cloneBase || cloneBase.strategy_id!==selected.id || cloneBase.version_id!==versionId)) throw new Error('Duplica prima la versione esatta da modificare.');
    const path = append && selected ? `${ROOT}/${selected.id}/versions` : ROOT;
    if (append && selected) payload.expected_revision = selected.revision;
    if(!pending.current)await lintSpec(object(payload.version));
    const saved = strategy((await api(path, payload, true)).strategy);
    assertCurrent(ticket);
    setNotice('Versione salvata. Nessuna nuova versione viene attivata automaticamente.');
    await refreshList(); assertCurrent(ticket); await selectStrategy(saved.id); assertCurrent(ticket);
  }
  function prepareArchive() {
    if(!selected||!sessionVisible||!canWrite||busy||transitionWarning||hasPending||!csrf.current||!gate.marker)return;
    setArchiveIntent(makeArchiveIntent(selected,gate.marker));
  }
  async function archiveSelected(intent:ArchiveIntent) {
    const ticket=activeTicket();setArchiveIntent(null);
    const payload=archiveRequest(intent,selected,gate.marker);
    if(!sessionVisible||!canWrite||verifyPrevious.current||pending.current!==null||!csrf.current)throw new Error('La conferma non appartiene più a una sessione scrivibile.');
    archiveAttempt.current=intent;
    try {
      const response=await api(`${ROOT}/${intent.strategyId}/archive`,payload);
      const saved=strategy(response.strategy);assertCurrent(ticket);
      if(saved.id!==intent.strategyId||saved.revision!==intent.revision+1||(saved.archived_at!==null)!==intent.archived)throw new Error('Risposta archiviazione incoerente.');
      setShowArchived(intent.archived);await refreshList();assertCurrent(ticket);await selectStrategy(intent.strategyId);assertCurrent(ticket);
      setNotice(intent.archived?'Strategia archiviata: versioni e test rimangono leggibili; ripristina per nuove attività.':'Strategia ripristinata; versioni e storico invariati.');
    } catch (e) {
      // A failed write, stale CAS or incomplete refresh must be reconciled by
      // an explicit read; no replay, no stale selection, no further writes.
      if(gate.isCurrent(ticket))requireArchiveVerification();
      throw e;
    } finally {if(archiveAttempt.current===intent)archiveAttempt.current=null;}
  }
  async function renameSelected(){
    const ticket=activeTicket(),target=selected,newName=renameName.trim();
    if(!target||!newName||newName===target.name||newName.length>160||!sessionVisible||!canWrite||verifyPrevious.current||pending.current!==null||!csrf.current)throw new Error('Seleziona la strategia e indica un nuovo nome.');
    renameAttempt.current=true;
    try{const response=await api(`${ROOT}/${target.id}/rename`,{expected_revision:target.revision,name:newName});const saved=strategy(response.strategy);assertCurrent(ticket);if(saved.id!==target.id||saved.revision!==target.revision+1||saved.name!==newName||saved.active_version_id!==target.active_version_id||saved.archived_at!==target.archived_at)throw new Error('Risposta rinomina incoerente.');await refreshList();assertCurrent(ticket);await selectStrategy(target.id);assertCurrent(ticket);setNotice('Nome della strategia aggiornato; versioni, hash e test invariati.');}
    catch(e){if(gate.isCurrent(ticket))requireArchiveVerification();throw e;}
    finally{renameAttempt.current=false;}
  }
  async function promote() {
    const ticket = activeTicket();
    if (!selected || selected.archived_at || !versionId || !selectedVersionInfo || selectedVersionInfo.version_id!==versionId || !promotionReason.trim()) throw new Error('Seleziona e verifica una versione e indica una motivazione.');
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
    setViewedRun(null);setDetails({title: `Versione ${item.version_number}`, data: value});
  }
  async function showRun(item: Run) {
    const ticket = activeTicket();
    if (!selected||runHistoryNeedsRead) return;
    setDetails(null);setViewedRun(null);
    const strategyId=selected.id,visibility=runVisibilityEnabled.current?await getRunVisibility(strategyId,item.run_id):null;
    try{
      const value=object((await api(`${ROOT}/${strategyId}/runs/${item.run_id}`)).run);assertCurrent(ticket);
      if(value.run_id!==item.run_id||value.strategy_id!==strategyId)throw Error('Risposta test incoerente.');
      if(visibility&&!runVisible(visibility.retention)){forgetRuns([item.run_id]);throw Error('Test non più visibile.');}
      setViewedRun(visibility);setDetails({title:'Dettagli del test',data:value});
    }catch(e){if(gate.isCurrent(ticket)&&e instanceof ApiFault&&e.status===404)forgetRuns([item.run_id]);throw e;}
  }
  async function executeBacktest() {
    const ticket = activeTicket();
    if (!selected || selected.archived_at || !versionId) throw new Error('Seleziona una strategia non archiviata e la versione da collaudare.');
    const policy=versionBacktestPolicy(selectedVersionInfo,versionId);
    if(!policy.allowed)throw new Error(policy.reason);
    const input = jsonObject(backtestInput);
    if (Object.keys(input).some(key => !['manifest','bars','cost_model'].includes(key)) || !Array.isArray(input.bars)) throw new Error('Il file deve contenere soltanto manifest, bars e cost_model.');
    const payload = {version_id: id(versionId), manifest: object(input.manifest), bars: input.bars, cost_model: object(input.cost_model)};
    const strategyId = selected.id;
    const saved = object((await api(`${ROOT}/${strategyId}/backtests`, payload, true)).run);
    assertCurrent(ticket);
    const savedId = id(saved.run_id);
    setNotice('Backtest simulato registrato dal servizio.');
    const history = await loadRunPage(strategyId,null);
    assertCurrent(ticket);
    await presentSavedRun(history,strategyId,savedId,saved,`Esito backtest ${savedId}`,ticket);
  }
  async function executePipelineBacktest(input:Obj){
    const ticket=activeTicket();if(!selected||selected.archived_at||!selectedVersionInfo||(selectedVersionInfo.rule!==PIPELINE_RULE&&!versionBacktestPolicy(selectedVersionInfo,versionId).allowed)||selectedVersionInfo.version_id!==versionId)throw new Error('Seleziona una versione a candele da collaudare.');
    const strategyId=selected.id;const body={version_id:id(versionId),manifest:object(input.manifest),bars:input.bars,cost_model:object(input.cost_model)};
    if(!Array.isArray(body.bars))throw new Error('Barre validate mancanti.');
    const saved=object((await api(`${ROOT}/${strategyId}/backtests`,body,true)).run);assertCurrent(ticket);const savedId=id(saved.run_id);
    const history=await loadRunPage(strategyId,null);assertCurrent(ticket);await presentSavedRun(history,strategyId,savedId,saved,`Esito backtest ${selectedVersionInfo.rule===PIPELINE_RULE?'pipeline':'guidato'} ${savedId}`,ticket);setNotice('Risultato simulato registrato; nessun ordine né conservazione delle barre raw in questo flusso.');
  }
  async function loadCapitalOther(strategyId:string):Promise<VerifiedVersion>{
    const ticket=activeTicket(),candidate=strategies.items.find(s=>s.id===strategyId);
    if(!candidate||candidate.archived_at||!candidate.active_version_id)throw new Error('Strategia attiva non disponibile.');
    const versionId=candidate.active_version_id,raw=object((await api(`${ROOT}/${strategyId}/versions/${versionId}`)).version);
    assertCurrent(ticket);const v=verifiedVersion(raw,strategyId,{version_id:versionId,version_number:integer(raw.version_number),content_hash:string(raw.content_hash)});
    if(v.rule!==ADVANCED_RULE||raw.is_active!==true)throw new Error('Serve una versione avanzata attiva verificata.');return v;
  }
  async function executeCapital(legs:Obj[],portfolio:Obj,save:boolean,versionHashes:Record<string,string>,isCurrentDraft:()=>boolean){
    const ticket=activeTicket();if(!selected||selected.archived_at||!selectedVersionInfo||selectedVersionInfo.rule!==ADVANCED_RULE||selectedVersionInfo.version_id!==versionId||!legs.length||legs[0].strategy_id!==selected.id||legs[0].version_id!==versionId)throw new Error('Seleziona la versione avanzata verificata.');
    const sid=selected.id,expectedHash=selectedVersionInfo.content_hash;
    function verifyCapitalIdentity(data:Obj){const manifest=object(data.manifest),versions=manifest.versions;if(!Array.isArray(versions)||versions.length!==1)throw new Error('Manifest della simulazione incoerente.');const v=object(versions[0]);if(v.strategy_id!==sid||v.version_id!==versionId||v.version_hash!==expectedHash)throw new Error('Versione del manifest non corrispondente.');}
    if(legs.length>1){if(save){const pinned:Obj[]=legs.map(l=>{const current=l.strategy_id===selected.id?selected:strategies.items.find(s=>s.id===l.strategy_id);if(!current||current.archived_at||current.active_version_id!==l.version_id)throw new Error('Seleziona versioni attive e revisioni correnti per ogni strategia.');return {...l,expected_revision:current.revision};});const data=await api(ROOT+'/portfolio-history',{legs:pinned,portfolio_policy:portfolio,rights_to_store_derived:true},true);assertCurrent(ticket);const record=object(data.record),summary=object(record.summary);if(summary.schema!=='derived-portfolio-history-v1'||summary.raw_retained!==false||summary.order_execution!==false||summary.as_observed!==false||summary.promotion_performed!==false||record.retention_assertion!==true)throw new Error('Report compatto non coerente.');verifyPortfolioVersions({versions:summary.bindings},pinned,versionHashes);if(!Array.isArray(summary.bindings)||summary.bindings.some(b=>{const binding=object(b);return !pinned.some(l=>l.strategy_id===binding.strategy_id&&l.expected_revision===binding.revision);}))throw new Error('Revisioni del portfolio non corrispondenti.');setDetails(null);setNotice(`Portfolio derivato compatto registrato: ${id(record.id)}. Carica lo storico portafogli per il dettaglio.`);return;}const result=await api(ROOT+'/portfolio-preview',{legs,portfolio_policy:portfolio});assertCurrent(ticket);if(result.persisted!==false)throw new Error('Risposta incoerente.');verifyPortfolioVersions(result.manifest,legs,versionHashes);if(isCurrentDraft())setDetails(current=>isCurrentDraft()?{title:'Portfolio simulato · non salvato',data:result}:current);return;}
    const {strategy_id:_strategyId,...leg}=legs[0];const body={...leg,portfolio_policy:portfolio};
    if(save){const saved=object((await api(`${ROOT}/${sid}/capital-backtest`,{...body,rights_to_store_results:true},true)).run);assertCurrent(ticket);if(saved.version_id!==versionId)throw new Error('Versione della simulazione incoerente.');verifyCapitalIdentity(saved);const savedId=id(saved.run_id);const history=await loadRunPage(sid,null);assertCurrent(ticket);await presentSavedRun(history,sid,savedId,saved,`Risultato capitale simulato ${savedId}`,ticket);setNotice('Risultato di capitale simulato registrato; nessun ordine o dato raw conservato.');}
    else{const result=await api(`${ROOT}/${sid}/capital-preview`,body);assertCurrent(ticket);if(result.persisted!==false||result.version_id!==versionId)throw new Error('Risposta simulazione incoerente.');verifyCapitalIdentity(result);if(isCurrentDraft())setDetails(current=>isCurrentDraft()?{title:'Simulazione di capitale · non salvata',data:result}:current);}
  }
  async function studyPreview(body:Obj,signal:AbortSignal){const ticket=activeTicket();if(!selected||selected.archived_at||!selectedVersionInfo||selectedVersionInfo.rule!==ADVANCED_RULE||!Array.isArray(body.version_ids)||body.version_ids[0]!==selectedVersionInfo.version_id)throw new Error('Versione di base non valida.');const result=await api(`${ROOT}/${selected.id}/research-preview`,body,false,signal);assertCurrent(ticket);if(signal.aborted)throw new Error('Anteprima interrotta.');const m=object(result.manifest);if(result.persisted!==false||result.as_observed!==false||result.promotion_performed!==false||m.base_version_id!==selectedVersionInfo.version_id||m.base_version_hash!==selectedVersionInfo.content_hash)throw new Error('Risposta studio non coerente.');return result;}
  async function loadResearchVersion(sid:string,vid:string):Promise<VerifiedVersion>{
    const ticket=activeTicket(),candidate=strategies.items.find(s=>s.id===sid),current=selectedVersionInfo?.strategy_id===sid&&selectedVersionInfo.version_id===vid?selectedVersionInfo:null;
    if(!candidate||candidate.archived_at||candidate.active_version_id!==vid&&!current)throw new Error('Versione scanner non selezionabile.');
    const raw=object((await api(`${ROOT}/${sid}/versions/${vid}`)).version);assertCurrent(ticket);
    const v=verifiedVersion(raw,sid,current??{version_id:vid,version_number:integer(raw.version_number),content_hash:string(raw.content_hash)});
    if(!current&&raw.is_active!==true)throw new Error('Versione attiva cambiata.');return v;
  }
  async function loadResearchWatchlist():Promise<MemberDoc[]>{
    const ticket=activeTicket(),data=await api(ROOT+'/watchlist');assertCurrent(ticket);
    if(data.schema!=='owner-watchlist-v1'||data.provider_verified!==false||data.source_scope!=='owner_declared_membership_only'||!Array.isArray(data.history)||data.history.length>256)throw new Error('Revisioni watchlist non coerenti.');
    const history=data.history.map(x=>object(x));if(history.some(r=>typeof r.instrument_id!=='string'||typeof r.mic!=='string'||typeof r.symbol!=='string'||typeof r.currency!=='string'||typeof r.available_at!=='string'||!Number.isInteger(r.revision)))throw new Error('Identità watchlist non valida.');
    return history as unknown as MemberDoc[];
  }
  async function researchPreview(kind:'screen-preview'|'news-preview',body:Obj){const ticket=activeTicket();const result=await api(`${ROOT}/${kind}`,body);assertCurrent(ticket);return result;}
  async function monitoringRequest(kind:MonitoringPath,body?:Obj){const ticket=activeTicket();const result=await api(`${ROOT}/${kind}`,body);assertCurrent(ticket);return result;}
  async function saveResearch(kind:'chronological_study'|'offline_model',input:Obj):Promise<Obj>{
    const ticket=activeTicket(),v=selectedVersionInfo;if(!selected||selected.archived_at||!v||v.version_id!==versionId||(kind==='chronological_study'?(v.rule!==ADVANCED_RULE||!Array.isArray(input.version_ids)||input.version_ids[0]!==v.version_id):(v.rule!==QUANT_RULE||selected.active_version_id!==v.version_id||input.version_id!==v.version_id)))throw new Error('Versione di ricerca non valida.');
    const sid=selected.id,revision=selected.revision;const data=await api(`${ROOT}/${sid}/research-history`,{kind,expected_revision:revision,rights_to_store_derived:true,input},true);assertCurrent(ticket);const record=object(data.record);if(record.strategy_id!==sid||record.version_id!==v.version_id||record.version_hash!==v.content_hash||record.kind!==kind||object(record.summary).raw_retained!==false)throw new Error('Record ricerca non coerente.');return record;
  }
  async function loadPortfolioHistory(){const ticket=activeTicket(),data=await api(ROOT+'/portfolio-history');assertCurrent(ticket);if(!Array.isArray(data.records)||data.physical_erasure_verified!==false)throw new Error('Storico portafogli non valido.');return data;}
  async function loadPortfolioRecord(id:string){const ticket=activeTicket();if(!UUID.test(id))throw new Error('Seleziona il report.');const record=object((await api(ROOT+'/portfolio-history/'+id)).record);assertCurrent(ticket);const summary=object(record.summary);if(record.id!==id||summary.raw_retained!==false||summary.as_observed!==false||summary.order_execution!==false||summary.schema!=='derived-portfolio-history-v1')throw new Error('Report portfolio non valido.');return record;}
  async function disposePortfolioRecord(id:string,body:Obj){const ticket=activeTicket();if(!UUID.test(id))throw new Error('Seleziona il report.');const retention=object((await api(ROOT+'/portfolio-history/'+id+'/disposition',body)).retention);assertCurrent(ticket);if(retention.physical_erasure_verified!==false||!['visible','hidden','expired'].includes(String(retention.state)))throw new Error('Esito conservazione non valido.');return retention;}
  async function loadResearchHistory(){const ticket=activeTicket();if(!selected)throw new Error('Seleziona una strategia.');const data=await api(`${ROOT}/${selected.id}/research-history`);assertCurrent(ticket);if(!Array.isArray(data.records)||!Array.isArray(data.incomplete_registered_attempts))throw new Error('Storico non valido.');return data;}
  async function loadResearchRecord(id:string){const ticket=activeTicket();if(!selected||!UUID.test(id))throw new Error('Seleziona il report.');const record=object((await api(`${ROOT}/${selected.id}/research-history/${id}`)).record);assertCurrent(ticket);if(record.id!==id||record.strategy_id!==selected.id||object(record.summary).raw_retained!==false)throw new Error('Report non valido.');return record;}
  async function rankResearch(body:Obj){const ticket=activeTicket();if(!selected)throw new Error('Seleziona una strategia.');const data=await api(`${ROOT}/${selected.id}/context-ranking`,body);assertCurrent(ticket);if(data.persisted!==false||data.promotion_performed!==false||data.oos_used!==false)throw new Error('Classifica non valida.');return data;}
  async function disposeResearch(id:string,body:Obj){const ticket=activeTicket();if(!selected||!UUID.test(id))throw new Error('Seleziona il report.');const data=await api(`${ROOT}/${selected.id}/research-history/${id}/disposition`,body);assertCurrent(ticket);const retention=object(data.retention);if(retention.physical_erasure_verified!==false||!['visible','hidden','expired'].includes(String(retention.state)))throw new Error('Esito conservazione non valido.');return retention;}

  async function adaptivePreview(body:Obj){const ticket=activeTicket();if(!selected||selected.archived_at||!selectedVersionInfo||selectedVersionInfo.rule!=='quant_l1_residual_v1'||selectedVersionInfo.version_id!==versionId||selected.active_version_id!==versionId||body.version_id!==versionId)throw new Error('Seleziona la versione quantitativa attiva.');const result=await api(`${ROOT}/${selected.id}/adaptive-preview`,body);assertCurrent(ticket);return result;}
  async function downloadHistoricalPreview(){
    const ticket=activeTicket();
    if(!selected||!versionId||selected.active_version_id!==versionId||!quantStatus)throw new Error('Attiva prima una versione quantitativa.');
    const allowed=object(quantStatus.provider).compatible_entitlement_kinds;
    if(!Array.isArray(allowed)||!allowed.includes(previewKind))throw new Error('Diritto di accesso al feed non approvato.');
    const result=await api(`${ROOT}/${selected.id}/market-preview`,{version_id:id(versionId),kind:previewKind,scope:previewKind==='stock_bars'?'asset_and_benchmark':'asset',start:previewStart.trim(),end:previewEnd.trim()});
    assertCurrent(ticket);setDetails({title:'Anteprima dati storici provider · non salvati',data:result});
    const preview=object(result.preview);
    const partial=preview.pagination_complete!==true;
    setNotice((partial?'Anteprima parziale: restringi la finestra; ':'Anteprima ricevuta: ')+ 'non salvata, copertura non verificata e nessuna evidenza as-observed o forward test.');
  }
  async function validateQuantManual(dataset:Obj,barVolumeUnit:'quantity'|'unknown_or_ticks'){const ticket=activeTicket();if(!selected||!selectedVersionInfo||selectedVersionInfo.rule!==QUANT_RULE||selected.active_version_id!==versionId||selectedVersionInfo.version_id!==versionId)throw new Error('Attiva la versione quantitativa verificata.');const data=await api(`${ROOT}/${selected.id}/quant-import-validate`,{version_id:id(versionId),dataset,quantity_units_asserted:true,bar_volume_unit:barVolumeUnit});assertCurrent(ticket);return data;}
  async function executeQuantImport(nativeDataset?:Obj,checkedHash?:string){
    const ticket=activeTicket();
    if(!selected||!versionId||selected.active_version_id!==versionId||!quantStatus||quantStatus.fixture_available!==true||(!nativeDataset&&!quantImportRights)||nativeDataset&&(!checkedHash||!(/^[a-f0-9]{64}$/.test(checkedHash))))throw new Error('Seleziona la versione quantitativa attiva e conferma i diritti sui dati.');
    const dataset=nativeDataset??jsonObject(quantImportInput);
    if(dataset.rights_to_store!==true)throw new Error('Nel JSON deve essere dichiarato rights_to_store: true solo per dati che puoi conservare.');
    const strategyId=selected.id;
    const saved=object((await api(`${ROOT}/${strategyId}/quant-import`,{version_id:id(versionId),dataset},true)).run);
    assertCurrent(ticket);const savedId=id(saved.run_id);
    if(nativeDataset&&(object(saved.manifest).source_snapshot_sha256!==checkedHash||object(saved.manifest).version_id!==versionId||object(saved.manifest).version_hash!==selectedVersionInfo?.content_hash))throw new Error('Impronta del salvataggio quantitativo non corrispondente; verifica lo storico.');
    setNotice('Analisi retrospettiva registrata con fonte dichiarata e snapshot originale. Non dimostra disponibilità as-observed.');
    const history=await loadRunPage(strategyId,null);
    assertCurrent(ticket);await presentSavedRun(history,strategyId,savedId,saved,`Analisi retrospettiva ${savedId}`,ticket);
  }
  async function executeProviderResearchImport(){
    const ticket=activeTicket();
    if(!selected||!versionId||selected.active_version_id!==versionId||!quantStatus||object(quantStatus.provider).crypto_research_import_enabled!==true)throw new Error('Dati e conservazione provider non autorizzati.');
    const metadata=jsonObject(providerImportInput);
    if(Object.keys(metadata).some(key=>!['availability_delay_ms','calendar_source','sessions','evaluation_start','evaluation_end'].includes(key)))throw new Error('Inserisci soltanto calendario e finestra di valutazione. Simboli e fonte vengono dal server.');
    const strategyId=selected.id;
    const saved=object((await api(`${ROOT}/${strategyId}/quant-provider-import`,{...metadata,version_id:id(versionId),start:previewStart.trim(),end:previewEnd.trim()},true)).run);
    assertCurrent(ticket);const savedId=id(saved.run_id);
    setNotice('Analisi su bundle storico provider conservata. Disponibilità ipotizzata, nessuna evidenza live.');
    const history=await loadRunPage(strategyId,null);
    assertCurrent(ticket);await presentSavedRun(history,strategyId,savedId,saved,`Analisi storica provider ${savedId}`,ticket);
  }
  async function executeQuantFixture() {
    const ticket=activeTicket();
    if (!selected || !versionId || selected.active_version_id!==versionId || !quantStatus || quantStatus.fixture_available!==true) throw new Error('Attiva prima una versione quantitativa e selezionala.');
    const strategyId=selected.id;
    const saved=object((await api(`${ROOT}/${strategyId}/quant-fixture`,{version_id:id(versionId)},true)).run);
    assertCurrent(ticket);
    const savedId=id(saved.run_id);
    setNotice('Scenario sintetico quantitativo registrato. Non è un risultato di mercato reale.');
    const history=await loadRunPage(strategyId,null);
    assertCurrent(ticket);await presentSavedRun(history,strategyId,savedId,saved,`Scenario quantitativo ${savedId}`,ticket);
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
  const backtestPolicy=versionBacktestPolicy(selectedVersionInfo,versionId);
  const canAppend=selected!==null&&selected.archived_at===null&&cloneBase!==null&&cloneBase.strategy_id===selected.id&&cloneBase.version_id===versionId;
  function leaveReadOnlyVersion(){
    if(!versionSelectionBlocked(versionSelectionRef.current))return;
    manualNavigationTransition(manualDraftBlocked.current,()=>{
    setPipelineDraft(null);setAdvancedDraft(null);manualDraftBlocked.current=false;setParameters('{}');setReason('');setName('');setBuilderPreview(null);setLintFeedback('');setPromotionReason('');
    clearSelection();
    const initial=families.find(f=>f.rule===PIPELINE_RULE)??families[0];
    if(initial)changeRule(initial.rule);
    else {setRule('');setEngineVersion('');}
    setWorkspaceArea('strategies');
    });
  }
  function cloneSelected() {
    manualNavigationTransition(manualDraftBlocked.current,()=>{});
    if(!selectedVersionInfo||selectedVersionInfo.version_id!==versionId)throw new Error('Versione non verificata.');
    loadVersionDraft(selectedVersionInfo,true);
    if(selectedVersionInfo.rule===ADVANCED_RULE&&workspaceArea!=='advanced'){
      setWorkspaceArea('strategies');
      requestAnimationFrame(()=>document.getElementById('sl-create-title')?.scrollIntoView());
    }
  }
  return (
    <main className="strategy-live" aria-busy={busy}>
      <div className="sl-heading">
        <div><p className="sl-kicker">TRADE-X · SOLO ANALISI E SIMULAZIONE</p><h1>Strategy Lab</h1><p>Crea una strategia, verifica i dati, simula il test e confronta i risultati. Nessun ordine o feed live.</p></div>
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
        <nav className="sl-workflow" aria-label="Percorso Strategy Lab">
          {WORKSPACE_AREAS.map(area=><button key={area.id} type="button" disabled={busy} aria-pressed={workspaceArea===area.id} onClick={()=>openArea(area.id)}>{area.label}</button>)}
          <button type="button" className="sl-advanced-nav" disabled={busy} aria-pressed={workspaceArea==='manual'} onClick={()=>openArea('manual')}>Strumenti manuali</button>
          <button type="button" className="sl-advanced-nav" disabled={busy} aria-pressed={workspaceArea==='alerts'} onClick={()=>openArea('alerts')}>Alert</button>
          <button type="button" className="sl-advanced-nav" disabled={busy} aria-pressed={workspaceArea==='advanced'} onClick={()=>openArea('advanced')}>Vista completa · avanzate</button>
        </nav>
        <div hidden={workspaceArea!=='manual'} className="sl-workflow-view"><ManualRegistryPanel busy={busy} writeBlocked={writeBlock||(hasPending?'Verifica l’esito precedente.':'')||(alertAttemptVisible?'Verifica prima il tentativo Alert.':'')||(selectionBlocked?'Esci dalla versione in sola lettura prima di scrivere.':'')} request={(path,body)=>api(ROOT+path,body)} run={work=>void action(work)} onAttempt={markManualAttempt}/></div>
        <div hidden={workspaceArea!=='alerts'} className="sl-workflow-view"><ManualAlertPanel busy={busy} writeBlocked={writeBlock||(hasPending?'Verifica l’esito precedente.':'')||(manualAttemptVisible?'Verifica il tentativo nel registro manuale.':'')||(selectionBlocked?'Esci dalla versione in sola lettura prima di creare una bozza.':'')} request={(path,body)=>api(ROOT+path,body)} run={work=>void action(work)} onAttempt={markAlertAttempt}/></div>
        {alertAttemptVisible&&workspaceArea!=='alerts'&&<p role="alert" className="sl-warning">Verifica il tentativo di salvataggio in Alert prima di altre modifiche.</p>}
        {manualAttemptVisible&&workspaceArea!=='manual'&&<p role="alert" className="sl-warning">Verifica il tentativo di scrittura in Strumenti manuali prima di altre modifiche.</p>}
        {selected&&workspaceArea!=='manual'&&workspaceArea!=='alerts'&&<p className="sl-workflow-context" role="status"><strong>{selected.name}</strong> · {selectedVersionInfo?`v${selectedVersionInfo.version_number}`:'Versione da selezionare'}{selected.archived_at?' · Archiviata':''}</p>}
        <div hidden={!workspacePanelVisible(workspaceArea,'strategies')} className="sl-workflow-view" aria-label="Strategie">
        <div className="sl-columns">
          <section className="sl-panel" aria-labelledby="sl-list-title">
            <h2 id="sl-list-title">Le mie strategie</h2>
            {strategies.items.length === 0 && <p>Nessuna strategia registrata.</p>}
            <label>Cerca tra le strategie caricate<input value={search} onChange={e=>setSearch(e.target.value)} placeholder="Nome strategia"/></label>
            <label className="sl-check"><input type="checkbox" checked={showArchived} onChange={e=>setShowArchived(e.target.checked)}/> Mostra archiviate (tra le strategie caricate)</label>
            <ul className="sl-list">{strategies.items.filter(item=>(item.archived_at!==null)===showArchived&&item.name.toLocaleLowerCase().includes(search.toLocaleLowerCase())).map(item => <li key={item.id}>
              <button type="button" disabled={busy||hasManualDraft(advancedDraft)} aria-pressed={selected?.id === item.id} onClick={() => void action(() => selectStrategy(item.id))}>
                <strong>{item.name}</strong><small>Revisione {item.revision} · {item.archived_at?'Archiviata':item.active_version_id ? 'Ha una versione attiva' : 'Inattiva'}</small>
              </button>
            </li>)}</ul>
            {strategies.next && <button type="button" disabled={busy} onClick={() => void action(moreStrategies)}>Carica altre strategie</button>}
          </section>
          <section className="sl-panel" aria-labelledby="sl-create-title">
            <h2 id="sl-create-title">Crea strategia o nuova versione</h2>
            {hasManualDraft(advancedDraft)&&<p role="status">{MANUAL_DRAFT_BLOCK} Rimuovi i prerequisiti manuali se vuoi riprendere le operazioni precedenti. <button type="button" disabled={busy||!canWrite} onClick={()=>{if(advancedDraft)changeAdvancedDraft({...advancedDraft,stages:advancedDraft.stages.map(s=>({...s,manualConditions:[]}))});}}>Rimuovi tutti i prerequisiti manuali della bozza</button></p>}
            <fieldset disabled={busy || !canWrite || transitionWarning || selectionBlocked}>
              {workflowCatalog?.templates.some(t=>t.id==='workflow-zone')&&<section className="sl-stage">
                <h3>Filtri multi-timeframe</h3>
                <p>Parti da una regola modificabile o carica l’esempio. La scelta sostituisce la bozza corrente.</p>
                <div className="sl-actions">
                  <button type="button" disabled={hasPending||hasManualDraft(advancedDraft)} onClick={()=>startWorkflow(false)}>Configura filtri multi-timeframe</button>
                  <button type="button" disabled={hasPending||hasManualDraft(advancedDraft)} onClick={()=>startWorkflow(true)}>Esempio 4h → 1h → 15m → 5m</button>
                </div>
                {rule===ADVANCED_RULE&&advancedDraft?.mode==='workflow_v1'&&<ol>
                  <li>Indica il nome e aggiungi gli strumenti. Imposta il timeframe più breve come primario.</li>
                  <li>Ordina gli stadi e scegli le regole. Prova i filtri sull’esempio sintetico o sullo storico guidato.</li>
                  <li>{canAppend?'Indica il motivo e scegli Aggiungi versione alla selezionata.':'Scegli Crea nuova strategia. Per modificarne una salvata apri la versione e scegli Duplica questa versione e modifica.'}</li>
                </ol>}
              </section>}
              <label>Nome della strategia<input value={name} onChange={event => setName(event.target.value)} maxLength={160} /></label>
              <label>Regola<select value={rule} disabled={hasManualDraft(advancedDraft)} onChange={event=>changeRule(event.target.value)}>{families.map(f=><option key={f.rule} value={f.rule}>{f.label}</option>)}</select></label>
              {families.some(f=>f.rule===SESSION_ORB_RULE)&&<button type="button" disabled={hasPending||hasManualDraft(advancedDraft)} onClick={()=>{changeRule(SESSION_ORB_RULE);setName('NQ ORB · 08:30–09:00 Chicago');setReason('Tesi sperimentale: prima chiusura sopra il range locale, un ingresso massimo e uscita dopo cinque barre complete.');}}>Imposta tesi NQ ORB 5m</button>}
              {rule===SESSION_ORB_RULE&&family?<>
                <SessionOrbEditor parameters={jsonObject(parameters)} onChange={values=>{setParameters(JSON.stringify(values));setBuilderPreview(null);setLintFeedback('');}}/>
                <div className="sl-actions"><button type="button" disabled={Boolean(draftBlock)||hasPending} onClick={()=>void action(previewDraft)}>Prova ORB su esempio sintetico</button><button type="button" disabled={Boolean(draftBlock)||hasPending} onClick={()=>void action(exportSpec)}>Esporta configurazione ORB</button></div>
                <label>Importa configurazione ORB<input type="file" accept=".json,application/json" disabled={hasPending} onChange={e=>{const f=e.target.files?.[0];if(f)void action(()=>importSpec(f));e.target.value='';}}/></label><p className="sl-help">Import/export solo configurazione immutabile, senza dati o risultati.</p>{builderPreview&&<SessionOrbResult data={builderPreview}/>}
              </>:rule===PIPELINE_RULE&&pipelineCatalog&&pipelineDraft?<>
                <label>Modello didattico<select value="" onChange={e=>{if(e.target.value&&window.confirm('Sostituire la bozza con il modello scelto?')){changeDraft(templateDraft(pipelineCatalog,e.target.value));setCloneBase(null);}}}><option value="">Scegli un modello (facoltativo)</option>{pipelineCatalog.templates.map(t=><option key={t.id} value={t.id}>{t.label}</option>)}</select></label>
                <BuilderEditor catalog={pipelineCatalog} draft={pipelineDraft} onChange={changeDraft}/>
                <div className="sl-actions"><button type="button" disabled={Boolean(draftBlock)||hasPending} onClick={()=>void action(previewDraft)}>Prova filtri su esempio sintetico</button><button type="button" disabled={Boolean(draftBlock)||hasPending} onClick={()=>void action(exportSpec)}>Esporta configurazione</button></div>
                <label>Importa configurazione pipeline<input type="file" accept=".json,application/json" disabled={hasPending} onChange={e=>{const f=e.target.files?.[0];if(f)void action(()=>importSpec(f));e.target.value='';}}/></label>
                <p className="sl-help">Import/export solo configurazione, non dati o risultati. Il file ha un’impronta semantica; una nuova versione avrà propria identità.</p>{builderPreview&&<BuilderPreview data={builderPreview}/>}
              </>:rule===ADVANCED_RULE&&advancedDraft&&advancedCatalog?<>
                <label>Modello avanzato<select value="" disabled={hasManualDraft(advancedDraft)} onChange={e=>{if(e.target.value){changeAdvancedDraft(advancedTemplate(advancedCatalog,e.target.value));setCloneBase(null);}}}><option value="">Scegli un modello (sostituisce la bozza)</option>{advancedCatalog.templates.map(t=><option key={t.id} value={t.id}>{t.label}</option>)}</select></label>
                <AdvancedBuilder catalog={advancedCatalog} draft={advancedDraft} onChange={changeAdvancedDraft} manualPreview={(file,derivations)=>void action(()=>previewAdvancedFile(file,derivations))} readFile={readLocalFile} run={work=>void action(work)} onEvidenceChange={()=>setBuilderPreview(null)}/>
                <div className="sl-actions"><button type="button" disabled={Boolean(draftBlock)||hasPending} onClick={()=>void action(previewDraft)}>Prova filtri avanzati su esempio sintetico</button><button type="button" disabled={Boolean(draftBlock)||hasPending} onClick={()=>void action(exportSpec)}>Esporta configurazione avanzata</button></div>
                <label>Importa configurazione avanzata<input type="file" accept=".json,application/json" disabled={hasPending||hasManualDraft(advancedDraft)} onChange={e=>{const f=e.target.files?.[0];if(f)void action(()=>importSpec(f));e.target.value='';}}/></label><p className="sl-help">Import/export solo configurazione immutabile. Nessun dato o risultato incluso.</p>{builderPreview&&<AdvancedPreview data={builderPreview}/>}
              </>:family&&rule!==PIPELINE_RULE&&rule!==ADVANCED_RULE?<div className="sl-form-grid">{[...family.required_parameters,...family.optional_parameters].map(key=>{const values=jsonObject(parameters);const value=typeof values[key]==='string'?String(values[key]):'';const change=(v:string)=>{const next={...values};if(!v&&family.optional_parameters.includes(key))delete next[key];else next[key]=v;setParameters(JSON.stringify(next));setLintFeedback('');};return <label key={key}>{PARAMETER_LABELS[key]??key}{family.optional_parameters.includes(key)?' (facoltativo)':''}{['timeframe','confirmation_timeframe'].includes(key)?<select value={value} onChange={e=>change(e.target.value)}>{(key==='confirmation_timeframe'?['none',...QUANT_FRAMES]:QUANT_FRAMES).map(v=><option key={v} value={v}>{v==='none'?'Nessuno':v}</option>)}</select>:<input value={value} inputMode={PARAMETER_INTS.has(key)?'numeric':PARAMETER_TEXT.has(key)?'text':'decimal'} maxLength={160} onChange={e=>change(e.target.value)}/>}</label>;})}</div>:<p className="sl-help">Regola non disponibile nel catalogo corrente.</p>}
              {lintFeedback&&<p className="sl-help" role="status">{lintFeedback}</p>}
              <label>Motore della nuova versione (server)<input readOnly value={engineVersion} maxLength={80} /></label>
              {canAppend&&cloneBase&&<p className='sl-help'>Base verificata v{cloneBase.version_number} · {cloneBase.content_hash.slice(0,12)}. La nuova versione parte come sperimentale con il motore corrente. La base e il suo motore ({cloneBase.engine_version}) restano immutati.</p>}
              {selected&&!canAppend&&<p className='sl-help'>Per modificare una strategia esistente, duplica prima la versione selezionata.</p>}
              <label>Motivazione della versione<input value={reason} onChange={event => setReason(event.target.value)} maxLength={1000} /></label>
              <div className="sl-actions"><button type="button" disabled={Boolean(saveBlock)} onClick={() => void action(() => saveStrategy(false))}>Crea nuova strategia</button>
                <button type="button" disabled={!canAppend||Boolean(saveBlock)} onClick={() => void action(() => saveStrategy(true))}>Aggiungi versione alla selezionata</button></div>
              {saveBlock&&<p className="sl-help" role="status">{saveBlock}</p>}
              {!canAppend&&selected&&<p className="sl-help">Per aggiungere una versione duplica prima la versione selezionata.</p>}
            </fieldset>
          </section>
        </div>
        </div>
        <div hidden={!workspacePanelVisible(workspaceArea,'sources')} className="sl-workflow-view" aria-label="Dati">
          <section className="sl-panel"><h2>Dati storici autorizzati</h2><p>Il dataset si convalida prima della simulazione guidata. Puoi utilizzare il tuo CSV o JSON autorizzato; non serve un collegamento live.</p>{!selectedVersionInfo&&<p>Seleziona prima una strategia e una versione nell’area Strategie.</p>}</section>
        {sourceInfo&&<section className="sl-panel"><h2>Fonti e disponibilità dati</h2><p>Calendari, mapping e strumenti di esempio sono fixture, non una conferma di copertura reale. Accesso privato alle sole anteprime già autorizzate; raccolta continua e persistenza provider non abilitate.</p><details><summary>Stato tecnico delle fonti</summary><pre className="sl-json">{JSON.stringify(sourceInfo,null,2)}</pre></details></section>}
        </div>
        {advancedVisited&&<div hidden={!workspacePanelVisible(workspaceArea,'advanced')} className="sl-workflow-view" aria-label="Strumenti avanzati">
          <section className="sl-panel"><h2>Strumenti avanzati</h2><p>Ricerca sperimentale, portafogli, watchlist, monitoraggio e dati quantitativi. Non fanno parte del percorso essenziale e non avviano ordini o acquisizione automatica.</p></section>
        {sourceInfo&&object(sourceInfo.portfolio_research_history??{}).available===true&&<PortfolioHistoryPanel busy={busy} blocked={writeBlock||(hasPending?'Verifica l’operazione precedente.':'')} run={work=>void action(work)} list={loadPortfolioHistory} detail={loadPortfolioRecord} dispose={disposePortfolioRecord}/>}
        {sourceInfo&&object(sourceInfo.research_preview??{}).adjustment_preview===true&&<AdjustmentPanel blocked={writeBlock||(hasPending?'Verifica l’operazione precedente.':'')} run={work=>void action(work)} request={async body=>{const ticket=activeTicket();const out=await api(ROOT+'/adjustment-preview',body);assertCurrent(ticket);return out;}}/>}
        {sourceInfo&&object(sourceInfo.research_preview??{}).watchlist_manager===true&&<WatchlistPanel selected={selectedVersionInfo} activeVersion={selected?.active_version_id??null} archived={!!selected?.archived_at} blocked={writeBlock||(hasPending?'Verifica l’operazione precedente.':'')} run={work=>void action(work)} request={monitoringRequest}/>}
        {sourceInfo&&object(sourceInfo.research_preview??{}).monitoring_dashboard===true&&<MonitoringPanel selected={selectedVersionInfo} activeVersion={selected?.active_version_id??null} archived={!!selected?.archived_at} blocked={writeBlock||(hasPending?'Verifica l’operazione precedente.':'')} run={work=>void action(work)} request={monitoringRequest}/>}
        {sourceInfo&&object(sourceInfo.research_preview??{}).screening===true&&<ResearchPanel savedWatchlistEnabled={object(sourceInfo.research_preview??{}).watchlist_manager===true} strategies={strategies.items} selected={selectedVersionInfo} blocked={writeBlock||(hasPending?'Verifica l’operazione precedente.':'')} run={work=>void action(work)} readFile={readLocalFile} request={researchPreview} loadVersion={loadResearchVersion} loadSaved={loadResearchWatchlist}/>}
        </div>}
        <section hidden={!workspacePanelVisible(workspaceArea,'guided')} className="sl-panel" aria-label="Calcolatore manuale">
          <PositionSizer/>
        </section>
        {selected && <>
          <div hidden={!workspacePanelVisible(workspaceArea,'strategies')} className="sl-workflow-view" aria-label="Versioni della strategia">
          <section className="sl-panel">
            <h2>{selected.name}</h2><p>Revisione {selected.revision} · {selected.archived_at?'Archiviata · ultima versione attiva conservata:':'Versione attiva:'} {selected.active_version_id ?? 'nessuna'}</p>
            <fieldset disabled={Boolean(writeBlock)||hasPending||archiveIntent!==null}><label>Nuovo nome della strategia (solo metadati)<input value={renameName} maxLength={160} onChange={e=>setRenameName(e.target.value)}/></label><button type="button" disabled={!renameName.trim()||renameName.trim()===selected.name} onClick={()=>void action(renameSelected)}>Salva nuovo nome strategia</button><p className="sl-help">Non modifica versioni, nome storico, motore o risultati. Revisione attesa {selected.revision}.</p></fieldset><button type="button" disabled={Boolean(writeBlock)||hasPending||archiveIntent!==null} onClick={prepareArchive}>{selected.archived_at?'Ripristina strategia':'Archivia strategia'}</button>
            {archiveIntent&&<div className="sl-panel" role="group" aria-labelledby="sl-archive-confirm-title" onKeyDown={e=>{if(e.key==='Escape')setArchiveIntent(null);}}>
              <p id="sl-archive-confirm-title" role="status">{archiveIntent.archived?'Archiviare la strategia senza cancellare versioni e test?':'Ripristinare questa strategia?'}</p>
              <div className="sl-actions"><button type="button" disabled={Boolean(writeBlock)||hasPending} onClick={()=>void action(()=>archiveSelected(archiveIntent))}>{archiveIntent.archived?'Conferma archiviazione':'Conferma ripristino'}</button>
                <button type="button" onClick={()=>setArchiveIntent(null)}>Annulla conferma</button></div>
            </div>}
            {selected.archived_at&&<p className="sl-help" role="status">Questa strategia non può avviare nuove analisi o versioni; lo storico resta accessibile. Puoi copiarne la configurazione in una nuova strategia.</p>}
            <h3>Versioni immutabili</h3>
            {!versions.items.length && <p>Nessuna versione disponibile.</p>}
            <ul className="sl-list">{versions.items.map(item => <li key={item.version_id}>
              <button type="button" disabled={busy} onClick={() => void action(() => showVersion(item))}>
                Versione {item.version_number} · {item.is_active ? 'Attiva' : 'Non attiva'}<small>{item.strategy_name} · {item.content_hash.slice(0, 12)}</small>
              </button>
            </li>)}</ul>
            {versions.next && <button type="button" disabled={busy} onClick={() => void action(moreVersions)}>Carica altre versioni</button>}
            <label>Versione da utilizzare<select disabled={busy || !versions.items.length || hasManualDraft(advancedDraft)} value={versionId} onChange={event => {const item=versions.items.find(v=>v.version_id===event.target.value);if(item)void action(()=>chooseVersion(selected.id,item));}}>
              <option value="" disabled>Seleziona una versione</option>
              {versions.items.map(item => <option value={item.version_id} key={item.version_id}>v{item.version_number} {item.is_active ? '· Attiva' : ''}</option>)}
            </select></label>
            {versionSelection.kind==='error'&&<p role="alert">{versionSelection.reason}</p>}
            {selectionBlocked&&<button type="button" disabled={busy||hasManualDraft(advancedDraft)} onClick={leaveReadOnlyVersion}>Torna alle strategie e avvia una nuova bozza</button>}
            {historicalFallback&&<section aria-label="Versione storica in sola lettura"><h3>Versione storica in sola lettura</h3><p role="status">{historicalFallback.reason} Nessuna modifica o simulazione da questa versione. Seleziona un’altra versione compatibile per duplicarla.</p><pre>{JSON.stringify(historicalFallback.version,null,2)}</pre></section>}
            {selectedVersionInfo&&<p className="sl-help">Specifica selezionata v{selectedVersionInfo.version_number} · {selectedVersionInfo.rule} · motore storico {selectedVersionInfo.engine_version}. Per aggiungere una nuova versione occorre duplicarla.</p>}
            <button type='button' disabled={busy||!canWrite||!selectedVersionInfo||transitionWarning||hasManualDraft(advancedDraft)} onClick={()=>void action(async()=>cloneSelected())}>Duplica questa versione e modifica</button>
            <fieldset disabled={busy || !canWrite || transitionWarning || Boolean(selected.archived_at)}>
              <label>Motivo della promozione<input value={promotionReason} onChange={event => setPromotionReason(event.target.value)} maxLength={1000} /></label>
              <button type="button" disabled={!selectedVersion || !selectedVersionInfo || selectedVersion.is_active || !promotionReason.trim()} onClick={() => void action(promote)}>Attiva versione selezionata</button>
            </fieldset>
            {selectedVersion?.is_active?<p className="sl-help">Versione già attiva.</p>:!promotionReason.trim()?<p className="sl-help">Per attivare una versione, selezionala e indica il motivo.</p>:null}
          </section>
          </div>
          <div hidden={!workspacePanelVisible(workspaceArea,'guided')} className="sl-workflow-view" aria-label="Importazione e simulazione guidate">
          {selectedVersionInfo?.rule===SESSION_ORB_RULE&&selectedVersionInfo.version_id===versionId&&<SessionOrbHistorical key={selectedVersionInfo.version_id} version={selectedVersionInfo} blocked={writeBlock||(hasPending?'Verifica l’operazione precedente.':selected.archived_at?'Strategia archiviata: ripristina prima di collaudare.':'')} run={work=>void action(work)} readFile={readLocalFile} submit={async dataset=>{const ticket=activeTicket(),v=selectedVersionInfo;const result=await api(`${ROOT}/${selected.id}/session-orb-preview`,{version_id:v.version_id,dataset});assertCurrent(ticket);if(result.valid!==true||result.persisted!==false||result.synthetic!==false||result.version_id!==v.version_id||result.version_hash!==v.content_hash)throw new Error('Risultato ORB non corrispondente alla versione selezionata.');return result;}}/>}
          {selectedVersionInfo?.rule===ADVANCED_RULE&&selectedVersionInfo.version_id===versionId&&families.find(f=>f.rule===ADVANCED_RULE)?.advanced_catalog?.capital_simulation_available===true&&<CapitalPanel key={selectedVersionInfo.version_id} version={selectedVersionInfo} blocked={writeBlock||(selected.archived_at?'Strategia archiviata: ripristina prima di collaudare.':'')} others={strategies.items.map(s=>s.id===selected.id?selected:s)} run={work=>void action(work)} readFile={readLocalFile} loadOther={loadCapitalOther} submit={executeCapital} onPreviewInvalidated={()=>setDetails(current=>isTransientCapitalDetails(current)?null:current)} portfolioHistoryAvailable={!!sourceInfo&&object(sourceInfo.portfolio_research_history??{}).available===true} research={sourceInfo&&object(sourceInfo.research_preview??{}).chronological_study===true?studyPreview:undefined} researchSave={sourceInfo&&object(sourceInfo.derived_research_history??{}).available===true?input=>saveResearch('chronological_study',input):undefined} compareVersions={versions.items.map(v=>({id:v.version_id,label:`v${v.version_number} · ${v.content_hash.slice(0,12)}`}))}/>}
          {selectedVersionInfo&&(selectedVersionInfo.rule===PIPELINE_RULE||versionBacktestPolicy(selectedVersionInfo,versionId).allowed)&&selectedVersionInfo.version_id===versionId&&<HistoricalWizard key={selectedVersionInfo.version_id} version={selectedVersionInfo} blocked={writeBlock||(selected.archived_at?'Strategia archiviata: ripristina prima di collaudare.':'')} run={work=>void action(work)} readFile={readLocalFile} validate={dataset=>api(`${ROOT}/${selected.id}/import-validate`,{version_id:versionId,dataset})} save={executePipelineBacktest}/>}
          </div>
          {advancedVisited&&<div hidden={!workspacePanelVisible(workspaceArea,'advanced')} className="sl-workflow-view" aria-label="Ricerca quantitativa della strategia">
          {sourceInfo&&object(sourceInfo.research_preview??{}).adaptive_model===true&&selectedVersionInfo?.rule==='quant_l1_residual_v1'&&selectedVersionInfo.version_id===versionId&&<AdaptivePanel key={selectedVersionInfo.version_id} version={selectedVersionInfo} guided={guidedQuant} blocked={writeBlock||(hasPending?'Verifica l’operazione precedente.':selected.archived_at?'Strategia archiviata: ripristina prima di studiare.':selected.active_version_id!==versionId?'Attiva prima la versione quantitativa selezionata.':'')} run={work=>void action(work)} readFile={readLocalFile} request={adaptivePreview} save={sourceInfo&&object(sourceInfo.derived_research_history??{}).available===true?input=>saveResearch('offline_model',input):undefined}/> }
          {sourceInfo&&object(sourceInfo.derived_research_history??{}).available===true&&<ResearchHistoryPanel key={selected.id} busy={busy||!sessionVisible} run={work=>void action(work)} list={loadResearchHistory} detail={loadResearchRecord} rank={rankResearch} dispose={disposeResearch} versions={versions.items.map(v=>({id:v.version_id,label:`v${v.version_number}`}))}/> }
          <section className="sl-panel" aria-labelledby="sl-quant-title">
            <h2 id="sl-quant-title">Motore quantitativo · L1 + residuo</h2>
            <p>Rilevazione sperimentale, con lookback e orizzonte distinti, conferma a timeframe superiore, calibrazione sui soli esiti precedenti, stime di probabilità, costo e rischio. Nessun ordine reale.</p>
            {!quantStatus&&<button type="button" disabled={busy} onClick={()=>void action(()=>loadQuantStatus(selected.id))}>Leggi stato motore quantitativo</button>}
            {quantStatus && <>
              <p>Scenario sintetico: {quantStatus.fixture_available===true ? 'disponibile per la versione attiva' : 'attiva una versione quantitativa'}.</p>
              {quantStatus.fixture_available!==true&&<p className="sl-help" role="status">Seleziona e attiva una versione L1 + residuo non archiviata per usare questi controlli.</p>}
              {object(quantStatus.provider).live_read_enabled!==true&&<p className="sl-help">Anteprima non disponibile: diritto di lettura o feed non abilitato.</p>}
              <p>Provider: {object(quantStatus.provider).credentials_configured===true ? 'credenziali configurate; verifica diritti e feed ancora necessaria' : 'credenziali non configurate'}. {object(quantStatus.provider).live_read_enabled===true ? 'Anteprima storica autorizzata; copertura da verificare sui risultati.' : 'Anteprima storica non abilitata.'} Forward continuo non abilitato.</p>
              {quantStatus.active_quant_version!==null&&<details><summary>Parametri immutabili della versione attiva</summary><pre className="sl-json">{JSON.stringify(quantStatus.active_quant_version,null,2)}</pre></details>}
              <fieldset disabled={busy||!canWrite||transitionWarning}>
                <button type="button" disabled={quantStatus.fixture_available!==true||selected.active_version_id!==versionId} onClick={()=>void action(executeQuantFixture)}>Esegui scenario sintetico quantitativo</button>
              </fieldset>
              <fieldset disabled={busy||!canWrite||transitionWarning||quantStatus.fixture_available!==true||selected.active_version_id!==versionId||object(quantStatus.provider).live_read_enabled!==true}>
                <legend>Visualizza anteprima storica (solo feed autorizzati; non salvata)</legend>
                <label>Tipo dati<select value={previewKind} onChange={event=>setPreviewKind(event.target.value)}><option value="">Nessun feed compatibile</option>{[['stock_bars','Azioni USA IEX · 1 minuto'],['crypto_quotes','Crypto USA · quote L1'],['crypto_trades','Crypto USA · trade']].filter(([kind])=>Array.isArray(object(quantStatus.provider).compatible_entitlement_kinds)&&(object(quantStatus.provider).compatible_entitlement_kinds as unknown[]).includes(kind)).map(([kind,label])=><option key={kind} value={kind}>{label}</option>)}</select></label>
                <label>Inizio ISO con fuso/UTC<input value={previewStart} onChange={event=>setPreviewStart(event.target.value)} placeholder="2026-06-01T10:00:00Z" maxLength={64}/></label>
                <label>Fine eclusiva ISO con fuso/UTC<input value={previewEnd} onChange={event=>setPreviewEnd(event.target.value)} placeholder="2026-06-01T11:00:00Z" maxLength={64}/></label>
                <button type="button" disabled={!previewStart.trim()||!previewEnd.trim()||!Array.isArray(object(quantStatus.provider).compatible_entitlement_kinds)||!(object(quantStatus.provider).compatible_entitlement_kinds as unknown[]).includes(previewKind)} onClick={()=>void action(downloadHistoricalPreview)}>Visualizza anteprima</button>
              </fieldset>
              {selectedVersionInfo?.rule===QUANT_RULE&&selectedVersionInfo.version_id===versionId&&<QuantImportWizard key={selectedVersionInfo.version_id} version={selectedVersionInfo} blocked={writeBlock||(hasPending?'Verifica l’operazione precedente.':quantStatus.fixture_available!==true||selected.active_version_id!==versionId?'Attiva la versione quantitativa.':'')} run={work=>void action(work)} readFile={readLocalFile} validate={validateQuantManual} save={(dataset,hash)=>executeQuantImport(dataset,hash)} onGuidedSource={setGuidedQuant} onInvalidate={()=>setGuidedQuant(null)}/>}
              <fieldset disabled={busy||!canWrite||transitionWarning||quantStatus.fixture_available!==true||selected.active_version_id!==versionId}>
                <legend>Importa dati storici tuoi · analisi retrospettiva (compatibilità JSON)</legend><p>Attenzione: il salvataggio di questo flusso conserva lo snapshot normalizzato personale nello storico immutabile insieme al risultato; non è il flusso solo derivato. Non procedere senza diritti specifici di conservazione.</p>
                <p className="sl-help">JSON: source_description, rights_to_store, availability_delay_ms, retrieved_at, market, timezone, calendar_source, sessions (open, close), evaluation_start, evaluation_end, bars (symbol, start, end, open, high, low, close, volume), quotes (symbol, t, bid, bid_size, ask, ask_size), trades (symbol, t, price, size, trade_id). Decimali come stringhe, timestamp ISO con fuso, quantità mancanti esplicite. Per 20s inserisci trade, non OHLC. Nessuna etichetta, score, previsione o available_at in input. Il periodo valutato va suddiviso in blocchi con massimo 8 decisioni non sovrapposte. Il budget di elaborazione può ridurre i campioni iniziali e richiedere periodi più brevi.</p>
                <label>File JSON<input type="file" accept="application/json,.json" onChange={event=>{const file=event.target.files?.[0];if(!file)return;void action(async()=>{if(file.size>1_000_000)throw new Error('Il file supera il limite di importazione.');const ticket=activeTicket();const text=await file.text();assertCurrent(ticket);setQuantImportInput(text);setQuantImportRights(false);});}}/></label>
                <label>Dati JSON<textarea rows={6} value={quantImportInput} onChange={event=>{setQuantImportInput(event.target.value);setQuantImportRights(false);}}/></label>
                <label><input type="checkbox" checked={quantImportRights} onChange={event=>setQuantImportRights(event.target.checked)}/> Confermo di poter usare e conservare questi dati nel mio spazio Trade-X.</label>
                <button type="button" disabled={!quantImportRights||!quantImportInput.trim()} onClick={()=>void action(executeQuantImport)}>Esegui e conserva analisi retrospettiva</button>
              </fieldset>
              <fieldset disabled={busy||!canWrite||transitionWarning||selected.active_version_id!==versionId||object(quantStatus.provider).crypto_research_import_enabled!==true}>
                <legend>Ricerca storica crypto 20s da Alpaca · non abilitata</legend>
                <p className="sl-help">Utilizza i due simboli crypto della versione quantitativa 20s attiva. Inizio/fine della richiesta sopra. Sono necessari permessi verificati di lettura e conservazione; pagine parziali o dati mancanti non producono un risultato salvato.</p>
                <label>Calendario dichiarato e finestra JSON<textarea value={providerImportInput} onChange={event=>setProviderImportInput(event.target.value)} rows={5} placeholder={'{"availability_delay_ms":0,"calendar_source":"Fonte calendario", "sessions":[{"open":"...Z","close":"...Z"}], "evaluation_start":"...Z", "evaluation_end":"...Z"}'}/></label>
                <button type="button" disabled={!previewStart.trim()||!previewEnd.trim()||!providerImportInput.trim()} onClick={()=>void action(executeProviderResearchImport)}>Scarica, analizza e conserva dati storici</button>
              </fieldset>
              <p className="sl-help">Conservazione provider: non abilitata. Servono diritti per fonte/feed e retention verificabile. L’anteprima è transitoria, non è un file, un ordine o un forward automatico.</p>
              <p className="sl-help">Le osservazioni sono generate sul server, etichettate come sintetiche e salvate nello storico. Le serie insufficienti non producono valori inventati. Il numero di campioni è limitato dal costo computazionale. Timeframe/orizzonti o lookback lunghi possono lasciare evidenza insufficiente.</p>
            </>}
          </section>
          </div>}
          <div hidden={!workspacePanelVisible(workspaceArea,'technical-backtest')} className="sl-workflow-view" aria-label="Compatibilità backtest">
            <section className="sl-panel" aria-labelledby="sl-backtest-title">
              <details open={workspaceArea==='advanced'?true:undefined}><summary>Backtest JSON (compatibilità tecnica)</summary>
              <h2 id="sl-backtest-title">Backtest simulato</h2>
              <p>Versione selezionata: {selectedVersion ? `v${selectedVersion.version_number}` : 'nessuna'}. Importa i dati normalizzati di cui disponi; nessun dato esterno viene scaricato.</p>
              <p className="sl-help">Il JSON contiene tre sezioni: <code>manifest</code> (intervallo, as_of, expected_interval_seconds, dataset_snapshot_hash SHA-256, calendar_version, trade_spec ed execution_policy), <code>bars</code> (array symbol, bar_start, bar_end, available_at, open, high, low, close, volume), <code>cost_model</code> (versione e costi). I prezzi e costi decimali vanno come stringhe; hash e disponibilità temporale sono verificati dal motore. Non è una previsione finanziaria.</p>
              {!backtestPolicy.allowed&&<p className='sl-help' role='status'>{backtestPolicy.reason}</p>}
              <fieldset disabled={busy || !canWrite || transitionWarning || hasManualDraft(advancedDraft) || Boolean(selected.archived_at) || !backtestPolicy.allowed}>
                <label>Importa file JSON<input type="file" accept="application/json,.json" onChange={event => {
                  const file = event.target.files?.[0]; if (!file) return;
                  void action(async () => { if (file.size > MAX_INPUT_BYTES) throw new Error('Il file supera il limite consentito.'); const ticket = activeTicket(); const text = await file.text(); assertCurrent(ticket); setBacktestInput(text); });
                }} /></label>
                <label>Dati JSON del test<textarea rows={10} value={backtestInput} onChange={event => setBacktestInput(event.target.value)} placeholder={'{"manifest": {...}, "bars": [...], "cost_model": {...}}'} /></label>
                <button type="button" disabled={!selectedVersion || !backtestPolicy.allowed || !backtestInput.trim()} onClick={() => void action(executeBacktest)}>Esegui backtest</button>
              </fieldset>
              </details>
            </section>
          </div>
          <div hidden={!workspacePanelVisible(workspaceArea,'results')} className="sl-workflow-view" aria-label="Risultati">
            <section className="sl-panel" aria-labelledby="sl-history-title">
              <h2 id="sl-history-title">Storico dei test</h2>
              {runHistoryNeedsRead?<><p role="status">Visibilità dello storico da rileggere: i risultati in memoria sono stati rimossi.</p><button type="button" disabled={busy} onClick={()=>void action(reloadRunHistory)}>Ricarica storico test</button></>:!runs.items.length&&<p>Nessun test registrato.</p>}
              <ul className="sl-list">{runs.items.map(item => <li key={item.run_id}><button type="button" disabled={busy} onClick={() => void action(() => showRun(item))}>
                {item.run_kind === 'backtest' ? 'Backtest' : item.run_kind === 'forward' ? 'Forward test' : item.run_kind}<small>{item.created_at} · {item.run_id.slice(0, 8)}</small>
              </button>{item.retention&&<><small>{item.retention.expires_at?'Visibile fino a '+item.retention.expires_at:'Nessuna scadenza logica impostata'}{item.retention.managed?'':' · Forward/checkpoint in sola lettura'}</small><button type="button" data-run-disposition={item.run_id} disabled={busy||!canWrite||transitionWarning} onClick={()=>void action(()=>manageRun(item))}>Gestisci visibilità test {item.run_id.slice(0,8)}</button></>}</li>)}</ul>
              {runIntent&&<RunDispositionPanel key={runIntent.strategyId+':'+runIntent.runId+':'+runIntent.retention.revision} runId={runIntent.runId} retention={runIntent.retention} blocked={!!writeBlock||hasPending} close={()=>setRunIntent(null)} apply={body=>void action(()=>applyRunDisposition(body))}/>}
              {runs.next && <button type="button" disabled={busy} onClick={() => void action(moreRuns)}>Carica altri test</button>}
              <p className="sl-help">I forward test registrati appaiono qui; questa pagina non avvia un processo automatico.</p>
            </section>
          </div>
          {details && <section className="sl-panel" aria-label="Dettaglio selezionato"><div className="sl-toolbar"><h2>{details.title}</h2><button type="button" onClick={() => {setViewedRun(null);setDetails(null);}}>Chiudi dettagli</button></div><QuantResearchSummary data={details.data}/><PipelineRunSummary data={details.data}/><CapitalSummary data={details.data}/><details><summary>Dati tecnici (facoltativi)</summary><pre className="sl-json">{JSON.stringify(details.data, null, 2)}</pre></details></section>}
        </>}
        {!selected&&(workspaceArea==='backtest'||workspaceArea==='results')&&<section className="sl-panel"><h2>{workspaceArea==='backtest'?'Backtest':'Risultati'}</h2><p>Seleziona prima una strategia nell’area Strategie.</p><button type="button" onClick={()=>openArea('strategies')}>Vai alle strategie</button></section>}
      </>}
    </main>
  );
}

 
function QuantResearchSummary({data}:{data:Obj}) {
  try {
    const result=object(data.result);
    if(result.family!==QUANT_RULE)return null;
    const evaluation=object(result.evaluation);
    const opportunities=Array.isArray(evaluation.opportunities)?evaluation.opportunities.map(object):[];
    const scored=opportunities.filter(x=>x.warmup===false);
    const latest=scored.length?scored[scored.length-1]:null;
    const research=latest&&latest.research!==null?object(latest.research):null;
    const outcome=latest?object(latest.hypothetical):null;
    const contexts=Array.isArray(evaluation.contextual)?evaluation.contextual.map(object):[];
    function metric(key:string){
      if(!research)return 'Non disponibile';
      const value=object(research[key]);
      if(value.value===null)return `Non disponibile (${String(value.unavailable_reason??'evidenza insufficiente')})`;
      return `${String(value.value)}${typeof value.unit==='string'&&value.unit!=='unitless'?` · ${value.unit}`:''}`;
    }
    return <section aria-label="Risultato quantitativo"><h3>{evaluation.source_kind==='provider_download_retrospective'?'Analisi retrospettiva provider · copertura/disponibilità non verificate':evaluation.synthetic===false?'Analisi retrospettiva · fonte dichiarata, non verificata':'Scenario sintetico · non mercato reale'}</h3>
      <p>Campioni iniziali: {String(evaluation.seeded_count)} · Decisioni valutate: {String(evaluation.scored_count)} · Esiti completi: {String(evaluation.completed_label_count)}</p>
      {evaluation.completed_label_count===0&&<p> Nessun esito ipotetico completo nel perimetro: verifica durata dell’orizzonte, limiti della sessione sintetica e disponibilità di quote. Non è un risultato di rendimento.</p>}
      {research&&<><h4>Ultima decisione sperimentale</h4><p>{research.signal===true?'Segnale di ricerca':'Nessun segnale'} · versione immutabile</p>
        <dl><dt>Probabilità stimata</dt><dd>{metric('probability')}</dd><dt>Soglia</dt><dd>{metric('threshold')}</dd><dt>EV netto (frazione di rendimento)</dt><dd>{metric('ev_net')}</dd><dt>Half-Kelly binaria (capitale a rischio)</dt><dd>{metric('binary_half_kelly')}</dd><dt>Half-Kelly per momenti (esposizione)</dt><dd>{metric('moment_half_kelly')}</dd><dt>Expected Shortfall 97,5%</dt><dd>{metric('expected_shortfall_975')}</dd><dt>Varianza dell’orizzonte</dt><dd>{metric('horizon_return_variance')}</dd></dl>
        {Array.isArray(research.reasons)&&research.reasons.length>0&&<><h4>Motivi</h4><ul>{research.reasons.map((x,i)=><li key={i}>{String(x)}</li>)}</ul></>}</>}
      {outcome&&<p>Esito ipotetico: {String(outcome.state)} {outcome.reason?`· ${String(outcome.reason)}`:''}. Nessun ordine effettuato.</p>}
      <h4>Risultati contestuali</h4>{contexts.length===0?<p>Nessun contesto valutato.</p>:<ul>{contexts.map((row,i)=><li key={i}>{String(row.month)} · {String(row.market)} / {String(row.session)} / {String(row.regime)}<br/>Segnali {String(row.signal_count)}, chiusi {String(row.closed_count)}, senza ingresso {String(row.no_entry_count)}, uscita non risolta {String(row.unresolved_exit_count)}. Rendimento medio: {row.mean_simulated_net_return===null?'non disponibile':String(row.mean_simulated_net_return)}{row.limited_sample===true?' (campione limitato)':''}</li>)}</ul>}
      <p className="sl-help">{evaluation.synthetic===false ? 'Fonte e calendario dichiarati; disponibilità temporale ipotizzata. I risultati non sono esecuzioni o prove di redditività.' : 'Probabilità ed EV da esiti sintetici non provano redditività. I risultati non sono confronti affidabili tra mercati reali.'}</p>
    </section>;
  }catch{return null;}
}
