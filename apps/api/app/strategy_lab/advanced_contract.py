"""G04 v2 immutable version and non-persisting research preview boundary.
No provider connection, orders, capital simulation, observed/forward or raw
retention. All external bars are asserted caller-owned retrospective, not
verified provider data. Risk assumptions are pinned for a later simulator.
"""
from __future__ import annotations
from datetime import datetime,timedelta,timezone,date
from decimal import Decimal as D
from typing import Mapping
import json
from app.strategy_lab.core import Bar,_utc
from app.strategy_lab.advanced_pipeline import (SCHEMA,RULE,ENGINE,MAX_STREAMS,MAX_SESSIONS,MAX_INPUT_ROWS,MAX_DECISIONS,AdvancedSpec,Stream,Session,Quote,StreamEvidence,Evidence,parse_json,evaluate,_grid,catalog,resample_closed)
from app.strategy_lab.advanced_indicators import Indicator
from app.strategy_lab.trade_evidence import parse_tape,TRADE_METRICS,Tape,Trade,CompleteInterval
from app.strategy_lab.depth_evidence import parse_depth
from app.strategy_lab.filter_pipeline import _shape,_parse_decimal,_decimal_text
from app.strategy_lab.filter_pipeline_version import parse_simulation_json
from app.strategy_lab.timestamp_input import parse_timestamp

MAX_PREVIEW_BYTES=1_500_000


def parse_version_parameters(parameters:Mapping[str,str]):
    if not isinstance(parameters,Mapping) or set(parameters)!={'pipeline','simulation'} or any(type(v) is not str for v in parameters.values()):raise ValueError('exact v2 flow and pinned simulation documents required')
    pipeline=parse_json(parameters['pipeline']);simulation=parse_simulation_json(parameters['simulation'])
    primary=next(s for s in pipeline.streams if s.id==pipeline.primary)
    if simulation.market!=primary.mic:raise ValueError('simulation market differs from primary stream')
    return pipeline,simulation


def canonical_parameters(parameters:Mapping[str,str])->dict[str,str]:
    pipeline,simulation=parse_version_parameters(parameters);return {'pipeline':pipeline.canonical_json(),'simulation':simulation.canonical_json()}


def _timestamp(value:object)->datetime:
    return parse_timestamp(value)


def _rows(value:object,limit:int):
    if type(value) is not list or len(value)>limit:raise ValueError('bounded row array required')
    return value


def _optional_decimal(value):return None if value is None else _parse_decimal(value)


