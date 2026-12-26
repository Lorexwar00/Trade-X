"""Bounded, owner-requested synthetic condition preview. No persistence or data fetch."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D
from app.strategy_lab.core import Bar, Rule
from app.strategy_lab.filter_pipeline import evaluate_pipeline
from app.strategy_lab.filter_pipeline_version import parse_version_parameters
from app.strategy_lab.persistence import build_version, content_digest, result_payload
from app.strategy_lab.strategy_catalog import lint_version_document


def preview_document(spec: dict) -> dict:
    lint=lint_version_document(spec)
    if not lint['valid']:return {**lint,'persisted':False}
    if lint['rule']==Rule.SESSION_ORB.value:
        from app.strategy_lab.session_orb import preview_synthetic
        return {**preview_synthetic(lint['normalized_parameters']),'semantic_hash':lint['semantic_hash']}
    if lint['rule']==Rule.FILTER_PIPELINE_V2.value:
        from app.strategy_lab.advanced_contract import preview_synthetic
        return {**preview_synthetic(lint['normalized_parameters']),'semantic_hash':lint['semantic_hash']}
    if lint['rule']!=Rule.FILTER_PIPELINE_V1.value:
        return {'valid':False,'errors':[{'path':'rule','code':'wrong_family','message':'La prova filtro richiede una pipeline.'}],'persisted':False}
    version=build_version('synthetic-preview',1,spec,version_id='synthetic-preview',created_at=datetime(2026,1,1,tzinfo=timezone.utc))
    pipeline,_=parse_version_parameters(dict(version.parameters))
    # Fixed independent hypothetical path, no provider/local market data.
    start=datetime(2026,1,1,tzinfo=timezone.utc);step=timedelta(seconds=pipeline.interval_seconds)
    count=max(f.period for s in pipeline.stages for f in s.filters)+3
    rows=[]
    for i in range(count):
        a=start+i*step;b=a+step;price=D(100)+D(i)/D(10)
        rows.append(Bar(pipeline.symbol,a,b,b,price,price+D('0.2'),price-D('0.2'),price,100+i))
    cutoff=rows[-1].bar_end
    trace=evaluate_pipeline(pipeline,rows,as_of=cutoff,expected_bar_end=cutoff)
    # Also expose an intentionally incomplete cutoff to show the honest UNKNOWN path.
    unavailable=evaluate_pipeline(pipeline,rows[:-1],as_of=cutoff,expected_bar_end=cutoff)
    return {'valid':True,'persisted':False,'simulation_only':True,'synthetic':True,'data_readiness':'synthetic_only',
            'source':'deterministic_synthetic_builder_v1','semantic_hash':lint['semantic_hash'],
            'trace':result_payload(trace),'unavailable_trace':result_payload(unavailable),
            'chart':[{'at':r.bar_end.isoformat(),'close':str(r.close)} for r in rows[-32:]],
            'fixture_hash':content_digest({'source':'deterministic_synthetic_builder_v1','symbol':pipeline.symbol,'interval':pipeline.interval_seconds,'bars':rows})}
