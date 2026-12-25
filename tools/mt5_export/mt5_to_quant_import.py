"""Convert two sealed, caller-owned MT5 demo exports to the existing 8F JSON import.

This utility does not connect to MetaTrader, fetch data, verify broker rights,
create signals, or submit orders. It only verifies the sealed export pair and
normalizes closed M1 bars for Trade-X's existing retrospective-import screen.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import sys
from datetime import datetime,timezone,timedelta

from mt5_readonly import ExportError, MAX_EXPORT_BYTES, translate_bar_only_import, _json_bytes, _timestamp, _decimal, _digest, _check_seal

MAX_CONFIG_BYTES=16_384
CONFIG_FIELDS={'market','timezone_name','calendar_source','sessions','evaluation_start','evaluation_end','availability_delay_ms'}
EXPORT_FIELDS={'schema','source_kind','broker_feed','broker_identity_verified','instrument','timeframe','export_level','timestamp_basis','timestamp_precision','market_coverage','as_observed','synthetic','rights_to_store_asserted','rights_reference','real_volume_semantics_asserted','requested_start','requested_end','retrieval_started_at','retrieved_at','terminal_build','bars','ticks','missing_fields','content_sha256'}
INSTRUMENT_FIELDS={'symbol','kind','classification','calc_mode','native_chart_mode','chart_price_basis','chart_basis_verification','currency_base','currency_profit','expiration_time','start_time','price_digits','point','tick_size','contract_size'}
BAR_FIELDS={'symbol','start','end','open','high','low','close','volume','tick_count','reported_real_volume','bar_spread_points'}
ISO_OFFSET_RE=re.compile(r'^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,9})?(?:Z|[+-]\d{2}:\d{2})$')

def _read_json(path:Path,maximum:int)->dict:
    with path.open('rb') as handle: raw=handle.read(maximum+1)
    if len(raw)>maximum:raise ExportError('input/config exceeds byte limit')
    def no_dupes(pairs):
        value={}
        for key,item in pairs:
            if key in value:raise ExportError('duplicate JSON key')
            value[key]=item
        return value
    try:out=json.loads(raw,object_pairs_hook=no_dupes)
    except (UnicodeDecodeError,json.JSONDecodeError,RecursionError):raise ExportError('invalid JSON file') from None
    if type(out) is not dict:raise ExportError('JSON object required')
    return out

def _import_time(value:object,name:str)->datetime:
    if type(value) is not str or len(value)>40 or not ISO_OFFSET_RE.fullmatch(value):raise ExportError(name+' must be offset-aware ISO time')
    try:out=datetime.fromisoformat(value.replace('Z','+00:00'))
    except (ValueError,TypeError,OverflowError):raise ExportError(name+' invalid') from None
    if out.tzinfo is None or out.utcoffset() is None:raise ExportError(name+' timezone required')
    return out.astimezone(timezone.utc)

def _validate_export(document:dict)->dict:
    """Accept only the exact v1 bars-only envelope this exporter produces."""
    document=_check_seal(document)
    if set(document)!=EXPORT_FIELDS:raise ExportError('exact sealed MT5 export fields required')
    if document['export_level']!='bars_only' or document['ticks']!=[]:raise ExportError('bars-only MT5 export required')
    if document['timeframe']!='1m' or document['broker_identity_verified'] is not False or document['as_observed'] is not False or document['synthetic'] is not False:raise ExportError('retrospective M1 source flags required')
    instrument=document['instrument']
    if type(instrument) is not dict or set(instrument)!=INSTRUMENT_FIELDS:raise ExportError('exact instrument metadata required')
    symbol=instrument.get('symbol')
    if type(symbol) is not str or not re.fullmatch(r'[A-Z0-9][A-Z0-9.\-/]{0,15}',symbol):raise ExportError('native symbol is not compatible with Trade-X')
    start,end=(_timestamp(document[key]) for key in ('requested_start','requested_end'))
    if start.second or start.microsecond or end.second or end.microsecond or not start<end<=start+timedelta(hours=1):raise ExportError('aligned export window of at most 60 minutes required')
    retrieval_started,retrieved=(_timestamp(document[key]) for key in ('retrieval_started_at','retrieved_at'))
    if not end<=retrieval_started<=retrieved<=datetime.now(timezone.utc):raise ExportError('retrieval times must follow the closed window and not be in the future')
    rows=document['bars']
    if type(rows) is not list or not 1<=len(rows)<=60:raise ExportError('1..60 closed M1 bars required')
    previous=None
    for row in rows:
        if type(row) is not dict or set(row)!=BAR_FIELDS or row.get('symbol')!=symbol:raise ExportError('exact matching M1 bar fields required')
        bar_start,bar_end=(_timestamp(row[key]) for key in ('start','end'))
        if bar_start.second or bar_start.microsecond or bar_start<start or bar_end> end or bar_end-bar_start!=timedelta(minutes=1) or previous is not None and bar_start<=previous:raise ExportError('closed aligned monotonic M1 bars inside export window required')
        if any(type(row[key]) is not str for key in ('open','high','low','close')) or row['volume'] is not None and type(row['volume']) is not str:raise ExportError('MT5 numeric fields must be canonical strings')
        opening,high,low,close=(_decimal(row[key],key,positive=True) for key in ('open','high','low','close'))
        if low>min(opening,close) or high<max(opening,close) or low>high:raise ExportError('invalid M1 OHLC')
        if row['volume'] is not None:_decimal(row['volume'],'volume')
        previous=bar_start
    return document

def _validate_import_config(config:dict,*,retrieved:datetime,start:datetime,end:datetime,bars:list)->dict:
    market=config['market'];zone=config['timezone_name'];source=config['calendar_source'];sessions=config['sessions']
    if type(market) is not str or not re.fullmatch(r'[A-Z0-9][A-Z0-9._-]{0,31}',market):raise ExportError('bounded uppercase market required')
    if type(zone) is not str or len(zone)>64 or not re.fullmatch(r'(?:UTC|[A-Za-z0-9._+-]+(?:/[A-Za-z0-9._+-]+)*)',zone) or any(part in ('.','..') for part in zone.split('/')):raise ExportError('IANA-style timezone name required')
    if type(source) is not str or not source.strip() or len(source)>160 or any(ord(char)<32 for char in source):raise ExportError('declared calendar source required')
    if type(sessions) is not list or not 1<=len(sessions)<=128:raise ExportError('1..128 declared sessions required')
    normalized=[]
    for row in sessions:
        if type(row) is not dict or set(row)!={'open','close'}:raise ExportError('session must contain only open and close')
        session_open,session_close=(_import_time(row[key],'session '+key) for key in ('open','close'))
        if not timedelta(0)<session_close-session_open<=timedelta(days=1):raise ExportError('session duration must be at most one day')
        normalized.append((session_open,session_close))
    normalized.sort()
    if any(left[1]>right[0] for left,right in zip(normalized,normalized[1:])) or normalized[-1][1]-normalized[0][0]>timedelta(days=366):raise ExportError('sessions must not overlap or span more than one year')
    for bar in bars:
        bs,be=_import_time(bar['start'],'bar start'),_import_time(bar['end'],'bar end')
        if not any(opened<=bs and be<=closed for opened,closed in normalized):raise ExportError('each bar must fit one declared session')
    evaluation_start,evaluation_end=(_import_time(config[key],'evaluation '+key) for key in ('evaluation_start','evaluation_end'))
    if not start<=evaluation_start<evaluation_end<=end or evaluation_end>retrieved or evaluation_end-evaluation_start>timedelta(days=31):raise ExportError('evaluation must be historical and inside the export window')
    delay=config['availability_delay_ms']
    if type(delay) is not int or not 0<=delay<60_000:raise ExportError('M1 availability delay must be an integer below 60 seconds')
    return config

def build_import(asset_path:Path,benchmark_path:Path,config_path:Path,*,confirm_rights:bool)->dict:
    if not confirm_rights:raise ExportError('confirm you have rights to use and store the data')
    config=_read_json(config_path,MAX_CONFIG_BYTES)
    if set(config)!=CONFIG_FIELDS:raise ExportError('exact import config fields required')
    if type(config['availability_delay_ms']) is not int or isinstance(config['availability_delay_ms'],bool):raise ExportError('integer availability_delay_ms required')
    if type(config['sessions']) is not list:raise ExportError('sessions array required')
    asset=_validate_export(_read_json(asset_path,MAX_EXPORT_BYTES));benchmark=_validate_export(_read_json(benchmark_path,MAX_EXPORT_BYTES))
    if asset['broker_feed']!=benchmark['broker_feed'] or asset['requested_start']!=benchmark['requested_start'] or asset['requested_end']!=benchmark['requested_end']:raise ExportError('asset and benchmark must share feed and exact export window')
    start,end=(_timestamp(asset[key]) for key in ('requested_start','requested_end'))
    retrieved=max(_timestamp(asset['retrieved_at']),_timestamp(benchmark['retrieved_at']))
    _validate_import_config(config,retrieved=retrieved,start=start,end=end,bars=asset['bars']+benchmark['bars'])
    return translate_bar_only_import(asset,benchmark,market=config['market'],timezone_name=config['timezone_name'],calendar_source=config['calendar_source'],sessions=config['sessions'],evaluation_start=config['evaluation_start'],evaluation_end=config['evaluation_end'],availability_delay_ms=config['availability_delay_ms'])

def main(argv:list[str]|None=None)->int:
    parser=argparse.ArgumentParser(description='Convert a sealed MT5 demo export pair for Trade-X retrospective M1 import only.')
    parser.add_argument('--asset-export',required=True,type=Path);parser.add_argument('--benchmark-export',required=True,type=Path)
    parser.add_argument('--config',required=True,type=Path,help='caller-declared market/calendar/evaluation JSON')
    parser.add_argument('--output',required=True,type=Path,help='new JSON file; existing files are never overwritten')
    parser.add_argument('--confirm-rights-to-store',action='store_true',help='confirm your actual broker terms allow this use and retention')
    args=parser.parse_args(argv)
    try:
        document=build_import(args.asset_export,args.benchmark_export,args.config,confirm_rights=args.confirm_rights_to_store)
        payload=_json_bytes(document)
        if len(payload)>MAX_EXPORT_BYTES:raise ExportError('converted dataset exceeds byte limit')
        # Exclusive create prevents accidental overwrite or symlink-follow writes.
        fd=os.open(args.output,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        try:
            with os.fdopen(fd,'wb') as handle:handle.write(payload)
        except BaseException:
            try:args.output.unlink(missing_ok=True)
            except OSError:pass
            raise
        print('Converted retrospective M1 import created; no data was fetched or uploaded.')
        return 0
    except (OSError,ValueError,TypeError,OverflowError,KeyError,IndexError,RecursionError):
        print('Conversion failed. Verify exact symbols, sealed exports, calendar, closed time range, rights and output path.',file=sys.stderr)
        return 1

if __name__=='__main__':raise SystemExit(main())
