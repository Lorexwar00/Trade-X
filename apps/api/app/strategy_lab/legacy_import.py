"""Opt-in native legacy candle wizard, separate from immutable old run format."""
from dataclasses import dataclass
from datetime import datetime,timezone
import re
from .core import Rule,StrategyVersion
from .filter_pipeline_version import parse_simulation,manual_source,SIMULATION_SCHEMA,MAX_RUN_BARS
from .dataset_coverage import validate_optional_coverage

SCHEMA='legacy-guided-import-v1'
LEGACY_RULES=frozenset({Rule.BREAKOUT_20_CLOSES,Rule.MA20_RECLAIM,Rule.RSI_BOUNCE,Rule.BULL_FLAG,Rule.ORB})

@dataclass(frozen=True,slots=True)
class LegacyScope:
    symbol:str;interval_seconds:int;volume_unit:str;warmup:int;work_per:int=1
    def document(self):return {'symbol':self.symbol,'interval_seconds':self.interval_seconds,'volume_unit':self.volume_unit}


def parse_scope(version,raw):
    if type(version) is not StrategyVersion or version.rule not in LEGACY_RULES or type(raw) is not dict or set(raw)!={'symbol','interval_seconds','volume_unit'} or type(raw['symbol']) is not str or not re.fullmatch('[A-Z0-9][A-Z0-9._:/-]{0,31}',raw['symbol']) or type(raw['interval_seconds']) is not int or not 1<=raw['interval_seconds']<=86400 or raw['volume_unit'] not in ('quantity','unknown_or_ticks'):raise ValueError('legacy declared instrument/grid/volume required')
    p=dict(version.parameters)
    if version.rule is Rule.BREAKOUT_20_CLOSES:warm=int(p.get('lookback','20'))
    elif version.rule is Rule.MA20_RECLAIM:warm=int(p.get('period','20'))
    elif version.rule is Rule.RSI_BOUNCE:warm=int(p['period'])+1
    elif version.rule is Rule.BULL_FLAG:warm=int(p['impulse_bars'])+int(p['flag_bars'])
    else:
        warm=int(p['range_minutes'])//int(p['bar_minutes'])
        if raw['interval_seconds']!=60*int(p['bar_minutes']):raise ValueError('ORB pinned interval mismatch')
    if warm>=MAX_RUN_BARS or (version.rule in (Rule.ORB,Rule.BULL_FLAG) and raw['volume_unit']!='quantity'):raise ValueError('legacy warmup or explicit trade quantity unavailable')
    return LegacyScope(raw['symbol'],raw['interval_seconds'],raw['volume_unit'],warm)


def check_session(version,intervals,start,end):
    if version.rule is Rule.ORB:
        from .source_rights import utc
        p=dict(version.parameters);a,b=(utc(datetime.fromisoformat(p[k].replace('Z','+00:00'))) for k in ('session_open','session_end'))
        if (a,b) not in intervals or not a<=start<end<=b:raise ValueError('ORB exact pinned session/evaluation required')


def validate_legacy_source(version,manifest,bars,cost_input,now=None):
    if version.rule not in LEGACY_RULES:raise ValueError('legacy version required')
    if manifest.get('legacy_import_schema')!=SCHEMA or type(manifest.get('legacy_scope')) is not dict or len(bars)>MAX_RUN_BARS:raise ValueError('legacy guided envelope required')
    scope=parse_scope(version,manifest['legacy_scope'])
    if manifest.get('expected_interval_seconds')!=scope.interval_seconds or any(b.symbol!=scope.symbol or (scope.volume_unit!='quantity' and b.volume is not None) for b in bars):raise ValueError('legacy scope or unknown volume mismatch')
    simulation=parse_simulation({'schema':SIMULATION_SCHEMA,'market':manifest.get('market'),'entry_timing':'next_open','trade_spec':manifest.get('trade_spec'),'execution_policy':manifest.get('execution_policy'),'cost_model':cost_input})
    source=manual_source({k:v for k,v in manifest.items() if k not in ('legacy_import_schema','legacy_scope')},simulation)
    # Provenance proof re-derived from the exact declared grid and normalized bars;
    # only a lower-bound warm-up, no market/calendar verification.
    raw=manifest.get('dataset_coverage');proof=validate_optional_coverage(dict(manifest),scope,bars,version.content_hash,warmup_required=scope.warmup,work_per_decision=scope.work_per)
    if proof is None:raise ValueError('legacy coverage proof required')
    from .dataset_coverage import _instant
    start,end,as_of=(_instant(manifest[k]) for k in ('requested_start','requested_end','as_of'))
    if as_of>(now or datetime.now(timezone.utc)):raise ValueError('historical as-of required')
    check_session(version,[(_instant(x['open']),_instant(x['close'])) for x in proof['sessions']],start,end)
    return {**source,'legacy_import_schema':SCHEMA,'legacy_scope':scope.document(),'dataset_coverage':proof}
