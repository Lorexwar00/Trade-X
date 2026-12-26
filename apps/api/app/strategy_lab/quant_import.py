from __future__ import annotations

from bisect import bisect_right
from datetime import datetime,timezone
from decimal import Decimal as D, localcontext
import re
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.strategy_lab.alpaca_readonly import _timestamp_ns,AlpacaReadError
from app.strategy_lab.persistence import content_digest,_check_json_input_size
from app.strategy_lab.quantitative import _context
from app.strategy_lab.quant_strategy import (
    NS,DAY,FRAME_NS,MAX_BARS,MAX_EVENTS,Timeframe,EvidenceMode,StrategyConfig,
    EvidenceStamp,SessionEvidence,FeatureBar,QuoteTick,TradeTick,CloseSchedule,
    aggregate_20s_trades,
)
from app.strategy_lab.quant_walkforward import (
    SimulationPolicy,DecisionContext,Opportunity,RetrospectiveDataset,MAX_WARMUP,
)

MAX_SESSIONS=128
MAX_CALENDAR_CLOSES=8192
MAX_IMPORT_PAIRS=500_000
MAX_IMPORT_EVENT_OPERATIONS=150_000
MAX_SCORED=8
REQUIRED_KEYS={'source_description','rights_to_store','availability_delay_ms','retrieved_at','market','timezone','calendar_source','sessions','evaluation_start','evaluation_end','bars','quotes','trades'}


def _shape(value:object,keys:set[str],name:str)->dict:
    if type(value) is not dict or set(value)!=keys:raise ValueError(name+' must contain exactly the documented fields')
    return value


def _rows(value:object,limit:int,name:str)->list:
    if type(value) is not list or len(value)>limit:raise ValueError(name+' exceeds supported record count')
    return value


def _text(value:object,name:str,limit:int=160)->str:
    if type(value) is not str or not value.strip() or len(value)>limit or any(ord(c)<32 for c in value):raise ValueError(name+' invalid')
    return value.strip()


def _ns(value:object,name:str)->int:
    try:out=_timestamp_ns(value)
    except (AlpacaReadError,ValueError,TypeError,OverflowError):raise ValueError(name+' must be offset-aware ISO timestamp (max 9 fractional digits)') from None
    if not 0<=out<=10**20:raise ValueError(name+' outside supported range')
    return out


def _decimal(value:object,name:str)->D:
    if type(value) is not str or len(value)>64 or not re.fullmatch(r'-?(?:0|[1-9][0-9]{0,30})(?:\.[0-9]{1,30})?',value):raise ValueError(name+' must be bounded ordinary decimal text')
    out=D(value)
    if len(out.as_tuple().digits)>50 or (out and (out.adjusted()>30 or out.adjusted()<-30)):raise ValueError(name+' outside supported precision/magnitude')
    return out


def _now_ns()->int:
    now=datetime.now(timezone.utc);delta=now-datetime(1970,1,1,tzinfo=timezone.utc)
    return ((delta.days*86400+delta.seconds)*1_000_000+delta.microseconds)*1_000


def _session_for(sessions:tuple[SessionEvidence,...],event:int,*,end:int|None=None)->SessionEvidence:
    matches=[s for s in sessions if s.opens_ns<=event<s.closes_ns and (end is None or end<=s.closes_ns)]
    if len(matches)!=1:raise ValueError('record is outside one declared session')
    return matches[0]


def _stamp(event:int,delay:int,retrieved:int,source:str,identity:str)->EvidenceStamp:
    if event+delay>retrieved:raise ValueError('assumed record availability after declared retrieval')
    return EvidenceStamp(event,event+delay,retrieved,EvidenceMode.RETROSPECTIVE,source,identity,delay)


def _close_grid(sessions:tuple[SessionEvidence,...],frame:Timeframe)->tuple[int,...]:
    out=[];step=FRAME_NS[frame]
    for session in sessions:
        if frame is Timeframe.DAY1:
            if len(out)>=MAX_CALENDAR_CLOSES:raise ValueError('calendar exceeds bounded close grid')
            out.append(session.closes_ns);continue
        count=(session.closes_ns-session.opens_ns)//step
        if len(out)+count>MAX_CALENDAR_CLOSES:raise ValueError('calendar exceeds bounded close grid; partition the dataset')
        out.extend(session.opens_ns+(i+1)*step for i in range(count))
    return tuple(out)


