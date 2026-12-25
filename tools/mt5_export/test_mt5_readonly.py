import copy
from datetime import datetime,timedelta,timezone
from types import SimpleNamespace
import unittest
from mt5_readonly import collect_export,translate_bar_only_import,inspect_contract,ExportError,MAX_TICKS

UTC=timezone.utc;START=datetime(2026,1,2,12,tzinfo=UTC);END=START+timedelta(minutes=2);NOW=END+timedelta(minutes=1)
def iso(t):return t.isoformat().replace('+00:00','Z')
def config(symbol='XAUUSD.demo'):
    return {'broker_feed':'disposable-demo-feed','symbol':symbol,'instrument_kind':'broker_otc_cfd','expected_calc_mode':3,'expected_chart_mode':0,'chart_price_basis':'bid','expected_currency_base':'XAU','expected_currency_profit':'USD','expected_expiration_time':0,'start':iso(START),'end':iso(END),'rights_to_store':True,'rights_reference':'fixture-rights','real_volume_verified':False}

class FakeSDK:
    TIMEFRAME_M1=1;COPY_TICKS_ALL=-1;TICK_FLAG_BID=2;TICK_FLAG_ASK=4;ACCOUNT_TRADE_MODE_DEMO=0
    def __init__(self,symbol='XAUUSD.demo'):
        self.calls=[];self.info=SimpleNamespace(name=symbol,custom=False,visible=True,select=True,trade_calc_mode=3,chart_mode=0,currency_base='XAU',currency_profit='USD',expiration_time=0,start_time=0,digits=2,point=.01,trade_tick_size=.01,trade_contract_size=100)
        self.terminal=SimpleNamespace(connected=True,trade_allowed=False,tradeapi_disabled=True,private_path='never-export-this',account_number=12345678)
        self.account=SimpleNamespace(trade_mode=self.ACCOUNT_TRADE_MODE_DEMO,login=12345678,balance=99999.0)
        self.current_open=int(END.timestamp())
        self.bars=[dict(time=int(t.timestamp()),open=1900.1,high=1901.2,low=1900.,close=1901.,real_volume=0,tick_volume=12,spread=2) for t in (START,START+timedelta(minutes=1),END)]
        def row(t,bid,ask):return {'time':int(t.timestamp()),'time_msc':int(t.timestamp())*1000+t.microsecond//1000,'bid':bid,'ask':ask,'last':0.,'flags':6,'volume':0,'volume_real':0.}
        event=START+timedelta(milliseconds=123)
        self.ticks=[row(event,1900.1,1900.13),row(event,1900.11,1900.13),row(event+timedelta(milliseconds=1),1900.15,1900.14),row(END,1900.1,1900.13)]
    def terminal_info(self):self.calls.append('terminal_info');return self.terminal
    def account_info(self):self.calls.append('account_info');return self.account
    def symbol_info(self,s):self.calls.append(('symbol_info',s));return self.info
    def copy_rates_from_pos(self,*args):self.calls.append(('current_bar',args));return [{'time':self.current_open}]
    def copy_rates_range(self,*args):self.calls.append(('rates',args));return self.bars
    def copy_ticks_from(self,*args):self.calls.append(('ticks',args));return self.ticks
    def version(self):return (500,6231,'fixture')

class MT5ExportTests(unittest.TestCase):
    def get(self,sdk=None,cfg=None):return collect_export(sdk or FakeSDK(),cfg or config(),clock=lambda:NOW)
    def test_exact_closed_bars_utc_spread_and_missing_sizes(self):
        sdk=FakeSDK();doc=self.get(sdk)
        self.assertEqual(len(doc['bars']),2);self.assertEqual(doc['bars'][-1]['end'],iso(END));self.assertIsNone(doc['bars'][0]['volume']);self.assertEqual(doc['bars'][0]['tick_count'],'12')
        self.assertEqual(len(doc['ticks']),3);first,second,crossed=doc['ticks']
        self.assertEqual(first['t'],'2026-01-02T12:00:00.123000Z');self.assertEqual(first['t'],second['t']);self.assertNotEqual(first['source_sequence'],second['source_sequence']);self.assertEqual(first['spread_price'],'0.03')
        self.assertIsNone(first['bid_size']);self.assertIsNone(first['ask_size']);self.assertIsNone(first['trade_id']);self.assertFalse(crossed['valid_price_pair']);self.assertIsNone(crossed['spread_price'])
        self.assertFalse(doc['as_observed']);self.assertFalse(doc['broker_identity_verified']);self.assertNotIn('never-export-this',str(doc));self.assertNotIn('12345678',str(doc))
        query=[x[1] for x in sdk.calls if type(x) is tuple and x[0]=='ticks'][0];self.assertEqual(query,(config()['symbol'],START,MAX_TICKS+1,sdk.COPY_TICKS_ALL))
    def test_rights_future_precision_and_terminal_gate(self):
        sdk=FakeSDK()
        for change in ({'rights_to_store':False},{'end':iso(NOW+timedelta(minutes=1))},{'start':'2026-01-02T12:00:00.000000001Z'}):
            with self.assertRaises(ExportError):self.get(sdk,{**config(),**change})
        self.assertEqual(sdk.calls,[])
        sdk.terminal.tradeapi_disabled=False
        with self.assertRaises(ExportError):self.get(sdk)
        self.assertEqual(sdk.calls,['terminal_info'])
    def test_live_account_mode_rejected_before_market_data(self):
        sdk=FakeSDK();sdk.account.trade_mode=1
        with self.assertRaisesRegex(ExportError,'demo account'):
            self.get(sdk)
        self.assertEqual(sdk.calls,['terminal_info','account_info'])
        self.assertNotIn('login',str(self.get(FakeSDK())))
        self.assertNotIn('balance',str(self.get(FakeSDK())))
    def test_account_mode_change_during_read_fails_closed(self):
        sdk=FakeSDK();read_rates=sdk.copy_rates_range
        def switch_account(*args):
            rows=read_rates(*args);sdk.account.trade_mode=1;return rows
        sdk.copy_rates_range=switch_account
        with self.assertRaisesRegex(ExportError,'demo account'):
            self.get(sdk)
        self.assertFalse(any(type(call) is tuple and call[0]=='ticks' for call in sdk.calls))
    def test_contract_type_currency_expiry_and_exact_symbol(self):
        for change in ({'expected_currency_profit':'EUR'},{'expected_calc_mode':1},{'instrument_kind':'exchange_future'},{'symbol':'XAUUSD.other'},{'expected_expiration_time':int(START.timestamp())}):
            with self.assertRaises(ExportError):self.get(FakeSDK(),{**config(),**change})
    def test_cap_timestamp_and_duplicate_bar_fail_closed(self):
        sdk=FakeSDK();sdk.ticks=[sdk.ticks[0]]*(MAX_TICKS+1)
        with self.assertRaisesRegex(ExportError,'tick cap'):self.get(sdk)
        sdk=FakeSDK();sdk.ticks[0]['time']+=1
        with self.assertRaisesRegex(ExportError,'timestamp'):self.get(sdk)
        sdk=FakeSDK();sdk.bars.insert(1,copy.deepcopy(sdk.bars[0]))
        with self.assertRaisesRegex(ExportError,'duplicate'):self.get(sdk)
    def test_inspection_no_history_or_account_fields(self):
        sdk=FakeSDK();out=inspect_contract(sdk,config()['symbol'])
        self.assertEqual(out['native_calc_mode'],3);self.assertEqual(out['native_chart_mode'],0)
        self.assertEqual(sdk.calls,['terminal_info','account_info',('symbol_info',config()['symbol']),'terminal_info','account_info'])
        self.assertNotIn('private_path',out);self.assertNotIn('account_number',out);self.assertNotIn('login',out);self.assertNotIn('balance',out)
    def test_terminal_unadvanced_current_bar_not_exported(self):
        sdk=FakeSDK();sdk.current_open=int((START+timedelta(minutes=1)).timestamp())
        self.assertEqual(len(self.get(sdk)['bars']),1)
        self.assertEqual(self.get(sdk)['instrument']['native_chart_mode'],0)
    def test_real_volume_never_use_tick_count(self):
        sdk=FakeSDK();sdk.bars[0]['real_volume']=25
        self.assertIsNone(self.get(sdk)['bars'][0]['volume'])
        self.assertEqual(self.get(sdk,{**config(),'real_volume_verified':True})['bars'][0]['volume'],'25')
        self.assertIsNone(self.get(sdk,{**config(),'real_volume_verified':True})['bars'][1]['volume'])
    def test_bars_only_does_not_read_ticks(self):
        sdk=FakeSDK();doc=collect_export(sdk,config(),clock=lambda:NOW,include_ticks=False)
        self.assertEqual(doc['export_level'],'bars_only');self.assertEqual(doc['ticks'],[])
        self.assertFalse(any(type(call) is tuple and call[0]=='ticks' for call in sdk.calls))
    def test_bar_only_translation_shape_and_tamper(self):
        a=self.get(FakeSDK('XAUUSD.DEMO'),config('XAUUSD.DEMO'));b=self.get(FakeSDK('XAGUSD.DEMO'),config('XAGUSD.DEMO'))
        args=dict(market='MT5_CFD',timezone_name='UTC',calendar_source='caller-declared broker hours',sessions=[{'open':iso(START),'close':iso(END)}],evaluation_start=iso(START+timedelta(minutes=1)),evaluation_end=iso(END),availability_delay_ms=0)
        out=translate_bar_only_import(a,b,**args)
        self.assertEqual(set(out),{'source_description','rights_to_store','availability_delay_ms','retrieved_at','market','timezone','calendar_source','sessions','evaluation_start','evaluation_end','bars','quotes','trades'})
        self.assertEqual(len(out['bars']),4);self.assertEqual(out['quotes'],[]);self.assertEqual(out['trades'],[]);self.assertIn('sizes/trade identity absent',out['source_description']);self.assertIsNone(out['bars'][0]['volume'])
        bad=copy.deepcopy(a);bad['bars'][0]['close']='1980'
        with self.assertRaisesRegex(ExportError,'digest'):translate_bar_only_import(bad,b,**args)
        with self.assertRaisesRegex(ExportError,'distinct'):translate_bar_only_import(a,a,**args)
        with self.assertRaisesRegex(ExportError,'native broker symbol not compatible'):translate_bar_only_import(self.get(),b,**args)
if __name__=='__main__':unittest.main()
