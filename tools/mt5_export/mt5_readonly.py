from __future__ import annotations

from datetime import datetime,timedelta,timezone
from decimal import Decimal,localcontext
from hashlib import sha256
import json
import operator
import re
from typing import Any

UTC=timezone.utc
MAX_TICKS=5_000
MAX_EXPORT_BYTES=1_000_000
SYMBOL_RE=re.compile(r'[A-Za-z0-9._/#-]{1,48}')
LABEL_RE=re.compile(r'[A-Za-z0-9._:/-]{1,128}')
CONFIG_FIELDS={'broker_feed','symbol','instrument_kind','expected_calc_mode','expected_chart_mode','chart_price_basis','expected_currency_base','expected_currency_profit','expected_expiration_time','start','end','rights_to_store','rights_reference','real_volume_verified'}

class ExportError(ValueError):
    pass

def _timestamp(value:object)->datetime:
    if type(value) is not str or len(value)>40 or not re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?Z',value):raise ExportError('UTC ISO Z timestamp required')
    try:out=datetime.fromisoformat(value[:-1]+'+00:00')
    except (ValueError,TypeError):raise ExportError('invalid UTC timestamp') from None
    if out.year<2000 or out.year>2099:raise ExportError('timestamp outside supported range')
    return out

def _iso(value:datetime)->str:
    return value.astimezone(UTC).isoformat().replace('+00:00','Z')

def _clock(value:datetime)->datetime:
    if type(value) is not datetime or value.tzinfo is None or value.utcoffset() is None:raise ExportError('aware capture clock required')
    return value.astimezone(UTC)

def _int(value:object,name:str,*,max_value:int=10**14)->int:
    if isinstance(value,bool):raise ExportError(name+' must be integer')
    try:out=operator.index(value)
    except (TypeError,ValueError,OverflowError):raise ExportError(name+' must be integer') from None
    if not 0<=out<=max_value:raise ExportError(name+' outside supported range')
    return out

def _decimal(value:object,name:str,*,positive:bool=False)->Decimal:
    if isinstance(value,bool):raise ExportError(name+' must be numeric')
    try:out=Decimal(str(value))
    except Exception:raise ExportError(name+' must be numeric') from None
    if not out.is_finite() or out<0 or (positive and out==0) or len(out.as_tuple().digits)>30 or (out and not -18<=out.adjusted()<=18):raise ExportError(name+' outside supported magnitude')
    return out

def _fmt(value:Decimal)->str:
    if value==0:return '0'
    t=format(value,'f')
    return t.rstrip('0').rstrip('.') if '.' in t else t

def _field(row:Any,key:str):
    try:return row[key]
    except (TypeError,KeyError,IndexError,ValueError):raise ExportError('missing source field '+key) from None

def _attr(info:Any,key:str):
    if not hasattr(info,key):raise ExportError('missing symbol property '+key)
    return getattr(info,key)

def _label(value:object,name:str)->str:
    if type(value) is not str or not LABEL_RE.fullmatch(value):raise ExportError(name+' invalid; use public identifier, never credentials')
    return value

def _config(config:dict,now:datetime)->tuple[datetime,datetime]:
    if type(config) is not dict or set(config)!=CONFIG_FIELDS:raise ExportError('exact export config fields required')
    if config['rights_to_store'] is not True:raise ExportError('explicit export/storage rights required')
    if type(config['real_volume_verified']) is not bool:raise ExportError('explicit real-volume semantics verification required')
    _label(config['broker_feed'],'broker feed');_label(config['rights_reference'],'rights reference')
    if type(config['symbol']) is not str or not SYMBOL_RE.fullmatch(config['symbol']):raise ExportError('explicit broker symbol required')
    if config['instrument_kind'] not in ('broker_otc_cfd','broker_spot','exchange_future'):raise ExportError('explicit broker contract classification required')
    for key in ('expected_currency_base','expected_currency_profit'):
        if type(config[key]) is not str or not re.fullmatch(r'[A-Z0-9]{2,12}',config[key]):raise ExportError(key+' invalid')
    _int(config['expected_calc_mode'],'expected calc mode',max_value=255)
    _int(config['expected_chart_mode'],'expected chart mode',max_value=255)
    if config['chart_price_basis'] not in ('bid','last','unknown'):raise ExportError('explicit chart basis required')
    expiration=_int(config['expected_expiration_time'],'expected expiration')
    start,end=_timestamp(config['start']),_timestamp(config['end'])
    if start.second or start.microsecond or end.second or end.microsecond or not start<end<=now or end-start>timedelta(hours=1):raise ExportError('closed aligned UTC range, maximum 60 minutes required')
    if config['instrument_kind']=='exchange_future' and not expiration:raise ExportError('dated futures expiration required')
    if config['instrument_kind']=='broker_spot' and expiration:raise ExportError('spot classification conflicts with dated contract')
    if expiration and end.timestamp()>expiration:raise ExportError('range crosses contract expiration')
    return start,end