def _rollup(bars:tuple[FeatureBar,...],target:Timeframe,delay:int,retrieved:int,source:str)->tuple[FeatureBar,...]:
    if not bars:return ()
    source_frame=bars[0].timeframe;step=FRAME_NS[target];child_step=FRAME_NS[source_frame]
    if step<=child_step or step%child_step:return ()
    groups={}
    for bar in bars:
        start=bar.session.opens_ns+(bar.start_ns-bar.session.opens_ns)//step*step
        if target is Timeframe.DAY1:start=bar.session.opens_ns
        groups.setdefault((bar.session.opens_ns,start),[]).append(bar)
    output=[]
    with localcontext(_context()):
        for (_,start),rows in sorted(groups.items()):
            rows.sort(key=lambda x:x.start_ns);session=rows[0].session
            end=session.closes_ns if target is Timeframe.DAY1 else start+step
            if end>session.closes_ns or (end-start)%child_step:continue
            if len(rows)!=(end-start)//child_step or any(x.start_ns!=start+i*child_step or x.end_ns!=x.start_ns+child_step for i,x in enumerate(rows)):continue
            volume=None if any(x.volume is None for x in rows) else sum((x.volume for x in rows),D('0'))
            identity=content_digest({'rollup':target.value,'children':rows})
            output.append(FeatureBar(rows[0].symbol,target,start,_stamp(end,delay,retrieved,source,identity),session,rows[0].open,max(x.high for x in rows),min(x.low for x in rows),rows[-1].close,volume))
    return tuple(output)


def _parse_rows(data:dict,config:StrategyConfig,sessions:tuple[SessionEvidence,...],delay:int,retrieved:int,source_id:str)->tuple[tuple[FeatureBar,...],tuple[FeatureBar,...],tuple[QuoteTick,...],tuple[TradeTick,...],tuple[FeatureBar,...]]:
    symbols={config.asset_symbol,config.benchmark_symbol};bars=[];quotes=[];trades=[];bar_ids=set();trade_ids={}
    for raw in _rows(data['bars'],2*MAX_BARS,'bars'):
        row=_shape(raw,{'symbol','start','end','open','high','low','close','volume'},'bar')
        if row['symbol'] not in symbols or config.timeframe is Timeframe.SEC20:raise ValueError('base OHLC scope invalid; 20s is derived from trades, not uploaded OHLC')
        start,end=_ns(row['start'],'bar start'),_ns(row['end'],'bar end');session=_session_for(sessions,start,end=end)
        identity=(row['symbol'],end)
        if identity in bar_ids:raise ValueError('duplicate imported bar close')
        bar_ids.add(identity)
        volume=None if row['volume'] is None else _decimal(row['volume'],'volume')
        bars.append(FeatureBar(row['symbol'],config.timeframe,start,_stamp(end,delay,retrieved,source_id+':bars',content_digest(row)),session,
            *(_decimal(row[k],k) for k in ('open','high','low','close')),volume))
    for raw in _rows(data['quotes'],MAX_EVENTS,'quotes'):
        row=_shape(raw,{'symbol','t','bid','bid_size','ask','ask_size'},'quote')
        if row['symbol']!=config.asset_symbol:raise ValueError('quote symbol must match pinned asset')
        event=_ns(row['t'],'quote timestamp');_session_for(sessions,event)
        quotes.append(QuoteTick(row['symbol'],_stamp(event,delay,retrieved,source_id+':bbo',content_digest(row)),
            *(_decimal(row[k],k) for k in ('bid','bid_size','ask','ask_size'))))
    for raw in _rows(data['trades'],MAX_EVENTS,'trades'):
        row=_shape(raw,{'symbol','t','price','size','trade_id'},'trade')
        if row['symbol'] not in symbols:raise ValueError('trade symbol outside pinned asset/benchmark')
        event=_ns(row['t'],'trade timestamp');_session_for(sessions,event)
        identity=None if row['trade_id'] is None else _text(row['trade_id'],'trade_id',128)
        price,size=_decimal(row['price'],'price'),_decimal(row['size'],'size')
        if identity is not None:
            key=(row['symbol'],identity);value=(event,price,size)
            if key in trade_ids:
                if trade_ids[key]!=value:raise ValueError('conflicting imported trade identity')
                continue
            trade_ids[key]=value
        trades.append(TradeTick(row['symbol'],_stamp(event,delay,retrieved,source_id+':trades',content_digest(row)),price,size,identity))
    if config.timeframe is Timeframe.SEC20:
        for symbol in sorted(symbols):
            selected=tuple(x for x in trades if x.symbol==symbol)
            for session in sessions:
                in_session=tuple(x for x in selected if session.opens_ns<=x.stamp.event_ns<session.closes_ns)
                if not in_session:continue
                result=aggregate_20s_trades(in_session,symbol=symbol,session=session,decision_ns=retrieved,mode=EvidenceMode.RETROSPECTIVE,finalization_evidence_id=content_digest(in_session))
                bars.extend(result.bars)
    asset=tuple(sorted((x for x in bars if x.symbol==config.asset_symbol),key=lambda x:x.end_ns))
    bench=tuple(sorted((x for x in bars if x.symbol==config.benchmark_symbol),key=lambda x:x.end_ns))
    if not asset or not bench or len(asset)>MAX_BARS or len(bench)>MAX_BARS:raise ValueError('paired base-bar evidence missing or too large; partition import')
    higher=() if config.confirmation_timeframe is None else _rollup(asset,config.confirmation_timeframe,delay,retrieved,source_id+':higher')
    return asset,bench,tuple(quotes),tuple(trades),higher


