"""G07 bounded retrospective study; chronological selection never uses final OOS.
No observed feed, no raw/derived retention, no actual orders or promotion.
"""
from __future__ import annotations
from dataclasses import dataclass,replace
from datetime import datetime,timedelta
from decimal import Decimal as D,localcontext
from random import Random
import json
from app.strategy_lab.core import Rule,StrategyVersion,_utc,_decimal_context
from app.strategy_lab.advanced_contract import parse_version_parameters,parse_preview_dataset,synthetic_inputs,_evidence_document,_timestamp
from app.strategy_lab.advanced_pipeline import _spans,evaluate,parse_spec
from app.strategy_lab.filter_pipeline import _shape,_parse_decimal,_decimal_text
from app.strategy_lab.persistence import content_digest,result_payload,canonical_json
from app.strategy_lab.portfolio_contract import parse_leg_policy,parse_portfolio_policy
from app.strategy_lab.portfolio_simulation import Leg,simulate
from app.strategy_lab.study_diagnostics import parse_diagnostics,periodic_metrics

SCHEMA='chronological-study-v1';MAX_CANDIDATES=8;MAX_RUNS=56;MAX_UNITS=2_000_000;MAX_RESULT=1_500_000
class StudyCancelled(Exception):pass
D0=D(0);D100=D(100);US=timedelta(microseconds=1)

def integer(x,lo,hi):
    if type(x) is not int or not lo<=x<=hi:raise ValueError('bounded integer study setting')
    return x

@dataclass(frozen=True,slots=True)
class Window:
    starts:datetime;ends:datetime;decisions:tuple[datetime,...]
    def document(self):return {'start':self.starts,'end_exclusive':self.ends,'expected_decisions':len(self.decisions),'first_close':self.decisions[0],'last_close':self.decisions[-1]}

def window(ends):
    if not ends:raise ValueError('empty study window')
    return Window(ends[0],ends[-1]+US,tuple(ends))

def split_grid(grid,raw):
    p=_shape(raw,{'mode','train_bars','validation_bars','oos_bars','fold_count','gap_bars','min_closed_trades'},'chronological split')
    t=integer(p['train_bars'],3,64);v=integer(p['validation_bars'],2,32);o=integer(p['oos_bars'],2,32);f=integer(p['fold_count'],1,3);g=integer(p['gap_bars'],1,16);integer(p['min_closed_trades'],2,32)
    if p['mode'] not in ('expanding','rolling'):raise ValueError('rolling or expanding split required')
    required=t+f*(g+v)+g+o
    if required>len(grid) or required>64:raise ValueError('insufficient bounded declared decision grid for split')
    # Use the last exact required closes, not sample counts of available rows.
    seq=tuple(grid[-required:]);folds=[];cursor=t
    for _ in range(f):
        train=window(seq[:cursor] if p['mode']=='expanding' else seq[cursor-t:cursor]);gap=seq[cursor:cursor+g];cursor+=g
        validation=window(seq[cursor:cursor+v]);cursor+=v
        folds.append((train,validation,tuple(gap)))
    oos_gap=seq[cursor:cursor+g];cursor+=g;oos=window(seq[cursor:cursor+o]);return tuple(folds),oos,tuple(oos_gap),len(grid)-required

def clipped(e,w):
    # Keep declared calendar (it is a schedule, not observation); data after
    # the last decision and late availability cannot enter this fold. No
    # OHLC next-open proxy can pull an unclosed post-cutoff row across split.
    cutoff=w.decisions[-1]
    return replace(e,streams=tuple(replace(s,bars=tuple(b for b in s.bars if b.bar_end<=cutoff and b.available_at<=cutoff),quotes=tuple(q for q in s.quotes if q.event_at<=cutoff and q.available_at<=cutoff)) for s in e.streams))

def normalize_candidate(v,pipeline,tag):
    params={'pipeline':pipeline.canonical_json(),'simulation':dict(v.parameters)['simulation']};seed=content_digest({'base':v.content_hash,'parameters':params,'tag':tag})
    return replace(v,version_id='ephemeral:'+seed[:32],parameters=tuple(sorted(params.items())),decision='experimental',reason='ephemeral study candidate; not an actual saved version',dataset_hash=None,test_reference=None,model_metadata=())

