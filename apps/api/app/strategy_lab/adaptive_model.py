"""G09 offline model research: server-derived retrospective labels, no inference route.
Model identity and pre-OOS seal are content-addressed. No source authorization,
model activation, collector, persistence, observed evidence or order execution.
"""
from __future__ import annotations
from dataclasses import dataclass,replace
from decimal import Decimal as D, localcontext
from typing import Sequence
from app.strategy_lab.core import Rule,StrategyVersion
from app.strategy_lab.filter_pipeline import _shape,_parse_decimal
from app.strategy_lab.persistence import content_digest,result_payload,canonical_json
from app.strategy_lab.quant_strategy import (EvidenceMode,LabeledSample,NS,extract_features,fit_logistic,_sigmoid)
from app.strategy_lab.quantitative import _context,adaptive_threshold
from app.strategy_lab.quant_walkforward import (QuantFixture,RetrospectiveDataset,FillState,simulate_horizon,_decision_session,_local_month,research_spec_hash)

SCHEMA='offline-adaptive-study-v1';MODEL='offline-l2-logistic-v1';MAX_WORK=2_000_000;MAX_RESULT=300_000

def _int(x,lo,hi):
    if type(x) is not int or not lo<=x<=hi:raise ValueError('bounded integer model setting')
    return x

def _token(x):
    if type(x) is not str or not x or len(x)>64 or any(ord(c)<32 for c in x):raise ValueError('bounded context token')
    return x

@dataclass(frozen=True,slots=True)
class Settings:
    train_count:int;validation_count:int;oos_count:int;gap_count:int;min_validation:int;min_oos:int;max_score_shift:D;max_class_shift:D;max_calibration_bias:D;context:dict|None
    def document(self):return result_payload(self)

def parse_settings(raw):
    p=_shape(raw,set(Settings.__dataclass_fields__),'model study settings')
    t=_int(p['train_count'],20,128);v=_int(p['validation_count'],8,48);o=_int(p['oos_count'],8,32);g=_int(p['gap_count'],1,16)
    if t+v+o+2*g>224:raise ValueError('bounded split')
    mv=_int(p['min_validation'],8,v);mo=_int(p['min_oos'],8,o)
    ds=tuple(_parse_decimal(p[k]) for k in ('max_score_shift','max_class_shift','max_calibration_bias'))
    if any(not D('0')<x<=D('1') for x in ds):raise ValueError('explicit bounded drift/calibration settings')
    c=p['context']
    if c is not None:
        c=dict(_shape(c,{'market','timezone','session','regime','month'},'exact prior context'));_int(c['month'],1,12)
        for k in ('market','timezone','session','regime'):_token(c[k])
    return Settings(t,v,o,g,mv,mo,*ds,c)

def split(opportunities,settings):
    n=settings.train_count+settings.validation_count+settings.oos_count+2*settings.gap_count
    if len(opportunities)<n:return None
    seq=tuple(opportunities[-n:]);a=settings.train_count;b=a+settings.gap_count;c=b+settings.validation_count;d=c+settings.gap_count
    return seq[:a],seq[a:b],seq[b:c],seq[c:d],seq[d:]

def _context_doc(o):
    return {'market':o.context.market,'timezone':o.context.timezone_name,'session':o.context.session_key,'regime':o.context.regime,'month':int(_local_month(o.decision_ns,o.context.timezone_name)[-2:])}

def _source(f):
    if type(f) is QuantFixture:return {'kind':'server_generated_synthetic_fixture','description':f.fixture_id,'rights':'local_fixture_only','availability':'synthetic_assumption','provider_verified':False}
    if type(f) is RetrospectiveDataset and f.source_kind=='caller_supplied_retrospective' and f.rights_to_store_asserted is True:return {'kind':f.source_kind,'description':f.source_description,'calendar':f.calendar_source_id,'delay_ns':str(f.availability_delay_ns),'rights':'caller_assertion_not_verified','availability':'caller_declared_retrospective_assumption','provider_verified':False}
    raise ValueError('no provider or observed source allowed in offline study')

