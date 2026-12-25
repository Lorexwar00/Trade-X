"""Owner-authored membership metadata, not securities master or provider grant."""
from datetime import datetime
from app.strategy_lab.core import _utc
from app.strategy_lab.advanced_contract import _timestamp
from app.strategy_lab.filter_pipeline import _shape
from app.strategy_lab.screening import Membership,parse_universe,resolve_universe,integer
from app.strategy_lab.persistence import result_payload

def parse_member_input(raw,now:datetime):
    p=_shape(raw,{'mic','symbol','currency','country','asset_class','timezone','listed_at','expected_revision','member','watchlisted','blacklisted'},'owner watchlist metadata');now=_utc(now);listed=_timestamp(p['listed_at']);rev=integer(p['expected_revision'],0,256)
    if type(p['member']) is not bool or not p['member'] and (p['watchlisted'] is not False or p['blacklisted'] is not False):raise ValueError('removed membership cannot be flagged')
    if type(p['mic']) is not str or ':' in p['mic'] or type(p['symbol']) is not str:raise ValueError('canonical exchange identifier required')
    item=Membership(p['mic']+':'+p['symbol'],p['mic'],p['symbol'],p['currency'],p['country'],p['asset_class'],p['timezone'],max(1,rev),now,now,listed,'active' if p['member'] else 'not_member',p['watchlisted'],p['blacklisted'],'owner_declared_membership')
    return (item.mic,item.symbol,item.currency,item.country,item.asset_class,item.timezone,item.listed_at,rev,p['member'],item.watchlisted,item.blacklisted)

def saved_universe(rows):
    # Authenticated DB rows only, owner authored metadata. This is not a right
    # to fetch, consume, store or export any provider market data.
    if type(rows) is not list:raise ValueError('invalid owner history')
    return parse_universe({'id':'owner-managed-watchlist','mode':'dynamic','source_kind':'caller_declared_retrospective','source_description':'Owner watchlist revisions (declared membership only; not verified listings or data rights)','rights_asserted':True,'observations':rows})

def watchlist_document(rows,now:datetime):
    if type(rows) is not list:raise ValueError('invalid owner watchlist history')
    if not rows:return {'schema':'owner-watchlist-v1','current':[],'history':[],'revision_count':0,'max_instruments':32,'max_revisions':256,'provider_verified':False,'source_scope':'owner_declared_membership_only','as_of':_utc(now).isoformat(),'universe_digest':None}
    u=saved_universe(rows);current,bad,digest=resolve_universe(u,_utc(now))
    if bad:raise ValueError('conflicting stored watchlist identity')
    return result_payload({'schema':'owner-watchlist-v1','current':tuple(current[k] for k in sorted(current)),'history':u.observations,'revision_count':len(u.observations),'max_instruments':32,'max_revisions':256,'provider_verified':False,'source_scope':'owner_declared_membership_only','as_of':_utc(now),'universe_digest':digest})
