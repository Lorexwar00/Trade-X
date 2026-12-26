"""Prior-only descriptive ranking of immutable saved versions.

This never uses OOS scores, ephemeral candidates, or automatic promotions.
Report timestamps are actual storage times, not backdated simulation dates.
"""
from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID
import re
from .advanced_contract import _timestamp
from .persistence import result_payload


def rank_request(body,now):
    if type(body) is not dict or set(body)!={'version_ids','scope_digest','source_kind','context','decision_at','min_closed_cycles','min_matched_windows'}:
        raise ValueError('rank request')
    ids=body['version_ids'];scope=body['scope_digest'];source=body['source_kind'];ctx=body['context'];cut=_timestamp(body['decision_at'])
    if type(ids) is not list or not 2<=len(ids)<=8 or any(type(x) is not str or str(UUID(x))!=x for x in ids) or len(set(ids))!=len(ids) or type(scope) is not str or not re.fullmatch('[0-9a-f]{64}',scope) or source not in ('synthetic','caller_declared_retrospective') or cut>now:
        raise ValueError('rank scope')
    if type(ctx) is not dict or set(ctx)!={'market','month_utc','session_utc_open_hour','regime'} or type(ctx['market']) is not str or not re.fullmatch('(?:[A-Z0-9]{4}|SYNTHETIC)',ctx['market']) or type(ctx['month_utc']) is not int or not 1<=ctx['month_utc']<=12 or type(ctx['session_utc_open_hour']) is not int or not 0<=ctx['session_utc_open_hour']<=23 or ctx['regime'] not in ('trend_up','trend_down','range'):
        raise ValueError('known context required')
    for key,lo,hi in [('min_closed_cycles',1,10000),('min_matched_windows',2,64)]:
        if type(body[key]) is not int or not lo<=body[key]<=hi:raise ValueError('rank minimum')
    return sorted(ids),scope,source,ctx,cut,body['min_closed_cycles'],body['min_matched_windows']


def rank_history(records,versions,scope,source,ctx,cut,min_cycles,min_windows):
    """Records have passed canonical stored-shape and digest verification.

    Compare identical validation windows of all requested saved versions in
    one report, by actual record availability. Oldest eligible evidence wins;
    overlapping intervals are skipped wholesale (not treated as independent).
    """
    if len(records)>64:raise ValueError('history bound')
    ids=sorted(versions);selected=[];skipped={'overlap':0,'unmatched':0,'unavailable_or_scope':0}
    for rec in sorted(records,key=lambda r:(_timestamp(r['recorded_at']),r['id'])):
        s=rec['summary'];record_time=_timestamp(rec['recorded_at'])
        if s['kind']!='chronological_study' or s['scope_digest']!=scope or s['source_kind']!=source or record_time>=cut or rec.get('retention',{}).get('state')!='visible':
            skipped['unavailable_or_scope']+=1;continue
        candidates={r['candidate_id']:r['candidate_hash'] for r in s['candidates'] if r['kind']=='saved_version'}
        if any(candidates.get(i)!=versions[i] for i in ids):skipped['unmatched']+=1;continue
        groups={};invalid=set()
        for row in s['context_rows']:
            if row['candidate_id'] not in versions or row['context']!=ctx:continue
            window=row['validation_window'];start=_timestamp(window['start']);end=_timestamp(window['end_exclusive']);available=_timestamp(row['available_at']);key=(start,end)
            if not start<end<=available<=record_time<cut or row['candidate_hash']!=versions[row['candidate_id']] or row['status']!='eligible' or row['validation_score'] is None:
                invalid.add(key);continue
            found=groups.setdefault(key,{})
            if row['candidate_id'] in found:invalid.add(key)
            found[row['candidate_id']]=row
        for (start,end),match in sorted(groups.items()):
            if (start,end) in invalid or set(match)!=set(ids) or any(row['validation_window']!=match[ids[0]]['validation_window'] for row in match.values()):skipped['unmatched']+=1;continue
            if any(start<x[1] and x[0]<end for x in selected):skipped['overlap']+=1;continue
            selected.append((start,end,rec,match))
    # No cherry picking by score, no independence or confidence claim.
    matrix=[]
    for i in ids:
        n=sum(x[3][i]['closed_cycles'] for x in selected)
        score=sum((Decimal(x[3][i]['validation_score']) for x in selected),Decimal(0))/len(selected) if len(selected)>=min_windows and n>=min_cycles else None
        matrix.append({'version_id':i,'version_hash':versions[i],'closed_cycles':n,'matched_windows':len(selected),'mean_validation_score':score})
    # All selected versions must meet identical sample qualification rules.
    complete=all(x['mean_validation_score'] is not None for x in matrix)
    winner=min(matrix,key=lambda x:(-x['mean_validation_score'],x['version_id']))['version_id'] if complete else None
    return result_payload({'schema':'prior-context-history-rank-v1','context':ctx,'scope_digest':scope,'source_kind':source,'as_of':cut,'status':'prior_context_diagnostic' if complete else 'INCONCLUSIVE','suggested_version_id':winner,'matched_windows':[{'record_id':r['id'],'summary_digest':r['summary_digest'],'recorded_at':r['recorded_at'],'start':a,'end_exclusive':b} for a,b,r,_ in selected],'matrix':matrix,'excluded':skipped,'minimum_closed_cycles':min_cycles,'minimum_matched_windows':min_windows,'simulation_only':True,'provider_verified':False,'calendar_verified':False,'persisted':False,'promotion_performed':False,'oos_used':False,'independent_samples_verified':False,'interpretation':'Equal-window mean validation return-minus-drawdown score; only prior retained matching versions and disjoint whole windows. Data/source/calendar declarations not verified; no prediction or auto-promotion.'})