def candidates(versions,raw,seed):
    if not versions or len(versions)>MAX_CANDIDATES or len({v.version_id for v in versions})!=len(versions):raise ValueError('distinct selected immutable versions required')
    base=versions[0];spec,sim=parse_version_parameters(dict(base.parameters));signature=canonical_json({'streams':[s.document() for s in spec.streams],'primary':spec.primary,'simulation':sim.document()})
    for v in versions:
        if v.rule is not Rule.FILTER_PIPELINE_V2 or v.strategy_id!=base.strategy_id:raise ValueError('same-strategy advanced versions only')
        p,s=parse_version_parameters(dict(v.parameters))
        if canonical_json({'streams':[x.document() for x in p.streams],'primary':p.primary,'simulation':s.document()})!=signature:raise ValueError('version scope/cost/risk differences are not comparable')
    out=[(v,'saved_version',None) for v in versions];seen={dict(v.parameters)['pipeline'] for v in versions}
    if raw is None:return tuple(out),None
    d=_shape(raw,{'mode','stage_index','filter_index','minimum','maximum','step','sample_count'},'one-threshold optimizer')
    si=integer(d['stage_index'],0,len(spec.stages)-1);fi=integer(d['filter_index'],0,len(spec.stages[si].group.filters)-1);cond=spec.stages[si].group.filters[fi]
    if cond.right_kind!='threshold' or cond.operator=='between':raise ValueError('optimization requires a scalar threshold (not range/series)')
    lo,hi,step=map(_parse_decimal,(d['minimum'],d['maximum'],d['step']))
    if step<=0 or lo>hi or (hi-lo)%step:raise ValueError('exact inclusive integer-step grid required')
    n=int((hi-lo)/step)+1
    if not 1<=n<=64:raise ValueError('grid domain cap')
    count=integer(d['sample_count'],1,MAX_CANDIDATES-1)
    if d['mode']=='grid':
        if n>MAX_CANDIDATES-len(out):raise ValueError('grid combination cap; select sampled')
        indices=list(range(n))
    elif d['mode']=='sampled':
        if count>n or count>MAX_CANDIDATES-len(out):raise ValueError('sampled combination cap')
        indices=sorted(Random(seed).sample(range(n),count))
    else:raise ValueError('grid or seeded sample required')
    for i in indices:
        threshold=lo+step*i;doc=spec.document();doc['stages'][si]['group']['filters'][fi]['right']['value']=_decimal_text(threshold);p=parse_spec(doc)
        if p.canonical_json() in seen:continue
        seen.add(p.canonical_json());v=normalize_candidate(base,p,'threshold');out.append((v,'ephemeral_threshold',{'stage_index':si,'filter_index':fi,'value':_decimal_text(threshold),'unit':cond.left.indicator.unit}))
    if len(out)>MAX_CANDIDATES:raise ValueError('combination cap')
    return tuple(out),{'domain_size':n,'evaluated_grid_indices':indices,'seed':seed,'path':[si,fi],'unit':cond.left.indicator.unit}

def comparison(base,v,kind):
    p,_=parse_version_parameters(dict(base.parameters));other,_=parse_version_parameters(dict(v.parameters));changes=[];total=0
    def compare(a,b,path):
        nonlocal total
        if type(a) is dict and type(b) is dict:
            for k in sorted(a.keys()|b.keys()):compare(a.get(k),b.get(k),path+[k])
        elif type(a) is list and type(b) is list:
            for i in range(max(len(a),len(b))):compare(a[i] if i<len(a) else None,b[i] if i<len(b) else None,path+[i])
        elif canonical_json(a)!=canonical_json(b):
            total+=1
            if len(changes)<128:changes.append({'path':path,'base':a,'candidate':b})
    compare(p.document(),other.document(),['pipeline'])
    return {'candidate_id':v.version_id,'candidate_hash':v.content_hash,'kind':kind,'saved_version_number':v.version_number if kind=='saved_version' else None,'base_version_id':base.version_id,'base_version_hash':base.content_hash,'semantic_changes':changes,'change_count':total,'truncated':total>len(changes),'same_pinned_simulation_and_scope':True}