def _instrument(sdk,config,start):
    info=sdk.symbol_info(config['symbol'])
    if info is None:raise ExportError('explicit broker symbol not found')
    if _attr(info,'name')!=config['symbol'] or _attr(info,'custom') is not False:raise ExportError('symbol identity/custom instrument mismatch')
    if _attr(info,'visible') is not True or _attr(info,'select') is not True:raise ExportError('display/enable exact symbol manually in the terminal')
    checks=(('trade_calc_mode','expected_calc_mode'),('chart_mode','expected_chart_mode'),('currency_base','expected_currency_base'),('currency_profit','expected_currency_profit'),('expiration_time','expected_expiration_time'))
    for source,expected in checks:
        if _attr(info,source)!=config[expected]:raise ExportError('broker contract metadata mismatch: '+source)
    begins=_int(_attr(info,'start_time'),'contract start')
    if begins and start.timestamp()<begins:raise ExportError('range predates contract start')
    return {'symbol':config['symbol'],'kind':config['instrument_kind'],'classification':'caller_verified_broker_contract_not_inferred_from_symbol','calc_mode':_int(_attr(info,'trade_calc_mode'),'calc mode',max_value=255),'native_chart_mode':_int(_attr(info,'chart_mode'),'chart mode',max_value=255),'chart_price_basis':config['chart_price_basis'],'chart_basis_verification':'caller asserted, native mode matched','currency_base':config['expected_currency_base'],'currency_profit':config['expected_currency_profit'],'expiration_time':config['expected_expiration_time'],'start_time':begins,'price_digits':_int(_attr(info,'digits'),'digits',max_value=18),'point':_fmt(_decimal(_attr(info,'point'),'point',positive=True)),'tick_size':_fmt(_decimal(_attr(info,'trade_tick_size'),'tick size',positive=True)),'contract_size':_fmt(_decimal(_attr(info,'trade_contract_size'),'contract size',positive=True))}

def _bars(sdk,config,start,end):
    current=sdk.copy_rates_from_pos(config['symbol'],sdk.TIMEFRAME_M1,0,1)
    if current is None or len(current)!=1:raise ExportError('terminal current M1 bar unavailable; closure cannot be verified')
    current_open=_int(_field(current[0],'time'),'terminal current M1 open')
    if current_open%60:raise ExportError('terminal current M1 open not aligned')
    rows=sdk.copy_rates_range(config['symbol'],sdk.TIMEFRAME_M1,start,end)
    if rows is None or len(rows)>61:raise ExportError('bounded M1 rates unavailable')
    out=[];seen=set();last=-1
    for raw in rows:
        seconds=_int(_field(raw,'time'),'bar timestamp');t=datetime.fromtimestamp(seconds,UTC)
        if seconds%60 or seconds<=last:raise ExportError('non-monotonic, duplicate or unaligned M1 bar')
        last=seconds
        if not start<=t<end or t+timedelta(minutes=1)>end or seconds>=current_open:continue
        if seconds in seen:raise ExportError('duplicate M1 bar')
        seen.add(seconds)
        o,h,l,c=(_decimal(_field(raw,k),k,positive=True) for k in ('open','high','low','close'))
        if l>min(o,c) or h<max(o,c) or l>h:raise ExportError('invalid OHLC')
        real=_int(_field(raw,'real_volume'),'real volume');tick=_int(_field(raw,'tick_volume'),'tick count')
        out.append({'symbol':config['symbol'],'start':_iso(t),'end':_iso(t+timedelta(minutes=1)),**dict(zip(('open','high','low','close'),map(_fmt,(o,h,l,c)))),'volume':str(real) if config['real_volume_verified'] and real>0 else None,'tick_count':str(tick),'reported_real_volume':str(real),'bar_spread_points':str(_int(_field(raw,'spread'),'bar spread points'))})
    return out

