"""G06 point-in-time universe, existing evaluator parity and news metadata."""
from dataclasses import replace
from datetime import datetime,timedelta,timezone
from copy import deepcopy
from unittest import TestCase
import json
from app.strategy_lab.screening import (Membership,Universe,resolve_universe,parse_universe,parse_filters,parse_screen_data,screen,synthetic_screen)
from app.strategy_lab.news_context import parse_news_filters,caller_news,synthetic_news
from app.strategy_lab.persistence import build_version,result_payload,content_digest
from app.strategy_lab.advanced_contract import preview_manual
from app.strategy_lab.builder_preview import preview_document
from test_strategy_lab_advanced_bridge import simple_spec,manual_dataset,T0
from test_strategy_lab_filter_pipeline_bridge import version as pipeline_version,version_input

O=datetime(2026,1,1,tzinfo=timezone.utc)
def stamp(n):return O+timedelta(minutes=n)
def filters(**extra):return parse_filters({'mics':[],'asset_classes':[],'countries':[],'search':'','watchlisted_only':False,'min_listing_days':0,'price_currency':None,'min_price':None,'max_price':None,'min_volume':None,'min_notional':None,'max_age_minutes':60,**extra})
def member(**kw):return replace(Membership('SYNTHETIC:DEMO','SYNTHETIC','DEMO','USD','ZZ','other','UTC',1,O-timedelta(days=365),O-timedelta(days=365),O-timedelta(days=365),'active',True,False,'declared fixture'),**kw)
def universe(*rows,mode='dynamic'):return Universe('caller-universe',mode,'caller_declared_retrospective','owned test fixture',True,tuple(rows))
def universe_raw(*rows):return result_payload(universe(*rows))
def version():return build_version('strategy1',1,simple_spec(),version_id='version1',created_at=T0)
def data(v,m,**kw):
    d=manual_dataset(simple_spec());d['streams'][0]['bars'][1]['available_at']=d['streams'][0]['bars'][1]['bar_end']
    return parse_screen_data({'instrument_id':m.instrument_id,'version_id':v.version_id,'volume_unit':'quantity','dataset':d,**kw},v,m)
def nfilters(**kw):return parse_news_filters({'mics':[],'countries':[],'categories':[],'instrument_ids':[],'search':'','max_age_hours':48,'upcoming_hours':24,**kw})
def news_source(**kw):return {'id':'owned-notes','description':'caller metadata notes','rights_reference':'caller asserts rights for transient computation','rights_asserted':True,'countries':['US'],'mics':['XNAS'],**kw}
def news_event(**kw):return {'story_id':'story','item_id':'item','revision':1,'source_id':'owned-notes','published_at':O.isoformat(),'available_at':O.isoformat(),'headline':'Synthetic note','url':None,'market_mics':['XNAS'],'countries':['US'],'instrument_ids':['XNAS:TEST'],'categories':['general'],'event_type':'news','status':'published','scheduled_at':None,'released_at':None,**kw}
def news_pack(events,sources=None):
    m=member(instrument_id='XNAS:TEST',mic='XNAS',symbol='TEST',country='US',asset_class='equity',timezone='America/New_York')
    u=universe_raw(m);u['observations']=list(u['observations'])
    return {'universe':u,'sources':sources or [news_source()],'events':events}