def report(result,w,min_trades):
    # Closed cycle, not exit fills: partial exits accumulate until flat.
    trades=[];acc=D0;entry=None
    for x in result['signals']:
        if x['reason']=='entry_simulated':entry=x['at'];acc=D0
        if x['reason']=='exit_simulated':
            acc+=x['net_pnl']
            if x['action']=='closed':trades.append({'entry_at':entry,'exit_at':x['at'],'net_pnl':acc});acc=D0;entry=None
    series=result['equity_series'];known=all(x['equity'] is not None and x['drawdown_pct'] is not None for x in series) and result['final_equity'] is not None
    n=len(trades);wins=sum(t['net_pnl']>0 for t in trades);losses=sum(t['net_pnl']<0 for t in trades);grosswin=sum((t['net_pnl'] for t in trades if t['net_pnl']>0),D0);grossloss=-sum((t['net_pnl'] for t in trades if t['net_pnl']<0),D0)
    trace=next(iter(result['decision_trace'].values()));counts={x:sum(t['verdict']==x for t in trace) for x in ('pass','fail','unknown')};expected=len(w.decisions);missing=expected-len(trace)
    if missing<0 or set(t['cutoff'] for t in trace)!=set(w.decisions):raise ValueError('decision grid mismatch')
    closed=not result['open_positions'];net=sum((t['net_pnl'] for t in trades),D0)
    if closed and net!=result['realized_net_pnl']:raise AssertionError('closed-cycle P&L reconciliation failed')
    drawdown=max([x['drawdown_pct'] for x in series],default=D0) if known else None
    ret=(result['final_equity']/result['initial_cash']-D(1))*D100 if known else None
    eligible=known and closed and n>=min_trades and counts['unknown']==0 and missing==0 and not any(x['window_outside_declared_bounds'] for x in result['declared_calendar_bounds'].values())
    reasons=[]
    if not known:reasons.append('equity_unavailable')
    if not closed:reasons.append('open_or_unresolved_cycle_at_boundary')
    if n<min_trades:reasons.append('insufficient_closed_cycles')
    if counts['unknown'] or missing:reasons.append('incomplete_decision_evidence')
    if any(x['window_outside_declared_bounds'] for x in result['declared_calendar_bounds'].values()):reasons.append('window_outside_declared_calendar')
    return {'window':w.document(),'status':'eligible' if eligible else 'INCONCLUSIVE','reasons':reasons,'currency':result['currency'],'initial_cash':result['initial_cash'],'final_cash':result['final_cash'],'final_equity':result['final_equity'],'realized_net_pnl':result['realized_net_pnl'],'closed_cycle_net_pnl':net,'return_pct':ret,'max_drawdown_pct':drawdown,'score_net_return_minus_drawdown_pct':None if not eligible else ret-drawdown,'fees':result['fees'],'completed_cycles':n,'wins':wins,'losses':losses,'flat_cycles':n-wins-losses,'win_rate_pct':None if n==0 else D(wins)*D100/n,'profit_factor':None if not grossloss else grosswin/grossloss,'expectancy_cash':None if not n else net/n,'sharpe':None,'sortino':None,'cagr':None,'benchmark_return_pct':None,'undefined_metrics_reason':'No validated periodic return/benchmark/annualization basis; PF undefined with no loss sample.','decision_counts':{**counts,'missing':missing,'expected':expected},'open_positions':result['open_positions'],'ambiguous_intrabar_count':result['ambiguous_intrabar_count'],'trades':trades,'equity_series':series}

