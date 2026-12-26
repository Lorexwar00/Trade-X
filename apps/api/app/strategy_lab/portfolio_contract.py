"""Owner-scoped G05 request boundary, deterministic manifest, no raw retention.

Capital policy is explicitly pinned in each retrospective run. Historical
version content and G04 signal preview are unchanged. No provider or forward.
"""
from __future__ import annotations
from dataclasses import fields
from decimal import Decimal as D
from typing import Sequence
from app.strategy_lab.core import Rule,StrategyVersion
from app.strategy_lab.advanced_contract import parse_version_parameters,parse_preview_dataset,synthetic_inputs,_evidence_document
from app.strategy_lab.filter_pipeline import _shape,_parse_decimal
from app.strategy_lab.advanced_pipeline import effective_evidence
from app.strategy_lab.portfolio_extension import parse_extension
from app.strategy_lab.persistence import canonical_json,content_digest,result_payload
from app.strategy_lab.portfolio_simulation import SCHEMA,InstrumentTerms,LegPolicy,PortfolioPolicy,Leg,simulate,MAX_LEGS

MAX_RESULT_BYTES=1_500_000

def _keys(cls):return {f.name for f in fields(cls)}

def parse_terms(raw)->InstrumentTerms:
    d=_shape(raw,_keys(InstrumentTerms),'explicit instrument terms')
    return InstrumentTerms(d['currency'],*(_parse_decimal(d[k]) for k in ('tick','lot','multiplier')),d['volume_unit'],d['quote_size_unit'])

def parse_leg_policy(raw)->LegPolicy:
    d=_shape(raw,_keys(LegPolicy),'explicit lifecycle and sizing policy');kw=dict(d);kw['terms']=parse_terms(d['terms'])
    for k in ('sizing_value','stop_value','target_value','target_fraction','short_margin_rate'):kw[k]=_parse_decimal(d[k])
    kw['trailing_distance']=None if d['trailing_distance'] is None else _parse_decimal(d['trailing_distance'])
    return LegPolicy(**kw)

def parse_portfolio_policy(raw)->PortfolioPolicy:
    d=_shape(raw,_keys(PortfolioPolicy),'explicit portfolio risk policy');kw=dict(d)
    for k in ('initial_cash','max_gross_pct','max_concentration_pct','max_drawdown_pct'):kw[k]=_parse_decimal(d[k])
    kw['max_abs_correlation']=None if d['max_abs_correlation'] is None else _parse_decimal(d['max_abs_correlation'])
    return PortfolioPolicy(**kw)

