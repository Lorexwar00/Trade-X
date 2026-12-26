"""Declared-grid coverage proof for G02 dry-run and persisted pipeline tests.

This is a consistency/digest proof over caller declarations, not proof of
market coverage, timestamps or a provider license. No absent bar is filled.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo,ZoneInfoNotFoundError
import re
from app.strategy_lab.source_rights import utc
from app.strategy_lab.filter_pipeline import Metric,Operator,PipelineSpec
from app.strategy_lab.persistence import canonical_json,content_digest

SCHEMA='dataset-coverage-v1'
MARKER=['coverage_schema',SCHEMA]
MAX_GRID=8192


def _instant(value):
    if type(value) is not str:raise ValueError('coverage timestamp required')
    return utc(datetime.fromisoformat(value.replace('Z','+00:00')))


def _digest(value):
    if type(value) is not str or re.fullmatch(r'[a-f0-9]{64}',value) is None:raise ValueError('invalid coverage digest')
    return value


@dataclass(frozen=True,slots=True)
class DeclaredCalendar:
    source:str
    timezone:str
    intervals:tuple[tuple[datetime,datetime],...]
    interval_seconds:int
    grid:tuple[datetime,...]
    session_ends:frozenset[datetime]
    digest:str


def make_calendar(source:str,zone:str,intervals,interval_seconds:int)->DeclaredCalendar:
    if type(source) is not str or not 1<=len(source)<=160 or any(ord(c)<32 for c in source):raise ValueError('invalid declared calendar source')
    if type(zone) is not str or not 1<=len(zone)<=64:raise ValueError('invalid declared timezone')
    try:ZoneInfo(zone)
    except (ZoneInfoNotFoundError,ValueError):raise ValueError('invalid declared timezone') from None
    if type(interval_seconds) is not int or interval_seconds<=0:raise ValueError('invalid interval')
    step=timedelta(seconds=interval_seconds)
    if not 1<=len(intervals)<=128:raise ValueError('session limit')
    intervals=tuple(sorted((utc(a),utc(b)) for a,b in intervals))
    if any(not timedelta(0)<b-a<=timedelta(hours=25) or (b-a)%step for a,b in intervals):raise ValueError('invalid session interval or grid')
    if any(a[1]>b[0] for a,b in zip(intervals,intervals[1:])) or intervals[-1][1]-intervals[0][0]>timedelta(days=366):raise ValueError('overlapping or excess calendar range')
    grid=[]
    for a,b in intervals:
        count=int((b-a)/step)
        if len(grid)+count>MAX_GRID:raise ValueError('calendar grid limit')
        grid.extend(a+i*step for i in range(count))
    digest=content_digest({'source':source,'timezone':zone,'sessions':intervals,'status':'caller_declared'})
    return DeclaredCalendar(source,zone,intervals,interval_seconds,tuple(grid),frozenset(b for a,b in intervals),digest)


def calendar_topology(calendar:DeclaredCalendar,bars,symbol:str):
    """Expected next opens from the calendar, not next surviving rows."""
    step=timedelta(seconds=calendar.interval_seconds);grid=calendar.grid
    next_grid={a+step:b for a,b in zip(grid,grid[1:])}
    gaps=[];opens=[]
    for bar in sorted(bars,key=lambda x:x.bar_start):
        nxt=next_grid.get(bar.bar_end)
        if nxt is None:continue
        opens.append([symbol,bar.bar_end.isoformat(),nxt.isoformat()])
        if nxt>bar.bar_end:
            if bar.bar_end not in calendar.session_ends:raise ValueError('invalid calendar gap')
            gaps.append({'symbol':symbol,'previous_bar_end':bar.bar_end.isoformat(),'next_bar_start':nxt.isoformat()})
    return gaps,opens


def coverage_proof(calendar:DeclaredCalendar,pipeline:PipelineSpec,bars,*,evaluation_start:datetime,evaluation_end:datetime,
                   as_of:datetime,delay_seconds:int,source_digest:str,normalized_digest:str,version_hash:str,warmup_required:int|None=None,work_per_decision:int|None=None)->dict:
    es,ee,cutoff=map(utc,(evaluation_start,evaluation_end,as_of))
    if not es<ee<=cutoff or calendar.interval_seconds!=pipeline.interval_seconds:raise ValueError('invalid requested coverage interval')
    source_digest,normalized_digest,version_hash=map(_digest,(source_digest,normalized_digest,version_hash))
    if type(delay_seconds) is not int or not 0<=delay_seconds<pipeline.interval_seconds:raise ValueError('invalid declared delay')
    step=timedelta(seconds=pipeline.interval_seconds);delay=timedelta(seconds=delay_seconds)
    starts=set(calendar.grid);by_start={}
    for bar in bars:
        if bar.symbol!=pipeline.symbol or bar.bar_start not in starts or bar.bar_end!=bar.bar_start+step or bar.available_at!=bar.bar_end+delay or bar.available_at>cutoff or bar.bar_start in by_start:
            raise ValueError('bar differs from declared coverage proof')
        by_start[bar.bar_start]=bar
    expected=[a for a in calendar.grid if es<=a+step<ee]
    from app.strategy_lab.filter_pipeline_version import MAX_RUN_DECISIONS,MAX_RUN_WORK
    per=work_per_decision if work_per_decision is not None else sum(2 if f.operator in (Operator.CROSS_UP,Operator.CROSS_DOWN) else 1 for stage in pipeline.stages for f in stage.filters)
    if not 1<=len(expected)<=MAX_RUN_DECISIONS or len(bars)*len(expected)*per>MAX_RUN_WORK:raise ValueError('declared evaluation grid exceeds decision or work limit')
    present=[a for a in expected if a in by_start]
    missing=[a for a in expected if a not in by_start]
    available=[a for a in present if by_start[a].available_at<=a+step]
    late=len(present)-len(available)
    if present:
        leading=sum(a<present[0] for a in missing);trailing=sum(a>present[-1] for a in missing);internal=len(missing)-leading-trailing
    else:leading=len(missing);trailing=internal=0
    # Lower bound only: the evaluator may use additional contiguous Wilder
    # history; no claim that minimum available bars guarantee a valid signal.
    if warmup_required is None:warmup_required=max(f.period-(1 if f.metric is Metric.SMA_GAP else 0)+int(f.operator in (Operator.CROSS_UP,Operator.CROSS_DOWN)) for stage in pipeline.stages for f in stage.filters)
    before=[a for a in calendar.grid if a<expected[0]]
    warmup=before[-warmup_required:] if warmup_required else []
    first_cutoff=expected[0]+step
    warmup_present=[a for a in warmup if a in by_start]
    warmup_available=sum(by_start[a].available_at<=first_cutoff for a in warmup_present)
    next_grid={a:b for a,b in zip(calendar.grid,calendar.grid[1:])}
    next_declared=[next_grid[a] for a in expected if a in next_grid]
    observable_next=[a for a in next_declared if a+step+delay<=cutoff]
    observed_next=sum(a in by_start for a in observable_next)
    tail=[a for a in calendar.grid if ee<=a+step and a+step+delay<=cutoff]
    tail_present=sum(a in by_start for a in tail)
    doc={'schema':SCHEMA,'source_digest':source_digest,'normalized_digest':normalized_digest,'version_hash':version_hash,
         'calendar_source':calendar.source,'timezone':calendar.timezone,'calendar_digest':calendar.digest,
         'sessions':[{'open':a.isoformat(),'close':b.isoformat()} for a,b in calendar.intervals],
         'evaluation_start':es.isoformat(),'evaluation_end':ee.isoformat(),'as_of':cutoff.isoformat(),
         'interval_seconds':pipeline.interval_seconds,'symbol':pipeline.symbol,'availability_delay_seconds':delay_seconds,
         'expected_decisions':len(expected),'present_decisions':len(present),'available_decisions':len(available),
         'late_decisions':late,'missing_decisions':len(missing),'leading_missing_decisions':leading,
         'trailing_missing_decisions':trailing,'internal_missing_decisions':internal,
         'minimum_warmup':{'required_prior_bars':warmup_required,'declared_expected_prior_bars':len(warmup),
                           'not_declared_prior_bars':warmup_required-len(warmup),'present_prior_bars':len(warmup_present),
                           'available_at_first_cutoff':warmup_available,'late_prior_bars':len(warmup_present)-warmup_available,
                           'missing_prior_bars':len(warmup)-len(warmup_present)},
         'entry_exit':{'declared_next_opens':len(next_declared),'not_declared_next_opens':len(expected)-len(next_declared),
                       'next_bars_after_retrieval':len(next_declared)-len(observable_next),
                       'expected_next_bars_by_retrieval':len(observable_next),'present_next_bars':observed_next,
                       'missing_next_bars':len(observable_next)-observed_next,
                       'declared_exit_tail_bars':len(tail),'present_exit_tail_bars':tail_present,
                       'missing_exit_tail_bars':len(tail)-tail_present,'exit_coverage_guaranteed':False},
         'calendar_verified':False,'source_verified':False,'as_observed':False}
    return {**doc,'coverage_digest':content_digest(doc)}


def validate_optional_coverage(manifest:dict,pipeline:PipelineSpec,bars,version_hash:str,*,warmup_required:int|None=None,work_per_decision:int|None=None)->dict|None:
    """Recompute every claimed count/digest from normalized rows and declared grid.

    Old manual manifests without marker/proof keep their historical shape/hash.
    They never obtain a coverage denominator. Caller claims remain unverified.
    """
    raw=manifest.get('dataset_coverage');revisions=manifest.get('dataset_revisions',[])
    if raw is None:
        if 'dataset_coverage' in manifest or MARKER in revisions:raise ValueError('missing dataset coverage proof')
        return None
    if type(raw) is not dict or raw.get('schema')!=SCHEMA or MARKER not in revisions:raise ValueError('invalid dataset coverage proof')
    source_digest=_digest(raw.get('source_digest'))
    if revisions!=[['caller_input',source_digest],MARKER]:raise ValueError('coverage source revision mismatch')
    sessions=raw.get('sessions')
    if type(sessions) is not list or any(type(x) is not dict or set(x)!={'open','close'} for x in sessions):raise ValueError('invalid coverage sessions')
    cal=make_calendar(raw.get('calendar_source'),raw.get('timezone'),[(_instant(x['open']),_instant(x['close'])) for x in sessions],pipeline.interval_seconds)
    if manifest.get('calendar_version')!='caller-declared:'+cal.digest:raise ValueError('coverage calendar digest mismatch')
    gaps,next_opens=calendar_topology(cal,bars,pipeline.symbol)
    if manifest.get('calendar_gaps')!=gaps or manifest.get('expected_next_opens')!=next_opens:raise ValueError('coverage calendar topology mismatch')
    proof=coverage_proof(cal,pipeline,bars,evaluation_start=_instant(manifest['requested_start']),evaluation_end=_instant(manifest['requested_end']),
                         as_of=_instant(manifest['as_of']),delay_seconds=raw.get('availability_delay_seconds'),source_digest=source_digest,
                         normalized_digest=manifest['dataset_snapshot_hash'],version_hash=version_hash,warmup_required=warmup_required,work_per_decision=work_per_decision)
    # Python equality treats bool as int; canonical JSON does not. Verify
    # the submitted digest as well as exact, typed, recomputed proof contents.
    claimed_digest=_digest(raw.get('coverage_digest'))
    if claimed_digest!=content_digest({k:v for k,v in raw.items() if k!='coverage_digest'}):
        raise ValueError('dataset coverage digest mismatch')
    if canonical_json(raw)!=canonical_json(proof):raise ValueError('dataset coverage proof mismatch')
    return proof
