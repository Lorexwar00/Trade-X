"""Owner-asserted DERIVED research records, never raw/provider data or live models.

The preview engines remain transient. Only an explicit save registers a sealed
holdout BEFORE its evaluation. Prior registrations (even failed attempts) are
an overlap warning, not proof of lifetime freshness or independent samples.
"""
from datetime import datetime,timezone
from app.strategy_lab.persistence import content_digest,canonical_json,result_payload
from app.strategy_lab.advanced_contract import parse_version_parameters

SCHEMA='derived-research-history-v1'
MAX_REPORT_BYTES=65536
MAX_OWNER_RECORDS=64
MAX_OWNER_EXPOSURES=128
KINDS=('chronological_study','offline_model')
SOURCE_KINDS=('synthetic','caller_declared_retrospective')

def ns(value):
    if type(value) is int:return value
    if not isinstance(value,datetime):raise ValueError('UTC time expected')
    delta=value.astimezone(timezone.utc)-datetime(1970,1,1,tzinfo=timezone.utc)
    return ((delta.days*86400+delta.seconds)*1_000_000+delta.microseconds)*1_000

def symbols_for(version,kind):
    if kind=='chronological_study':
        spec,_=parse_version_parameters(dict(version.parameters));return sorted({s.symbol for s in spec.streams})
    if kind=='offline_model':return sorted({dict(version.parameters)[k] for k in ('asset_symbol','benchmark_symbol')})
    raise ValueError('unsupported research kind')

def _take(value,keys):
    if value is None:return None
    if type(value) is not dict:raise ValueError('computed report must be an object')
    return {k:value.get(k) for k in keys}

def _phase(p):
    return _take(p,('expected','context_matched','labeled','missing_count','start_ns','cutoff_ns','evidence_digest','status','reasons','statistics','brier','benchmark_brier','calibration_bias','score_shift','class_shift','threshold_diagnostics'))

def _metrics(p):
    return _take(p,('window','status','reasons','currency','completed_cycles','wins','losses','flat_cycles','win_rate_pct','closed_cycle_net_pnl','realized_net_pnl','fees','initial_cash','final_cash','final_equity','max_drawdown_pct','return_pct','score_net_return_minus_drawdown_pct','profit_factor','expectancy_cash','sharpe','sortino','cagr','benchmark_return_pct','undefined_metrics_reason','decision_counts','ambiguous_intrabar_count'))