def _phase_stream(rows,cutoff,source,kind):
    # The legacy manual parser embeds the whole raw-file digest in stamp source
    # IDs (including OOS); rebind local phase evidence to its declared source
    # and own normalized row content. Original snapshot hash is separately
    # recorded with the report; no prior-model hash may depend on future values.
    current=[];source_id='offline-study:'+content_digest(source)+':'+kind
    for row in rows:
        st=row.stamp
        if st.event_ns>cutoff or st.available_ns>cutoff:continue
        neutral=replace(row,stamp=replace(st,source_id=source_id,capture_or_assumption_id='phase-record'))
        current.append(replace(neutral,stamp=replace(neutral.stamp,capture_or_assumption_id=content_digest(neutral))))
    return tuple(current)

@dataclass(frozen=True,slots=True)
class Phase:
    expected:int;matched:int;labels:tuple[LabeledSample,...];missing:tuple[dict,...];start_ns:int;cutoff_ns:int;evidence_digest:str;contexts:tuple[dict,...]
    def summary(self):
        return {'expected':self.expected,'context_matched':self.matched,'labeled':len(self.labels),'missing_count':len(self.missing),'missing':self.missing,'start_ns':str(self.start_ns),'cutoff_ns':str(self.cutoff_ns),'evidence_digest':self.evidence_digest,'contexts':self.contexts}

def collect_phase(f,ops,cutoff,settings,source):
    # Need strict label availability BEFORE selection/next partition; no fill
    # after cutoff. Each extract_features call additionally gates at its own
    # decision. Only phase-eligible normalized rows become local evidence.
    if not ops or any(o.decision_ns>=cutoff for o in ops):raise ValueError('phase cutoff must follow decisions')
    a,b,q,t,h=(_phase_stream(getattr(f,name),cutoff-1,source,name) for name in ('asset_bars','benchmark_bars','quotes','trades','higher_bars'))
    labels=[];missing=[];contexts=[];evidence=[];matched=0
    for o in ops:
        ctx=_context_doc(o);context_entry={'decision_ns':str(o.decision_ns),**ctx,'context_evidence_id':o.context.evidence_id,'context_available_ns':str(o.context.available_ns)}
        if settings.context is not None and ctx!=settings.context:continue
        matched+=1;contexts.append(context_entry)
        feature=extract_features(f.config,decision_ns=o.decision_ns,base_schedule=o.base_schedule,asset_bars=a,benchmark_bars=b,quotes=q,trades=t,higher_schedule=o.higher_schedule,higher_bars=h)
        horizon=o.decision_ns+f.config.horizon_seconds*NS
        entry={'decision_ns':str(o.decision_ns),'feature_digest':feature.digest,'context':context_entry}
        if horizon>=cutoff:reason='label_not_strictly_prior_to_cutoff'
        elif feature.score.value is None:reason='feature_unavailable'
        else:
            outcome=simulate_horizon(f.config,f.policy,q,decision_ns=o.decision_ns,as_of_ns=cutoff-1,session=_decision_session(f,o))
            reason=None if outcome.state is FillState.FILLED else outcome.reason or str(outcome.state)
        if reason is not None:
            miss={'decision_ns':str(o.decision_ns),'reason':reason};missing.append(miss);evidence.append({**entry,'unavailable':reason});continue
        assert outcome.gross_return is not None and outcome.roundtrip_cost is not None and outcome.outcome_digest is not None and feature.score.value is not None
        row=LabeledSample(f.config.fingerprint,EvidenceMode.RETROSPECTIVE,o.decision_ns,o.decision_ns,horizon,horizon,feature.digest,outcome.outcome_digest,feature.score.value,outcome.gross_return,outcome.roundtrip_cost,False)
        labels.append(row);evidence.append({**entry,'label':row})
    ed=content_digest({'source':source,'cutoff_ns':str(cutoff),'decisions':[str(o.decision_ns) for o in ops],'evidence':evidence,'matched':matched,'context_selector':settings.context})
    return Phase(len(ops),matched,tuple(labels),tuple(missing),ops[0].decision_ns,cutoff,ed,tuple(contexts))

