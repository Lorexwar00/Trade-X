import unittest
from dataclasses import replace
from datetime import datetime,timezone
from decimal import Decimal as D, localcontext
from unittest.mock import patch

from app.strategy_lab.alpaca_readonly import AVAILABILITY_BASIS
from app.strategy_lab.quantitative import _context
from app.strategy_lab.quant_spec import QUANT_PARAMETERS,parse_quant_spec
from app.strategy_lab.quant_fixture import make_server_fixture
from app.strategy_lab.quant_strategy import NS,Timeframe,EvidenceMode
from app.strategy_lab.quant_walkforward import RetrospectiveDataset,run_quant_walk_forward
from app.strategy_lab.quant_import import parse_retrospective_import,parse_server_crypto_bundle
from app.strategy_lab import provider_preview as pp

VERSION='33333333-3333-4333-8333-333333333333'
APPROVED={key:'true' for key in ('TX_ALPACA_MARKET_DATA_ENABLED','TX_ALPACA_DATA_RIGHTS_VERIFIED','TX_ALPACA_TIMESTAMP_MAPPING_VERIFIED','TX_ALPACA_PROVIDER_APPROVED','TX_ALPACA_IEX_ENTITLEMENT_VERIFIED','TX_ALPACA_CRYPTO_US_ENTITLEMENT_VERIFIED','TX_ALPACA_STORAGE_RIGHTS_VERIFIED')}
APPROVED.update({'TX_ALPACA_KEY_ID':'test-key','TX_ALPACA_SECRET_KEY':'test-secret'})