def summarize(version,kind,source_kind,result):
    """Explicit projection from a server-computed result; no raw rows/ledger.
    Original report/selection digests are references, compact digest verifies
    the retained projection. No client-supplied result can enter this path.
    """
    if kind not in KINDS or source_kind not in SOURCE_KINDS or result.get('persisted') is not False or result.get('as_observed') is not False or result.get('simulation_only') is not True or result.get('promotion_performed') is not False:raise ValueError('computed retrospective study required')
    m=result['manifest'];same_source=False
    doc={'schema':SCHEMA,'kind':kind,'source_kind':source_kind,'source_rights':'explicit_caller_retention_assertion_not_independently_verified' if source_kind!='synthetic' else 'local_synthetic_explicit_retention','strategy_id':version.strategy_id,'version_id':version.version_id,'version_hash':version.content_hash,'symbols':symbols_for(version,kind),'simulation_only':True,'as_observed':False,'provider_verified':False,'calendar_verified':False,'promotion_performed':False,'raw_retained':False,'status':result['status'],'selection_digest':result['selection_digest'],'lifetime_holdout_freshness':'not_verified','retention_scope':'compact_derived_aggregates_spec_digests_and_offline_model_only'}
    if kind=='chronological_study':
        same_source=m['source_kind']==source_kind and m.get('source_rights_asserted') is True
        if m['base_version_id']!=version.version_id or m['base_version_hash']!=version.content_hash:raise ValueError('computed study version differs')
        spec,sim=parse_version_parameters(dict(version.parameters));scope={'streams':[s.document() for s in spec.streams],'primary':spec.primary,'simulation':sim.document(),'leg_policy':m['leg_policy'],'portfolio_policy':m['portfolio_policy']}
        hashes={x['candidate_id']:x['candidate_hash'] for x in result['candidate_ranking']}
        # Every validation row records its historical interval and exact
        # candidate hash. Availability is declared historical context, not a
        # claim this report was generated in the past. No cross-report ranking.
        contexts=[]
        matrix=result['context_development_matrix'];i=0
        for fold in result['folds']:
            for report in fold['validation_reports']:
                r=matrix[i];i+=1
                if r['candidate_id']!=report['candidate_id']:raise ValueError('context ordering mismatch')
                contexts.append({**_take(r,('candidate_id','context','available_at','closed_cycles','status','net_cash')),'candidate_hash':hashes[r['candidate_id']],'validation_window':fold['validation'],'validation_score':report['report']['score_net_return_minus_drawdown_pct']})
        if i!=len(matrix):raise ValueError('context evidence mismatch')
        selected_spec=result['selected_candidate_spec']
        retained_spec=None if selected_spec is None else {**_take(selected_spec,('rule','engine_version','experimental_only','saved_version_id')),'parameters_digest':content_digest(selected_spec['parameters'])}
        settings=dict(m['selection_config']);settings.setdefault('diagnostics',None)
        from app.strategy_lab.advanced_contract import _timestamp
        for k in ('requested_start','requested_end'):
            if settings[k] is not None:settings[k]=_timestamp(settings[k]).isoformat()
        diagnostic=result.get('diagnostics_oos')
        diagnostics=None if diagnostic is None else {'metrics':_take(diagnostic['metrics'],('periods_per_year_declared','risk_free_period_return','benchmark_instrument','benchmark_basis','equity_basis','sample_returns','same_window_equity_return_pct','benchmark_return_pct','sharpe','sortino','cagr_pct','reasons')),'execution_shocks':[{**_take(x,('scenario','status','reason')),'report':_metrics(x['report'])} for x in diagnostic['execution_shocks']]}
        compact_scope={'streams':scope['streams'],'primary':scope['primary'],'simulation_digest':content_digest(scope['simulation']),'leg_policy_digest':content_digest(scope['leg_policy']),'portfolio_policy_digest':content_digest(scope['portfolio_policy'])}
        doc.update(original_report_digest=result['result_hash'],original_manifest_digest=m['manifest_hash'],source_evidence_digest=m['source_evidence_digest'],scope_digest=content_digest(compact_scope),scope=compact_scope,selection_settings=settings,selected_candidate_id=result['selected_candidate_id'],selected_candidate_spec=retained_spec,candidates=result['candidate_ranking'],context_rows=contexts,oos_opened=result['oos'] is not None,oos_window=result['oos_window'] if result['oos'] is not None else None,oos_metrics=_metrics(result['oos']),model=None,train_metrics=None,validation_metrics=None,context_suggestion=None,activation_blockers=[],diagnostics_oos=diagnostics)
    else:
        expected='server_generated_synthetic_fixture' if source_kind=='synthetic' else 'caller_supplied_retrospective';same_source=m['source']['kind']==expected
        if m['version_id']!=version.version_id or m['version_hash']!=version.content_hash:raise ValueError('computed model version differs')
        model=result['model']
        # Model produced exclusively by the immutable score-only offline engine;
        # the complete coefficient metadata permits independent hash verification.
        if model is not None and content_digest({k:v for k,v in model.items() if k!='model_digest'})!=model.get('model_digest'):raise ValueError('computed model digest differs')
        if result.get('promotion_eligible') is not False or result.get('real_inference_enabled') is not False:raise ValueError('offline-only result required')
        scope={'research_spec_hash':m['research_spec_hash'],'settings_digest':content_digest(m['settings'])}
        doc.update(original_report_digest=result['report_digest'],original_manifest_digest=content_digest(m),source_evidence_digest=result['original_snapshot_hash'],scope_digest=content_digest(scope),scope=scope,selection_settings=m['settings'],selected_candidate_id=None,selected_candidate_spec=None,candidates=[],context_rows=[],oos_opened=result['oos_opened'],oos_window=_take(result['oos'],('start_ns','cutoff_ns')),oos_metrics=_phase(result['oos']),train_metrics=_phase(result['train']),validation_metrics=_phase(result['validation']),model=model,context_suggestion=result['context_suggestion'],activation_blockers=result['activation_blockers'],diagnostics_oos=None)
    if not same_source:raise ValueError('source retention policy differs')
    doc=result_payload(doc)
    if not validate_shape(doc,SHAPES[kind]) or not doc['symbols'] or len(canonical_json(doc).encode())>MAX_REPORT_BYTES:raise ValueError('derived storage cap exceeded')
    return doc

