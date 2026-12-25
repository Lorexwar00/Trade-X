from __future__ import annotations
from copy import deepcopy
from dataclasses import replace
from datetime import date,datetime,time,timedelta,timezone
from decimal import Decimal as D
import json
from unittest import TestCase
from unittest.mock import patch

from app.main import app,_load_strategy_active_only
from app.database import StoreUnavailable,StoreRevisionConflict
from app.strategy_lab.data_contracts import fixture_calendar,WallSession,SymbolBinding,resolve_symbol,DatedAction,historical_split_factor,DeclaredFx,fx_rate
from app.strategy_lab.markets import INSTRUMENTS
from app.strategy_lab.source_rights import SourceScope,SourceGrant,GrantState,Right,Entitlement,RightsRegistry,authorize
from app.strategy_lab.resource_budget import WorkBudget,CacheScope,MetricKey,ScopedMetricCache
from app.strategy_lab.manual_import import dry_run,DryRunError
from app.strategy_lab.persistence import evaluate_backtest
from app.strategy_lab.quant_import import derive_provider_fixture_summary
from app.strategy_lab.provider_preview import provider_status,ProviderPreviewError,bounded_crypto_research_bundle,compatible_preview_kinds
from app.strategy_lab.quant_spec import parse_quant_spec,QUANT_PARAMETERS
from asgi_harness import request,response_json
from test_strategy_lab_filter_pipeline_bridge import version, OWNER,OTHER,PRINCIPAL,STRATEGY,VERSION,T0,bars_fixture,stored,trusted_write,PATH,HEADERS
from test_quant_import import source_fixture,provider_bundle,APPROVED

DUTC=lambda y,m,d,h=0,mi=0:datetime(y,m,d,h,mi,tzinfo=timezone.utc)


def payload():
    rows=[{'sym':b.symbol,'start':b.bar_start.isoformat(),'o':str(b.open),'h':str(b.high),'l':str(b.low),'c':str(b.close),'v':str(b.volume)} for b in bars_fixture()]
    return {'format':'json','rows':rows,'mapping':{'symbol':'sym','start':'start','open':'o','high':'h','low':'l','close':'c','volume':'v'},
            'source_timezone':'UTC','decimal_separator':'.','delimiter':',','source_kind':'caller_supplied_synthetic','source_description':'synthetic fixture',
            'rights_to_use_and_store_results':True,'calendar_source':'synthetic','sessions':[{'open':T0.isoformat(),'close':(T0+timedelta(minutes=30)).isoformat()}],
            'availability_delay_seconds':0,'retrieved_at':(T0+timedelta(minutes=30)).isoformat(),
            'evaluation_start':(T0+timedelta(minutes=5)).isoformat(),'evaluation_end':(T0+timedelta(minutes=30)).isoformat()}