def parse_preview_dataset(spec:AdvancedSpec,raw:object):
    d=_shape(raw,{'source_kind','source_description','rights_asserted','requested_start','requested_end','streams'}|({'derive_streams'} if type(raw) is dict and 'derive_streams' in raw else set()),'advanced retrospective evidence')
    if d['source_kind']!='caller_declared_retrospective' or d['rights_asserted'] is not True or type(d['source_description']) is not str or not 1<=len(d['source_description'].strip())<=256 or len(d['source_description'])>256 or any(ord(x)<32 for x in d['source_description']):raise ValueError('explicit caller-held rights and source description required')
    streams=[];count=0
    for item in _rows(d['streams'],MAX_STREAMS):
        item=_shape(item,{'stream','sessions','bars','quotes'}|({k for k in ('trade_tape','depth_book') if k in item} if type(item) is dict else set()),'stream evidence')
        # Stream identity is exact, never inferred from names or provider labels.
        declared=Stream(**_shape(item['stream'],set(spec.streams[0].document()),'stream scope'))
        scope=next((x for x in spec.streams if declared==x),None)
        if scope is None:raise ValueError('stream scope differs from version declaration')
        # calendar sessions may include a trading_day for a session-day stream
        sessions=[]
        for row in _rows(item['sessions'],MAX_SESSIONS):
            keys={'open','close'}|({'trading_day'} if type(row) is dict and 'trading_day' in row else set());s=_shape(row,keys,'explicit session');args=(_timestamp(s['open']),_timestamp(s['close']))
            if 'trading_day' in s:args+= (date.fromisoformat(s['trading_day']),)
            sessions.append(Session(*args))
        rows=_rows(item['bars'],MAX_INPUT_ROWS);quotes=_rows(item['quotes'],MAX_INPUT_ROWS);count+=len(rows)+len(quotes)
        if count>MAX_INPUT_ROWS:raise ValueError('aggregate input row limit exceeded')
        bars=[]
        for row in rows:
            r=_shape(row,{'bar_start','bar_end','available_at','open','high','low','close','volume'},'closed bar')
            bars.append(Bar(scope.symbol,_timestamp(r['bar_start']),_timestamp(r['bar_end']),_timestamp(r['available_at']),*(_parse_decimal(r[k]) for k in ('open','high','low','close')),r['volume']))
        qrows=[]
        for row in quotes:
            r=_shape(row,{'event_at','available_at','bid','ask','bid_size','ask_size'},'quote');qrows.append(Quote(_timestamp(r['event_at']),_timestamp(r['available_at']),_parse_decimal(r['bid']),_parse_decimal(r['ask']),_optional_decimal(r['bid_size']),_optional_decimal(r['ask_size'])))
        tape=parse_tape(item['trade_tape'],_timestamp) if 'trade_tape' in item else None
        depth=parse_depth(item['depth_book'],_timestamp) if 'depth_book' in item else None
        if tape is not None:count+=tape.row_count
        if depth is not None:count+=depth.row_count
        if count>MAX_INPUT_ROWS:raise ValueError('aggregate input row limit exceeded')
        streams.append(StreamEvidence(scope,tuple(sessions),tuple(bars),tuple(qrows),tape,depth))
    start,end=_timestamp(d['requested_start']),_timestamp(d['requested_end'])
    if start>=end:raise ValueError('invalid requested retrospective window')
    derivations=[];supplied={s.stream.id:s for s in streams};expected={s.id:s for s in spec.streams}
    if len(supplied)!=len(streams):raise ValueError('duplicate source evidence stream')
    if 'derive_streams' in d:
        for raw_map in _rows(d['derive_streams'],MAX_STREAMS-1):
            row=_shape(raw_map,{'target','source'},'explicit resample mapping');target,source=row['target'],row['source']
            if type(target) is not str or type(source) is not str or target not in expected or target in supplied or source not in supplied or any(t==target for t,_ in derivations):raise ValueError('resample needs omitted target and directly supplied source; no chain or overwrite')
            derivations.append((target,source))
        if (set(supplied)|{t for t,_ in derivations})!=set(expected):raise ValueError('provide all remaining declared streams; no inference for unassigned stream')
        # Aggregate exact same scope/complete lower grid. Preserve component
        # availability; never manufacture quotes or fill gaps.
        for target,source in sorted(derivations):streams.append(resample_closed(supplied[source],expected[target],as_of=end))
        if derivations:streams.sort(key=lambda s:s.stream.id)
    return Evidence(tuple(streams),d['source_kind'],True,tuple(sorted(derivations))),start,end,d['source_description'].strip()


def _obs(o):
    if o is None:return None
    r=o.reading
    anchors=[{'level':_decimal_text(x.level),'at':x.at.isoformat(),'confirmed':x.confirmed.isoformat(),
              'available':x.available.isoformat()} for x in r.pivots]
    return {**({'pivots':anchors} if anchors else {}),'stream':o.ref.stream,'metric':o.ref.indicator.metric,'cutoff':o.cutoff.isoformat(),'expected_end':None if o.expected_end is None else o.expected_end.isoformat(),'evidence_at':None if o.evidence_at is None else o.evidence_at.isoformat(),'available_at':None if o.available_at is None else o.available_at.isoformat(),'value':None if r.value is None else _decimal_text(r.value),'unit':r.unit,'samples':r.sample_count,'reason':r.reason,'warning':r.warning,'sensitivity':None if r.sensitivity is None else _decimal_text(r.sensitivity)}


def _group(g,config):
    if g is None:return None
    return {'verdict':g.verdict.value,'mode':config.mode,'k':config.k,'filters':[{'metric':f.condition.left.indicator.metric,'stream':f.condition.left.stream,'operator':f.condition.operator,'condition':f.condition.document(),'verdict':f.verdict.value,'reason':f.reason,'left':_obs(f.left),'right':_obs(f.right),'previous_left':_obs(f.previous_left),'previous_right':_obs(f.previous_right)} for f in g.filters]}


def _evidence_document(e:Evidence):
    out={'kind':e.kind,'rights_asserted':e.rights_asserted,'streams':[{'stream':s.stream.document(),'sessions':[{'open':x.opens.isoformat(),'close':x.closes.isoformat(),'trading_day':None if getattr(x,'trading_day',None) is None else x.trading_day.isoformat()} for x in s.sessions],'bars':s.bars,'quotes':s.quotes,**({'trade_tape':s.tape.document()} if s.tape is not None else {}),**({'depth_book':s.depth.document()} if s.depth is not None else {})} for s in e.streams]}
    if e.derivations:out['derive_streams']=[{'target':t,'source':s} for t,s in e.derivations]
    return out

