"""Server-owned capabilities and a non-persisting structural lint boundary.

The catalog exposes only implemented rules. This is not a feed/rights check,
strategy profitability claim, promotion or order interface.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Mapping

from app.strategy_lab.core import Rule
from app.strategy_lab.filter_pipeline import catalog as pipeline_catalog, parse_pipeline_json
from app.strategy_lab.filter_pipeline_version import parse_simulation_json
from app.strategy_lab.persistence import build_version,canonical_new_engine,require_new_version_engine
from app.strategy_lab.quant_spec import QUANT_PARAMETERS

_CLASSIC = {
    Rule.BREAKOUT_20_CLOSES: ('Breakout delle chiusure', {'lookback':'20'}, (), ('lookback',)),
    Rule.BULL_FLAG: ('Bull flag', {}, ('impulse_bars','flag_bars','min_impulse_pct','max_retrace_pct','max_flag_volume_ratio','breakout_volume_multiple'), ()),
    Rule.MA20_RECLAIM: ('Recupero media mobile', {'period':'20'}, (), ('period',)),
    Rule.RSI_BOUNCE: ('Rimbalzo RSI', {}, ('period','oversold'), ()),
    Rule.ORB: ('Opening range breakout', {}, ('session_open','session_end','range_minutes','bar_minutes','min_volume'), ()),
}


def _family(rule: Rule) -> str:
    if rule in _CLASSIC:return 'legacy_candle'
    if rule is Rule.QUANT_L1_RESIDUAL:return 'quantitative_research'
    if rule is Rule.FILTER_PIPELINE_V1:return 'filter_pipeline'
    raise ValueError('unsupported family')


def catalog_document() -> dict:
    families=[]
    for rule in Rule:
        f=_family(rule)
        if f=='legacy_candle':
            name,defaults,required,optional=_CLASSIC[rule]
            families.append({'rule':rule.value,'family':f,'label':name,'engine_version':canonical_new_engine(rule),
                'historical_engine_metadata_preserved':True,'engine_field_editable':False,
                'defaults':dict(defaults),'required_parameters':list(required),'optional_parameters':list(optional),
                'test_kind':'manual_candle_backtest','availability':'authorized_normalized_closed_bars'})
        elif f=='quantitative_research':
            families.append({'rule':rule.value,'family':f,'label':'Quantitativa L1 + residuo (simulazione)',
                'engine_version':canonical_new_engine(rule),'engine_field_editable':False,'defaults':dict(QUANT_PARAMETERS),
                'required_parameters':list(QUANT_PARAMETERS),'optional_parameters':[],
                'test_kind':'quantitative_research','availability':'separate_quote_trade_or_synthetic_fixture'})
        else:
            families.append({'rule':rule.value,'family':f,'label':'Pipeline a filtri (simulazione)',
                'engine_version':canonical_new_engine(rule),'engine_field_editable':False,'required_parameters':['pipeline','simulation'],
                'optional_parameters':[],'test_kind':'manual_pipeline_backtest','availability':'authorized_normalized_closed_bars',
                'pipeline_catalog':_detailed_pipeline_catalog()})
    return {'catalog_schema':'strategy-catalog-v1','families':families,'simulation_only':True,
            'data_readiness':'separate_from_structural_validation','order_execution':False}


def _detailed_pipeline_catalog() -> dict:
    doc=pipeline_catalog()
    for key,definition in doc['metrics'].items():
        definition['formula_version']='filter-pipeline-v1'
        definition['input_fields']=['close'] if not definition['requires_volume'] else ['volume']
        definition['minimum_closed_bars']='period' if key=='close_vs_sma_pct' else 'period+1'
        definition['cross_requires_previous_cutoff']=True
    doc['execution_mode']='same_closed_decision'
    doc['unknown_is_not_false']=True
    return doc


def _fault(path: str, code: str, message: str) -> dict:
    return {'path':path,'code':code,'message':message}


def lint_version_document(spec: Mapping[str,object]) -> dict:
    """Use the existing authoritative parsers; never echo arbitrary bad text."""
    errors=[]
    try:rule=Rule(spec.get('rule'))
    except (ValueError,TypeError):
        return {'valid':False,'errors':[_fault('rule','unsupported_rule','Regola non supportata.')],'data_readiness':'not_evaluated'}
    family=_family(rule)
    params=spec.get('parameters')
    if spec.get('engine_version')!=canonical_new_engine(rule):
        errors.append(_fault('engine_version','wrong_engine','Motore non compatibile con la famiglia della nuova versione.'))
    if family=='filter_pipeline':
        if not isinstance(params,Mapping) or set(params)!={'pipeline','simulation'}:
            errors.append(_fault('parameters','invalid_shape','Sono richiesti flusso e simulazione.'))
        else:
            try:parse_pipeline_json(params['pipeline'])
            except (ValueError,TypeError,KeyError,OverflowError):errors.append(_fault('parameters.pipeline','invalid_pipeline','Controlla stadi, indicatori, periodi, unità e soglie.'))
            try:parse_simulation_json(params['simulation'])
            except (ValueError,TypeError,KeyError,OverflowError):errors.append(_fault('parameters.simulation','invalid_simulation','Controlla ingresso simulato, rischio e costi.'))
    if not errors:
        try:
            version=build_version('lint-only',1,spec,version_id='lint-only',created_at=datetime(2026,1,1,tzinfo=timezone.utc))
            require_new_version_engine(version)
        except (ValueError,TypeError,KeyError,OverflowError):
            errors.append(_fault('parameters','invalid_version','Configurazione della versione non valida.'))
    result={'valid':not errors,'family':family,'errors':errors,'data_readiness':'not_evaluated','simulation_only':True}
    if not errors:
        result['normalized_parameters']=dict(version.parameters)
        result['rule']=version.rule.value
        result['engine_version']=version.engine_version
    return result