def _ticks(sdk,config,start,end):
    raw=sdk.copy_ticks_from(config['symbol'],start,MAX_TICKS+1,sdk.COPY_TICKS_ALL)
    if raw is None or len(raw)>MAX_TICKS+1:raise ExportError('bounded tick history unavailable')
    out=[];last=-1
    bid_flag=_int(sdk.TICK_FLAG_BID,'bid flag');ask_flag=_int(sdk.TICK_FLAG_ASK,'ask flag')
    if not bid_flag or not ask_flag or bid_flag&ask_flag:raise ExportError('invalid SDK flag constants')
    for seq,row in enumerate(raw):
        ms=_int(_field(row,'time_msc'),'tick ms');second=_int(_field(row,'time'),'tick seconds')
        if second!=ms//1000 or ms<last:raise ExportError('inconsistent/non-monotonic tick timestamp')
        last=ms;t=datetime.fromtimestamp(second,UTC)+timedelta(milliseconds=ms%1000)
        if not start<=t<end:continue
        bid,ask,last_price=(_decimal(_field(row,k),k) for k in ('bid','ask','last'))
        flags=_int(_field(row,'flags'),'tick flags');real_size=_decimal(_field(row,'volume_real'),'reported last volume')
        valid=bid>0 and ask>=bid
        with localcontext() as ctx:
            ctx.prec=50
            spread=_fmt(ask-bid) if valid else None
        out.append({'symbol':config['symbol'],'t':_iso(t),'time_msc':str(ms),'source_sequence':seq,'bid':_fmt(bid) if bid else None,'ask':_fmt(ask) if ask else None,'spread_price':spread,'valid_price_pair':valid,'quote_change_flag':bool(flags&(bid_flag|ask_flag)),'bid_size':None,'ask_size':None,'last_price':_fmt(last_price) if last_price else None,'reported_last_volume':_fmt(real_size) if real_size else None,'reported_volume_integer':str(_int(_field(row,'volume'),'reported volume integer')),'flags':flags,'trade_id':None})
    if len(out)>MAX_TICKS:raise ExportError('tick cap reached within requested interval; partition shorter window')
    return out

def _terminal_safe(sdk):
    info=sdk.terminal_info()
    if info is None or _attr(info,'connected') is not True:raise ExportError('connected terminal required')
    if _attr(info,'trade_allowed') is not False or _attr(info,'tradeapi_disabled') is not True:raise ExportError('disable Algo Trading and external Python API trading first')
    # This tool is deliberately demo-only. Read only the account mode; never
    # serialize account_info(), which contains identifiers and financial data.
    account=sdk.account_info()
    demo_mode=getattr(sdk,'ACCOUNT_TRADE_MODE_DEMO',None)
    if account is None or demo_mode is None or _attr(account,'trade_mode')!=demo_mode:
        raise ExportError('connected demo account required')
    return info

def _json_bytes(value:dict)->bytes:
    return json.dumps(value,ensure_ascii=True,allow_nan=False,sort_keys=True,separators=(',',':')).encode('utf-8')

def _digest(value:dict)->str:return sha256(_json_bytes(value)).hexdigest()

def collect_export(sdk,config:dict,*,clock=lambda:datetime.now(UTC),include_ticks:bool=True)->dict:
    """Already connected SDK object. Read-only data methods only; no auth/session changes."""
    if type(include_ticks) is not bool:raise ExportError('explicit tick-capture choice required')
    before=_clock(clock());start,end=_config(config,before)
    _terminal_safe(sdk);instrument=_instrument(sdk,config,start)
    bars=_bars(sdk,config,start,end)
    # Re-check demo/read-only status before any optional second SDK read.
    _terminal_safe(sdk)
    ticks=_ticks(sdk,config,start,end) if include_ticks else []
    _terminal_safe(sdk)
    if instrument!=_instrument(sdk,config,start):raise ExportError('broker symbol metadata changed during retrieval')
    retrieved=_clock(clock())
    if retrieved<before:raise ExportError('retrieval clock moved backwards')
    version=sdk.version()
    if type(version) not in (tuple,list) or len(version)<2:raise ExportError('terminal version unavailable')
    out={'schema':'trade-x-mt5-retrospective-export-v1','source_kind':'caller_supplied_broker_terminal_history','broker_feed':config['broker_feed'],'broker_identity_verified':False,'instrument':instrument,'timeframe':'1m','export_level':'bars_and_ticks' if include_ticks else 'bars_only','timestamp_basis':'SDK documented UTC, broker actual mapping not yet verified','timestamp_precision':{'bars':'seconds','ticks':'milliseconds'},'market_coverage':'returned rows only; entitlement/calendar/history completeness not verified','as_observed':False,'synthetic':False,'rights_to_store_asserted':True,'rights_reference':config['rights_reference'],'real_volume_semantics_asserted':config['real_volume_verified'],'requested_start':_iso(start),'requested_end':_iso(end),'retrieval_started_at':_iso(before),'retrieved_at':_iso(retrieved),'terminal_build':_int(version[1],'terminal build',max_value=10**7),'bars':bars,'ticks':ticks,'missing_fields':['per-side displayed bid/ask sizes','stable trade IDs','verified exchange trade classification','independent benchmark/session/calendar coverage']}
    out['content_sha256']=_digest(out)
    if len(_json_bytes(out))>MAX_EXPORT_BYTES:raise ExportError('export byte cap; partition shorter window')
    return out

