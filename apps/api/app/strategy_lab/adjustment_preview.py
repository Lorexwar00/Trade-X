"""Caller-declared, non-persisting corporate action/FX research transforms.

No real registry, provider entitlement, calendar truth, order or accounting
effect. Never feed adjusted prices into execution. Exact UTC availability
and source-bound declared completeness are mandatory; raw values untouched.
"""
from __future__ import annotations
from datetime import timedelta
from decimal import Decimal as D,localcontext
from app.strategy_lab.advanced_contract import _timestamp
from app.strategy_lab.filter_pipeline import _shape,_parse_decimal,_decimal_text
from app.strategy_lab.core import _decimal_context
from app.strategy_lab.persistence import content_digest
import re

MAX_ACTIONS=64;MAX_FX=128
def token(v,n=64):
    if type(v) is not str or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9.:_/-]{0,'+str(n-1)+'}',v):raise ValueError('invalid declared instrument/source identity')
    return v
def currency(v):
    if type(v) is not str or not re.fullmatch('[A-Z]{3}',v):raise ValueError('invalid currency')
    return v
def pos(v):
    d=_parse_decimal(v)
    if d<=0:raise ValueError('positive decimal required')
    return d
def rows(v,maxn):
    if type(v) is not list or len(v)>maxn:raise ValueError('bounded declared rows required')
    return v

def select_fx(raw,base,quote,*,cut,max_age_seconds):
    """Only direct exact pair, eligible event AND availability, stale/conflict unknown."""
    if type(max_age_seconds) is not int or not 1<=max_age_seconds<=604800:raise ValueError('FX age bound')
    if base==quote:
        if raw:raise ValueError('same-currency identity conversion has no FX input')
        return D(1),None,{'method':'same_currency_identity','rate':'1'}
    records=[]
    for item in rows(raw,MAX_FX):
        x=_shape(item,{'source_id','base','quote','event_at','available_at','rate'},'direct FX observation')
        if currency(x['base'])!=base or currency(x['quote'])!=quote:raise ValueError('explicit direct pair only')
        event,available=_timestamp(x['event_at']),_timestamp(x['available_at'])
        if available<event:raise ValueError('FX availability before event')
        rate=pos(x['rate']);src=token(x['source_id'])
        if event<=cut and available<=cut:records.append((event,available,src,rate))
    if not records:return None,'fx_missing_at_cutoff',{'method':'direct_declared','rate':None}
    last=max(x[0] for x in records);eligible=[x for x in records if x[0]==last]
    if len(eligible)!=1:return None,'fx_conflicting_or_duplicate_event',{'method':'direct_declared','rate':None}
    event,available,src,rate=eligible[0];proof={'method':'direct_declared','rate':_decimal_text(rate),'source_id':src,'event_at':event.isoformat(),'available_at':available.isoformat()}
    if cut-event>timedelta(seconds=max_age_seconds):return None,'fx_stale_at_cutoff',proof
    return rate,None,proof

