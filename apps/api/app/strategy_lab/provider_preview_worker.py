from datetime import datetime
import json
import sys
from app.strategy_lab.provider_preview import PreviewQuery,ProviderPreviewError,download_preview,MAX_PREVIEW_BYTES,require_crypto_storage_rights


def _parse_query(data):
    if type(data) is not dict or set(data)!={'kind','symbols','start','end'} or type(data['symbols']) is not list:raise ValueError
    return PreviewQuery(data['kind'],tuple(data['symbols']),datetime.fromisoformat(data['start']),datetime.fromisoformat(data['end']))


def main():
    try:
        raw=sys.stdin.buffer.read(8193)
        if len(raw)>8192:raise ValueError
        data=json.loads(raw)
        if type(data) is dict and set(data)=={'queries'}:
            require_crypto_storage_rights()
            if type(data['queries']) is not list or len(data['queries'])!=2:raise ValueError
            trades,quotes=tuple(_parse_query(x) for x in data['queries'])
            if trades.kind!='crypto_trades' or quotes.kind!='crypto_quotes' or len(trades.symbols)!=2 or quotes.symbols!=(trades.symbols[0],) or trades.start!=quotes.start or trades.end!=quotes.end:raise ValueError
            result={'previews':[download_preview(trades),download_preview(quotes)]}
        else:result={'preview':download_preview(_parse_query(data))}
    except ProviderPreviewError as exc:result={'error':exc.code}
    except Exception:result={'error':'provider_worker_unavailable'}
    encoded=json.dumps(result,separators=(',',':')).encode('utf-8')
    if len(encoded)>MAX_PREVIEW_BYTES+1024:encoded=b'{"error":"provider_response_too_large"}'
    sys.stdout.buffer.write(encoded)

if __name__=='__main__':main()