def iso(ns):
    return datetime.fromtimestamp(ns//NS,tz=timezone.utc).strftime('%Y-%m-%dT%H:%M:%S')+('.%09d'% (ns%NS) if ns%NS else '')+'Z'


def decimal(value):
    if value is None:return None
    with localcontext(_context()):return format(value.quantize(D('0.000000000001')),'f')


def source_fixture(*,crypto=False):
    params=dict(QUANT_PARAMETERS)
    if crypto:params.update(asset_symbol='BTC/USD',benchmark_symbol='ETH/USD',timeframe='20s',horizon_seconds='20')
    config,policy=parse_quant_spec(VERSION,params)
    with patch('app.strategy_lab.quant_fixture.FIXTURE_BASE_BARS',30):fixture,as_of=make_server_fixture(config,policy)
    session=fixture.asset_bars[0].session
    decision=fixture.opportunities[-2].decision_ns if len(fixture.opportunities)>1 else fixture.opportunities[0].decision_ns
    metadata={'source_description':'owned test historical export','rights_to_store':True,'availability_delay_ms':0,'retrieved_at':iso(as_of),'market':'TEST','timezone':'UTC','calendar_source':'caller declared test session','sessions':[{'open':iso(session.opens_ns),'close':iso(session.closes_ns)}], 'evaluation_start':iso(decision),'evaluation_end':iso(decision+1000)}
    bars=[] if crypto else [{'symbol':bar.symbol,'start':iso(bar.start_ns),'end':iso(bar.end_ns),'open':decimal(bar.open),'high':decimal(bar.high),'low':decimal(bar.low),'close':decimal(bar.close),'volume':decimal(bar.volume)} for bar in fixture.asset_bars+fixture.benchmark_bars]
    quotes=[{'symbol':q.symbol,'t':iso(q.stamp.event_ns),'bid':decimal(q.bid),'bid_size':decimal(q.bid_size),'ask':decimal(q.ask),'ask_size':decimal(q.ask_size)} for q in fixture.quotes]
    trades=[{'symbol':t.symbol,'t':iso(t.stamp.event_ns),'price':decimal(t.price),'size':decimal(t.size),'trade_id':t.trade_id} for t in fixture.trades]
    # crypto fixture only stores asset ticks; build matching benchmark tick source from its synthetic trade-derived bars for this input test.
    if crypto:
        for i,bar in enumerate(fixture.benchmark_bars):
            trades.extend(({'symbol':bar.symbol,'t':iso(bar.start_ns+1),'price':decimal(bar.open),'size':'1','trade_id':'b'+str(i)+'o'},
                           {'symbol':bar.symbol,'t':iso(bar.end_ns-1),'price':decimal(bar.close),'size':'1','trade_id':'b'+str(i)+'c'}))
    data={**metadata,'bars':bars,'quotes':quotes,'trades':trades}
    return config,policy,data,as_of


def provider_bundle(data,config):
    def record(row,kind):
        from app.strategy_lab.alpaca_readonly import _timestamp_ns
        return {'kind':kind,'symbol':row['symbol'],'source_timestamp':row['t'],'source_timestamp_ns':str(_timestamp_ns(row['t'])),'retrieved_at':data['retrieved_at'],'availability_basis':AVAILABILITY_BASIS,'location':'us',**{k:v for k,v in row.items() if k not in ('symbol','t')}}
    ranges={'requested_start':data['sessions'][0]['open'],'requested_end':data['retrieved_at'],'retrieved_at':data['retrieved_at'],'as_observed':False,'persisted':False,'availability_basis':AVAILABILITY_BASIS,'pagination_complete':True,'symbols_without_returned_records':[]}
    from app.strategy_lab.alpaca_readonly import _timestamp_ns
    trades=[record(row,'trade') for row in data['trades'] if _timestamp_ns(row['t'])<_timestamp_ns(data['retrieved_at'])];quotes=[record(row,'quote') for row in data['quotes'] if _timestamp_ns(row['t'])<_timestamp_ns(data['retrieved_at'])]
    return ({**ranges,'kind':'crypto_trades','requested_symbols':[config.asset_symbol,config.benchmark_symbol],'records':trades,'record_count':len(trades)},
            {**ranges,'kind':'crypto_quotes','requested_symbols':[config.asset_symbol],'records':quotes,'record_count':len(quotes)})


class RetrospectiveImportTests(unittest.TestCase):
    def test_import_generates_own_schedules_labels_and_truthful_source(self):
        cfg,policy,data,as_of=source_fixture()
        dataset=parse_retrospective_import(data,cfg,policy,now_ns=as_of)
        self.assertIs(type(dataset),RetrospectiveDataset)
        self.assertEqual(dataset.source_kind,'caller_supplied_retrospective')
        self.assertTrue(dataset.fixture_id.startswith('trade-x:import:'))
        self.assertTrue(all(x.stamp.mode is EvidenceMode.RETROSPECTIVE for x in dataset.asset_bars))
        result=run_quant_walk_forward(dataset,as_of_ns=dataset.retrieved_ns)
        self.assertFalse(result.synthetic);self.assertEqual(result.source_kind,'caller_supplied_retrospective')
        self.assertEqual(result.scored_count,1)
        self.assertEqual(result.snapshot_hash,dataset.snapshot_hash)
        self.assertEqual(len(result.opportunities[-1].feature_digest),64)

    def test_no_client_labels_proof_unauthorized_data_and_wrong_symbol(self):
        cfg,policy,data,as_of=source_fixture()
        invalid=[{**data,'labels':[]},{**data,'rights_to_store':False},{**data,'provider_verified':True},
                 {**data,'bars':[dict(data['bars'][0],available_at=data['retrieved_at'])]+data['bars'][1:]},
                 {**data,'quotes':[dict(data['quotes'][0],symbol='OTHER')]+data['quotes'][1:]},
                 {**data,'sessions':data['sessions']+data['sessions']}]
        for item in invalid:
            with self.subTest(keys=tuple(item)),self.assertRaises((ValueError,TypeError)):
                parse_retrospective_import(item,cfg,policy,now_ns=as_of)

    def test_20s_uses_trade_ticks_and_keeps_source_nanoseconds(self):
        cfg,policy,data,as_of=source_fixture(crypto=True)
        dataset=parse_retrospective_import(data,cfg,policy,now_ns=as_of)
        self.assertTrue(dataset.asset_bars);self.assertTrue(dataset.benchmark_bars)
        self.assertTrue(all(x.timeframe is Timeframe.SEC20 for x in dataset.asset_bars))
        self.assertTrue(any(x.stamp.event_ns%1000!=0 for x in dataset.trades))
        with self.assertRaisesRegex(ValueError,'20s is derived from trades'):
            parse_retrospective_import({**data,'bars':[{'symbol':cfg.asset_symbol,'start':data['sessions'][0]['open'],'end':data['retrieved_at'],'open':'1','high':'1','low':'1','close':'1','volume':'1'}]},cfg,policy,now_ns=as_of)


    def test_event_work_budget_partitions_or_reduces_warmup(self):
        from app.strategy_lab.quant_import import _opportunities,MAX_IMPORT_EVENT_OPERATIONS,_decimal
        from app.strategy_lab.quant_strategy import SessionEvidence
        from app.strategy_lab.alpaca_readonly import _timestamp_ns
        cfg,_,data,as_of=source_fixture();session=SessionEvidence(_timestamp_ns(data['sessions'][0]['open']),_timestamp_ns(data['sessions'][0]['close']),'fixture_calendar')
        a,b=_timestamp_ns(data['evaluation_start']),_timestamp_ns(data['evaluation_end'])
        args=(cfg,(session,),0,as_of,a,b,'TEST','UTC','fixture_calendar')
        with self.assertRaisesRegex(ValueError,'event-work budget'):_opportunities(*args,MAX_IMPORT_EVENT_OPERATIONS+1)
        rows,warmup=_opportunities(*args,MAX_IMPORT_EVENT_OPERATIONS//2)
        self.assertLessEqual(len(rows),2);self.assertLessEqual(warmup,1)
        self.assertEqual(_decimal('0.00000000000000000123','test'),D('1.23E-18'))


class ProviderStorageTests(unittest.TestCase):
    def test_storage_rights_separate_from_preview_and_complete_server_bundle_only(self):
        cfg,policy,data,as_of=source_fixture(crypto=True);bundle=provider_bundle(data,cfg)
        kwargs=dict(availability_delay_ms=0,calendar_source=data['calendar_source'],sessions=data['sessions'],evaluation_start=data['evaluation_start'],evaluation_end=data['evaluation_end'],now_ns=as_of)
        with patch.dict('os.environ',{**APPROVED,'TX_ALPACA_STORAGE_RIGHTS_VERIFIED':'false'},clear=True):
            self.assertTrue(pp.provider_status()['live_read_enabled']);self.assertFalse(pp.provider_status()['crypto_research_import_enabled'])
            with self.assertRaisesRegex(pp.ProviderPreviewError,'provider_storage_not_approved'):parse_server_crypto_bundle(bundle,cfg,policy,**kwargs)
        with patch.dict('os.environ',APPROVED,clear=True):
            dataset,snapshot=parse_server_crypto_bundle(bundle,cfg,policy,**kwargs)
            self.assertEqual(dataset.source_kind,'provider_download_retrospective')
            self.assertEqual(len(snapshot['provider_bundle_sha256']),64)
            self.assertEqual(snapshot['provider_bundle']['trades_preview'],bundle[0])
            self.assertEqual(snapshot['provider_bundle']['kind'],'server_alpaca_crypto_retrospective_normalized_bundle')
            from app.strategy_lab.alpaca_readonly import _timestamp_ns
            late=dict(bundle[0]['records'][0],source_timestamp=bundle[0]['requested_end'],source_timestamp_ns=str(_timestamp_ns(bundle[0]['requested_end'])))
            with self.assertRaisesRegex(pp.ProviderPreviewError,'provider_response_invalid'):
                parse_server_crypto_bundle(({**bundle[0],'records':[late]+bundle[0]['records'][1:]},bundle[1]),cfg,policy,**kwargs)
            with self.assertRaisesRegex(pp.ProviderPreviewError,'provider_response_invalid'):
                parse_server_crypto_bundle(({**bundle[0],'retrieved_at':bundle[0]['requested_start']},bundle[1]),cfg,policy,**kwargs)

            result=run_quant_walk_forward(dataset,as_of_ns=dataset.retrieved_ns)
            self.assertFalse(result.synthetic);self.assertEqual(result.source_kind,'provider_download_retrospective')
            with self.assertRaisesRegex(pp.ProviderPreviewError,'provider_partial_or_invalid_snapshot'):
                parse_server_crypto_bundle(({**bundle[0],'pagination_complete':False},bundle[1]),cfg,policy,**kwargs)
            bad={**bundle[0],'records':[dict(bundle[0]['records'][0],source_timestamp_ns='1')]+bundle[0]['records'][1:]}
            with self.assertRaisesRegex(pp.ProviderPreviewError,'provider_response_invalid'):parse_server_crypto_bundle((bad,bundle[1]),cfg,policy,**kwargs)

if __name__=='__main__':unittest.main()
