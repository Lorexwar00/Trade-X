"""NQ ORB hypothesis controls and private no-persistence route."""
from copy import deepcopy
from datetime import date,datetime,timedelta,timezone
from decimal import Decimal as D
import json
from unittest import TestCase
from unittest.mock import patch
from uuid import UUID
from app.auth_boundary import AuthenticatedPrincipal
from app.main import app,api
from app.strategy_lab.core import Rule
from test_strategy_lab_core import evaluate_last
from app.strategy_lab.persistence import build_version,version_spec,version_from_record,evaluate_backtest
from app.strategy_lab.session_orb import DEFAULTS,ENGINE,RULE,parse_parameters,preview_manual,preview_synthetic
from app.strategy_lab.builder_preview import preview_document
from app.strategy_lab.strategy_catalog import lint_version_document
from app.database import StoreNotFound
from asgi_harness import request,response_json

DAY=date(2026,1,6)
OWNER=UUID('11111111-1111-4111-8111-111111111111')
STRATEGY=UUID('22222222-2222-4222-8222-222222222222')
VERSION=UUID('33333333-3333-4333-8333-333333333333')
PRINCIPAL=AuthenticatedPrincipal(OWNER,b'x'*32)
PATH=f'/api/v1/me/strategies/{STRATEGY}/session-orb-preview'
SPEC={'rule':RULE,'parameters':DEFAULTS,'engine_version':ENGINE}

def fixture(day=DAY,parameters=DEFAULTS,n=32):
    config=parse_parameters(parameters);a,z=config.bounds(day);step=timedelta(minutes=config.bar_minutes)
    contract='NQ-TEST-CONTRACT';rows=[]
    for i in range(n):
        t=a+i*step
        # Six range bars have high 101, close 100. At 09:05 first post-range
        # close equals high, no trigger. At 09:10 next bar strictly exceeds high.
        # Entry open differs from signal close, exit open differs from held closes.
        op,hi,lo,cl=(D(100),D(101),D(99),D(100)) if t<z else (D(102),D(103),D(101),D(102))
        if t==z:op,hi,lo,cl=map(D,(100,102,99,101))
        if t==z+step:op,hi,lo,cl=map(D,(101,103,100,102))
        if t==z+2*step:op,hi,lo,cl=map(D,(104,105,101,102))
        if t==z+7*step:op,hi,lo,cl=map(D,(106,107,101,102))
        rows.append(dict(symbol=contract,start=t.isoformat(),end=(t+step).isoformat(),available_at=(t+step).isoformat(),open=str(op),high=str(hi),low=str(lo),close=str(cl)))
    end=a+n*step
    return {'source_kind':'caller_declared_retrospective','source_description':'SYNTHETIC TEST FIXTURE ONLY','rights_asserted':True,'as_of':end.isoformat(),'instrument':{'root_symbol':parameters['symbol'],'contract_symbol':contract,'currency':'USD','tick_size':'0.25','quantity':'1','point_value':'20','rollover':'single_contract_no_roll'},'sessions':[{'trading_date':day.isoformat(),'open':a.isoformat(),'close':end.isoformat()}],'bars':rows}

def one(data,params=DEFAULTS):return preview_manual(params,data)['sessions'][0]

async def trusted_write(scope,receive,send):
    scope.setdefault('state',{})['tx_csrf_verified']=True
    await app(scope,receive,send)

def stored():
    v=build_version(str(STRATEGY),1,SPEC,version_id=str(VERSION),created_at=datetime(2026,1,1,tzinfo=timezone.utc))
    return v,{'strategy_id':STRATEGY,'version_id':VERSION,'version_number':1,'created_at':v.created_at,'spec':version_spec(v),'content_hash':v.content_hash}

def post(payload,*,trusted=True,principal=PRINCIPAL,path=PATH):
    return request(trusted_write if trusted else app,'POST',path,principal=principal,headers={'content-type':'application/json'},body=json.dumps(payload).encode())