def capital_documents(items:Sequence[tuple[StrategyVersion,object,object]],portfolio_raw:object,*,retain:bool,rights_asserted:bool):
    """No client-supplied signal/fill/label/result, no provider source flag.

    The caller must separately authorize retaining derived results. Multi-asset
    portfolio previews remain non-persisting to avoid misusing strategy_run FK.
    """
    if type(items) not in (tuple,list) or not 1<=len(items)<=MAX_LEGS or type(retain) is not bool or type(rights_asserted) is not bool or retain and (len(items)!=1 or rights_asserted is not True):
        raise ValueError('explicit single-strategy result-retention consent required')
    versions=[item[0] for item in items if type(item) is tuple and len(item)==3]
    if len(versions)!=len(items) or any(type(v) is not StrategyVersion or v.rule is not Rule.FILTER_PIPELINE_V2 for v in versions) or len({v.strategy_id for v in versions})!=len(versions):raise ValueError('one selected immutable advanced version per strategy')
    extension=None
    if type(portfolio_raw) is dict and 'research_extension' in portfolio_raw:
        if retain:raise ValueError('FX/maintenance extensions are transient, no retention policy yet')
        extension=parse_extension(portfolio_raw['research_extension']);portfolio_raw={k:v for k,v in portfolio_raw.items() if k!='research_extension'}
    policy=parse_portfolio_policy(portfolio_raw);legs=[];sources=[];starts=[];ends=[]
    all_synthetic=True
    for v,dataset,raw_leg_policy in items:
        if type(v) is not StrategyVersion or v.rule is not Rule.FILTER_PIPELINE_V2:raise ValueError('advanced immutable version required')
        spec,sim=parse_version_parameters(dict(v.parameters));lp=parse_leg_policy(raw_leg_policy)
        if dataset is None:
            _,e,start,end,_=synthetic_inputs(dict(v.parameters));description='server_generated_deterministic_synthetic_advanced_v1'
        else:
            e,start,end,description=parse_preview_dataset(spec,dataset);all_synthetic=False
        if lp.terms.currency!=policy.currency and extension is None:raise ValueError('cross-currency portfolio requires explicit declared direct FX evidence')
        source={'strategy_id':v.strategy_id,'version_id':v.version_id,'version_hash':v.content_hash,'strategy_engine':v.engine_version,
                'evidence_digest':content_digest({'evidence':_evidence_document(e),'source_description':description,'window_start':start,'window_end':end,'spec':spec.canonical_json()}),
                'source_kind':e.kind,'source_description':description,'source_window_start':start,'source_window_end':end,
                'source_rights_asserted':e.rights_asserted,'provider_verified':False,'calendar_verified':False,
                'pinned_simulation':sim.document(),'run_policy':result_payload(lp)}
        if lp.terms.volume_unit!='quantity' or lp.terms.quote_size_unit!='quantity':
            effective=effective_evidence(e,volume_unit=lp.terms.volume_unit,quote_size_unit=lp.terms.quote_size_unit)
            source['effective_evidence_digest']=content_digest({'evidence':_evidence_document(effective),'source_description':description,'window_start':start,'window_end':end,'spec':spec.canonical_json()})
        if e.derivations:source['derived_streams']=[{'target':t,'source':s} for t,s in e.derivations]
        legs.append(Leg(v,e,lp));sources.append(source);starts.append(start);ends.append(end)
    # Caller windows must agree. Synthetic windows have different per-stream
    # warmup cutoffs, so use their intersection; never enlarge a source window.
    if not all_synthetic and (len(set(starts))!=1 or len(set(ends))!=1):raise ValueError('all manual portfolio source windows must match exactly')
    start=max(starts);end=min(ends)
    if start>=end:raise ValueError('no overlapping evaluation window')
    candle_synthetic=all_synthetic
    source_mixed=bool(extension is not None and any(x['source_kind']=='synthetic' for x in sources) and (not candle_synthetic or extension.rates))
    if extension is not None and extension.rates:all_synthetic=False
    sources.sort(key=lambda x:(x['strategy_id'],x['version_id']));result=simulate(legs,policy,requested_start=start,requested_end=end,extension=extension)
    manifest={'schema':SCHEMA,'run_kind':'backtest','simulation_only':True,'as_observed':False,'forward_checkpoint':False,
              'synthetic':all_synthetic,'requested_start':start,'requested_end':end,'portfolio_policy':result_payload(policy),
              'versions':sources,'retained_derived_results':retain,'rights_to_use_and_store_results_asserted':rights_asserted if retain else False,
              'raw_retained':False,'provider_verified':False,'calendar_verified':False,'availability_basis':'caller_declared_retrospective_or_server_synthetic_not_as_observed'}
    if extension is not None:
        manifest.update(candles_all_synthetic=candle_synthetic,mixed_evidence=source_mixed,fx_source_kind='caller_declared_retrospective' if extension.rates else 'none')
        manifest['research_extension']={'schema':'portfolio-research-extension-v1','source_kind':'caller_declared_retrospective','source_description':extension.source_description.strip(),'rights_asserted':True,'fx_max_age_seconds':extension.fx_max_age_seconds,'fx_observation_count':len(extension.rates),'maintenance_short_pct':extension.maintenance_short_pct,'evidence_digest':content_digest(extension.document()),'raw_retained':False,'provider_verified':False}
    manifest=result_payload(manifest);manifest_hash=content_digest(manifest);manifest['manifest_hash']=manifest_hash
    result=result_payload(result);result.update(manifest_hash=manifest_hash,synthetic=all_synthetic,raw_retained=False)
    if extension is not None:result.update(candles_all_synthetic=candle_synthetic,mixed_evidence=source_mixed,fx_source_kind=manifest['fx_source_kind'])
    result['result_hash']=content_digest(result)
    provenance={'schema':SCHEMA,'manifest_hash':manifest_hash,'result_hash':result['result_hash'],'simulation_only':True,'as_observed':False,'forward_checkpoint':False,
                'provider_verified':False,'calendar_verified':False,'raw_retained':False,'synthetic':all_synthetic,
                'rights_to_use_and_store_results_asserted':rights_asserted if retain else False,
                'source_evidence_digests':[v['evidence_digest'] for v in sources],
                'version_hashes':[v['version_hash'] for v in sources]}
    if extension is not None:provenance.update(portfolio_extension_evidence_digest=manifest['research_extension']['evidence_digest'],candles_all_synthetic=candle_synthetic,mixed_evidence=source_mixed,fx_source_kind=manifest['fx_source_kind'])
    if any('effective_evidence_digest' in v for v in sources):provenance['effective_evidence_digests']=[v.get('effective_evidence_digest',v['evidence_digest']) for v in sources]
    if len(canonical_json({'manifest':manifest,'result':result,'provenance':provenance}).encode('utf-8'))>MAX_RESULT_BYTES:raise ValueError('capital simulation result exceeds response budget; partition window')
    return manifest,result,provenance,content_digest({'manifest':manifest,'result_hash':result['result_hash']})