def _stats(labels):
    n=len(labels)
    if not n:return None
    return {'sample_count':n,'positive_count':sum(x.gross_return>0 for x in labels),'negative_or_flat_count':sum(x.gross_return<=0 for x in labels),'prevalence':sum((D(x.gross_return>0) for x in labels),D(0))/D(n),'mean_scaled_score':sum((x.score/D(20) for x in labels),D(0))/D(n)}

def _prob(model,label):return _sigmoid(model['slope_scaled']*label.score/D(20)+model['intercept'])

def assess_phase(phase,model,train_stats,min_samples,settings):
    stats=_stats(phase.labels);reasons=[]
    if len(phase.labels)<min_samples:reasons.append('insufficient_context_labels')
    if phase.missing:reasons.append('incomplete_feature_or_hypothetical_fill_evidence')
    if stats is None or min(stats['positive_count'],stats['negative_or_flat_count'])<2:reasons.append('insufficient_both_classes')
    if reasons:return {**phase.summary(),'status':'INCONCLUSIVE','reasons':reasons,'statistics':stats,'brier':None,'benchmark_brier':None,'calibration_bias':None,'score_shift':None,'class_shift':None,'threshold_diagnostics':None}
    n=D(len(phase.labels));probs=[_prob(model,x) for x in phase.labels];ys=[D(x.gross_return>0) for x in phase.labels]
    brier=sum(((p-y)**2 for p,y in zip(probs,ys)),D(0))/n;benchmark=sum(((train_stats['prevalence']-y)**2 for y in ys),D(0))/n
    bias=abs(sum(probs,D(0))/n-stats['prevalence']);score_shift=abs(stats['mean_scaled_score']-train_stats['mean_scaled_score']);class_shift=abs(stats['prevalence']-train_stats['prevalence'])
    if brier>=benchmark:reasons.append('model_not_better_than_constant_train_prevalence')
    if bias>settings.max_calibration_bias:reasons.append('calibration_bias_exceeds_limit')
    if score_shift>settings.max_score_shift or class_shift>settings.max_class_shift:reasons.append('context_drift_exceeds_limit')
    def diagnostics(threshold):
        selected=[x.gross_return-x.estimated_roundtrip_cost for p,x in zip(probs,phase.labels) if p>=threshold]
        return {'threshold':threshold,'label_count':len(phase.labels),'accepted_count':len(selected),'mean_hypothetical_net_return':sum(selected,D(0))/D(len(selected)) if len(selected)>=4 else None,'net_return_insufficient_sample':len(selected)<4}
    return {**phase.summary(),'status':'INCONCLUSIVE' if reasons else 'diagnostic_pass','reasons':reasons,'statistics':stats,'brier':brier,'benchmark_brier':benchmark,'calibration_bias':bias,'score_shift':score_shift,'class_shift':class_shift,'threshold_diagnostics':{'base':diagnostics(model['base_threshold']),'adaptive':diagnostics(model['adaptive_threshold'])}}