def preview(raw):
    d=_shape(raw,{'source_kind','source_description','rights_asserted','scope','raw_bar','cutoff','action_coverage','actions','target_currency','fx_max_age_seconds','fx'},'adjustment preview')
    if d['source_kind']!='caller_declared_retrospective' or d['rights_asserted'] is not True or type(d['source_description']) is not str or not 1<=len(d['source_description'].strip())<=256 or len(d['source_description'])>256 or any(ord(x)<32 for x in d['source_description']):raise ValueError('explicit caller-held rights and source description required')
    scope=_shape(d['scope'],{'instrument_id','mic','source_id','source_symbol','currency','tick','lot','binding_known_at','binding_valid_from','binding_valid_until'},'instrument scope and declared mapping')
    for key in ('instrument_id','mic','source_id','source_symbol'):token(scope[key])
    cur=currency(scope['currency']);target=currency(d['target_currency']);tick,lot=pos(scope['tick']),pos(scope['lot'])
    cut=_timestamp(d['cutoff']);known,begin=_timestamp(scope['binding_known_at']),_timestamp(scope['binding_valid_from']);until=None if scope['binding_valid_until'] is None else _timestamp(scope['binding_valid_until'])
    if until is not None and until<=begin:raise ValueError('invalid declared mapping interval')
    bar=_shape(d['raw_bar'],{'end','available_at','open','high','low','close','quantity'},'raw closed observation')
    end,avail=_timestamp(bar['end']),_timestamp(bar['available_at'])
    if not begin<=end or until is not None and end>=until or not end<=avail<=cut or known>cut:raise ValueError('raw bar not available/mapped at cutoff')
    prices={k:pos(bar[k]) for k in ('open','high','low','close')}
    if not prices['low']<=min(prices['open'],prices['close'])<=max(prices['open'],prices['close'])<=prices['high']:raise ValueError('invalid raw OHLC')
    q=None if bar['quantity'] is None else _parse_decimal(bar['quantity'])
    if q is not None and q<0:raise ValueError('negative quantity')
    cov=_shape(d['action_coverage'],{'start','through','complete_at','complete_declared'},'corporate action coverage assertion')
    start,through,coverage_at=map(_timestamp,(cov['start'],cov['through'],cov['complete_at']))
    if type(cov['complete_declared']) is not bool or not start<=through<=coverage_at:raise ValueError('invalid corporate action coverage chronology')
    visible=[]
    for row in rows(d['actions'],MAX_ACTIONS):
        a=_shape(row,{'id','kind','effective_at','known_at','split_ratio','cash_dividend','reference_close','reference_available_at'},'declared corporate action')
        identity=token(a['id']);effect,knowledge=_timestamp(a['effective_at']),_timestamp(a['known_at'])
        if a['kind']=='split':
            ratio=pos(a['split_ratio'])
            if ratio>D(1000) or ratio<D('0.001') or any(a[k] is not None for k in ('cash_dividend','reference_close','reference_available_at')):raise ValueError('invalid split ratio or extra fields')
            value={'ratio':_decimal_text(ratio)}
        elif a['kind']=='cash_dividend':
            cash,reference=pos(a['cash_dividend']),pos(a['reference_close']);ref_at=_timestamp(a['reference_available_at'])
            if cash>=reference or ref_at>=effect or a['split_ratio'] is not None:raise ValueError('dividend requires valid prior raw reference close and time')
            value={'cash':_decimal_text(cash),'reference_close':_decimal_text(reference),'reference_available_at':ref_at.isoformat()}
        elif a['kind']=='delist':
            if any(a[k] is not None for k in ('split_ratio','cash_dividend','reference_close','reference_available_at')):raise ValueError('delist has no price factor')
            value={}
        else:raise ValueError('unsupported corporate action')
        if knowledge<=cut and a['kind']=='delist' and effect<=end:raise ValueError('raw observation at or after known delisting')
        if knowledge<=cut and end<effect<=cut:
            if a['kind']=='cash_dividend' and ref_at>cut:raise ValueError('reference not available at cutoff')
            visible.append({'id':identity,'kind':a['kind'],'effective_at':effect.isoformat(),'known_at':knowledge.isoformat(),**value})
    visible.sort(key=lambda x:(x['effective_at'],x['id']))
    if len({x['id'] for x in visible})!=len(visible) or len({x['effective_at'] for x in visible})!=len(visible):raise ValueError('duplicate or ambiguous same-time action')
    with localcontext(_decimal_context()):
        if any(v%tick for v in prices.values()) or q is not None and q%lot:raise ValueError('raw price/quantity not on declared tick/lot')
        rate,fx_reason,fx_proof=select_fx(d['fx'],cur,target,cut=cut,max_age_seconds=d['fx_max_age_seconds'])
        reasons=[];split=D(1);dividend=D(1);delisted=False
        if not (cov['complete_declared'] and start<=end and through>=cut and coverage_at<=cut):reasons.append('corporate_action_coverage_missing_or_not_known')
        if any(_timestamp(x['known_at'])>coverage_at for x in visible):reasons.append('action_known_after_declared_completeness')
        if not reasons:
            for a in visible:
                if a['kind']=='split':split*=D(a['ratio'])
                elif a['kind']=='cash_dividend':dividend*=D(1)-D(a['cash'])/D(a['reference_close'])
                else:delisted=True
        raw_out={**{k:_decimal_text(v) for k,v in prices.items()},'quantity':None if q is None else _decimal_text(q),'end':end.isoformat(),'available_at':avail.isoformat()}
        adjusted=None if reasons else {'split_adjusted_ohlc':{k:_decimal_text(v/split) for k,v in prices.items()},'split_adjusted_quantity':None if q is None else _decimal_text(q*split),'dividend_adjusted_research_close':_decimal_text(prices['close']/split*dividend),'split_ratio_product':_decimal_text(split),'cash_dividend_reference_factor':_decimal_text(dividend)}
        converted=None if adjusted is None or rate is None else {'currency':target,'raw_close_equivalent':_decimal_text(prices['close']*rate),'research_close_equivalent':_decimal_text(prices['close']/split*dividend*rate)}
        if delisted:reasons.append('known_delisting_no_new_execution')
        if fx_reason:reasons.append(fx_reason)
    proof={'schema':'declared-adjustment-preview-v1','source_kind':d['source_kind'],'source_description':d['source_description'].strip(),'scope':scope,'raw':raw_out,'cutoff':cut.isoformat(),'action_coverage':cov,'visible_actions':visible,'target_currency':target,'fx_max_age_seconds':d['fx_max_age_seconds'],'fx':fx_proof}
    return {'schema':proof['schema'],'scope':scope,'raw':raw_out,'cutoff':cut.isoformat(),'visible_actions':visible,'adjusted':adjusted,'fx':fx_proof,'converted':converted,'reasons':reasons,'delisted':delisted,'evidence_digest':content_digest(proof),'rights_asserted':True,'provider_verified':False,'calendar_verified':False,'as_observed':False,'persisted':False,'execution_eligible':False,'simulation_only':True,'method':'split quantity/price adjustment and prior-reference cash dividend factor for research only; not portfolio cashflow or actual total return'}
