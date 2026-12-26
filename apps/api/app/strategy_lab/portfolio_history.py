"""Compact, explicitly authorized retrospective portfolio research projection.

No market rows, raw FX observations, position/ledger/fill events, or source
access retained. Hashes refer to the transient canonical source computations.
"""
from decimal import Decimal
from uuid import UUID
from .advanced_contract import _timestamp,parse_version_parameters
from .persistence import canonical_json,content_digest,result_payload
from .research_history import C,N,A,fields,validate_shape

SCHEMA='derived-portfolio-history-v1'
BINDING={**fields('strategy_id version_id','id'),**fields('version_hash evidence_digest effective_evidence_digest simulation_digest leg_policy_digest','hash'),'revision':'integer','market':'token','symbol':'symbol','currency':'currency','source_kind':['one',C('synthetic'),C('caller_declared_retrospective')],'source_rights_asserted':C(True),'source_window_start':'instant','source_window_end':'instant'}
# No nested source descriptions, rates, fill/position/ledger rows or arbitrary maps.
METRICS={**fields('initial_cash final_cash realized_net_pnl fees short_collateral','decimal'),**fields('final_equity final_gross_exposure',N('decimal')) ,**fields('fills_count open_positions_count unresolved_positions_count ambiguous_intrabar_count maintenance_trigger_count maintenance_unknown_count signal_pass signal_fail signal_unknown','integer')}
EXTENSION={'evidence_digest':'hash','fx_observation_count':'integer','fx_max_age_seconds':'integer','maintenance_short_pct':N('decimal'),'source_kind':C('caller_declared_retrospective'),'source_rights_asserted':C(True)}
SHAPE={'schema':C(SCHEMA),'source_kind':['one',C('synthetic'),['one',C('caller_declared_retrospective'),C('mixed_synthetic_caller_declared')]],'retention_assertion':C(True),'retention_scope':C('compact_derived_portfolio_aggregates_and_digests_only'),'base_currency':'currency','requested_start':'instant','requested_end':'instant','bindings':A(BINDING,8),'portfolio_policy_digest':'hash','extension':N(EXTENSION),'scope_digest':'hash','request_hash':'hash','original_manifest_digest':'hash','original_result_digest':'hash','metrics':METRICS,'simulation_only':C(True),**{k:C(False) for k in ('as_observed','provider_verified','calendar_verified','raw_retained','order_execution','promotion_performed','physical_erasure_verified')}}


def selectors(body,now):
    if type(body) is not dict or set(body)!={'legs','portfolio_policy','rights_to_store_derived'} or body['rights_to_store_derived'] is not True or type(body['legs']) is not list or not 2<=len(body['legs'])<=8 or type(body['portfolio_policy']) is not dict:raise ValueError('explicit bounded multiasset retention required')
    out=[];seen=set()
    for item in body['legs']:
        if type(item) is not dict or set(item)!={'strategy_id','version_id','expected_revision','dataset','leg_policy'} or any(type(item[k]) is not str or str(UUID(item[k]))!=item[k] for k in ('strategy_id','version_id')) or type(item['expected_revision']) is not int or not 1<=item['expected_revision']<=4294967295:raise ValueError('exact strategy revision and version required')
        sid,vid=UUID(item['strategy_id']),UUID(item['version_id'])
        if sid in seen:raise ValueError('single version per strategy')
        seen.add(sid)
        ds=item['dataset']
        if ds is not None and (type(ds) is not dict or ds.get('rights_asserted') is not True or ds.get('source_kind')!='caller_declared_retrospective' or _timestamp(ds['requested_end'])>now):raise ValueError('retrospective caller source/rights required')
        out.append((sid,vid,item))
    ext=body['portfolio_policy'].get('research_extension')
    if ext is not None:
        from .portfolio_extension import parse_extension
        e=parse_extension(ext)
        if any(x.available_at>now for x in e.rates):raise ValueError('future FX not retainable')
    return sorted(out,key=lambda item:str(item[0]))


def scope_doc(doc):
    return {k:doc[k] for k in ('bindings','base_currency','portfolio_policy_digest','extension','requested_start','requested_end')}


