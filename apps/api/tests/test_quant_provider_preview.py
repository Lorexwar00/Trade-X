import json
import subprocess
import unittest
from datetime import datetime,timedelta,timezone
from unittest.mock import Mock,patch

from app.strategy_lab import provider_preview as pp
from app.strategy_lab.alpaca_readonly import HttpResponse
from app.strategy_lab.quant_spec import parse_quant_spec,QUANT_PARAMETERS

UTC=timezone.utc
START=datetime(2026,6,1,10,0,tzinfo=UTC)
END=START+timedelta(minutes=1)
NOW=START+timedelta(hours=1)
APPROVED={key:'true' for key in ('TX_ALPACA_MARKET_DATA_ENABLED','TX_ALPACA_DATA_RIGHTS_VERIFIED','TX_ALPACA_TIMESTAMP_MAPPING_VERIFIED','TX_ALPACA_PROVIDER_APPROVED','TX_ALPACA_IEX_ENTITLEMENT_VERIFIED','TX_ALPACA_CRYPTO_US_ENTITLEMENT_VERIFIED')}
APPROVED.update({'TX_ALPACA_KEY_ID':'fixture-paper-key','TX_ALPACA_SECRET_KEY':'fixture-paper-secret'})

class FakeTransport:
    def __init__(self,*responses):self.responses=list(responses);self.calls=[]
    def get(self,url,headers,timeout):self.calls.append((url,headers,timeout));return self.responses.pop(0)


def response(payload):return HttpResponse(200,{},json.dumps(payload).encode())

