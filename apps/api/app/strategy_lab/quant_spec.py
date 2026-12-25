from __future__ import annotations

from decimal import Decimal, localcontext
import re
from typing import Mapping

from app.strategy_lab.quant_strategy import StrategyConfig, Timeframe, EvidenceMode, NS
from app.strategy_lab.quantitative import _context
from app.strategy_lab.quant_walkforward import SimulationPolicy

QUANT_RULE='quant_l1_residual_v1'
QUANT_ENGINE_VERSION='quant-research-v1'
QUANT_PARAMETERS={
    'asset_symbol':'AAA', 'benchmark_symbol':'BBB', 'timeframe':'1m',
    'lookback':'20', 'horizon_seconds':'60', 'confirmation_timeframe':'none',
    'max_quote_age_seconds':'10', 'queue_weight':'1', 'residual_weight':'1',
    'probability_threshold':'0.60','target_acceptance':'0.25',
    'threshold_learning_rate':'0.05','threshold_min':'0.50','threshold_max':'0.90',
    'risk_cap':'0.02','min_calibration_labels':'20', 'latency_seconds':'2',
    'quantity':'1','fee_bps_per_side':'1','slippage_bps_per_side':'1.5',
}


def _int(values:Mapping[str,str],name:str)->int:
    raw=values[name]
    if not re.fullmatch(r'0|[1-9][0-9]{0,8}',raw):raise ValueError(name+' must be canonical nonnegative integer text')
    return int(raw)


def _decimal(values:Mapping[str,str],name:str)->Decimal:
    raw=values[name]
    if not re.fullmatch(r'-?(?:0|[1-9][0-9]{0,15})(?:\.[0-9]{1,12})?',raw):raise ValueError(name+' must be bounded ordinary decimal text')
    return Decimal(raw)


def parse_quant_spec(version_id:str,parameters:Mapping[str,str])->tuple[StrategyConfig,SimulationPolicy]:
    if not isinstance(parameters,Mapping) or set(parameters)!=set(QUANT_PARAMETERS) or any(type(value) is not str for value in parameters.values()):raise ValueError('quantitative version requires exactly the explicit v1 parameter set')
    for key in ('asset_symbol','benchmark_symbol'):
        if not re.fullmatch(r'[A-Z0-9][A-Z0-9.\-/]{0,15}',parameters[key]):raise ValueError('symbol must be bounded uppercase instrument text')
    frame=Timeframe(parameters['timeframe'])
    higher=None if parameters['confirmation_timeframe']=='none' else Timeframe(parameters['confirmation_timeframe'])
    policy=SimulationPolicy(_int(parameters,'latency_seconds')*NS,_decimal(parameters,'quantity'),_decimal(parameters,'fee_bps_per_side'),_decimal(parameters,'slippage_bps_per_side'))
    with localcontext(_context()):extra=Decimal('2')*(policy.fee_bps_per_side+policy.slippage_bps_per_side)
    config=StrategyConfig(version_id,parameters['asset_symbol'],parameters['benchmark_symbol'],frame,
        _int(parameters,'lookback'),_int(parameters,'horizon_seconds'),EvidenceMode.RETROSPECTIVE,
        confirmation_timeframe=higher,max_quote_age_seconds=_int(parameters,'max_quote_age_seconds'),
        queue_weight=_decimal(parameters,'queue_weight'),residual_weight=_decimal(parameters,'residual_weight'),
        probability_threshold=_decimal(parameters,'probability_threshold'),target_acceptance=_decimal(parameters,'target_acceptance'),
        threshold_learning_rate=_decimal(parameters,'threshold_learning_rate'),threshold_min=_decimal(parameters,'threshold_min'),
        threshold_max=_decimal(parameters,'threshold_max'),extra_roundtrip_bps=extra,risk_cap=_decimal(parameters,'risk_cap'),
        min_calibration_labels=_int(parameters,'min_calibration_labels'))
    if policy.latency_ns>=config.horizon_seconds*NS:raise ValueError('latency must precede forecast horizon')
    return config,policy