class ScreeningContextTests(TestCase):
    def test_point_in_time_delist_and_future_source_invariance(self):
        a=member();later=replace(a,revision=2,effective_at=stamp(10),available_at=stamp(11),status='delisted',reason='delisted as declared')
        old=resolve_universe(universe(a),stamp(5));self.assertEqual(old,resolve_universe(universe(a,later),stamp(5)))
        self.assertEqual(resolve_universe(universe(a,later),stamp(10))[0][a.instrument_id].status,'active')
        self.assertEqual(resolve_universe(universe(a,later),stamp(11))[0][a.instrument_id].status,'delisted')
        conflict=replace(a,reason='different visible item');x=resolve_universe(universe(a,conflict),stamp(5));self.assertEqual(x[1][a.instrument_id],'conflicting_visible_membership_revision')
        self.assertEqual(parse_universe(universe_raw(a)),universe(a))
    def test_advanced_scanner_parity_and_universe_filters(self):
        v=version();m=member();u=universe(m);d=data(v,m)
        out=screen(u,[v],[d],filters(),as_of=stamp(1));row=out['rows'][0];self.assertEqual(row['outcome'],'candidate');self.assertFalse(row['risk_eligible']);self.assertFalse(out['persisted']);self.assertEqual(out['counts']['candidate'],1)
        manual=manual_dataset(simple_spec());trace=preview_manual(dict(v.parameters),manual)['decisions'][0];self.assertEqual(row['trace'],trace)
        for f,reason in ((filters(search='other'),'search_filter'),(filters(min_listing_days=366),'listing_age_filter'),(filters(price_currency='EUR',min_price='1'),'price_currency_mismatch_no_fx'),(filters(price_currency='USD',min_price='101'),'price_filter'),(filters(min_volume='101'),'bar_quantity_filter'),(filters(price_currency='USD',min_notional='10001'),'bar_close_times_quantity_proxy_filter')):
            x=screen(u,[v],[d],f,as_of=stamp(1));self.assertEqual(x['rows'][0]['reason'],reason)
        x=screen(u,[v],[replace(d,volume_unit='unknown_or_ticks')],filters(min_volume='1'),as_of=stamp(1));self.assertEqual(x['rows'][0]['outcome'],'unknown')
        self.assertEqual(screen(u,[v],[],filters(),as_of=stamp(1))['rows'][0]['reason'],'dataset_missing')
        black=replace(m,blacklisted=True);self.assertEqual(screen(universe(black),[v],[d],filters(),as_of=stamp(1))['rows'][0]['reason'],'blacklisted')
        with self.assertRaises(ValueError):screen(u,[v],[d,d],filters(),as_of=stamp(1))
    def test_v1_fixture_parity_and_v2_late_no_reconstruction(self):
        v=pipeline_version();x=synthetic_screen([v],filters(),as_of=stamp(5));row=next(r for r in x['rows'] if r['symbol']=='TEST')
        exp=preview_document(version_input())['trace']['verdict']
        self.assertEqual(row['trace']['verdict'],exp);self.assertEqual(row['outcome'],'candidate' if exp=='pass' else 'no_signal' if exp=='fail' else 'unknown')
        v=version();m=member();raw=manual_dataset(simple_spec());d=parse_screen_data({'instrument_id':m.instrument_id,'version_id':v.version_id,'volume_unit':'quantity','dataset':raw},v,m)
        y=screen(universe(m),[v],[d],filters(),as_of=stamp(2)+timedelta(seconds=30));self.assertEqual(y['rows'][0]['reason'],'expected_closed_bar_missing_or_late');self.assertEqual(y['rows'][0]['outcome'],'unknown')
    def test_duplicate_ticker_and_version_scope(self):
        v=version();m=member();copy=replace(m,instrument_id='different-listing')
        out=screen(universe(m,copy),[v],[],filters(),as_of=stamp(1));self.assertEqual(out['counts']['unknown'],2);self.assertTrue(all(r['reason']=='ambiguous_active_ticker' for r in out['rows']))
        other=replace(m,instrument_id='other',symbol='OTHER')
        out=screen(universe(other),[v],[],filters(),as_of=stamp(1));self.assertEqual(out['rows'][0]['reason'],'immutable_strategy_scope_mismatch_or_quant_family')
        with self.assertRaises(ValueError):screen(universe(m),[v,replace(v,version_id='v2',version_number=2)],[],filters(),as_of=stamp(1))
    def test_news_visible_revision_and_future_macro_release(self):
        first=news_event();second=news_event(revision=2,headline='Corrected note',available_at=stamp(3).isoformat())
        a=caller_news(news_pack([first]),nfilters(),stamp(1));b=caller_news(news_pack([second,first]),nfilters(),stamp(1));self.assertEqual(a,b);self.assertEqual(a['events'][0]['headline'],'Synthetic note')
        later=caller_news(news_pack([first,second,second]),nfilters(),stamp(4));self.assertEqual(later['events'][0]['revision'],2);self.assertEqual(later['duplicate_count'],1)
        scheduled=news_event(story_id='macro',item_id='macro-item',event_type='macro',status='scheduled',categories=['macro'],scheduled_at=stamp(60).isoformat(),headline='Macro announcement')
        released={**scheduled,'revision':2,'status':'released','released_at':stamp(60).isoformat(),'available_at':stamp(61).isoformat(),'published_at':stamp(60).isoformat(),'headline':'Declared release'}
        a=caller_news(news_pack([scheduled,released]),nfilters(categories=['macro']),stamp(5));self.assertEqual(a['events'][0]['temporal_status'],'upcoming_announcement_only');self.assertIsNone(a['events'][0]['released_at']);self.assertFalse(a['provider_verified'])
        b=caller_news(news_pack([scheduled,released]),nfilters(),stamp(61));self.assertEqual(b['events'][0]['temporal_status'],'released_as_declared')
    def test_news_binding_scope_rights_conflict_and_no_fetch(self):
        good=news_event();bad=news_event(story_id='wrong',item_id='wrong',instrument_ids=['UNKNOWN']);unknown=news_event(story_id='unknown',item_id='unknown',source_id='unapproved')
        x=caller_news(news_pack([good,bad,unknown]),nfilters(),stamp(1));self.assertEqual(len(x['events']),1);self.assertEqual({e['reason'] for e in x['exclusions']},{'instrument_market_mismatch_or_unknown','source_undeclared'})
        no=caller_news(news_pack([good],[news_source(rights_asserted=False)]),nfilters(),stamp(1));self.assertEqual(no['events'],[]);self.assertEqual(no['exclusions'][0]['reason'],'source_rights_not_asserted')
        conflict=deepcopy(good);conflict['headline']='Different revision content';x=caller_news(news_pack([good,conflict]),nfilters(),stamp(1));self.assertEqual(x['events'],[]);self.assertEqual(x['exclusions'][0]['reason'],'conflicting_source_item_revision')
        fixture=synthetic_news(nfilters(),stamp(1));self.assertTrue(fixture['synthetic']);self.assertFalse(fixture['persisted']);self.assertTrue(any(e['temporal_status']=='upcoming_announcement_only' for e in fixture['events']))
        with self.assertRaises(ValueError):caller_news(news_pack([news_event(url='http://example.invalid')]),nfilters(),stamp(1))

    def test_new_fixed_session_no_prior_session_carry(self):
        v=version();m=member();raw=manual_dataset(simple_spec())
        raw['streams'][0]['sessions']=[{'open':stamp(0).isoformat(),'close':stamp(1).isoformat()},{'open':stamp(2).isoformat(),'close':stamp(3).isoformat()}]
        raw['streams'][0]['bars']=[raw['streams'][0]['bars'][0],raw['streams'][0]['bars'][2]]
        d=parse_screen_data({'instrument_id':m.instrument_id,'version_id':v.version_id,'volume_unit':'quantity','dataset':raw},v,m)
        x=screen(universe(m),[v],[d],filters(),as_of=stamp(2)+timedelta(seconds=30));self.assertEqual(x['rows'][0]['outcome'],'unknown');self.assertEqual(x['rows'][0]['reason'],'no_completed_decision_bar')
    def test_denied_or_unbound_conflict_cannot_veto_authorized_news(self):
        valid=news_event();denied=news_source(id='denied',rights_asserted=False)
        bad1=news_event(source_id='denied',headline='denied one');bad2=news_event(source_id='denied',headline='denied two')
        x=caller_news(news_pack([valid,bad1,bad2],[news_source(),denied]),nfilters(),stamp(1));self.assertEqual(len(x['events']),1);self.assertEqual(x['events'][0]['source_id'],'owned-notes');self.assertEqual({e['reason'] for e in x['exclusions']},{'source_rights_not_asserted'})
        scope=news_source(id='wrongscope',countries=['IT'],mics=['XMIL'])
        y=caller_news(news_pack([valid,{**bad1,'source_id':'wrongscope'},{**bad2,'source_id':'wrongscope'}],[news_source(),scope]),nfilters(),stamp(1));self.assertEqual(len(y['events']),1);self.assertEqual({e['reason'] for e in y['exclusions']},{'source_scope_mismatch'})

    def test_unknown_volume_is_not_trade_quantity_inside_strategy(self):
        spec=simple_spec();pipeline=json.loads(spec['parameters']['pipeline']);pipeline['stages'][0]['group']['filters'][0]={'left':{'stream':'asset','indicator':{'metric':'volume','period':1}},'operator':'gt','right':{'kind':'threshold','value':'50'},'negate':False};spec['parameters']['pipeline']=json.dumps(pipeline)
        v=build_version('strategy1',1,spec,version_id='version1',created_at=T0);m=member();raw=manual_dataset(spec);d=parse_screen_data({'instrument_id':m.instrument_id,'version_id':v.version_id,'volume_unit':'quantity','dataset':raw},v,m)
        self.assertEqual(screen(universe(m),[v],[d],filters(),as_of=stamp(1))['rows'][0]['outcome'],'candidate')
        masked=screen(universe(m),[v],[replace(d,volume_unit='unknown_or_ticks')],filters(),as_of=stamp(1))['rows'][0];self.assertEqual(masked['outcome'],'unknown');self.assertIsNone(masked['bar_volume']);self.assertIsNone(masked.get('bar_close_times_quantity_proxy'))
