"""Integration with the existing 8F parser; mocked historical broker data only."""
import unittest
from datetime import timedelta
from test_mt5_readonly import FakeSDK,START,iso,config
from mt5_readonly import collect_export,translate_bar_only_import

class TradeXImportTest(unittest.TestCase):
    def test_bar_only_abstains_without_microstructure(self):
        from app.strategy_lab.quant_spec import QUANT_PARAMETERS,parse_quant_spec
        from app.strategy_lab.quant_import import parse_retrospective_import
        from app.strategy_lab.quant_walkforward import run_quant_walk_forward
        end=START+timedelta(minutes=30)
        now=end+timedelta(minutes=2)
        def out(symbol):
            sdk=FakeSDK(symbol)
            sdk.bars=[{**sdk.bars[0],'time':int((START+timedelta(minutes=i)).timestamp())} for i in range(31)]
            sdk.current_open=int(end.timestamp())
            return collect_export(sdk,{**config(symbol),'end':iso(end)},clock=lambda:now)
        a,b=out('XAUUSD.DEMO'),out('XAGUSD.DEMO')
        d=translate_bar_only_import(a,b,market='MT5_CFD',timezone_name='UTC',calendar_source='mock session',sessions=[{'open':iso(START),'close':iso(end)}],evaluation_start=iso(end-timedelta(minutes=2)),evaluation_end=iso(end-timedelta(minutes=1)),availability_delay_ms=0)
        cfg,policy=parse_quant_spec('33333333-3333-4333-8333-333333333333',{**QUANT_PARAMETERS,'asset_symbol':'XAUUSD.DEMO','benchmark_symbol':'XAGUSD.DEMO'})
        dataset=parse_retrospective_import(d,cfg,policy,now_ns=int(now.timestamp())*10**9)
        result=run_quant_walk_forward(dataset,as_of_ns=dataset.retrieved_ns)
        self.assertEqual((len(dataset.asset_bars),len(dataset.benchmark_bars),result.scored_count),(30,30,1))
        self.assertTrue(all(not x.signaled and x.training_label is None for x in result.opportunities))
        self.assertFalse(dataset.quotes);self.assertFalse(dataset.trades)
if __name__=='__main__':unittest.main()