def _model(config,train,settings,version,source,train_cut):
    stats=_stats(train.labels);reasons=[]
    if len(train.labels)<config.min_calibration_labels:reasons.append('insufficient_training_labels')
    if train.missing:reasons.append('incomplete_training_evidence')
    if stats is None or min(stats['positive_count'],stats['negative_or_flat_count'])<2:reasons.append('insufficient_training_both_classes')
    if reasons:return None,stats,reasons
    fit=fit_logistic(config,train.labels,decision_ns=train_cut)
    if fit.unavailable_reason is not None:return None,stats,[fit.unavailable_reason]
    model={'model_schema':MODEL,'strategy_id':version.strategy_id,'version_id':version.version_id,'version_hash':version.content_hash,'config_fingerprint':config.fingerprint,'engine_version':version.engine_version,'source_scope':source,'training_evidence_digest':train.evidence_digest,'fit_training_digest':fit.training_digest,'completed_through_ns':str(fit.completed_through_ns),'target':'gross_positive_hypothetical_midpoint_return','feature':'existing_weighted_L1_residual_score_scaled_div20','slope_scaled':fit.slope_scaled,'intercept':fit.intercept,'iterations':fit.iterations,'algorithm':'fixed_64_step_L2_gradient_no_rng','context':settings.context,'base_threshold':config.probability_threshold,'training_sample_count':fit.sample_count,'benchmark_probability':stats['prevalence']}
    rate=D(sum(_prob(model,x)>=config.probability_threshold for x in train.labels))/D(len(train.labels));proposal=adaptive_threshold(config.probability_threshold,rate,config.target_acceptance,config.threshold_learning_rate,minimum=config.threshold_min,maximum=config.threshold_max)
    if proposal.value is None:return None,stats,['adaptive_threshold_unavailable']
    model.update(adaptive_threshold=proposal.value,train_threshold_acceptance_rate=rate,target_acceptance=config.target_acceptance,threshold_learning_rate=config.threshold_learning_rate,threshold_min=config.threshold_min,threshold_max=config.threshold_max)
    # Model artifact includes complete immutable fit parameters, not activation.
    model=result_payload(model);model['model_digest']=content_digest(model)
    return model,stats,[]

def _numeric_model(doc):return {**doc,**{k:D(doc[k]) for k in ('slope_scaled','intercept','base_threshold','adaptive_threshold')}}