def _current_session(sessions:tuple[SessionEvidence,...],decision:int)->tuple[SessionEvidence|None,SessionEvidence|None]:
    for i,session in enumerate(sessions):
        if session.opens_ns<=decision<session.closes_ns:return session,sessions[i-1] if i else None
    # At exactly a declared close, features may be evaluated but same-session fill cannot occur.
    for i,session in enumerate(sessions):
        if session.closes_ns==decision:return session,sessions[i-1] if i else None
    return None,None


def _opportunities(config:StrategyConfig,sessions:tuple[SessionEvidence,...],delay:int,retrieved:int,evaluation_start:int,evaluation_end:int,market:str,zone:str,calendar_id:str,event_work:int)->tuple[tuple[Opportunity,...],int]:
    base=_close_grid(sessions,config.timeframe)
    higher=() if config.confirmation_timeframe is None else _close_grid(sessions,config.confirmation_timeframe)
    horizon=config.horizon_seconds*NS
    prior_candidates=[];scored_candidates=[]
    for i,close in enumerate(base):
        if i<config.lookback+1:continue
        decision=close+delay
        if decision>=evaluation_end or decision>retrieved:break
        current,previous=_current_session(sessions,decision)
        if current is None:continue
        candidate=(i,decision,current,previous)
        if decision+horizon<evaluation_start:prior_candidates.append(candidate)
        elif evaluation_start<=decision<evaluation_end:
            if not scored_candidates or scored_candidates[-1][1]+horizon<=decision:scored_candidates.append(candidate)
            if len(scored_candidates)>MAX_SCORED:raise ValueError('evaluation window has more than 8 nonoverlapping decisions; partition explicitly')
    if not scored_candidates:raise ValueError('no eligible decision time in declared evaluation window')
    per_decision=config.lookback*(config.lookback-1)//2
    event_budget=MAX_IMPORT_EVENT_OPERATIONS//max(1,event_work)
    if len(scored_candidates)>event_budget:raise ValueError('evaluation window exceeds event-work budget; partition explicitly')
    seed_budget=max(0,min(200,MAX_WARMUP,MAX_IMPORT_PAIRS//max(1,per_decision)-len(scored_candidates),event_budget-len(scored_candidates)))
    chosen=[];next_start=scored_candidates[0][1]
    for candidate in reversed(prior_candidates):
        if candidate[1]+horizon<next_start:
            if len(chosen)>=seed_budget:break
            chosen.append(candidate);next_start=candidate[1]
    selected=list(reversed(chosen))+scored_candidates
    opportunities=[]
    for i,decision,current,previous in selected:
        schedule=CloseSchedule(base[i-config.lookback-1:i+1],calendar_id,current_session=current,previous_session=previous)
        higher_schedule=None
        if higher:
            hi=bisect_right(higher,decision)
            if hi>=2:higher_schedule=CloseSchedule(higher[hi-2:hi],calendar_id,current_session=current,previous_session=previous)
        # Context is intentionally unclassified; do not infer regime from ex-post labels.
        context=DecisionContext(market,zone,'caller_declared_session','unclassified',decision,'retrospective_calendar_assumption:'+calendar_id)
        opportunities.append(Opportunity(decision,schedule,context,higher_schedule))
    return tuple(opportunities),len(chosen)


def parse_retrospective_import(data:dict,config:StrategyConfig,policy:SimulationPolicy,*,now_ns:int|None=None,
                               trusted_source_kind:str='caller_supplied_retrospective')->RetrospectiveDataset:
    """Server parser. trusted_source_kind is internal-only; route always fixes caller-supplied.
    Provider wrapper may use provider_download_retrospective after server-side fetch and storage gate.
    """
    if type(config) is not StrategyConfig or config.mode is not EvidenceMode.RETROSPECTIVE or type(policy) is not SimulationPolicy:raise ValueError('retrospective pinned strategy/policy required')
    if trusted_source_kind not in ('caller_supplied_retrospective','provider_download_retrospective'):raise ValueError('invalid internal source mode')
    _check_json_input_size(data,maximum_bytes=1_000_000)
    data=_shape(data,REQUIRED_KEYS,'dataset')
    if data['rights_to_store'] is not True:raise ValueError('explicit data storage rights assertion required')
    description=_text(data['source_description'],'source description',160);calendar_source=_text(data['calendar_source'],'calendar source',160)
    market=_text(data['market'],'market',32);zone=_text(data['timezone'],'timezone',64)
    if not re.fullmatch(r'[A-Z0-9][A-Z0-9._-]{0,31}',market):raise ValueError('market key invalid')
    try:ZoneInfo(zone)
    except (ZoneInfoNotFoundError,ValueError):raise ValueError('timezone must be IANA identifier') from None
    delay_ms=data['availability_delay_ms']
    if type(delay_ms) is not int or not 0<=delay_ms<=3_600_000:raise ValueError('availability delay assumption must be milliseconds 0..3600000')
    delay=delay_ms*1_000_000
    if delay>=FRAME_NS[config.timeframe]:raise ValueError('availability delay must be below selected decision timeframe')
    retrieved=_ns(data['retrieved_at'],'retrieved_at');now=_now_ns() if now_ns is None else now_ns
    if type(now) is not int or retrieved>now:raise ValueError('declared retrieval cannot be in future')
    eval_start,eval_end=_ns(data['evaluation_start'],'evaluation_start'),_ns(data['evaluation_end'],'evaluation_end')
    if not eval_start<eval_end<=retrieved or eval_end-eval_start>31*DAY:raise ValueError('evaluation window must be historical, positive and at most 31 days')
    session_rows=_rows(data['sessions'],MAX_SESSIONS,'sessions')
    if not session_rows:raise ValueError('explicit caller-declared session windows required')
    normalized=[]
    for raw in session_rows:
        row=_shape(raw,{'open','close'},'session')
        normalized.append((_ns(row['open'],'session open'),_ns(row['close'],'session close')))
    normalized.sort()
    if any(not 0<end-start<=DAY for start,end in normalized) or any(a[1]>b[0] for a,b in zip(normalized,normalized[1:])) or normalized[-1][1]-normalized[0][0]>366*DAY:raise ValueError('calendar sessions overlap or exceed duration/range limits')
    calendar_id='declared-calendar:'+content_digest({'source':calendar_source,'zone':zone,'sessions':normalized})
    sessions=tuple(SessionEvidence(a,b,calendar_id) for a,b in normalized)
    raw_digest=content_digest(data);source_id='retrospective-import:'+raw_digest
    asset,bench,quotes,trades,higher=_parse_rows(data,config,sessions,delay,retrieved,source_id)
    event_work=len(asset)+len(bench)+len(higher)+3*len(quotes)+len(trades)
    opportunities,warmup=_opportunities(config,sessions,delay,retrieved,eval_start,eval_end,market,zone,calendar_id,event_work)
    return RetrospectiveDataset('trade-x:import:'+raw_digest,config,policy,opportunities,asset,bench,quotes,trades,higher,warmup,
        source_kind=trusted_source_kind,source_description=description,rights_to_store_asserted=True,
        calendar_source_id=calendar_id,availability_delay_ns=delay,retrieved_ns=retrieved)


def import_quality(data:RetrospectiveDataset)->dict:
    """Bounded, non-evaluating validation. Counts are coverage only, not fills."""
    if type(data) is not RetrospectiveDataset or data.source_kind!='caller_supplied_retrospective':raise ValueError('caller-only quality')
    asset={b.end_ns:b for b in data.asset_bars};bench={b.end_ns:b for b in data.benchmark_bars};higher={b.end_ns:b for b in data.higher_bars};scored=data.opportunities[data.warmup_count:];total=paired=high_total=high_available=quote_cutoffs=0
    for opportunity in scored:
        cut=opportunity.decision_ns;ends=opportunity.base_schedule.expected_ends;total+=len(ends)
        paired+=sum(1 for end in ends if end in asset and end in bench and asset[end].stamp.available_ns<=cut and bench[end].stamp.available_ns<=cut)
        if opportunity.higher_schedule is not None:
            h=opportunity.higher_schedule.expected_ends;high_total+=len(h);high_available+=sum(1 for end in h if end in higher and higher[end].stamp.available_ns<=cut)
        quote_cutoffs+=int(any(q.stamp.event_ns<=cut and q.stamp.available_ns<=cut and cut-q.stamp.event_ns<=data.config.max_quote_age_seconds*NS for q in data.quotes))
    return {'normalized_asset_bars':len(asset),'normalized_benchmark_bars':len(bench),'normalized_higher_bars':len(higher),'normalized_quotes':len(data.quotes),'normalized_trades':len(data.trades),'warmup_opportunities':data.warmup_count,'scored_opportunities':len(scored),'decision_close_pairs_expected':total,'decision_close_pairs_available':paired,'higher_expected':high_total,'higher_available':high_available,'scored_cutoffs_with_recent_quote':quote_cutoffs,'calendar_verified':False,'provider_verified':False,'as_observed':False,'execution_verified':False,'interpretation':'Coverage of declared retrospective close schedules and quote receipt at decision only; no independent source verification or guaranteed fill/label.'}


def parse_server_crypto_bundle(bundle:tuple[dict,dict],config:StrategyConfig,policy:SimulationPolicy,*,
                               availability_delay_ms:int,calendar_source:str,sessions:list,
                               evaluation_start:str,evaluation_end:str,now_ns:int|None=None)->tuple[RetrospectiveDataset,dict]:
    from app.strategy_lab.provider_preview import _require_legacy_bundle_parse_flags,ProviderPreviewError
    from app.strategy_lab.alpaca_readonly import AVAILABILITY_BASIS
    _require_legacy_bundle_parse_flags()
    if type(bundle) is not tuple or len(bundle)!=2 or config.timeframe is not Timeframe.SEC20:raise ValueError('server crypto trade/BBO bundle required')
    trade_preview,quote_preview=bundle
    for preview,kind,syms in ((trade_preview,'crypto_trades',[config.asset_symbol,config.benchmark_symbol]),(quote_preview,'crypto_quotes',[config.asset_symbol])):
        if type(preview) is not dict or preview.get('kind')!=kind or preview.get('requested_symbols')!=syms or preview.get('as_observed') is not False or preview.get('persisted') is not False or preview.get('availability_basis')!=AVAILABILITY_BASIS or preview.get('pagination_complete') is not True:raise ProviderPreviewError('provider_partial_or_invalid_snapshot')
        if type(preview.get('records')) is not list or preview.get('record_count')!=len(preview['records']) or preview.get('symbols_without_returned_records'):raise ProviderPreviewError('provider_missing_records')
    if trade_preview.get('requested_start')!=quote_preview.get('requested_start') or trade_preview.get('requested_end')!=quote_preview.get('requested_end'):raise ValueError('provider query window mismatch')
    retrieved=max((trade_preview['retrieved_at'],quote_preview['retrieved_at']),key=lambda x:_ns(x,'provider retrieval'))
    def checked(row,kind,syms,preview):
        if type(row) is not dict or row.get('kind')!=kind or row.get('symbol') not in syms or row.get('availability_basis')!=AVAILABILITY_BASIS or row.get('location')!='us':raise ProviderPreviewError('provider_response_invalid')
        event=_ns(row.get('source_timestamp'),'provider event')
        if row.get('source_timestamp_ns')!=str(event) or event>_ns(row.get('retrieved_at'),'provider row retrieval') or _ns(row.get('retrieved_at'),'provider row retrieval')>_ns(retrieved,'snapshot retrieval'):raise ProviderPreviewError('provider_response_invalid')
        if not _ns(preview['requested_start'],'query start')<=event<_ns(preview['requested_end'],'query end') or _ns(row.get('retrieved_at'),'row retrieval')>_ns(preview['retrieved_at'],'own preview retrieval'):raise ProviderPreviewError('provider_response_invalid')
        return row
    trows=[];qrows=[]
    for raw in trade_preview['records']:
        row=checked(raw,'trade',{config.asset_symbol,config.benchmark_symbol},trade_preview)
        trows.append({'symbol':row['symbol'],'t':row['source_timestamp'],'price':row['price'],'size':row['size'],'trade_id':row['trade_id']})
    for raw in quote_preview['records']:
        row=checked(raw,'quote',{config.asset_symbol},quote_preview)
        qrows.append({'symbol':row['symbol'],'t':row['source_timestamp'],'bid':row['bid'],'bid_size':row['bid_size'],'ask':row['ask'],'ask_size':row['ask_size']})
    source_snapshot={'kind':'server_alpaca_crypto_retrospective_normalized_bundle','trades_preview':trade_preview,'quotes_preview':quote_preview}
    source_hash=content_digest(source_snapshot)
    normalized={'source_description':'Alpaca US historical crypto trades and BBO; bundle SHA '+source_hash,
        'rights_to_store':True,'availability_delay_ms':availability_delay_ms,'retrieved_at':retrieved,'market':'CRYPTO_US','timezone':'UTC',
        'calendar_source':calendar_source,'sessions':sessions,'evaluation_start':evaluation_start,'evaluation_end':evaluation_end,
        'bars':[],'quotes':qrows,'trades':trows}
    dataset=parse_retrospective_import(normalized,config,policy,now_ns=now_ns,trusted_source_kind='provider_download_retrospective')
    return dataset,{'provider_bundle':source_snapshot,'provider_bundle_sha256':source_hash,'normalized_import':normalized}


def derive_provider_fixture_summary(bundle,config,policy,**kwargs)->dict:
    """Pure, in-memory fixture proof of aggregate-only output.
    No route invokes this with provider data in G02, no durable grant implied.
    """
    from app.strategy_lab.quant_walkforward import run_quant_walk_forward
    from app.strategy_lab.persistence import content_digest,canonical_json
    import json
    dataset,evidence=parse_server_crypto_bundle(bundle,config,policy,**kwargs)
    result=run_quant_walk_forward(dataset,as_of_ns=dataset.retrieved_ns)
    # Allowlist only aggregate counts, contextual metrics and hashes; no
    # opportunities, quote/trade/bar arrays, raw snapshot or normalized inputs.
    summary={'schema':'provider-retrospective-aggregate-v1','source_kind':'provider_download_retrospective',
        'provider_bundle_sha256':evidence['provider_bundle_sha256'],'snapshot_hash':result.snapshot_hash,
        'scored_count':result.scored_count,'seeded_count':result.seeded_count,
        'completed_label_count':result.completed_label_count,'contextual':json.loads(canonical_json(result.contextual)),
        'calendar_verified':False,'provider_verified':False,'as_observed':False,'raw_persisted':False,
        'replay_possible_without_authorized_source':False,'simulation_only':True,'persisted':False,'retention_authorized':False}
    return {**summary,'summary_hash':content_digest(summary)}
