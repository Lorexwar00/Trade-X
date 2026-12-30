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
from app.strategy_lab.persistence import build_version,canonical_new_engine,require_new_version_engine,content_digest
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
    if rule is Rule.FILTER_PIPELINE_V2:return 'advanced_filter_pipeline'
    if rule is Rule.SESSION_ORB:return 'recurring_session_orb'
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
        elif f=='recurring_session_orb':
            from app.strategy_lab.session_orb import DEFAULTS,KEYS
            families.append({'rule':rule.value,'family':f,'label':'ORB ricorrente · range locale (simulazione)',
                'engine_version':canonical_new_engine(rule),'engine_field_editable':False,'defaults':dict(DEFAULTS),
                'required_parameters':list(KEYS),'optional_parameters':[],'test_kind':'session_orb_preview',
                'availability':'synthetic_or_caller_declared_single_contract'})
        elif f=='advanced_filter_pipeline':
            families.append({'rule':rule.value,'family':f,'label':'Pipeline avanzata · filtri e sequenze (analisi)',
                'engine_version':canonical_new_engine(rule),'engine_field_editable':False,'required_parameters':['pipeline','simulation'],
                'optional_parameters':[],'test_kind':'advanced_signal_preview','availability':'synthetic_or_caller_owned_multistream_closed_bars_and_quotes',
                'advanced_catalog':_detailed_advanced_catalog()})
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
    doc['simulation_schema']='filter-simulation-v1'
    doc['simulation_defaults']={'schema':'filter-simulation-v1','market':'SYNTHETIC','entry_timing':'next_open',
        'trade_spec':{'direction':'long','quantity':'1','stop_distance':'1','target_distance':'2'},
        'execution_policy':{'spread_bps':'0','max_volume_participation':'1','max_entry_gap_bps':'10000','open_fill_assumption':'quantity_fully_filled'},
        'cost_model':{'version':'manual-v1','buy_slippage_bps':'0','sell_slippage_bps':'0','commission_per_unit':'0','commission_bps':'0'}}
    doc['simulation_fields']=[
        {'group':'trade_spec','key':'quantity','label':'Quantità simulata','unit':'unità','min':'0','max':'1000000','exclusive_min':True},
        {'group':'trade_spec','key':'stop_distance','label':'Distanza stop','unit':'prezzo','min':'0','max':'1000000000','exclusive_min':True},
        {'group':'trade_spec','key':'target_distance','label':'Distanza target','unit':'prezzo','min':'0','max':'1000000000','exclusive_min':True},
        {'group':'execution_policy','key':'spread_bps','label':'Spread ipotizzato','unit':'bps','min':'0','max':'1000','exclusive_min':False},
        {'group':'execution_policy','key':'max_volume_participation','label':'Quota massima del volume','unit':'frazione','min':'0','max':'1','exclusive_min':True},
        {'group':'execution_policy','key':'max_entry_gap_bps','label':'Gap massimo ingresso','unit':'bps','min':'0','max':'10000','exclusive_min':False},
        {'group':'cost_model','key':'buy_slippage_bps','label':'Slippage acquisto','unit':'bps','min':'0','max':'1000','exclusive_min':False},
        {'group':'cost_model','key':'sell_slippage_bps','label':'Slippage vendita','unit':'bps','min':'0','max':'1000','exclusive_min':False},
        {'group':'cost_model','key':'commission_per_unit','label':'Commissione per unità','unit':'valuta quotazione','min':'0','max':'1000000','exclusive_min':False},
        {'group':'cost_model','key':'commission_bps','label':'Commissione proporzionale','unit':'bps','min':'0','max':'1000','exclusive_min':False}]
    doc['templates']=[{'id':'synthetic-sma','label':'Esempio didattico · media mobile','pipeline':{'schema':doc['schema'],'symbol':'DEMO','interval_seconds':300,'stages':[{'mode':'all','filters':[{'metric':'close_vs_sma_pct','period':20,'operator':'gt','threshold':'0'}]}]}},
        {'id':'synthetic-two-stage','label':'Esempio didattico · trend, poi RSI e volume','pipeline':{'schema':doc['schema'],'symbol':'DEMO','interval_seconds':300,'stages':[{'mode':'all','filters':[{'metric':'close_vs_sma_pct','period':20,'operator':'gt','threshold':'0'}]},{'mode':'all','filters':[{'metric':'rsi_wilder','period':14,'operator':'between','threshold':'30','upper':'70'},{'metric':'relative_volume','period':10,'operator':'ge','threshold':'1'}]}]}}]

    doc['unknown_is_not_false']=True
    return doc