def summarize_portfolio(versions,revisions,request_hash,manifest,result,provenance):
    if manifest['manifest_hash']!=content_digest({k:v for k,v in manifest.items() if k!='manifest_hash'}) or result['result_hash']!=content_digest({k:v for k,v in result.items() if k!='result_hash'}) or result['manifest_hash']!=manifest['manifest_hash'] or provenance['manifest_hash']!=manifest['manifest_hash'] or provenance['result_hash']!=result['result_hash'] or any(x.get('simulation_only') is not True or x.get('raw_retained') is not False or x.get('as_observed') is not False or x.get('provider_verified') is not False or x.get('calendar_verified') is not False for x in (manifest,result,provenance)) or manifest['retained_derived_results'] is not False:raise ValueError('unverified transient portfolio result')
    by={v.strategy_id:v for v in versions};bindings=[];synth=False;caller=False
    if len(by)!=len(versions) or len(manifest['versions'])!=len(versions) or {x['strategy_id'] for x in manifest['versions']}!=set(by) or provenance['source_evidence_digests']!=[x['evidence_digest'] for x in manifest['versions']] or provenance['version_hashes']!=[x['version_hash'] for x in manifest['versions']] or result['currency']!=manifest['portfolio_policy']['currency'] or any(result[k]!=manifest[k] for k in ('requested_start','requested_end')):raise ValueError('portfolio manifest scope mismatch')
    # Optional evidence digests must match the exact transient manifest; a
    # digest does not authenticate the source or grant storage rights.
    has_effective=any('effective_evidence_digest' in x for x in manifest['versions'])
    if has_effective:
        if provenance.get('effective_evidence_digests')!=[x.get('effective_evidence_digest',x['evidence_digest']) for x in manifest['versions']]:raise ValueError('effective evidence provenance mismatch')
    elif 'effective_evidence_digests' in provenance:raise ValueError('unexpected effective evidence provenance')
    optional_flags=('candles_all_synthetic','mixed_evidence','fx_source_kind')
    if 'research_extension' in manifest:
        ext=manifest['research_extension']
        if type(ext) is not dict or provenance.get('portfolio_extension_evidence_digest')!=ext['evidence_digest'] or any(k not in manifest or k not in result or k not in provenance or manifest[k]!=result[k] or manifest[k]!=provenance[k] for k in optional_flags) or result.get('portfolio_extension')!=ext['schema'] or result.get('maintenance_short_pct')!=ext['maintenance_short_pct']:raise ValueError('portfolio extension provenance mismatch')
    elif 'portfolio_extension_evidence_digest' in provenance or any(k in x for k in (*optional_flags,'portfolio_extension','maintenance_short_pct') for x in (manifest,result,provenance)):
        raise ValueError('unexpected portfolio extension provenance')
    for source in manifest['versions']:
        v=by[source['strategy_id']];spec,sim=parse_version_parameters(dict(v.parameters));primary=next(x for x in spec.streams if x.id==spec.primary)
        if source['version_id']!=v.version_id or source['version_hash']!=v.content_hash or source['pinned_simulation']!=result_payload(sim.document()) or source['source_rights_asserted'] is not True:raise ValueError('source version mismatch')
        synth|=source['source_kind']=='synthetic';caller|=source['source_kind']=='caller_declared_retrospective'
        bindings.append({'strategy_id':v.strategy_id,'version_id':v.version_id,'version_hash':v.content_hash,'revision':revisions[v.strategy_id],'market':primary.mic,'symbol':primary.symbol,'currency':primary.currency,'source_kind':source['source_kind'],'source_rights_asserted':True,'source_window_start':source['source_window_start'],'source_window_end':source['source_window_end'],'evidence_digest':source['evidence_digest'],'effective_evidence_digest':source.get('effective_evidence_digest',source['evidence_digest']),'simulation_digest':content_digest(source['pinned_simulation']),'leg_policy_digest':content_digest(source['run_policy'])})
    ext=manifest.get('research_extension');extension=None if ext is None else {**{k:ext[k] for k in ('evidence_digest','fx_observation_count','fx_max_age_seconds','maintenance_short_pct','source_kind')},'source_rights_asserted':ext['rights_asserted']}
    if ext is not None and extension['fx_observation_count']>0:caller=True
    positions=result['open_positions'];maint=result.get('maintenance_events',[])
    metrics={k:result[k] for k in ('initial_cash','final_cash','final_equity','final_gross_exposure','realized_net_pnl','fees','short_collateral','ambiguous_intrabar_count')};metrics.update(fills_count=len(result['fills']),open_positions_count=len(positions),unresolved_positions_count=sum(x['unresolved'] is True for x in positions),maintenance_trigger_count=sum(x['state']=='triggered' for x in maint),maintenance_unknown_count=sum(x['state']=='unknown' for x in maint),**{'signal_'+k:sum(v[k] for v in result['signal_counts'].values()) for k in ('pass','fail','unknown')})
    doc={'schema':SCHEMA,'source_kind':'mixed_synthetic_caller_declared' if synth and caller else 'caller_declared_retrospective' if caller else 'synthetic','retention_assertion':True,'retention_scope':'compact_derived_portfolio_aggregates_and_digests_only','base_currency':result['currency'],'requested_start':manifest['requested_start'],'requested_end':manifest['requested_end'],'bindings':sorted(bindings,key=lambda x:x['strategy_id']),'portfolio_policy_digest':content_digest(manifest['portfolio_policy']),'extension':extension,'request_hash':request_hash,'original_manifest_digest':manifest['manifest_hash'],'original_result_digest':result['result_hash'],'metrics':metrics,'simulation_only':True,**{k:False for k in ('as_observed','provider_verified','calendar_verified','raw_retained','order_execution','promotion_performed','physical_erasure_verified')}}
    doc['scope_digest']=content_digest(scope_doc(doc));doc=result_payload(doc)
    verify_summary(doc)
    return doc