def funnel(spec,e,w):
    out=evaluate(spec,e,requested_start=w.starts,requested_end=w.ends);decisions=out['decisions'];total=len(w.decisions)
    if set(x.cutoff for x in decisions)!=set(w.decisions):raise ValueError('funnel denominator mismatch')
    def counts(values):
        d={k:sum(v==k for v in values) for k in ('pass','fail','unknown','skipped')};d['expected']=total;d['evaluated']=total-d['skipped'];return d
    stages=[]
    for i,stage in enumerate(spec.stages):
        groups=[d.groups[i] for d in decisions];stage_count=counts([g.verdict.value for g in groups]);flt=[]
        for j,c in enumerate(stage.group.filters):
            f=counts([g.filters[j].verdict.value for g in groups]);flt.append({'filter_index':j,'condition':c.document(),'counts':f})
        stages.append({'stage_index':i,'mode':stage.group.mode,'k':stage.group.k,'counts':stage_count,'filters':flt})
    return {'expected_decisions':total,'decision_counts':counts([d.verdict.value for d in decisions]),'stages':stages,'interpretation':'Short-circuit skipped is not failure; counts are within the same decision grid, not marginal causality.'}

def bootstrap(values,seed,block,reps):
    if len(values)<max(5,block):return {'status':'INCONCLUSIVE','sample_count':len(values),'reason':'insufficient_closed_cycles_for_block_resampling','seed':seed,'block_size':block,'replications':reps}
    rng=Random(seed);n=len(values);samples=[]
    for _ in range(reps):
        sample=[]
        while len(sample)<n:
            j=rng.randrange(0,n-block+1);sample.extend(values[j:j+block])
        samples.append(sum(sample[:n],D0))
    samples.sort();tail=max(1,(reps*5+99)//100);return {'status':'diagnostic','sample_count':n,'seed':seed,'block_size':block,'replications':reps,'p05_cash':samples[tail-1],'median_cash':samples[(reps-1)//2],'p95_cash':samples[reps-tail],'expected_shortfall_95_loss_cash':-sum(samples[:tail],D0)/tail,'interpretation':'Block resampling of simulated closed-cycle net cash, not calibrated forecasts or market-return VaR.'}

def context_key(primary,w):
    months={(t.year,t.month) for t in w.decisions};daily_open={b:a.hour for a,b in _spans(primary.sessions,primary.stream.interval_seconds,primary.stream.bar_mode)} if primary.stream.bar_mode=='session_day' else {};sessions={daily_open.get(t) if daily_open else next((s.opens.hour for s in primary.sessions if s.opens<t<=s.closes),None) for t in w.decisions}
    # Small declared causal regime classifier: exactly five preceding expected
    # closes, each available at its own close, never data inside the window.
    prev=[b for _,b in _spans(primary.sessions,primary.stream.interval_seconds,primary.stream.bar_mode) if b<w.starts][-5:];by={b.bar_end:b for b in primary.bars if b.bar_end<w.starts and b.available_at<=b.bar_end};regime='unknown'
    if len(prev)==5 and all(x in by for x in prev):
        move=(by[prev[-1]].close/by[prev[0]].close-D(1))*D100
        regime='trend_up' if move>D('0.5') else 'trend_down' if move<D('-0.5') else 'range'
    return {'market':primary.stream.mic,'month_utc':next(iter(months))[1] if len(months)==1 else None,'session_utc_open_hour':next(iter(sessions)) if len(sessions)==1 else None,'regime':regime}

def contextual_ranking(observations,key,cutoff,minimum):
    visible=[x for x in observations if x['context']==key and x['available_at']<=cutoff and x['validation']['status']=='eligible'];grouped={}
    for row in visible:grouped.setdefault(row['candidate_id'],[]).append(row['validation'])
    matrix=[]
    for cid,rs in sorted(grouped.items()):
        n=sum(r['completed_cycles'] for r in rs);scores=[r['score_net_return_minus_drawdown_pct'] for r in rs];matrix.append({'candidate_id':cid,'fold_count':len(rs),'closed_cycles':n,'context_score':sum(scores,D0)/len(scores) if n>=minimum and key['month_utc'] is not None and key['session_utc_open_hour'] is not None and key['regime']!='unknown' else None})
    ranked=sorted((r for r in matrix if r['context_score'] is not None),key=lambda x:(-x['context_score'],x['candidate_id']))
    return {'as_of':cutoff,'context':key,'matrix':matrix,'candidate_id':ranked[0]['candidate_id'] if ranked else None,'status':'prior_context_diagnostic' if ranked else 'INCONCLUSIVE','regime_available':key['regime']!='unknown','context_policy':'UTC month and declared session open hour; five strictly preceding eligible closes: trend >+0.5%/<-0.5%, otherwise range; no live regime claim','not_active_version_change':True}

def _study(versions,dataset,leg_raw,portfolio_raw,config,cancelled,register_holdout):
    if cancelled():raise StudyCancelled()
    d=_shape(config,{'requested_start','requested_end','split','optimizer','seed','bootstrap_block','bootstrap_reps','ablation'}|({'diagnostics'} if type(config) is dict and 'diagnostics' in config else set()),'study settings');diag=parse_diagnostics(d['diagnostics']) if 'diagnostics' in d else None;seed=integer(d['seed'],0,2**32-1);block=integer(d['bootstrap_block'],1,8);reps=integer(d['bootstrap_reps'],100,2000)
    choices,opt=candidates(versions,d['optimizer'],seed);base=versions[0];spec,_=parse_version_parameters(dict(base.parameters));lp=parse_leg_policy(leg_raw);policy=parse_portfolio_policy(portfolio_raw)
    if dataset is None:_,e,source_start,source_end,primary=synthetic_inputs(dict(base.parameters));description='server_generated_deterministic_synthetic_advanced_v1'
    else:
        e,source_start,source_end,description=parse_preview_dataset(spec,dataset);primary=next((x for x in e.streams if x.stream.id==spec.primary),None)
    if primary is None:raise ValueError('primary execution evidence required')
    # Volume and size declarations cover the whole research bundle. Unresolved
    # units cannot satisfy signal filters or synthetic fills. Bind both source
    # and effective evidence; no value is silently invented.
    received=e
    if lp.terms.volume_unit!='quantity' or lp.terms.quote_size_unit!='quantity':
        e=replace(e,streams=tuple(replace(s,bars=tuple(replace(b,volume=None) for b in s.bars) if lp.terms.volume_unit!='quantity' else s.bars,quotes=tuple(replace(q,bid_size=None,ask_size=None) for q in s.quotes) if lp.terms.quote_size_unit!='quantity' else s.quotes) for s in e.streams));primary=next(x for x in e.streams if x.stream.id==spec.primary)
    start=source_start if d['requested_start'] is None else _timestamp(d['requested_start']);end=source_end if d['requested_end'] is None else _timestamp(d['requested_end'])
    if not source_start<=start<end<=source_end:raise ValueError('requested study outside declared source window')
    grid=tuple(b for _,b in _spans(primary.sessions,primary.stream.interval_seconds,primary.stream.bar_mode) if start<=b<end);folds,oos,oos_gap,unused=split_grid(grid,d['split']);minimum=d['split']['min_closed_trades']
    # Explicit ablation only for semantically defined same-close all/any
    # group with >=2 conditions; no silent change of K/N or THEN state.
    abl=d['ablation'];ablation_path=None
    if abl is not None:
        a=_shape(abl,{'stage_index','filter_index'},'ablation');si=integer(a['stage_index'],0,len(spec.stages)-1);fi=integer(a['filter_index'],0,len(spec.stages[si].group.filters)-1)
        if spec.mode!='same_close' or spec.stages[si].group.mode=='k_of_n' or len(spec.stages[si].group.filters)<2:raise ValueError('ablation only within non-singleton same-close all/any group')
        ablation_path=(si,fi)
    if len(choices)*len(folds)*2+8>MAX_RUNS:raise ValueError('study run budget')
    counts=[sum(len(t.group.filters) for t in parse_version_parameters(dict(v.parameters))[0].stages) for v,_,_ in choices]
    units=(sum(counts)*sum(len(t.decisions)+len(a.decisions) for t,a,_ in folds)+max(counts)*len(oos.decisions)*8)*200
    if units>MAX_UNITS:raise ValueError('study complexity budget; reduce candidates/windows')
    # Each candidate/fold uses only clipped evidence. Cache within request;
    # never use provider storage or persist anything.
    cache={};runs=0
    def one(candidate,w,leg=lp,shock=None):
        nonlocal runs
        if cancelled():raise StudyCancelled()
        key=(candidate.content_hash,candidate.version_id,w.starts,w.ends,content_digest(leg),None if shock is None else content_digest(shock))
        if key not in cache:
            runs+=1
            if runs>MAX_RUNS:raise ValueError('study run budget exceeded')
            x=simulate([Leg(candidate,clipped(e,w),leg)],policy,requested_start=w.starts,requested_end=w.ends,diagnostic_shock=shock);cache[key]=(report(x,w,minimum),x)
        return cache[key]
    # Phase A: train then validate. No call to one(...,oos) here.
    folds_out=[];observations=[];validation_by={v.version_id:[] for v,_,_ in choices};train_by={v.version_id:[] for v,_,_ in choices}
    for i,(tr,va,gap) in enumerate(folds):
        ctx=context_key(primary,va);prior=contextual_ranking(observations,ctx,va.starts,minimum)
        train=[{'candidate_id':v.version_id,'report':one(v,tr)[0]} for v,_,_ in choices]
        ranked=sorted((x for x in train if x['report']['status']=='eligible'),key=lambda x:(-x['report']['score_net_return_minus_drawdown_pct'],x['candidate_id']))
        # Every candidate gets transparently reported validation figures; only
        # those eligible in each training window can enter final selection.
        valid=[{'candidate_id':v.version_id,'report':one(v,va)[0]} for v,_,_ in choices]
        for x in train:train_by[x['candidate_id']].append(x['report'])
        for x in valid:
            validation_by[x['candidate_id']].append(x['report']);observations.append({'candidate_id':x['candidate_id'],'context':ctx,'available_at':va.ends,'validation':x['report']})
        folds_out.append({'index':i+1,'train':tr.document(),'gap_closes':gap,'validation':va.document(),'training_choice_candidate_id':ranked[0]['candidate_id'] if ranked else None,'training_reports':train,'validation_reports':valid,'prior_context':prior})
    ranking=[]
    for v,kind,parameter in choices:
        train=train_by[v.version_id];valid=validation_by[v.version_id];eligible=all(r['status']=='eligible' for r in train+valid)
        ranking.append({'candidate_id':v.version_id,'candidate_hash':v.content_hash,'kind':kind,'parameter':parameter,'eligible':eligible,'validation_score':sum((r['score_net_return_minus_drawdown_pct'] for r in valid),D0)/len(valid) if eligible else None,'training_score':sum((r['score_net_return_minus_drawdown_pct'] for r in train),D0)/len(train) if eligible else None})
    rank=sorted((r for r in ranking if r['eligible']),key=lambda r:(-r['validation_score'],-r['training_score'],r['candidate_id']))
    chosen=next((v for v,_,_ in choices if rank and v.version_id==rank[0]['candidate_id']),None)
    dev=clipped(e,folds[-1][1]);seal={'schema':SCHEMA,'source_description':description,'development_evidence_digest':content_digest(_evidence_document(dev)),'development_end_exclusive':folds[-1][1].ends,'candidate_specs':[(v.version_id,v.content_hash,dict(v.parameters)) for v,_,_ in choices],'selection_inputs':{'split':d['split'],'optimizer':opt,'optimizer_declared':d['optimizer'],'seed':seed,'leg_policy':result_payload(lp),'portfolio_policy':result_payload(policy),'ablation':abl,'bootstrap_block':block,'bootstrap_reps':reps},'development_folds_digest':content_digest(folds_out),'ranking':ranking,'selected_candidate_id':None if chosen is None else chosen.version_id,'oos_window':oos.document(),'oos_gap_closes':oos_gap}
    if diag is not None:seal['selection_inputs']['diagnostics_declared']=d['diagnostics']
    selection_seal=result_payload(seal);selection_digest=content_digest(selection_seal)
    result_oos=None;oos_ledger=None;funn=None;stress=[];perturbations=[];ablation=None;boot=None;params=None;diagnostics_oos=None
    if chosen is not None:
        if cancelled():raise StudyCancelled()
        if register_holdout is not None:register_holdout(selection_digest,oos.starts,oos.ends)
        # Phase B: one selected baseline OOS. Diagnostics are declared before
        # evaluation; no selection/change of candidate after opening holdout.
        result_oos,_raw=one(chosen,oos);oos_ledger={k:_raw[k] for k in ('fills','ledger','signals','assumptions')};p,_=parse_version_parameters(dict(chosen.parameters));funn=funnel(p,clipped(e,oos),oos)
        for scenario in ('base','prudent','adverse'):
            r,_=one(chosen,oos,replace(lp,cost_scenario=scenario));stress.append({'scenario':scenario,'report':r})
        if diag is not None:
            # Post-selection only. Same immutable strategy, evidence and time
            # cutoff; neither counterfactual can influence any ranking.
            cp=clipped(e,oos);clipped_primary=next(s for s in cp.streams if s.stream.id==spec.primary)
            metrics=periodic_metrics(_raw,oos,clipped_primary,diag['periods_per_year'])
            shocks=[]
            for name,key in (('adverse_open_gap','gap_shock'),('delayed_expected_open','latency_shock')):
                if key=='gap_shock' and lp.fill_mode!='ohlc_assumed':
                    shocks.append({'scenario':name,'status':'INCONCLUSIVE','reason':'OHLC_only_no_fabricated_BBO','report':None});continue
                r,raw=one(chosen,oos,shock=diag[key])
                shocks.append({'scenario':name,'status':'diagnostic_not_selection','report':r,'execution_shock':raw['execution_shock'],'signal_trace':[{k:x[k] for k in ('at','action','reason')} for x in raw['signals']]})
            diagnostics_oos={'metrics':metrics,'execution_shocks':shocks,'comparison':'counterfactual diagnostics only; no fabricated observed BBO/fills or selection'}
        boot=bootstrap([t['net_pnl'] for t in result_oos['trades']],seed,block,reps)
        if opt is not None:
            si,fi=opt['path'];step=_parse_decimal(d['optimizer']['step'])
            if si<len(p.stages) and fi<len(p.stages[si].group.filters):
                c=p.stages[si].group.filters[fi]
                if c.right_kind=='threshold' and c.operator!='between' and c.left.indicator.unit==opt['unit']:
                    for delta in (-step,step):
                        try:
                            dd=p.document();dd['stages'][si]['group']['filters'][fi]['right']['value']=_decimal_text(c.threshold+delta);alt=normalize_candidate(chosen,parse_spec(dd),'diagnostic-perturbation')
                        except ValueError:
                            perturbations.append({'delta':delta,'status':'INCONCLUSIVE','reason':'threshold_outside_metric_domain'});continue
                        r,_=one(alt,oos);perturbations.append({'delta':delta,'candidate_id':alt.version_id,'candidate_hash':alt.content_hash,'report':r,'status':'diagnostic_not_selection'})

        params={'rule':chosen.rule.value,'engine_version':chosen.engine_version,'parameters':dict(chosen.parameters),'experimental_only':True,'saved_version_id':chosen.version_id if not chosen.version_id.startswith('ephemeral:') else None}
        if ablation_path is not None:
            si,fi=ablation_path
            if p.mode!='same_close' or si>=len(p.stages) or p.stages[si].group.mode=='k_of_n' or len(p.stages[si].group.filters)<2 or fi>=len(p.stages[si].group.filters):ablation={'status':'INCONCLUSIVE','reason':'selected_candidate_ablation_path_incompatible'}
            else:
                ad=p.document();removed=ad['stages'][si]['group']['filters'].pop(fi);alternate=normalize_candidate(chosen,parse_spec(ad),'diagnostic-ablation');r,_=one(alternate,oos)
                ablation={'status':'diagnostic_not_selection','removed_condition':removed,'path':ablation_path,'candidate_id':alternate.version_id,'candidate_hash':alternate.content_hash,'report':r,'same_window_and_policy':True,'noncausal':True}
    if cancelled():raise StudyCancelled()
    # No qualified candidate means holdout and its final embargo context
    # stay unopened: development-only manifest cannot attest those prices.
    matrix=contextual_ranking(observations,context_key(primary,oos),oos.starts,minimum) if chosen is not None else None
    digest_window=oos if chosen is not None else folds[-1][1]
    manifest={'schema':SCHEMA,'source_kind':e.kind,'source_description':description,'source_rights_asserted':e.rights_asserted,'source_evidence_digest':content_digest(_evidence_document(clipped(received,digest_window))),'effective_evidence_digest':content_digest(_evidence_document(clipped(e,digest_window))),'digest_observation_scope':'through_oos' if chosen is not None else 'development_only_no_oos_simulation','source_window_start':source_start,'source_window_end':source_end,'requested_start':start,'requested_end':end,'provider_verified':False,'calendar_verified':False,'as_observed':False,'persisted':False,'raw_retained':False,'simulation_only':True,'selection_digest':selection_digest,'selection_config':d,'leg_policy':result_payload(lp),'portfolio_policy':result_payload(policy),'base_version_id':base.version_id,'base_version_hash':base.content_hash,'candidate_count':len(choices),'omitted_early_decisions':unused,'cold_start_each_fold':True,'cross_fold_label_overlap':'no carry; clipped observation, explicit unused closes between phases; open cycle disqualifies selection','holdout_scope':'single selected baseline per request; no lifetime holdout freshness claim; diagnostics never feed selection'}
    if e.derivations:manifest['derived_streams']=[{'target':t,'source':s} for t,s in e.derivations]
    manifest=result_payload(manifest);manifest['manifest_hash']=content_digest(manifest)
    doc={'schema':SCHEMA,'manifest':manifest,'selection_digest':selection_digest,'selection_seal':selection_seal,'selected_candidate_id':None if chosen is None else chosen.version_id,'selected_candidate_spec':params,'status':'INCONCLUSIVE' if result_oos is None or result_oos['status']!='eligible' else 'completed_research_only','candidate_ranking':ranking,'candidate_comparison':[comparison(base,v,kind) for v,kind,_ in choices],'folds':folds_out,'oos':result_oos,'oos_ledger':oos_ledger,'oos_window':oos.document(),'oos_gap_closes':oos_gap,'funnel_oos':funn,'ablation_oos':ablation,'stress_oos':stress,'parameter_perturbation_oos':perturbations,'bootstrap_oos':boot,'prior_oos_context':matrix,'prior_oos_context_unavailable_reason':None if matrix is not None else 'no_eligible_candidate_holdout_context_not_opened','context_development_matrix':[{'candidate_id':x['candidate_id'],'context':x['context'],'available_at':x['available_at'],'closed_cycles':x['validation']['completed_cycles'],'status':x['validation']['status'],'net_cash':x['validation']['closed_cycle_net_pnl']} for x in observations],'simulation_runs':runs,'persisted':False,'as_observed':False,'simulation_only':True,'promotion_performed':False,'comparison_scope':'only same primary/streams/pinned simulation; no global winner. Hypothetical cost/risk score, not investment advice.'}
    if diag is not None:doc['diagnostics_oos']=diagnostics_oos
    out=result_payload(doc);out['result_hash']=content_digest(out)
    if len(canonical_json(out).encode('utf-8'))>MAX_RESULT:raise ValueError('study response budget exceeded; reduce folds/candidates')
    return out

def research_study(versions,dataset,leg_raw,portfolio_raw,config,*,cancelled=lambda:False,register_holdout=None):
    if type(versions) not in (tuple,list) or not 1<=len(versions)<=MAX_CANDIDATES or any(type(v) is not StrategyVersion or v.rule is not Rule.FILTER_PIPELINE_V2 for v in versions):raise ValueError('bounded immutable advanced versions required')
    with localcontext(_decimal_context()):return _study(versions,dataset,leg_raw,portfolio_raw,config,cancelled,register_holdout)