class ProviderPreviewTests(unittest.TestCase):
    def test_denial_before_network_and_no_claim_of_coverage_by_credentials(self):
        query=pp.PreviewQuery('stock_bars',('AAA',),START,END)
        state=pp.provider_status({'TX_ALPACA_KEY_ID':'fixture','TX_ALPACA_SECRET_KEY':'fixture'})
        self.assertTrue(state['credentials_configured']);self.assertFalse(state['live_read_enabled']);self.assertFalse(state['market_coverage_verified'])
        transport=FakeTransport()
        for env in ({},{**APPROVED,'TX_ALPACA_DATA_RIGHTS_VERIFIED':'false'}, {**APPROVED,'TX_ALPACA_IEX_ENTITLEMENT_VERIFIED':'false'}):
            with self.assertRaisesRegex(pp.ProviderPreviewError,'provider_not_approved'):
                pp.download_preview(query,environ=env,transport=transport,clock=lambda:NOW)
        self.assertEqual(transport.calls,[])

    def test_pinned_symbols_kind_and_bounded_window(self):
        cfg,_=parse_quant_spec('v1',QUANT_PARAMETERS)
        self.assertEqual(pp.pinned_query(cfg,'stock_bars','asset_and_benchmark',START,END).symbols,('AAA','BBB'))
        with self.assertRaises(ValueError):pp.pinned_query(cfg,'crypto_quotes','asset',START,END)
        with self.assertRaises(ValueError):pp.PreviewQuery('stock_bars',('AAA',),START,START+timedelta(hours=25))
        with self.assertRaises(ValueError):pp.PreviewQuery('stock_bars',('AAA',),START+timedelta(seconds=1),END)
        future=pp.PreviewQuery('stock_bars',('AAA',),NOW,NOW+timedelta(minutes=1))
        with self.assertRaisesRegex(pp.ProviderPreviewError,'future_requested_window'):
            pp.download_preview(future,environ=APPROVED,transport=FakeTransport(),clock=lambda:NOW)

    def test_normalized_stock_preview_preserves_source_and_no_as_observed_stamp(self):
        row={'t':'2026-06-01T10:00:00Z','o':'100','h':'101','l':'99','c':'100','v':9007199254740993,'n':9007199254740993,'vw':'100'}
        transport=FakeTransport(response({'bars':{'AAA':[row]},'next_page_token':None}))
        result=pp.download_preview(pp.PreviewQuery('stock_bars',('AAA',),START,END),environ=APPROVED,transport=transport,clock=lambda:NOW)
        self.assertEqual(result['record_count'],1);self.assertEqual(result['feed'],'iex')
        self.assertTrue(result['pagination_complete']);self.assertFalse(result['as_observed']);self.assertFalse(result['persisted']);self.assertFalse(result['usable_as_live_forward_evidence'])
        self.assertEqual(result['records'][0]['source_timestamp'],row['t']);self.assertIsInstance(result['records'][0]['source_timestamp_ns'],str)
        self.assertEqual(result['records'][0]['volume'],'9007199254740993');self.assertEqual(result['records'][0]['trade_count'],'9007199254740993')
        self.assertNotIn('available_at',result['records'][0]);self.assertNotIn('next_page_token',result)
        self.assertNotIn('fixture-paper-secret',json.dumps(result))

    def test_crypto_quote_and_trade_preview_identity_ns_and_side(self):
        raw='2026-06-01T10:00:00.123456789Z'
        quote={'t':raw,'bp':'100','bs':'0.2','ap':'101','as':'0.1'}
        trade={'t':raw,'p':'100','s':'0.01','i':123,'tks':'B'}
        for kind,name,row in (('crypto_quotes','quotes',quote),('crypto_trades','trades',trade)):
            result=pp.download_preview(pp.PreviewQuery(kind,('BTC/USD',),START,END),environ=APPROVED,transport=FakeTransport(response({name:{'BTC/USD':[row]}})),clock=lambda:NOW)
            item=result['records'][0];self.assertEqual(item['source_timestamp'],raw);self.assertTrue(item['source_timestamp_ns'].endswith('123456789'))
            self.assertFalse(result['as_observed'])
            if kind=='crypto_quotes':self.assertTrue(item['l1_usable'])
            else:self.assertEqual(item['trade_id'],'123');self.assertEqual(item['taker_side'],'B')

    def test_scientific_provider_decimals_serialized_exact_without_rounding(self):
        raw='2026-06-01T10:00:00.123456789Z'
        row={'t':raw,'p':'1E-8','s':'1.230E-18','i':123,'tks':'B'}
        result=pp.download_preview(pp.PreviewQuery('crypto_trades',('BTC/USD',),START,END),environ=APPROVED,transport=FakeTransport(response({'trades':{'BTC/USD':[row]}})),clock=lambda:NOW)
        self.assertEqual(result['records'][0]['price'],'0.00000001')
        self.assertEqual(result['records'][0]['size'],'0.00000000000000000123')

    def test_worker_boundary_hard_timeout_kill_and_no_secret_arguments(self):
        query=pp.PreviewQuery('stock_bars',('AAA',),START,END)
        child=Mock();child.returncode=0
        child.communicate.return_value=(json.dumps({'preview':{'kind':'stock_bars','as_observed':False,'persisted':False}}).encode(),None)
        with patch.dict('os.environ',APPROVED,clear=True),patch.object(pp,'_LAST_REQUEST',0.0),patch.object(pp.subprocess,'Popen',return_value=child) as popen:
            self.assertEqual(pp.bounded_provider_preview(query)['kind'],'stock_bars')
            args=popen.call_args.args[0]
            self.assertEqual(args[-2:],['-m','app.strategy_lab.provider_preview_worker']);self.assertFalse(popen.call_args.kwargs['shell'])
            self.assertNotIn('fixture-paper-secret',str(args));self.assertEqual(child.communicate.call_args.kwargs['timeout'],pp.MAX_WORKER_SECONDS)
        timed=Mock();timed.communicate.side_effect=[subprocess.TimeoutExpired('worker',pp.MAX_WORKER_SECONDS),(b'',None)]
        with patch.dict('os.environ',APPROVED,clear=True),patch.object(pp,'_LAST_REQUEST',0.0),patch.object(pp.subprocess,'Popen',return_value=timed):
            with self.assertRaisesRegex(pp.ProviderPreviewError,'provider_deadline_exceeded'):pp.bounded_provider_preview(query)
        timed.kill.assert_called_once()
        self.assertEqual(timed.communicate.call_count,2)

if __name__=='__main__':unittest.main()