class RecurringOrbTests(TestCase):
    def test_strict_high_six_bars_next_open_no_signal_close_and_exact_five_bars(self):
        data=fixture();s=one(data);t=s['trades'][0]
        self.assertEqual((s['range_high'],s['range_low']),('101','99'))
        self.assertEqual(s['entries'],1);self.assertEqual(len(s['trades']),1)
        self.assertEqual(t['signal_close_at'],'2026-01-06T15:10:00+00:00')
        self.assertEqual(t['signal_close'],'102');self.assertEqual(t['entry']['price'],'104')
        self.assertEqual(t['entry']['at'],t['signal_close_at'])
        self.assertGreater(t['entry']['evidence_available_at'],t['entry']['at'])
        self.assertEqual(t['held_complete_bars'],5);self.assertEqual(t['exit']['price'],'106')
        self.assertEqual(t['exit']['at'],'2026-01-06T15:35:00+00:00')
        self.assertEqual(t['gross_price_points'],'2')
        result=preview_manual(DEFAULTS,data)
        for key in ('persisted','order_execution','net_pnl_available','costs_modeled','stop_targets_modeled','provider_verified','calendar_verified','rollover_performed'):self.assertIs(result[key],False)
        self.assertNotIn('bars',result)
    def test_dst_local_range_winter_summer_and_ambiguous_window(self):
        winter=one(fixture());summer=one(fixture(date(2026,7,6)))
        self.assertEqual(winter['range_start'],'2026-01-06T14:30:00+00:00')
        self.assertEqual(summer['range_start'],'2026-07-06T13:30:00+00:00')
        p={**DEFAULTS,'range_start':'01:00','range_end':'01:30'}
        with self.assertRaisesRegex(ValueError,'ambiguous'):parse_parameters(p).bounds(date(2026,11,1))
        p={**DEFAULTS,'range_start':'02:00','range_end':'02:30'}
        with self.assertRaisesRegex(ValueError,'nonexistent'):parse_parameters(p).bounds(date(2026,3,8))
    def test_missing_late_range_and_earlier_decision_cannot_skip_to_later_signal(self):
        for index,reason in [(3,'range_bar_missing_or_late'),(6,'decision_bar_missing_or_late')]:
            data=fixture();data['bars'].pop(index);s=one(data)
            self.assertEqual((s['entries'],s['reason']),(0,reason))
        data=fixture();data['bars'][2]['available_at']='2026-01-06T15:00:01Z';self.assertEqual(one(data)['reason'],'range_bar_missing_or_late')
        data=fixture();data['bars'][6]['available_at']='2026-01-06T15:05:01Z';self.assertEqual(one(data)['reason'],'decision_bar_missing_or_late')
    def test_cutoff_no_unobserved_open_no_fabricated_exit(self):
        data=fixture();data['as_of']='2026-01-06T15:10:00Z';s=one(data)
        self.assertEqual(s['entries'],0);self.assertIsNone(s['trades'][0]['entry']);self.assertEqual(s['reason'],'next_entry_open_missing_or_unavailable')
        data=fixture();data['as_of']='2026-01-06T15:30:00Z';s=one(data)
        self.assertEqual(s['entries'],1);self.assertIsNone(s['trades'][0]['exit']);self.assertEqual(s['reason'],'holding_bar_missing_or_late')
        data=fixture();data['bars'].pop(10);s=one(data)
        self.assertEqual(s['reason'],'holding_bar_missing_or_late');self.assertIsNone(s['trades'][0]['exit'])
    def test_session_end_no_forced_close_or_overnight_fill(self):
        s=one(fixture(n=13));self.assertEqual(s['reason'],'timed_exit_next_open_outside_session');self.assertIsNone(s['trades'][0]['exit'])
        s=one(fixture(n=8));self.assertEqual(s['reason'],'entry_outside_declared_session');self.assertEqual(s['entries'],0)
    def test_limit_two_no_same_exit_bar_reentry_and_next_day_reset(self):
        p={**DEFAULTS,'max_entries_per_day':'2'};data=fixture(parameters=p);s=one(data,p)
        self.assertEqual(s['entries'],2);self.assertEqual(len(s['trades']),2)
        first,second=s['trades'];self.assertGreater(datetime.fromisoformat(second['signal_close_at']),datetime.fromisoformat(first['exit']['at'])+timedelta(minutes=5))
        data=fixture();next_day=fixture(date(2026,1,7));data['sessions']+=next_day['sessions'];data['bars']+=next_day['bars'];data['as_of']=next_day['as_of']
        result=preview_manual(DEFAULTS,data)
        self.assertEqual([x['entries'] for x in result['sessions']],[1,1])
    def test_schema_rights_symbol_tick_schedule_and_bound_parameters(self):
        for k,value in [('symbol',''),('timezone','invalid/zone'),('range_end','08:34'),('max_entries_per_day','0'),('max_entries_per_day','5'),('exit_after_bars','65'),('direction','short')]:
            self.assertRaises(ValueError,parse_parameters,{**DEFAULTS,k:value})
        for mutate in [lambda d:d.update(rights_asserted=False),lambda d:d['instrument'].update(contract_symbol='NQ'),lambda d:d['instrument'].update(rollover='automatic'),lambda d:d['bars'][0].update(symbol='WRONG'),lambda d:d['bars'][0].update(high='101.01'),lambda d:d['bars'][0].update(volume=1),lambda d:d['bars'].append(d['bars'][0]),lambda d:d['sessions'].append(d['sessions'][0])]:
            data=fixture();mutate(data);self.assertRaises(ValueError,one,data)
    def test_immutable_version_synthetic_lint_legacy_excluded(self):
        lint=lint_version_document(SPEC);self.assertTrue(lint['valid']);self.assertEqual(lint['normalized_parameters'],DEFAULTS)
        v,row=stored();self.assertIs(v.rule,Rule.SESSION_ORB)
        stored_row={**row,'version_spec':row['spec']};self.assertEqual(version_from_record(stored_row).content_hash,v.content_hash)
        bad=deepcopy(stored_row);bad['version_spec']['parameters']['exit_after_bars']='6'
        self.assertRaises(ValueError,version_from_record,bad)
        self.assertFalse(lint_version_document({**SPEC,'engine_version':'engine-v1'})['valid'])
        synthetic=preview_document(SPEC);self.assertTrue(synthetic['synthetic']);self.assertEqual(synthetic['sessions'][0]['entries'],1)
        self.assertFalse(preview_synthetic(DEFAULTS)['provider_verified'])
        self.assertRaises(ValueError,evaluate_backtest,v,{},[],{})
        self.assertRaises(ValueError,evaluate_last,Rule.SESSION_ORB,[])
    def test_synthetic_long_hold_respects_bounded_session_and_does_not_invent_exit(self):
        p={**DEFAULTS,'bar_minutes':'60','range_start':'08:00','range_end':'09:00','exit_after_bars':'64'}
        out=preview_synthetic(p);s=out['sessions'][0]
        self.assertTrue(out['synthetic']);self.assertEqual(s['entries'],1);self.assertEqual(s['status'],'unknown')
        self.assertEqual(s['reason'],'holding_crosses_declared_session_end');self.assertIsNone(s['trades'][0]['exit'])
        # Force the first fixture date to be ambiguous, then require actual
        # exact local bounds of a deterministic alternative.
        from app.strategy_lab.session_orb import SessionOrb
        original=SessionOrb.bounds
        def bounded(self,day):
            if day==date(2026,3,10):raise ValueError('ambiguous synthetic local date')
            return original(self,day)
        with patch.object(SessionOrb,'bounds',bounded):
            alt=preview_synthetic(DEFAULTS)['sessions'][0]
        self.assertEqual(alt['trading_date'],'2026-01-06')
        self.assertEqual(alt['range_start'],'2026-01-06T14:30:00+00:00')
        self.assertEqual(alt['range_end'],'2026-01-06T15:00:00+00:00')
    def test_scanner_explicit_exclusion(self):
        from app.strategy_lab.screening import ScreenFilters,synthetic_screen
        v,_=stored()
        # Empty search, explicit not a candidate and not generic evaluation.
        filters=ScreenFilters((),(),(),'',False,0,None,None,None,None,None,1440)
        out=synthetic_screen([v],filters,as_of=datetime(2026,1,7,tzinfo=timezone.utc))
        self.assertGreater(len(out['rows']),0)
        self.assertTrue(all(x['outcome']=='excluded' and x['reason']=='dedicated_session_orb_preview_not_scanner' for x in out['rows']))
        self.assertEqual(out['counts']['candidate'],0)
    def test_create_and_append_api_real_version_boundary(self):
        from uuid import uuid5
        root='/api/v1/me/strategies'
        key='orb-version-fixture-0001';strategy_id=uuid5(OWNER,'strategy:'+key)
        summary={'id':strategy_id,'name':'NQ ORB','revision':1,'active_version_id':None,'archived_at':None}
        payload={'name':'NQ ORB','version':SPEC,'response_mode':'summary'}
        def submit(path,body,idem):
            return request(trusted_write,'POST',path,principal=PRINCIPAL,headers={'content-type':'application/json','idempotency-key':idem},body=json.dumps(body).encode())
        with patch('app.main.load_strategy_detail',side_effect=[None,summary]),patch('app.main.save_strategy',return_value={'replayed':False}) as save:
            status,_,raw=submit(root,payload,key);self.assertEqual(status,201,raw)
            args=save.call_args.args;self.assertEqual(args[0],PRINCIPAL);self.assertEqual(args[1],strategy_id);self.assertEqual(args[5]['parameters'],DEFAULTS);self.assertEqual(args[5]['content_hash'],args[6]);old=deepcopy(args[5])
        updated={**summary,'revision':2}
        with patch('app.main.load_strategy_detail',side_effect=[summary,updated]),patch('app.main.load_strategy_version_detail',return_value=None),patch('app.main.load_strategy_versions',return_value=([{'version_number':1}],False)),patch('app.main.save_strategy_version',return_value={'replayed':False}) as save:
            v2={**SPEC,'parameters':{**DEFAULTS,'exit_after_bars':'6'}}
            status,_,raw=submit(root+'/'+str(strategy_id)+'/versions',{**payload,'version':v2,'expected_revision':1},'orb-version-fixture-0002');self.assertEqual(status,201,raw)
            args=save.call_args.args;self.assertEqual(args[5],2);self.assertEqual(args[7]['parameters']['exit_after_bars'],'6');self.assertNotEqual(args[8],old['content_hash']);self.assertEqual(old['parameters'],DEFAULTS)
    def test_owner_csrf_saved_version_no_persistence_archive_and_private_route(self):
        v,row=stored();payload={'version_id':str(VERSION),'dataset':fixture()}
        self.assertEqual(post(payload,principal=None)[0],401)
        self.assertEqual(post(payload,trusted=False)[0],503)
        self.assertNotIn('/api/v1/me/strategies/{strategy_id}/session-orb-preview',api.openapi()['paths'])
        with patch('app.main.load_strategy_detail',return_value={'id':STRATEGY,'archived_at':None}) as detail,patch('app.main.load_strategy_version_detail',return_value=row) as version,patch('app.main.save_strategy_run') as write:
            status,headers,raw=post(payload);self.assertEqual(status,200,raw)
            self.assertEqual(headers['cache-control'],'no-store');result=response_json(raw)
            self.assertEqual(result['version_hash'],v.content_hash);self.assertEqual(result['version_id'],str(VERSION));self.assertFalse(result['persisted']);write.assert_not_called()
            detail.assert_called_once_with(PRINCIPAL,STRATEGY);version.assert_called_once_with(PRINCIPAL,STRATEGY,VERSION)
            self.assertEqual(post({**payload,'owner_id':str(OWNER)})[0],400)
            detail.return_value={'id':STRATEGY,'archived_at':'2026-01-01T00:00:00Z'};self.assertEqual(post(payload)[0],409)
            detail.return_value=None;self.assertEqual(post(payload)[0],404)
            detail.return_value={'id':STRATEGY,'archived_at':None};version.return_value={**row,'version_id':OWNER};self.assertEqual(post(payload)[0],503)