def _detailed_advanced_catalog() -> dict:
    from app.strategy_lab.advanced_pipeline import catalog as advanced_catalog
    doc=advanced_catalog();v1=_detailed_pipeline_catalog()
    doc['simulation_schema']=v1['simulation_schema'];doc['simulation_defaults']=v1['simulation_defaults'];doc['simulation_fields']=v1['simulation_fields']
    doc['simulation_assumptions_status']='pinned_not_executed_in_signal_preview'
    streams=[{'id':'asset','symbol':'DEMO','mic':'SYNTHETIC','feed':'caller','currency':'USD','interval_seconds':900,'bar_mode':'fixed'},
             {'id':'hour','symbol':'DEMO','mic':'SYNTHETIC','feed':'caller','currency':'USD','interval_seconds':3600,'bar_mode':'fixed'}]
    def condition(stream,metric,period,operator,value,upper=None):
        return {'left':{'stream':stream,'indicator':{'metric':metric,'period':period}},'operator':operator,'right':{'kind':'threshold','value':value,**({'upper':upper} if upper is not None else {})},'negate':False}
    def stage(filters,transition='start',repeat=1,window=1):return {'group':{'mode':'all','filters':filters},'transition':transition,'repeat':repeat,'window_bars':window,'kind':'positive','max_elapsed_minutes':None}
    first=stage([condition('hour','close_vs_ema_pct',50,'gt','0')]);second=stage([condition('asset','rsi_wilder',14,'between','30','70'),condition('asset','relative_volume',20,'ge','1')]);then=stage(second['group']['filters'],'within',1,4)
    doc['templates']=[{'id':'mtf-ema-rsi-volume','label':'EMA50 1h e RSI14/volume 15m allo stesso istante','pipeline':{'schema':doc['schema'],'primary':'asset','streams':streams,'mode':'same_close','stages':[first,second],'reset':None}},
        {'id':'then-ema-rsi-volume','label':'EMA50 1h, POI RSI/volume entro quattro barre 15m','pipeline':{'schema':doc['schema'],'primary':'asset','streams':streams,'mode':'then','stages':[first,then],'reset':None}}]
    def compare(key,metric,n,op,target,m,source=None):
        rule=condition(key,metric,n,op,'0')
        rule['right']={'kind':'previous_event' if source else 'series',
                       'ref':{'stream':source or key,'indicator':{'metric':target,'period':m}}}
        return rule
    stages=[
        stage([compare('bias','close',1,'gt','sma',2)]),
        stage([condition('hour','confirmed_swing_low',1,'eq','1')],'within',1,3),
        stage([compare('asset','close',1,'gt','donchian_prior_high',2)],'within',1,4),
        stage([compare('fast','sma',2,'gt','sma',3), compare('fast','sma',3,'gt','sma',5),
               compare('fast','low',1,'le','high',1,'asset'),
               compare('fast','close',1,'gt','high',1,'asset')],'within',1,6)]
    stages[-1]['kind']='long_retest'
    scopes=streams+[dict(streams[0],id=k,interval_seconds=t) for k,t in [('bias',14400),('fast',300)]]
    doc['templates'].append({'id':'workflow-zone','label':'F2 · bias 4h → swing 1h → breakout 15m → tre SMA e rimbalzo 5m',
        'pipeline':{'schema':doc['schema'],'primary':'fast','streams':scopes,'mode':'workflow_v1','stages':stages,'reset':None}})
    doc['available_test_modes']=['synthetic_signal_trace','caller_declared_retrospective_signal_trace'];doc['capital_backtest_available']=False;doc['capital_simulation_available']=True;doc['forward_available']=False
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
    if family=='advanced_filter_pipeline':
        from app.strategy_lab.advanced_pipeline import parse_json
        if not isinstance(params,Mapping) or set(params)!={'pipeline','simulation'}:
            errors.append(_fault('parameters','invalid_shape','Sono richiesti flusso avanzato e assunzioni della simulazione.'))
        else:
            try:parse_json(params['pipeline'])
            except (ValueError,TypeError,KeyError,OverflowError):errors.append(_fault('parameters.pipeline','invalid_pipeline','Controlla strumenti, timeframe, indicatori, gruppi e sequenza.'))
            try:parse_simulation_json(params['simulation'])
            except (ValueError,TypeError,KeyError,OverflowError):errors.append(_fault('parameters.simulation','invalid_simulation','Controlla le assunzioni fissate per la futura simulazione.'))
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
        # Semantic fingerprint deliberately excludes new version identity, reason, and test metadata.
        result['semantic_hash']=content_digest({'rule':version.rule.value,'engine_version':version.engine_version,'parameters':dict(version.parameters)})
    return result