def _payload(result:dict,spec:AdvancedSpec)->dict:
    # Preserve the canonical configured comparison even for UNKNOWN or
    # SKIPPED filters: threshold/upper/NOT and indicator parameters are
    # essential evidence, not inferable from a missing right Observation.
    out={k:v for k,v in result.items() if k!='decisions'}
    out['reset_configured']=spec.reset is not None
    out['decisions']=[{'cutoff':d.cutoff.isoformat(),'verdict':d.verdict.value,'stage_index':d.stage_index,'state':d.state,'reason':d.reason,'match_start':None if d.match_start is None else d.match_start.isoformat(),'previous_event':None if d.previous_event is None else d.previous_event.isoformat(),'streak':d.streak,'expiry_bar':d.expiry_bar,'groups':[_group(g,s.group) for g,s in zip(d.groups,spec.stages,strict=True)],'reset':_group(d.reset,spec.reset)} for d in result['decisions']]
    if spec.mode=='workflow_v1':
        out['funnel']=[]
        out['replay']={'decisions':len(result['decisions']),'complete':True,'state':'single_request'}
        for row,d in zip(out['decisions'],result['decisions']):
            if d.zone:
                row['zone']={'stream':d.zone.stream,'at':d.zone.at.isoformat(),
                             'known_at':d.zone.known_at.isoformat(),'expires':d.zone.expires.isoformat(),
                             'high':str(d.zone.high),'low':str(d.zone.low)}
        for i,stage in enumerate(spec.stages):
            events=[d for d in result['decisions'] if d.stage_index==i]
            checks=[d.groups[i].verdict.value for d in events if d.groups[i].verdict.value!='skipped']
            out['funnel'].append({'stage':i+1,'stream':stage.group.filters[0].left.stream,
                'reached':len(events),'pass':checks.count('pass'),
                'checks':len(checks),'pass_rate':checks.count('pass')/len(checks) if checks else None,
                'fail':checks.count('fail'),'unknown':checks.count('unknown'),
                'completed':sum(d.reason in ('stage_matched_next_decision_only','sequence_complete') for d in events),
                'expired':sum(d.reason=='sequence_expired' for d in events),
                'pending':sum(d.state=='waiting' and d.reason!='stage_matched_next_decision_only' for d in events),
                'blocked':sum(d.verdict.value=='unknown' and d.groups[i].verdict.value=='skipped' for d in events),
                'invalidated':sum(d.reason in ('bias_invalidated','zone_invalidated','session_reset','explicit_reset') for d in events)})
    if len(json.dumps(out,separators=(',',':'),ensure_ascii=True).encode())>MAX_PREVIEW_BYTES:raise ValueError('trace response budget exceeded; no partial result')
    return out


def preview_manual(parameters:Mapping[str,str],raw:object)->dict:
    from app.strategy_lab.persistence import content_digest
    spec,_=parse_version_parameters(parameters);e,start,end,description=parse_preview_dataset(spec,raw);result=_payload(evaluate(spec,e,requested_start=start,requested_end=end,preview_replay=True),spec)
    return {**result,**({'derived_streams':[{'target':t,'source':s} for t,s in e.derivations]} if e.derivations else {}),'valid':True,'source_description':description,'rights_asserted':True,'evidence_digest':content_digest({'normalized_evidence':_evidence_document(e),'source_description':description,'start':start,'end':end,'spec':spec.canonical_json()}),'test_kind':'signal_trace_only','capital_simulation':False,'data_readiness':'retrospective_caller_declared_not_verified'}