# Exact compact JSON shapes mirrored into the normal migration. No arbitrary
# nested maps or arbitrary arrays enter retained history; user-authored specs
# are represented by digests/typed parameter metadata, never opaque JSON.
def N(x):return ['nullable',x]
def A(x,cap):return ['array',x,cap]
def C(x):return ['const',x]
def fields(keys,kind):return {k:kind for k in keys.split()}
DEC=N('decimal');TXT=N('text');HASH=N('hash')
WINDOW={**fields('start end_exclusive first_close last_close','instant'),'expected_decisions':'integer'}
MODEL_CONTEXT={**fields('market timezone session regime','short_text'),'month':'integer'}
STUDY_CONTEXT={'market':'token','month_utc':N('integer'),'session_utc_open_hour':N('integer'),'regime':'token'}
SOURCE_SYNTH={'kind':C('server_generated_synthetic_fixture'),'description':'text','rights':C('local_fixture_only'),'availability':C('synthetic_assumption'),'provider_verified':C(False)}
SOURCE_CALLER={'kind':C('caller_supplied_retrospective'),'description':'text','calendar':'token','delay_ns':'ns','rights':C('caller_assertion_not_verified'),'availability':C('caller_declared_retrospective_assumption'),'provider_verified':C(False)}
MODEL={**fields('strategy_id version_id','id'),**fields('version_hash config_fingerprint training_evidence_digest fit_training_digest model_digest','hash'),**fields('model_schema engine_version target feature algorithm','token'),'source_scope':['one',SOURCE_SYNTH,SOURCE_CALLER],'completed_through_ns':'ns','context':N(MODEL_CONTEXT),**fields('slope_scaled intercept base_threshold benchmark_probability adaptive_threshold train_threshold_acceptance_rate target_acceptance threshold_learning_rate threshold_min threshold_max','decimal'),**fields('iterations training_sample_count','integer')}
STATS={**fields('sample_count positive_count negative_or_flat_count','integer'),**fields('prevalence mean_scaled_score','decimal')}
THRES={'threshold':'decimal',**fields('label_count accepted_count','integer'),'mean_hypothetical_net_return':DEC,'net_return_insufficient_sample':'boolean'}
PHASE={**fields('expected context_matched labeled missing_count','integer'),**fields('start_ns cutoff_ns','ns'),'evidence_digest':'hash','status':N('token'),'reasons':N(A('token',16)),'statistics':N(STATS),**fields('brier benchmark_brier calibration_bias score_shift class_shift',DEC),'threshold_diagnostics':N({'base':THRES,'adaptive':THRES})}
METRICS={'window':WINDOW,'status':'token','reasons':A('token',16),'currency':'currency',**fields('completed_cycles wins losses flat_cycles ambiguous_intrabar_count','integer'),**fields('win_rate_pct closed_cycle_net_pnl realized_net_pnl fees initial_cash final_cash final_equity max_drawdown_pct return_pct score_net_return_minus_drawdown_pct profit_factor expectancy_cash sharpe sortino cagr benchmark_return_pct',DEC),'undefined_metrics_reason':'text','decision_counts':fields('pass fail unknown missing expected','integer')}
PERIODIC={**fields('periods_per_year_declared sample_returns','integer'),'risk_free_period_return':'decimal','benchmark_instrument':'token','benchmark_basis':'text','equity_basis':'text',**fields('same_window_equity_return_pct benchmark_return_pct sharpe sortino cagr_pct',DEC),'reasons':A('token',16)}
DIAGNOSTICS={'metrics':PERIODIC,'execution_shocks':A({'scenario':'token','status':'token','reason':N('token'),'report':N(METRICS)},2)}
PARAMETER={**fields('stage_index filter_index','integer'),'value':'decimal','unit':'token'}
CANDIDATE={'candidate_id':'id','candidate_hash':'hash','kind':'token','parameter':N(PARAMETER),'eligible':'boolean','validation_score':DEC,'training_score':DEC}
CONTEXT_ROW={'candidate_id':'id','candidate_hash':'hash','context':STUDY_CONTEXT,'available_at':'instant','closed_cycles':'integer','status':'token','net_cash':DEC,'validation_window':WINDOW,'validation_score':DEC}
STREAM={**fields('id symbol mic feed bar_mode','token'),'currency':'currency','interval_seconds':'integer'}
ADV_SCOPE={'streams':A(STREAM,8),'primary':'token',**fields('simulation_digest leg_policy_digest portfolio_policy_digest','hash')}
MODEL_SCOPE=fields('research_spec_hash settings_digest','hash')
ADV_SETTINGS={'requested_start':N('instant'),'requested_end':N('instant'),'split':{'mode':'token',**fields('train_bars validation_bars oos_bars fold_count gap_bars min_closed_trades','integer')},'optimizer':N({'mode':'token',**fields('stage_index filter_index sample_count','integer'),**fields('minimum maximum step','decimal')}),'seed':'integer','bootstrap_block':'integer','bootstrap_reps':'integer','ablation':N(fields('stage_index filter_index','integer')),'diagnostics':N({'periods_per_year':'integer','adverse_open_gap_bps':'decimal','delay_expected_opens':'integer'})}
MODEL_SETTINGS={**fields('train_count validation_count oos_count gap_count min_validation min_oos','integer'),**fields('max_score_shift max_class_shift max_calibration_bias','decimal'),'context':N(MODEL_CONTEXT)}
COMMON={'schema':C(SCHEMA),'source_kind':['one',C('synthetic'),C('caller_declared_retrospective')],'source_rights':['one',C('local_synthetic_explicit_retention'),C('explicit_caller_retention_assertion_not_independently_verified')],'strategy_id':'id','version_id':'id','version_hash':'hash','symbols':A('symbol',8),'simulation_only':C(True),**{k:C(False) for k in ('as_observed','provider_verified','calendar_verified','promotion_performed','raw_retained')},'status':'token','selection_digest':HASH,'lifetime_holdout_freshness':C('not_verified'),'retention_scope':C('compact_derived_aggregates_spec_digests_and_offline_model_only'),**fields('original_report_digest original_manifest_digest scope_digest','hash'),'source_evidence_digest':HASH,'oos_opened':'boolean'}
SHAPES={
 'chronological_study':{**COMMON,'kind':C('chronological_study'),'scope':ADV_SCOPE,'selection_settings':ADV_SETTINGS,'selected_candidate_id':N('id'),'selected_candidate_spec':N({'rule':'token','engine_version':'token','experimental_only':C(True),'saved_version_id':N('id'),'parameters_digest':'hash'}),'candidates':A(CANDIDATE,8),'context_rows':A(CONTEXT_ROW,24),'oos_window':N(WINDOW),'oos_metrics':N(METRICS),'model':C(None),'train_metrics':C(None),'validation_metrics':C(None),'context_suggestion':C(None),'activation_blockers':C([]),'diagnostics_oos':N(DIAGNOSTICS)},
 'offline_model':{**COMMON,'kind':C('offline_model'),'scope':MODEL_SCOPE,'selection_settings':MODEL_SETTINGS,'selected_candidate_id':C(None),'selected_candidate_spec':C(None),'candidates':C([]),'context_rows':C([]),'oos_window':N(fields('start_ns cutoff_ns','ns')),'oos_metrics':N(PHASE),'model':N(MODEL),'train_metrics':N(PHASE),'validation_metrics':N(PHASE),'context_suggestion':N({'context':MODEL_CONTEXT,'candidate_threshold':'decimal','model_digest':'hash','manual_review_only':C(True),'interpretation':'text'}),'activation_blockers':A('token',16),'diagnostics_oos':C(None)}
}
def validate_shape(v,s):
    import re
    if type(s) is dict:
        return type(v) is dict and v.keys()==s.keys() and all(validate_shape(v[k],t) for k,t in s.items())
    if type(s) is list:
        if s[0]=='const':return canonical_json(v)==canonical_json(s[1])
        if s[0]=='nullable':return v is None or validate_shape(v,s[1])
        if s[0]=='array':return type(v) is list and len(v)<=s[2] and all(validate_shape(x,s[1]) for x in v)
        if s[0]=='one':return any(validate_shape(v,x) for x in s[1:])
        return False
    if s=='boolean':return type(v) is bool
    if s=='integer':return type(v) is int and 0<=v<=4294967295
    if type(v) is not str:return False
    patterns={'id':r'(?:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|ephemeral:[0-9a-f]{32})','hash':r'[0-9a-f]{64}','symbol':r'[A-Z0-9][A-Z0-9._:/-]{0,31}','token':r'[A-Za-z0-9][A-Za-z0-9._:/-]{0,255}','currency':r'[A-Z]{3}','ns':r'[0-9]{1,21}','instant':r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|[+-][0-9]{2}:[0-9]{2})','decimal':r'-?[0-9]{1,129}(?:\.[0-9]{1,128})?'}
    if s in ('text','short_text'):return 1<=len(v)<=(64 if s=='short_text' else 256) and not any(ord(c)<32 or ord(c)==127 for c in v)
    return s in patterns and re.fullmatch(patterns[s],v) is not None