def verify_summary(doc):
    if not validate_shape(doc,SHAPE) or len(canonical_json(doc).encode())>32768 or content_digest(scope_doc(doc))!=doc['scope_digest']:raise ValueError('compact portfolio shape/digest')
    ids=[x['strategy_id'] for x in doc['bindings']];start,end=_timestamp(doc['requested_start']),_timestamp(doc['requested_end'])
    if not 2<=len(ids)<=8 or ids!=sorted(set(ids)) or not start<end or any(str(UUID(x['strategy_id']))!=x['strategy_id'] or str(UUID(x['version_id']))!=x['version_id'] or not x['revision'] or not _timestamp(x['source_window_start'])<=start<end<=_timestamp(x['source_window_end']) for x in doc['bindings']):raise ValueError('portfolio identity/window')
    ext=doc['extension'];m=doc['metrics'];kinds={x['source_kind'] for x in doc['bindings']};caller='caller_declared_retrospective' in kinds or ext is not None and ext['fx_observation_count']>0
    expected='mixed_synthetic_caller_declared' if 'synthetic' in kinds and caller else 'caller_declared_retrospective' if caller else 'synthetic'
    instruments={(x['market'],x['symbol']) for x in doc['bindings']}
    equity=None if m['final_equity'] is None else Decimal(m['final_equity']);gross=None if m['final_gross_exposure'] is None else Decimal(m['final_gross_exposure'])
    cash=Decimal(m['final_cash']);collateral=Decimal(m['short_collateral'])
    if len(instruments)!=len(ids) or Decimal(m['initial_cash'])<=0 or Decimal(m['fees'])<0 or collateral<0 or gross is not None and gross<0 or (equity is None)!=(gross is None) or m['open_positions_count']==0 and (gross!=0 or collateral!=0 or equity!=cash):raise ValueError('impossible compact portfolio aggregate or duplicate instrument')
    if doc['source_kind']!=expected or not 0<=m['unresolved_positions_count']<=m['open_positions_count']<=8 or (ext is None and (m['maintenance_trigger_count'] or m['maintenance_unknown_count'] or any(x['currency']!=doc['base_currency'] for x in doc['bindings']))) or (ext is not None and (not 1<=ext['fx_max_age_seconds']<=604800 or ext['fx_observation_count']>128 or (not ext['fx_observation_count'] and ext['maintenance_short_pct'] is None) or (ext['maintenance_short_pct'] is not None and not Decimal('0.01')<=Decimal(ext['maintenance_short_pct'])<=Decimal(100)) or (ext['maintenance_short_pct'] is None and (m['maintenance_trigger_count'] or m['maintenance_unknown_count'])))):
        raise ValueError('portfolio source/aggregate mismatch')
    return doc