def synthetic_inputs(parameters:Mapping[str,str]):
    """Deterministic, explicitly synthetic input shared by signal/capital fixtures."""
    spec,_=parse_version_parameters(parameters);cutoff=datetime(2026,3,10,21,tzinfo=timezone.utc);streams=[];nstreams=len(spec.streams);limit=min(600,MAX_INPUT_ROWS//(2*nstreams));max_days=min(100,max(2,limit//20+3))
    if spec.mode=='workflow_v1':
        # One synthetic path per instrument. Higher intervals derive from the same closed rows.
        base=next(x for x in spec.streams if x.id==spec.primary)
        session=Session(cutoff-timedelta(days=1),cutoff)
        step=timedelta(seconds=base.interval_seconds)
        ends=_grid((session,),base.interval_seconds)
        for scope in spec.streams:
            source=Stream(scope.id,scope.symbol,scope.mic,scope.feed,scope.currency,base.interval_seconds)
            bars=[]
            for j,t in enumerate(ends,1):
                c=D(100)+D(j)/10
                if j==190:c-=5
                if j>=207:c+=2
                bars.append(Bar(scope.symbol,t-step,t,t,c,c+D('.05'),c-(D('.25') if j in (208,209) else D('.05')),c,100))
            lower=StreamEvidence(source,(session,),tuple(bars))
            streams.append(lower if scope==source else resample_closed(lower,scope,as_of=cutoff))
        primary=next(x for x in streams if x.stream.id==spec.primary)
        start=max(0,len(ends)*2//3-1)
        return spec,Evidence(tuple(streams),'synthetic',True),ends[start],ends[min(start+40,len(ends)-1)]+timedelta(microseconds=1),primary
    trade_streams={r.stream for g in [s.group for s in spec.stages]+([spec.reset] if spec.reset is not None else []) for f in g.filters for r in (f.left,f.right) if r is not None and r.indicator.metric in TRADE_METRICS}
    if trade_streams:limit=min(limit,MAX_INPUT_ROWS//(2*nstreams+5*len(trade_streams)))
    for i,scope in enumerate(spec.streams):
        session_mode=getattr(scope,'bar_mode','fixed')=='session_day';step=timedelta(seconds=scope.interval_seconds)
        # Fixture calendar, not real exchange hours; include day slots only
        # around the requested warm-up need to keep total grid bounded.
        if session_mode:
            days=min(100,limit);sessions=tuple(Session(cutoff-timedelta(days=days-j-1,hours=6,minutes=30),cutoff-timedelta(days=days-j-1),(cutoff-timedelta(days=days-j-1)).date()) for j in range(days));ends=tuple(s.closes for s in sessions)
        else:
            # use full 24-hour declared fixture sessions with a shared end;
            # choose recent sessions from required bar bound; not real MIC hours.
            per_day=86400//scope.interval_seconds;days=min(max_days,max(1,(limit+per_day-1)//per_day))
            sessions=tuple(Session(cutoff-timedelta(days=days-j),cutoff-timedelta(days=days-j-1)) for j in range(days));ends=_grid(sessions,scope.interval_seconds)
        bars=[];quotes=[]
        for j,t in enumerate(ends[-limit:]):
            session_start=t-timedelta(hours=6,minutes=30) if session_mode else t-step
            c=D(100+i*10)+D(j)/D(10)+D(j%5)/D(100)
            bars.append(Bar(scope.symbol,session_start,t,t,c,c+D('0.2'),c-D('0.2'),c,100+j%17))
            # One explicit synthetic two-sided quote per recent completed bar,
            # no artificial depth, aggressor or trade labels.
            if j>=max(0,len(ends[-limit:])-32):quotes.append(Quote(t-timedelta(seconds=1),t,c-D('0.01'),c+D('0.01'),D(11+j%5),D(8+j%3)))
        tape=None
        if scope.id in trade_streams:
            trades=[];complete=[]
            for b in bars[-min(64,len(bars)):]:
                # 4 invented transactions only in synthetic fixture, with
                # total quantity and extrema consistent with synthetic OHLCV.
                dt=(b.bar_end-b.bar_start)/5
                if scope.bar_mode=='session_day':dt=(b.bar_end-b.bar_start)/5
                qty=D(b.volume)/D(4)
                for k,price in enumerate((b.open,b.low,b.high,b.close),1):
                    trades.append(Trade(b.bar_start+dt*k,b.bar_end,len(trades)+1,price,qty))
                complete.append(CompleteInterval(b.bar_start,b.bar_end,b.bar_end))
            tape=Tape(D('0.01'),tuple(trades),tuple(complete))
        streams.append(StreamEvidence(scope,sessions,tuple(bars),tuple(quotes),tape))
    primary=next(x for x in streams if x.stream.id==spec.primary);last=primary.bars[-1].bar_end;first=primary.bars[-min(24,len(primary.bars))].bar_end
    e=Evidence(tuple(streams),'synthetic',True)
    return spec,e,first,last+timedelta(microseconds=1),primary


def preview_synthetic(parameters:Mapping[str,str])->dict:
    """Bounded deterministic bars and explicitly synthetic single BBO."""
    from app.strategy_lab.persistence import content_digest
    spec,e,start,end,primary=synthetic_inputs(parameters)
    result=_payload(evaluate(spec,e,requested_start=start,requested_end=end,preview_replay=True),spec)
    return {**result,'valid':True,'source':'deterministic_synthetic_advanced_v1','test_kind':'signal_trace_only','capital_simulation':False,'data_readiness':'synthetic_only','evidence_digest':content_digest({'normalized_evidence':_evidence_document(e),'spec':spec.canonical_json()}),'chart':[{'at':b.bar_end.isoformat(),'close':_decimal_text(b.close)} for b in primary.bars[-32:]]}