def offline_study(version:StrategyVersion,fixture,as_of_ns:int,settings_raw,*,register_holdout=None):
    if type(version) is not StrategyVersion or version.rule is not Rule.QUANT_L1_RESIDUAL or version.engine_version!='quant-research-v1' or fixture.config.version_id!=version.version_id or fixture.config.mode is not EvidenceMode.RETROSPECTIVE:raise ValueError('exact immutable quantitative retrospective version required')
    from app.strategy_lab.quant_spec import parse_quant_spec
    expected,policy=parse_quant_spec(version.version_id,dict(version.parameters))
    if (fixture.config.fingerprint,fixture.policy.fingerprint)!=(expected.fingerprint,policy.fingerprint):raise ValueError('fixture does not match pinned version')
    if type(as_of_ns) is not int or as_of_ns<fixture.opportunities[-1].decision_ns:raise ValueError('actual declared historical cutoff required')
    settings=parse_settings(settings_raw);source=_source(fixture);parts=split(fixture.opportunities,settings)
    scope={'schema':SCHEMA,'strategy_id':version.strategy_id,'version_id':version.version_id,'version_hash':version.content_hash,'research_spec_hash':research_spec_hash(expected,policy),'source':source,'settings':settings.document(),'as_of_ns':str(as_of_ns),'selection_policy':'predeclared chronological train → gap → validation → gap; freeze one model before single OOS; no refit/selection from OOS','seed':None,'determinism':'fixed Decimal context, fixed iterations, no random optimizer'}
    result={'schema':SCHEMA,'simulation_only':True,'synthetic':type(fixture) is QuantFixture,'as_observed':False,'provider_verified':False,'persisted':False,'promotion_performed':False,'promotion_eligible':False,'actual_forward_verified':False,'real_inference_enabled':False,'status':'INCONCLUSIVE','reasons':[],'model':None,'train':None,'validation':None,'oos':None,'oos_opened':False,'selection_seal':None,'selection_digest':None,'context_suggestion':None,'manifest':scope}
    if parts is None:result['reasons']=['insufficient_declared_opportunities_for_exact_split']
    else:
        train,gap,val,ogap,oos=parts
        # All windows are declared before reading features. Cutoffs are next
        # partition decisions (including embargo); future data not consumed.
        first_val=val[0].decision_ns;first_oos=oos[0].decision_ns;end_oos=as_of_ns+1
        scope.update(split={k:[str(x.decision_ns) for x in rows] for k,rows in zip(('train','embargo','validation','oos_embargo','oos'),parts)})
        total_rows=sum(len(getattr(fixture,x)) for x in ('asset_bars','benchmark_bars','quotes','trades','higher_bars'));work=(len(train)+len(val)+len(oos))*(total_rows+expected.lookback*(expected.lookback-1)//2+64)
        if work>MAX_WORK:raise ValueError('offline study deterministic work cap exceeded')
        # Admission cap may inspect structural package size, but unseen OOS
        # row counts are not feature/selection evidence (including in the seal).
        scope.update(work_cap=MAX_WORK,work_policy='bounded full input admission; actual future row count excluded from selection seal')
        with localcontext(_context()):
            t=collect_phase(fixture,train,first_val,settings,source);result['train']=t.summary();model,stats,reasons=_model(expected,t,settings,version,source,first_val);result['train']['statistics']=stats
            validation=None;selected=False
            if model is not None:
                validation=assess_phase(collect_phase(fixture,val,first_oos,settings,source),_numeric_model(model),stats,settings.min_validation,settings);selected=validation['status']=='diagnostic_pass';result['validation']=validation
                if not selected:reasons=validation['reasons']
            result['model']=model;result['reasons']=list(reasons)
            # Seal excludes source raw-file digest, OOS outcome, OOS gap feature
            # values, and any OOS-derived metric. Declared boundaries/settings
            # are known in advance. Compact, independently recomputable.
            seal={'scope':scope,'train_digest':t.evidence_digest,'train_report_digest':content_digest(result['train']),'model_digest':None if model is None else model['model_digest'],'validation_report_digest':None if validation is None else content_digest(validation),'selected':selected,'selection_reason':'validation_gate_pass' if selected else 'development_gate_inconclusive'}
            result['selection_seal']=result_payload(seal);result['selection_digest']=content_digest(result['selection_seal'])
            if selected:
                if register_holdout is not None:register_holdout(result['selection_digest'],first_oos,end_oos)
                result['oos_opened']=True
                report=assess_phase(collect_phase(fixture,oos,end_oos,settings,source),_numeric_model(model),stats,settings.min_oos,settings);result['oos']=report;result['reasons']=list(report['reasons']);result['status']='diagnostic_pass' if report['status']=='diagnostic_pass' else 'INCONCLUSIVE'
                if result['status']=='diagnostic_pass' and settings.context is not None:result['context_suggestion']={'context':settings.context,'candidate_threshold':model['adaptive_threshold'],'model_digest':model['model_digest'],'manual_review_only':True,'interpretation':'One prior-only selectivity step, not a profit forecast or recommendation to trade.'}
    # Raw original snapshot digest is provenance only, never input to fit or seal.
    # If OOS unopened, no raw snapshot digest is published: only consumed phase
    # evidence and explicit known scope. The importer may parse structure first.
    result['evidence_scope']='development_only' if not result['oos_opened'] else 'development_and_single_oos'
    result['original_snapshot_hash']=fixture.snapshot_hash if result['oos_opened'] else None
    result['activation_blockers']=['actual_observed_forward_evidence_unavailable','trusted_source_rights_and_capture_unverified','model_registry_and_executable_observed_family_not_installed','manual_promotion_required']
    wire=result_payload(result);wire['report_digest']=content_digest(wire)
    if len(canonical_json(wire).encode())>MAX_RESULT:raise ValueError('offline model report cap exceeded')
    return wire