def _check_seal(document:dict)->dict:
    if type(document) is not dict or document.get('schema')!='trade-x-mt5-retrospective-export-v1' or document.get('as_observed') is not False or document.get('rights_to_store_asserted') is not True:raise ExportError('retrospective MT5 export required')
    unsigned=dict(document);digest=unsigned.pop('content_sha256',None)
    if digest!=_digest(unsigned) or len(_json_bytes(document))>MAX_EXPORT_BYTES:raise ExportError('export digest or byte bound invalid')
    return document

def translate_bar_only_import(asset_export:dict,benchmark_export:dict,*,market:str,timezone_name:str,calendar_source:str,sessions:list,evaluation_start:str,evaluation_end:str,availability_delay_ms:int)->dict:
    """Exact current 8F caller-owned M1 input shape. Explicitly no L1/real trade claims."""
    a,b=(_check_seal(x) for x in (asset_export,benchmark_export))
    if (a['broker_feed'],a['requested_start'],a['requested_end'])!=(b['broker_feed'],b['requested_start'],b['requested_end']) or a['instrument']['symbol']==b['instrument']['symbol']:raise ExportError('distinct symbols and matching broker/window required')
    if not a['bars'] or not b['bars']:raise ExportError('paired closed bar evidence missing')
    if any(not re.fullmatch(r'[A-Z0-9][A-Z0-9.\-/]{0,15}',x['instrument']['symbol']) for x in (a,b)):raise ExportError('native broker symbol not compatible with Trade-X pinned symbol; explicit alias mapping not yet supported')
    if type(availability_delay_ms) is not int or not 0<=availability_delay_ms<60_000:raise ExportError('M1 retrospective delay assumption out of bounds')
    retrieval=max((a['retrieved_at'],b['retrieved_at']),key=_timestamp)
    eval_start,eval_end=_timestamp(evaluation_start),_timestamp(evaluation_end)
    if not _timestamp(a['requested_start'])<=eval_start<eval_end<=_timestamp(a['requested_end']):raise ExportError('evaluation must be inside exported window')
    bar_fields=('symbol','start','end','open','high','low','close','volume')
    bars=[{k:row[k] for k in bar_fields} for document in (a,b) for row in document['bars']]
    pair_digest=_digest({'asset':a['content_sha256'],'benchmark':b['content_sha256']})
    result={'source_description':'MT5 broker M1 only; BBO sizes/trade identity absent; pair digest '+pair_digest,'rights_to_store':True,'availability_delay_ms':availability_delay_ms,'retrieved_at':retrieval,'market':market,'timezone':timezone_name,'calendar_source':calendar_source,'sessions':sessions,'evaluation_start':evaluation_start,'evaluation_end':evaluation_end,'bars':bars,'quotes':[],'trades':[]}
    if len(_json_bytes(result))>MAX_EXPORT_BYTES:raise ExportError('translated import byte cap')
    return result

def _read_config(path):
    from pathlib import Path
    def no_dupes(pairs):
        out={}
        for k,v in pairs:
            if k in out:raise ExportError('duplicate config key')
            out[k]=v
        return out
    with Path(path).open('rb') as f:raw=f.read(16385)
    if len(raw)>16384:raise ExportError('config too large')
    return json.loads(raw,object_pairs_hook=no_dupes)

def inspect_contract(sdk,symbol:str)->dict:
    if type(symbol) is not str or not SYMBOL_RE.fullmatch(symbol):raise ExportError('explicit symbol required')
    _terminal_safe(sdk);info=sdk.symbol_info(symbol)
    if info is None or _attr(info,'name')!=symbol or _attr(info,'custom') is not False:raise ExportError('exact noncustom symbol required')
    result={'schema':'trade-x-mt5-contract-inspection-v1','symbol':symbol,'native_calc_mode':_int(_attr(info,'trade_calc_mode'),'calc mode',max_value=255),'native_chart_mode':_int(_attr(info,'chart_mode'),'chart mode',max_value=255),'currency_base':_attr(info,'currency_base'),'currency_profit':_attr(info,'currency_profit'),'expiration_time':_int(_attr(info,'expiration_time'),'expiration'),'start_time':_int(_attr(info,'start_time'),'start'),'price_digits':_int(_attr(info,'digits'),'digits',max_value=18),'point':_fmt(_decimal(_attr(info,'point'),'point',positive=True)),'tick_size':_fmt(_decimal(_attr(info,'trade_tick_size'),'tick size',positive=True)),'contract_size':_fmt(_decimal(_attr(info,'trade_contract_size'),'contract size',positive=True)),'visible_selected':_attr(info,'visible') is True and _attr(info,'select') is True,'instrument_classification':'not inferred; verify broker contract documentation'}
    for key in ('currency_base','currency_profit'):
        if type(result[key]) is not str or not re.fullmatch(r'[A-Z0-9]{2,12}',result[key]):raise ExportError('unexpected currency property')
    _terminal_safe(sdk)
    return result