class CalendarMappingTests(TestCase):
    def test_calendar_fixture_dst_holiday_special_and_overnight(self):
        before=fixture_calendar('XNAS',date(2026,3,6),date(2026,3,6));after=fixture_calendar('XNAS',date(2026,3,9),date(2026,3,9))
        self.assertIn('14:30:00+00:00',before['sessions'][0]['open']);self.assertIn('13:30:00+00:00',after['sessions'][0]['open'])
        holiday=fixture_calendar('XNAS',date(2026,1,19),date(2026,1,19));self.assertEqual(holiday['sessions'],[])
        self.assertFalse(holiday['calendar_verified']);self.assertFalse(holiday['as_observed_eligible'])
        special=fixture_calendar('XNAS',date(2026,3,9),date(2026,3,9),overrides={date(2026,3,9):(WallSession(time(9,30),time(13)),)})
        self.assertIn('17:00:00+00:00',special['sessions'][0]['close'])
        self.assertNotEqual(special['calendar_hash'],after['calendar_hash'])
        overnight=fixture_calendar('XNAS',date(2026,3,9),date(2026,3,10),overrides={date(2026,3,9):(WallSession(time(22),time(5),True),)})
        self.assertEqual(overnight['sessions'][0]['open'],'2026-03-10T02:00:00+00:00')
        self.assertEqual(overnight['sessions'][0]['close'],'2026-03-10T09:00:00+00:00')
        with self.assertRaisesRegex(ValueError,'nonexistent'):
            fixture_calendar('XNAS',date(2026,3,8),date(2026,3,8),overrides={date(2026,3,8):(WallSession(time(2,30),time(4)),)})

    def test_mapping_collision_delist_knowledge_split_fx_precision(self):
        start=DUTC(2026,1,1);de=DUTC(2026,7,1);now=DUTC(2026,5,1)
        us=SymbolBinding('synthetic','feed','XNAS','SAME','XNAS:SYNUS',start,start,de)
        it=SymbolBinding('synthetic','feed','XMIL','SAME','XMIL:SYNIT',start,start)
        self.assertEqual(resolve_symbol((us,it),'synthetic','feed','XNAS','SAME',event=now,as_of=now).currency,'USD')
        self.assertEqual(resolve_symbol((us,it),'synthetic','feed','XMIL','SAME',event=now,as_of=now).currency,'EUR')
        self.assertIsNone(resolve_symbol((us,it),'synthetic','feed','XNAS','SAME',event=de,as_of=de))
        self.assertIsNone(resolve_symbol((us,it),'synthetic','feed2','XNAS','SAME',event=now,as_of=now))
        self.assertIsNone(resolve_symbol((us,us),'synthetic','feed','XNAS','SAME',event=now,as_of=now))
        self.assertIsNone(resolve_symbol((replace(us,known_at=de),),'synthetic','feed','XNAS','SAME',event=now,as_of=now))
        instrument=INSTRUMENTS['XNAS:SYNUS'];action=instrument.corporate_actions[0]
        record=DatedAction(instrument.instrument_id,action,DUTC(2026,6,16))
        self.assertEqual(historical_split_factor((record,),instrument.instrument_id,date(2026,6,1),as_of=DUTC(2026,6,14,20)),D(1))
        self.assertIsNone(historical_split_factor((record,),instrument.instrument_id,date(2026,6,1),as_of=DUTC(2026,6,15,20)))
        self.assertEqual(historical_split_factor((record,),instrument.instrument_id,date(2026,6,1),as_of=DUTC(2026,6,16,20)),D(2))
        self.assertEqual(instrument.tick_size,D('0.01'));self.assertEqual(INSTRUMENTS['XHKG:SYNHK'].lot_size,D(100))
        fx=DeclaredFx('USD','EUR',D('0.91'),de,'synthetic-fx')
        self.assertIsNone(fx_rate((fx,),'USD','EUR',as_of=now));self.assertEqual(fx_rate((fx,),'USD','EUR',as_of=de),D('0.91'))
        self.assertIsNone(fx_rate((fx,),'EUR','USD',as_of=de))


class RightsBudgetTests(TestCase):
    def test_source_scope_grants_expiry_revocation_distinct_rights(self):
        current=DUTC(2026,1,5);scope=SourceScope('fixture','IEX','USA')
        g=SourceGrant(OWNER,scope,'license-ref-1',GrantState.VERIFIED,current-timedelta(days=1),current+timedelta(days=1),(Entitlement(Right.PREVIEW,60),Entitlement(Right.DERIVED,3600)))
        self.assertTrue(authorize(g,OWNER,scope,Right.PREVIEW,now=current).allowed)
        self.assertFalse(authorize(g,OWNER,scope,Right.RAW,now=current,retention_enforced=True).allowed)
        self.assertFalse(authorize(g,OWNER,scope,Right.DERIVED,now=current).allowed)
        self.assertTrue(authorize(g,OWNER,scope,Right.DERIVED,now=current,retention_enforced=True).allowed)
        self.assertFalse(authorize(g,OTHER,scope,Right.PREVIEW,now=current).allowed)
        self.assertFalse(authorize(g,OWNER,replace(scope,feed='crypto'),Right.PREVIEW,now=current).allowed)
        self.assertFalse(authorize(replace(g,state=GrantState.REVOKED),OWNER,scope,Right.PREVIEW,now=current).allowed)
        self.assertFalse(authorize(g,OWNER,scope,Right.PREVIEW,now=g.expires_at).allowed)
        self.assertFalse(RightsRegistry().decide(OWNER,scope,Right.PREVIEW,now=current).allowed)
        self.assertTrue(RightsRegistry((g,)).decide(OWNER,scope,Right.PREVIEW,now=current).allowed)
        with self.assertRaises(ValueError):RightsRegistry((g,g))

    def test_volatile_cache_scope_cutoff_ttl_bound_and_budget(self):
        now=[0.0];clock=lambda:now[0];scope=CacheScope(OWNER,'caller','hash-a','caller-asserted','filter-pipeline-v1','TEST',300)
        cache=ScopedMetricCache(scope,max_entries=1,ttl_seconds=2,clock=clock)
        k=MetricKey('rsi_wilder',2,T0,T0);calls=[]
        def value():calls.append(1);return D(1),None
        self.assertEqual(cache.get_or_compute(scope,k,value),(D(1),None));self.assertEqual(cache.get_or_compute(scope,k,value),(D(1),None));self.assertEqual(len(calls),1)
        for changed in (replace(scope,owner=OTHER),replace(scope,source_revision='hash-b'),replace(scope,grant_ref='new'),replace(scope,formula='other')):
            with self.assertRaisesRegex(ValueError,'scope'):cache.get_or_compute(changed,k,value)
        now[0]=3;cache.get_or_compute(scope,k,value);self.assertEqual(len(calls),2)
        cache.get_or_compute(scope,replace(k,period=3),value);self.assertEqual(len(cache.items),1)
        cache.get_or_compute(scope,k,value);self.assertEqual(len(calls),4)
        with self.assertRaises(ValueError):cache.get_or_compute(scope,replace(k,period=4),lambda:([1,2],None))
        budget=WorkBudget(5,12,2,clock=clock);budget.charge(4,8)
        with self.assertRaisesRegex(ValueError,'budget'):budget.charge(2)
        now[0]=5
        with self.assertRaisesRegex(ValueError,'deadline'):budget.charge(0)
        stopped=WorkBudget(1,1,1,cancelled=lambda:True)
        with self.assertRaisesRegex(ValueError,'cancelled'):stopped.charge()


