"""Immutable candle-pipeline version envelope and simulation assumptions.

The builder's signal AST is stable. Execution assumptions are separate,
canonically pinned in the same version; a run cannot silently change them.
No broker, automatic capture, credentials, or forward worker is used here.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal as D
import json
import re
from typing import Mapping

from app.strategy_lab.core import CostModel
from app.strategy_lab.evaluation import ExecutionPolicy, RunManifest, TradeSpec
from app.strategy_lab.filter_pipeline import (PipelineSpec, _bad_constant,
    _decimal_text, _parse_decimal, _shape, _unique_pairs, parse_pipeline_json)

RULE = 'filter_pipeline_v1'
ENGINE = 'filter-pipeline-v1'
SIMULATION_SCHEMA = 'filter-simulation-v1'
MAX_SIMULATION_BYTES = 4096
MAX_RUN_BARS = 500
MAX_RUN_DECISIONS = 64
MAX_RUN_WORK = 150_000
MARKET = re.compile(r'[A-Z0-9][A-Z0-9._:-]{0,31}')
COST_VERSION = re.compile(r'[A-Za-z0-9][A-Za-z0-9._:-]{0,63}')
TRADE_KEYS = {'direction','quantity','stop_distance','target_distance'}
POLICY_KEYS = {'spread_bps','max_volume_participation','max_entry_gap_bps','open_fill_assumption'}
COST_KEYS = {'version','buy_slippage_bps','sell_slippage_bps','commission_per_unit','commission_bps'}
MANIFEST_KEYS = {'requested_start','requested_end','as_of','expected_interval_seconds',
    'dataset_snapshot_hash','calendar_version','calendar_gaps','expected_next_opens','dataset_revisions',
    'trade_spec','execution_policy','market','source_kind','source_description','rights_to_use_and_store_results','dataset_coverage'}
SOURCE_KINDS = frozenset({'caller_supplied_retrospective','caller_supplied_synthetic'})


def _bounded(value: object, low: str, high: str, *, positive=False) -> D:
    number = _parse_decimal(value)
    if not D(low) <= number <= D(high) or (positive and number <= 0):
        raise ValueError('simulation parameter outside supported range')
    return number


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True)


@dataclass(frozen=True, slots=True)
class PinnedSimulation:
    market: str
    trade_spec: TradeSpec
    execution_policy: ExecutionPolicy
    cost_model: CostModel

    def document(self) -> dict:
        t,p,c = self.trade_spec,self.execution_policy,self.cost_model
        return {'schema':SIMULATION_SCHEMA,'market':self.market,'entry_timing':'next_open',
                'trade_spec':{'direction':t.direction,'quantity':_decimal_text(t.quantity),
                    'stop_distance':_decimal_text(t.stop_distance),'target_distance':_decimal_text(t.target_distance)},
                'execution_policy':{'spread_bps':_decimal_text(p.spread_bps),
                    'max_volume_participation':_decimal_text(p.max_volume_participation),
                    'max_entry_gap_bps':_decimal_text(p.max_entry_gap_bps),
                    'open_fill_assumption':p.open_fill_assumption},
                'cost_model':{'version':c.version,'buy_slippage_bps':_decimal_text(c.buy_slippage_bps),
                    'sell_slippage_bps':_decimal_text(c.sell_slippage_bps),
                    'commission_per_unit':_decimal_text(c.commission_per_unit),
                    'commission_bps':_decimal_text(c.commission_bps)}}

    def canonical_json(self) -> str:
        return _canonical(self.document())


def parse_simulation(data: object) -> PinnedSimulation:
    doc = _shape(data, {'schema','market','entry_timing','trade_spec','execution_policy','cost_model'}, 'simulation')
    if doc['schema']!=SIMULATION_SCHEMA or doc['entry_timing']!='next_open':
        raise ValueError('unsupported simulation schema or entry timing')
    if type(doc['market']) is not str or MARKET.fullmatch(doc['market']) is None:
        raise ValueError('canonical market key required')
    t = _shape(doc['trade_spec'], TRADE_KEYS, 'trade spec')
    p = _shape(doc['execution_policy'], POLICY_KEYS, 'execution policy')
    c = _shape(doc['cost_model'], COST_KEYS, 'cost model')
    if type(t['direction']) is not str or t['direction'] not in ('long','short'):
        raise ValueError('simulation direction must be long or short')
    if p['open_fill_assumption']!='quantity_fully_filled':
        raise ValueError('explicit next-open liquidity assumption required')
    if type(c['version']) is not str or COST_VERSION.fullmatch(c['version']) is None:
        raise ValueError('bounded cost version required')
    return PinnedSimulation(doc['market'], TradeSpec(t['direction'],
        _bounded(t['quantity'],'0','1000000',positive=True),
        _bounded(t['stop_distance'],'0','1000000000',positive=True),
        _bounded(t['target_distance'],'0','1000000000',positive=True)), ExecutionPolicy(
        _bounded(p['spread_bps'],'0','1000'),
        _bounded(p['max_volume_participation'],'0','1',positive=True),
        _bounded(p['max_entry_gap_bps'],'0','10000'),p['open_fill_assumption']), CostModel(c['version'],
        _bounded(c['buy_slippage_bps'],'0','1000'),_bounded(c['sell_slippage_bps'],'0','1000'),
        _bounded(c['commission_per_unit'],'0','1000000'),_bounded(c['commission_bps'],'0','1000')))


def parse_simulation_json(value: str) -> PinnedSimulation:
    if type(value) is not str or len(value)>MAX_SIMULATION_BYTES or len(value.encode('utf-8'))>MAX_SIMULATION_BYTES:
        raise ValueError('bounded simulation JSON required')
    try:
        return parse_simulation(json.loads(value,object_pairs_hook=_unique_pairs,parse_constant=_bad_constant))
    except (RecursionError, UnicodeError) as exc:
        raise ValueError('invalid simulation JSON') from exc


def parse_version_parameters(parameters: Mapping[str,str]) -> tuple[PipelineSpec,PinnedSimulation]:
    if not isinstance(parameters,Mapping) or set(parameters)!={'pipeline','simulation'} or any(type(v) is not str for v in parameters.values()):
        raise ValueError('exact pipeline and simulation documents required')
    return parse_pipeline_json(parameters['pipeline']),parse_simulation_json(parameters['simulation'])


def canonical_parameters(parameters: Mapping[str,str]) -> dict[str,str]:
    pipeline,simulation=parse_version_parameters(parameters)
    return {'pipeline':pipeline.canonical_json(),'simulation':simulation.canonical_json()}


def manual_source(manifest_input: Mapping[str,object], simulation: PinnedSimulation) -> dict:
    if type(manifest_input) is not dict or set(manifest_input)-MANIFEST_KEYS:
        raise ValueError('unsupported pipeline manifest fields')
    if manifest_input.get('market')!=simulation.market:
        raise ValueError('manifest market differs from version declaration')
    kind=manifest_input.get('source_kind')
    description=manifest_input.get('source_description')
    if type(kind) is not str or kind not in SOURCE_KINDS or type(description) is not str or not 1<=len(description.strip())<=256 or len(description)>256 or any(ord(char)<32 for char in description):
        raise ValueError('bounded caller source declaration required')
    if manifest_input.get('rights_to_use_and_store_results') is not True:
        raise ValueError('caller must assert rights to use data and retain derived simulation results')
    # This is an assertion, not a rights approval or provider provenance proof.
    source={'market':simulation.market,'source_kind':kind,'source_description':description,
            'rights_to_use_and_store_results_asserted':True,'provider_verified':False,
            'availability_basis':'caller_declared_retrospective_availability_not_as_observed',
            'calendar_basis':'caller_declared_calendar_not_verified','calendar_verified':False,
            'synthetic':kind=='caller_supplied_synthetic','forward_checkpoint':False}
    # Only the evaluator's recomputed proof may enter the provenance envelope.
    # Historical manual manifests retain their exact shape/hash. Never copy raw proof.
    return source


def validate_manifest(pipeline: PipelineSpec, simulation: PinnedSimulation,
                      manifest: RunManifest, cost: CostModel) -> None:
    if manifest.run_kind!='backtest' or manifest.freeze_at is not None:
        raise ValueError('pipeline only supports explicit manual retrospective backtests')
    if manifest.expected_interval.total_seconds()!=pipeline.interval_seconds:
        raise ValueError('manifest timeframe differs from version')
    if manifest.trade_spec!=simulation.trade_spec or manifest.execution_policy!=simulation.execution_policy or cost!=simulation.cost_model:
        raise ValueError('manifest risk or cost differs from immutable version')
    if any(row.symbol!=pipeline.symbol for row in manifest.calendar_gaps) or any(row[0]!=pipeline.symbol for row in manifest.expected_next_opens):
        raise ValueError('manifest scope differs from pinned instrument')