def _run_local_worker(terminal,config_path=None,inspect_symbol=None,include_ticks=True):
    from pathlib import Path
    import sys
    if sys.platform!='win32':raise ExportError('local Windows terminal only')
    chosen=Path(terminal)
    if not chosen.is_absolute() or chosen.name.lower() not in ('terminal64.exe','terminal.exe') or not chosen.is_file():raise ExportError('exact existing MT5 executable required')
    config=None if inspect_symbol is not None else _read_config(config_path)
    if config is not None:_config(config,datetime.now(UTC))
    import MetaTrader5 as sdk
    if not sdk.initialize(str(chosen),timeout=5000):raise ExportError('terminal connection failed')
    try:
        info=_terminal_safe(sdk)
        if Path(_attr(info,'path')).resolve()!=chosen.parent.resolve():raise ExportError('unexpected terminal installation')
        return inspect_contract(sdk,inspect_symbol) if inspect_symbol is not None else collect_export(sdk,config,include_ticks=include_ticks)
    finally:sdk.shutdown()

def main()->int:
    import argparse,subprocess,sys
    from pathlib import Path
    parser=argparse.ArgumentParser(description='Bounded historical MT5 market-data export; no orders')
    parser.add_argument('--terminal',required=True);parser.add_argument('--config');parser.add_argument('--inspect-symbol');parser.add_argument('--output')
    parser.add_argument('--bars-only',action='store_true',help='skip tick retrieval; suitable for the existing M1 retrospective importer')
    parser.add_argument('--ack-sdk-may-launch',action='store_true');parser.add_argument('--_worker',action='store_true',help=argparse.SUPPRESS)
    args=parser.parse_args()
    if not args.ack_sdk_may_launch:parser.error('SDK may launch the explicitly selected terminal; operator acknowledgement required')
    if bool(args.config)==bool(args.inspect_symbol):parser.error('choose exactly one: --config or --inspect-symbol')
    try:
        if args._worker:
            document=_run_local_worker(args.terminal,args.config,args.inspect_symbol,include_ticks=not args.bars_only);sys.stdout.buffer.write(_json_bytes(document));return 0
        if sys.platform!='win32':raise ExportError('Windows terminal only')
        if args.inspect_symbol:
            if args.output:raise ExportError('inspection only prints contract metadata')
            child=subprocess.run([sys.executable,str(Path(__file__).resolve()),'--terminal',args.terminal,'--inspect-symbol',args.inspect_symbol,'--ack-sdk-may-launch','--_worker'],capture_output=True,timeout=60,check=False)
            if child.returncode or len(child.stdout)>4096:raise ExportError('contract inspection failed')
            doc=json.loads(child.stdout)
            if doc.get('schema')!='trade-x-mt5-contract-inspection-v1':raise ExportError('invalid contract inspection')
            print(json.dumps(doc,indent=2));return 0
        if not args.output:raise ExportError('explicit output path required')
        target=Path(args.output)
        if target.exists() or not target.parent.is_dir():raise ExportError('output must be new file in existing project folder')
        child=subprocess.run([sys.executable,str(Path(__file__).resolve()),'--terminal',args.terminal,'--config',args.config,*(['--bars-only'] if args.bars_only else []),'--ack-sdk-may-launch','--_worker'],capture_output=True,timeout=60,check=False)
        if child.returncode or len(child.stdout)>MAX_EXPORT_BYTES:raise ExportError('local read-only capture failed; check terminal/settings/metadata/partition')
        document=_check_seal(json.loads(child.stdout));payload=_json_bytes(document)
        with target.open('xb') as f:
            try:f.write(payload)
            except BaseException:
                f.close();target.unlink(missing_ok=True);raise
        print('Read-only retrospective export saved. No trade eligibility claim.');return 0
    except (Exception,KeyboardInterrupt):
        print('MT5 export unavailable; verify selected terminal, safe settings, contract metadata, rights and window.',file=sys.stderr);return 1

if __name__=='__main__':raise SystemExit(main())