class ImportAndRoutesTests(TestCase):
    def test_import_formats_manifest_determinism_owner_and_actual_backtest_cache_parity(self):
        p=payload();v=version();one=dry_run(OWNER,v,p);two=dry_run(OWNER,v,p)
        self.assertEqual(one,two);self.assertFalse(one['persisted']);self.assertFalse(one['dataset_manifest']['as_observed'])
        self.assertNotEqual(one['dataset_manifest']['manifest_digest'],dry_run(OTHER,v,p)['dataset_manifest']['manifest_digest'])
        x=one['backtest_input'];m,c,a=evaluate_backtest(v,x['manifest'],x['bars'],x['cost_model'])
        m2,c2,b=evaluate_backtest(v,x['manifest'],x['bars'],x['cost_model'],owner_id=OWNER)
        self.assertEqual(a.filter_traces,b.filter_traces);self.assertEqual(a.closed_cycles,b.closed_cycles)
        self.assertEqual(a.closed_cycles[0].net_pnl,D(2))
        rows=p['rows'];csv='\n'.join([','.join(rows[0]),*[','.join(str(r[k]) for k in rows[0]) for r in rows]])
        csvresult=dry_run(OWNER,v,{**p,'format':'csv','rows':csv})
        mt5result=dry_run(OWNER,v,{**p,'format':'mt5_normalized_bars','rows':{'bars':rows}})
        self.assertEqual(csvresult['dataset_manifest']['normalized_digest'],one['dataset_manifest']['normalized_digest'])
        self.assertEqual(mt5result['backtest_input']['bars'],one['backtest_input']['bars'])
        self.assertNotEqual(csvresult['dataset_manifest']['source_digest'],one['dataset_manifest']['source_digest'])

    def test_missing_bar_is_not_calendar_gap_and_invalid_input_does_not_pass(self):
        p=payload();p['rows'].pop(2);result=dry_run(OWNER,version(),p)
        self.assertEqual(result['dataset_manifest']['missing_expected_bars'],1)
        self.assertEqual(result['backtest_input']['manifest']['calendar_gaps'],[])
        self.assertIn('missing_bars_not_filled',result['warnings'])
        for change in (lambda x:x.update(rights_to_use_and_store_results=False),lambda x:x.update(source_kind='provider_download_retrospective'),
                       lambda x:x['rows'].append(x['rows'][0]),lambda x:x['rows'][0].update(start='2026-03-08T02:30:00'),
                       lambda x:x.update(source_timezone='not/a-zone'),lambda x:x['rows'][0].update(o='1.234567890123456789012345'),
                       lambda x:x.update(rows=x['rows']*100),lambda x:x.update(mapping={'symbol':'sym'})):
            bad=deepcopy(payload());change(bad)
            with self.subTest(change=change),self.assertRaises((DryRunError,ValueError)):dry_run(OWNER,version(),bad)

    def test_declared_evaluation_grid_denominator_missing_edges_and_tail(self):
        for removed,counts in (([0],(1,0,0)),([4],(0,1,0)),([2],(0,0,1)),([0,2,4],(1,1,1))):
            p=payload();p['rows']=[r for i,r in enumerate(p['rows']) if i not in removed]
            doc=dry_run(OWNER,version(),p);cov=doc['dataset_manifest']['dataset_coverage']
            self.assertEqual(cov['expected_decisions'],5)
            self.assertEqual((cov['leading_missing_decisions'],cov['trailing_missing_decisions'],cov['internal_missing_decisions']),counts)
            self.assertEqual(cov['missing_decisions'],sum(counts));self.assertEqual(cov['available_decisions'],5-sum(counts))
            self.assertEqual(doc['dataset_manifest']['missing_expected_bars'],sum(counts))
            self.assertEqual(doc['backtest_input']['manifest']['calendar_gaps'],[])
            self.assertIn('missing_bars_not_filled',doc['warnings'])
            self.assertEqual(doc['backtest_input']['manifest']['dataset_coverage'],cov)
        p=payload();p['rows'].pop()
        cov=dry_run(OWNER,version(),p)['dataset_manifest']['dataset_coverage']
        self.assertEqual(cov['missing_decisions'],0)
        self.assertEqual(cov['entry_exit']['missing_exit_tail_bars'],1)
        self.assertEqual(cov['entry_exit']['missing_next_bars'],1)
        p=payload();p['availability_delay_seconds']=1;p['retrieved_at']=(T0+timedelta(minutes=30,seconds=1)).isoformat()
        cov=dry_run(OWNER,version(),p)['dataset_manifest']['dataset_coverage']
        self.assertEqual(cov['present_decisions'],5);self.assertEqual(cov['available_decisions'],0);self.assertEqual(cov['late_decisions'],5);self.assertEqual(cov['missing_decisions'],0)

    def test_warmup_and_coverage_proof_tampering_and_legacy_compatibility(self):
        p=payload();p['evaluation_start']=(T0+timedelta(minutes=15)).isoformat();p['rows'].pop(0)
        v=version();d=dry_run(OWNER,v,p);cov=d['dataset_manifest']['dataset_coverage'];w=cov['minimum_warmup']
        self.assertEqual(w['declared_expected_prior_bars'],2);self.assertEqual(w['missing_prior_bars'],1)
        x=d['backtest_input']
        from app.strategy_lab.persistence import canonical_json,content_digest,evaluate_backtest_with_source,manifest_payload,pipeline_manifest_binding
        from app.strategy_lab.filter_pipeline_version import parse_version_parameters,manual_source
        m,_,result,source=evaluate_backtest_with_source(v,x['manifest'],x['bars'],x['cost_model'],owner_id=OWNER)
        _,sim=parse_version_parameters(dict(v.parameters));binding=pipeline_manifest_binding(m,source)
        self.assertEqual(canonical_json(source['dataset_coverage']),canonical_json(cov))
        self.assertIsNot(source['dataset_coverage'],x['manifest']['dataset_coverage'])
        self.assertNotIn('dataset_coverage',manual_source(x['manifest'],sim))
        self.assertEqual(cov['coverage_digest'],content_digest({k:z for k,z in cov.items() if k!='coverage_digest'}));self.assertEqual(len(binding['source_declaration_hash']),64)
        for change in (
            lambda y:y['manifest']['dataset_coverage'].update(missing_decisions=0,expected_decisions=88),
            lambda y:y['manifest']['dataset_coverage'].update(source_digest='f'*64),
            lambda y:y['manifest']['dataset_coverage'].update(coverage_digest='a'*64),
            lambda y:y['manifest']['dataset_coverage']['sessions'][0].update(open=(T0+timedelta(minutes=5)).isoformat()),
            lambda y:y['manifest'].update(expected_next_opens=[]),
            lambda y:y['manifest'].pop('dataset_coverage'),
            lambda y:y['manifest']['dataset_revisions'].pop(),
        ):
            bad=deepcopy(x);change(bad)
            with self.subTest(change=change),self.assertRaises(ValueError):evaluate_backtest(v,bad['manifest'],bad['bars'],bad['cost_model'])
        # Bool/int have different canonical JSON despite Python's equality.
        for path,value in ((('missing_decisions',),False),(('entry_exit','exit_coverage_guaranteed'),0),(('minimum_warmup','missing_prior_bars'),True)):
            for reseal in (False,True):
                bad=deepcopy(x);raw=bad['manifest']['dataset_coverage'];node=raw
                for key in path[:-1]:node=node[key]
                self.assertEqual(node[path[-1]],value);node[path[-1]]=value
                if reseal:raw['coverage_digest']=content_digest({k:z for k,z in raw.items() if k!='coverage_digest'})
                with self.subTest(path=path,reseal=reseal),self.assertRaises(ValueError):
                    evaluate_backtest(v,bad['manifest'],bad['bars'],bad['cost_model'])
        from test_strategy_lab_filter_pipeline_bridge import body_for
        old=body_for(v);mold,_,rold,old_source=evaluate_backtest_with_source(v,old['manifest'],old['bars'],old['cost_model'])
        self.assertEqual(old_source,manual_source(old['manifest'],sim))
        self.assertNotIn('dataset_coverage',manual_source(old['manifest'],sim))
        self.assertNotIn('coverage_schema',str(manifest_payload(mold)))

    def test_generated_coverage_persisted_bound_and_no_raw(self):
        v=version();p=payload();p['rows'].pop(0);dry=dry_run(OWNER,v,p);x=dry['backtest_input'];cov=dry['dataset_manifest']['dataset_coverage']
        stored_detail={**stored(v)['versions'][0],'strategy_id':STRATEGY,'version_id':VERSION}
        path=f'{PATH}/{STRATEGY}/backtests';saved=[]
        def save(*args):
            saved.append(args);return {'run_id':args[1],'manifest':args[7],'result':args[8],'provenance':args[9],'created_at':T0,'replayed':False}
        body={'version_id':str(VERSION),**x}
        with patch('app.main.load_strategy_version_detail',return_value=stored_detail),patch('app.main.save_strategy_run',side_effect=save):
            status,_,raw=request(trusted_write,'POST',path,principal=PRINCIPAL,headers=HEADERS,body=json.dumps(body).encode())
            self.assertEqual(status,201,raw);result=response_json(raw)['run']
            for k in ('manifest','result','provenance'):
                self.assertEqual(result[k]['dataset_coverage'],cov)
                self.assertNotIn('bars',result[k]);self.assertEqual(result[k]['dataset_coverage']['leading_missing_decisions'],1)
            self.assertEqual(result['manifest']['source_declaration_hash'],result['result']['source_declaration_hash'])
            bad=deepcopy(body);bad['manifest']['dataset_coverage']['leading_missing_decisions']=0
            status,_,_=request(trusted_write,'POST',path,principal=PRINCIPAL,headers=HEADERS,body=json.dumps(bad).encode())
            self.assertEqual(status,400);self.assertEqual(len(saved),1)
            bad=deepcopy(body);bad['manifest']['dataset_coverage']['leading_missing_decisions']=True
            status,_,_=request(trusted_write,'POST',path,principal=PRINCIPAL,headers=HEADERS,body=json.dumps(bad).encode())
            self.assertEqual(status,400);self.assertEqual(len(saved),1)

    def test_owner_csrf_dryrun_no_save_and_sources_fixture_route(self):
        path=f'{PATH}/{STRATEGY}/import-validate';v=version();data={'version_id':str(VERSION),'dataset':payload()}
        def call(handler=trusted_write,principal=PRINCIPAL,body=data):
            return request(handler,'POST',path,principal=principal,headers=HEADERS,body=json.dumps(body).encode())
        self.assertEqual(call(app,None)[0],401);self.assertEqual(call(app)[0],503)
        detail={**stored(v)['versions'][0],'strategy_id':STRATEGY,'version_id':VERSION}
        with patch('app.main.load_strategy_version_detail',return_value=detail) as read,patch('app.main.save_strategy_run') as save:
            status,headers,raw=call();self.assertEqual(status,200,raw);self.assertEqual(headers['cache-control'],'no-store')
            self.assertTrue(response_json(raw)['valid']);read.assert_called_once_with(PRINCIPAL,STRATEGY,VERSION);save.assert_not_called()
            bad=deepcopy(data);bad['dataset']['rights_to_use_and_store_results']=False
            self.assertFalse(response_json(call(body=bad)[2])['valid']);save.assert_not_called()
        with patch('app.main.load_strategy_version_detail',return_value=None):self.assertEqual(call()[0],404)
        self.assertEqual(request(app,'GET',PATH+'/data-sources')[0],401)
        with patch.dict('os.environ',APPROVED,clear=True):
            status,_,raw=request(app,'GET',PATH+'/data-sources',principal=PRINCIPAL);doc=response_json(raw)
            self.assertEqual(status,200);self.assertFalse(doc['sources']['provider_raw_retention']);self.assertNotIn(b'fixture-paper-secret',raw)
        status,_,raw=request(trusted_write,'POST',PATH+'/calendar-preview',principal=PRINCIPAL,headers=HEADERS,body=json.dumps({'mic':'XNAS','first':'2026-01-19','last':'2026-01-19'}).encode())
        self.assertEqual(status,200,raw);self.assertEqual(response_json(raw)['sessions'],[])

    def test_active_point_read_consistency_without_all_versions(self):
        v=version();row={'id':STRATEGY,'active_version_id':VERSION,'revision':1}
        detail={**stored(v)['versions'][0],'version_id':VERSION,'strategy_id':STRATEGY,'is_active':True}
        with patch('app.main.load_strategy_detail',return_value=row),patch('app.main.load_strategy_version_detail',return_value=detail) as single,patch('app.main._load_strategy') as all_rows:
            result=_load_strategy_active_only(PRINCIPAL,STRATEGY)
            self.assertEqual(len(result['versions']),1);single.assert_called_once_with(PRINCIPAL,STRATEGY,VERSION);all_rows.assert_not_called()
        with patch('app.main.load_strategy_detail',return_value=row),patch('app.main.load_strategy_version_detail',return_value={**detail,'is_active':False}):
            with self.assertRaises(StoreRevisionConflict):_load_strategy_active_only(PRINCIPAL,STRATEGY)
        with patch('app.main.load_strategy_detail',return_value=row),patch('app.main.load_strategy_version_detail',return_value={**detail,'strategy_id':OTHER}):
            with self.assertRaises(StoreUnavailable):_load_strategy_active_only(PRINCIPAL,STRATEGY)

    def test_provider_aggregate_fixture_only_and_raw_replay_denied(self):
        cfg,policy,data,as_of=source_fixture(crypto=True);bundle=provider_bundle(data,cfg)
        kwargs=dict(availability_delay_ms=0,calendar_source=data['calendar_source'],sessions=data['sessions'],evaluation_start=data['evaluation_start'],evaluation_end=data['evaluation_end'],now_ns=as_of)
        with patch.dict('os.environ',APPROVED,clear=True),patch('app.strategy_lab.provider_preview.subprocess.Popen') as launch:
            status=provider_status();self.assertFalse(status['storage_rights_verified']);self.assertFalse(status['crypto_research_import_enabled'])
            self.assertEqual(compatible_preview_kinds(cfg,status),['crypto_quotes','crypto_trades'])
            summary=derive_provider_fixture_summary(bundle,cfg,policy,**kwargs)
            self.assertFalse(summary['raw_persisted']);self.assertFalse(summary['retention_authorized']);self.assertFalse(summary['as_observed'])
            self.assertNotIn('source_snapshot',summary);self.assertNotIn('opportunities',summary);self.assertNotIn('records',summary)
            with self.assertRaisesRegex(ProviderPreviewError,'provider_retention_not_enforced'):bounded_crypto_research_bundle(cfg,T0,T0+timedelta(minutes=1))
            launch.assert_not_called()
        old={'run_id':VERSION,'provenance':{'source_kind':'provider_download_retrospective'},'result':{'source_snapshot':{'provider_bundle':{'records':['private']}}}}
        with patch('app.main.load_strategy_run_detail',return_value=old):
            status,_,raw=request(app,'GET',f'{PATH}/{STRATEGY}/runs/{VERSION}',principal=PRINCIPAL)
            self.assertEqual(status,403);self.assertNotIn(b'private',raw)
