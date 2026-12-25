"""CLI roundtrip to the existing 8F import shape; mock data only."""
import json
from pathlib import Path
import tempfile
import unittest
from datetime import timedelta
from test_mt5_readonly import FakeSDK,START,iso,config
from mt5_readonly import collect_export,_json_bytes,_digest
from mt5_to_quant_import import build_import,main

def export(symbol):
    sdk=FakeSDK(symbol)
    sdk.bars=[{**sdk.bars[0],'time':int((START+timedelta(minutes=i)).timestamp())} for i in range(31)]
    sdk.current_open=int((START+timedelta(minutes=30)).timestamp())
    end=START+timedelta(minutes=30)
    return collect_export(sdk,{**config(symbol),'end':iso(end)},clock=lambda:end+timedelta(minutes=1),include_ticks=False)

class MT5ToQuantImportTests(unittest.TestCase):
    def files(self,root):
        start=START;end=start+timedelta(minutes=30)
        asset=root/'asset.json';bench=root/'benchmark.json';cfg=root/'config.json'
        asset.write_bytes(_json_bytes(export('XAUUSD.DEMO')));bench.write_bytes(_json_bytes(export('XAGUSD.DEMO')))
        config_doc={'market':'MT5_CFD','timezone_name':'UTC','calendar_source':'fixture calendar','sessions':[{'open':iso(start),'close':iso(end)}],'evaluation_start':iso(end-timedelta(minutes=2)),'evaluation_end':iso(end-timedelta(minutes=1)),'availability_delay_ms':0}
        cfg.write_text(json.dumps(config_doc),encoding='utf-8')
        return asset,bench,cfg

    def test_build_import_matches_existing_8f_shape_and_has_no_l1(self):
        with tempfile.TemporaryDirectory() as temp:
            a,b,c=self.files(Path(temp));result=build_import(a,b,c,confirm_rights=True)
            self.assertEqual(set(result),{'source_description','rights_to_store','availability_delay_ms','retrieved_at','market','timezone','calendar_source','sessions','evaluation_start','evaluation_end','bars','quotes','trades'})
            self.assertTrue(result['rights_to_store']);self.assertEqual(len(result['bars']),60)
            self.assertEqual(result['quotes'],[]);self.assertEqual(result['trades'],[])
            self.assertIn('BBO sizes/trade identity absent',result['source_description']);self.assertNotIn('login',json.dumps(result));self.assertNotIn('balance',json.dumps(result))
            # Run the same strict parser used by the existing authenticated 8F
            # route with an exact-symbol pinned strategy; this is validation
            # only and does not persist or send the dataset anywhere.
            from app.strategy_lab.quant_import import parse_retrospective_import
            from app.strategy_lab.quant_spec import QUANT_PARAMETERS,parse_quant_spec
            params={**QUANT_PARAMETERS,'asset_symbol':'XAUUSD.DEMO','benchmark_symbol':'XAGUSD.DEMO'}
            config,policy=parse_quant_spec('mt5-import-test-version',params)
            dataset=parse_retrospective_import(result,config,policy)
            self.assertEqual(dataset.source_kind,'caller_supplied_retrospective')
            self.assertEqual(len(dataset.asset_bars),30);self.assertEqual(len(dataset.benchmark_bars),30)
            self.assertEqual(dataset.quotes,());self.assertEqual(dataset.trades,())

    def test_cli_exclusive_output_and_reuse(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);a,b,c=self.files(root);out=root/'normalized.json'
            args=['--asset-export',str(a),'--benchmark-export',str(b),'--config',str(c),'--output',str(out),'--confirm-rights-to-store']
            self.assertEqual(main(args),0);saved=out.read_bytes();self.assertEqual(json.loads(saved)['quotes'],[])
            self.assertEqual(main(args),1);self.assertEqual(out.read_bytes(),saved)

    def test_confirmation_and_seal_are_required(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);a,b,c=self.files(root)
            with self.assertRaisesRegex(ValueError,'rights'):
                build_import(a,b,c,confirm_rights=False)
            broken=json.loads(a.read_text());broken['bars'][0]['close']='999';a.write_text(json.dumps(broken))
            with self.assertRaisesRegex(ValueError,'digest'):
                build_import(a,b,c,confirm_rights=True)

    def test_malformed_resealed_export_and_config_fail_without_output(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);a,b,c=self.files(root);out=root/'must-not-exist.json'
            broken=json.loads(a.read_text());broken['instrument']=None
            unsigned={key:value for key,value in broken.items() if key!='content_sha256'}
            broken['content_sha256']=_digest(unsigned);a.write_text(json.dumps(broken))
            args=['--asset-export',str(a),'--benchmark-export',str(b),'--config',str(c),'--output',str(out),'--confirm-rights-to-store']
            self.assertEqual(main(args),1);self.assertFalse(out.exists())
            # Restore good source; malformed calendar config must also fail closed.
            a.write_bytes(_json_bytes(export('XAUUSD.DEMO')))
            malformed=json.loads(c.read_text());malformed['sessions']='not-an-array';c.write_text(json.dumps(malformed))
            self.assertEqual(main(args),1);self.assertFalse(out.exists())

if __name__=='__main__':unittest.main()
