"""G06 caller metadata and explicit fixture-only news/macro context.

No URL fetch, article bodies, provider grant, raw retention, sentiment or
causal inference. Future publications, availability and revisions are absent.
"""
from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime,timedelta
from urllib.parse import urlsplit
import re
from app.strategy_lab.core import _utc
from app.strategy_lab.advanced_contract import _timestamp
from app.strategy_lab.filter_pipeline import _shape
from app.strategy_lab.news import NewsCategory,NewsObservation,fixture_provenance,normalize_news
from app.strategy_lab.markets import MARKETS
from app.strategy_lab.screening import parse_universe,resolve_universe,token,string,tokens,integer
from app.strategy_lab.persistence import content_digest,canonical_json,result_payload

SCHEMA='news-context-preview-v1';MAX_ITEMS=200;MAX_SOURCES=32;MAX_RESULT=1_000_000
CATEGORIES=tuple(x.value for x in NewsCategory)
@dataclass(frozen=True,slots=True)
class Source:
    id:str;description:str;rights_reference:str;rights_asserted:bool;countries:tuple[str,...];mics:tuple[str,...]
    def __post_init__(self):
        token(self.id);string(self.description,256);string(self.rights_reference,128)
        if type(self.rights_asserted) is not bool or not self.countries or not self.mics:raise ValueError('explicit source rights and scope required')
@dataclass(frozen=True,slots=True)
class Event:
    story_id:str;item_id:str;revision:int;source_id:str
    published_at:datetime;available_at:datetime
    headline:str;url:str|None;market_mics:tuple[str,...];countries:tuple[str,...];instrument_ids:tuple[str,...];categories:tuple[str,...]
    event_type:str;status:str;scheduled_at:datetime|None;released_at:datetime|None
    def __post_init__(self):
        for x in (self.story_id,self.item_id,self.source_id):token(x)
        integer(self.revision,1,1_000_000);string(self.headline,240)
        a,b=_utc(self.published_at),_utc(self.available_at)
        if a>b:raise ValueError('news availability precedes publication')
        object.__setattr__(self,'published_at',a);object.__setattr__(self,'available_at',b)
        if not self.market_mics or not self.countries or not self.categories or any(x not in CATEGORIES for x in self.categories):raise ValueError('explicit market/country/topic bindings required')
        if self.url is not None:
            url=string(self.url,2048)
            if any(x.isspace() for x in url):raise ValueError('invalid metadata URL')
            parsed=urlsplit(url)
            if parsed.scheme!='https' or not parsed.hostname or parsed.username is not None or parsed.password is not None or parsed.fragment:raise ValueError('HTTPS metadata URL only; never fetched')
        if self.event_type=='news':
            if self.status!='published' or self.scheduled_at is not None or self.released_at is not None:raise ValueError('news status cannot imply a macro result')
        elif self.event_type=='macro':
            if 'macro' not in self.categories or self.status not in ('scheduled','released','cancelled') or self.scheduled_at is None:raise ValueError('explicit macro calendar status/time required')
            object.__setattr__(self,'scheduled_at',_utc(self.scheduled_at))
            if self.status=='released':
                if self.released_at is None or _utc(self.released_at)>b:raise ValueError('release cannot be known before it occurred')
                object.__setattr__(self,'released_at',_utc(self.released_at))
            elif self.released_at is not None:raise ValueError('non-released macro event cannot carry release time')
        else:raise ValueError('unsupported event type')
@dataclass(frozen=True,slots=True)
class NewsFilters:
    mics:tuple[str,...];countries:tuple[str,...];categories:tuple[str,...];instrument_ids:tuple[str,...];search:str;max_age_hours:int;upcoming_hours:int
def parse_news_filters(raw):
    d=_shape(raw,set(NewsFilters.__dataclass_fields__),'news filters')
    if type(d['search']) is not str or len(d['search'])>64 or any(ord(x)<32 for x in d['search']):raise ValueError('bounded search required')
    return NewsFilters(tokens(d['mics']),tokens(d['countries']),tokens(d['categories'],CATEGORIES),tokens(d['instrument_ids']),d['search'].strip().casefold(),integer(d['max_age_hours'],1,24*365),integer(d['upcoming_hours'],0,24*30))
def parse_sources(raw):
    if type(raw) is not list or not 1<=len(raw)<=MAX_SOURCES:raise ValueError('bounded declared source list required')
    out=[]
    for row in raw:
        x=_shape(row,set(Source.__dataclass_fields__),'news source')
        countries=tokens(x['countries']);mics=tokens(x['mics'])
        if any(not re.fullmatch(r'[A-Z]{2}',c) for c in countries):raise ValueError('invalid country scope')
        out.append(Source(x['id'],x['description'],x['rights_reference'],x['rights_asserted'],countries,mics))
    if len({s.id for s in out})!=len(out):raise ValueError('duplicate news source ID')
    return tuple(out)
def parse_events(raw):
    if type(raw) is not list or len(raw)>MAX_ITEMS:raise ValueError('bounded metadata records required')
    out=[]
    for row in raw:
        x=dict(_shape(row,set(Event.__dataclass_fields__),'news/macro observation'))
        for k in ('published_at','available_at','scheduled_at','released_at'):x[k]=None if x[k] is None else _timestamp(x[k])
        for k in ('market_mics','countries','instrument_ids','categories'):x[k]=tokens(x[k],CATEGORIES if k=='categories' else None)
        out.append(Event(**x))
    return tuple(out)

def _news_context(sources,events,bindings,instruments,filters,cut,*,synthetic,universe_digest):
    if len(sources)>MAX_SOURCES or len(events)>MAX_ITEMS:raise ValueError('news work budget exceeded')
    source_by={s.id:s for s in sources};observable=[e for e in events if e.published_at<=cut and e.available_at<=cut]
    exclusions=[];eligible=[]
    def exclude(e,reason):exclusions.append({'story_id':e.story_id,'item_id':e.item_id,'source_id':e.source_id,'revision':e.revision,'reason':reason})
    # Authorization and binding gates precede all deduplication/conflict
    # grouping. Unapproved metadata cannot veto authorized canonical stories.
    for e in observable:
        src=source_by.get(e.source_id)
        if src is None:exclude(e,'source_undeclared');continue
        if not src.rights_asserted:exclude(e,'source_rights_not_asserted');continue
        if not set(e.market_mics)<=set(src.mics) or not set(e.countries)<=set(src.countries):exclude(e,'source_scope_mismatch');continue
        if any(m not in bindings or bindings[m] is None for m in e.market_mics):exclude(e,'unknown_or_ambiguous_market');continue
        if {bindings[m] for m in e.market_mics}!=set(e.countries):exclude(e,'country_market_mismatch');continue
        if any(i not in instruments or instruments[i] not in e.market_mics for i in e.instrument_ids):exclude(e,'instrument_market_mismatch_or_unknown');continue
        eligible.append(e)
    exact=set(eligible);duplicates=len(eligible)-len(exact);groups={}
    for e in exact:groups.setdefault((e.source_id,e.item_id,e.revision),[]).append(e)
    visible_by_story={};blocked_stories=set()
    for key,items in sorted(groups.items()):
        if len(items)>1:
            for e in items:exclude(e,'conflicting_source_item_revision');blocked_stories.add(e.story_id)
            continue
        e=items[0];visible_by_story.setdefault(e.story_id,[]).append(e)
    selected=[]
    for story,items in sorted(visible_by_story.items()):
        if story in blocked_stories:continue
        rev=max(e.revision for e in items);newest=[e for e in items if e.revision==rev]
        semantic={(e.headline,e.market_mics,e.countries,e.instrument_ids,e.categories,e.event_type,e.status,e.scheduled_at,e.released_at) for e in newest}
        if len(semantic)!=1:
            for e in newest:exclude(e,'conflicting_canonical_story_revision')
            continue
        winner=min(newest,key=lambda e:(e.source_id,e.item_id,e.published_at,e.available_at,e.url or ''))
        duplicates+=len(newest)-1;src=source_by[winner.source_id]
        if winner.event_type=='macro' and winner.status=='scheduled':
            elapsed=winner.scheduled_at-cut
            if elapsed>timedelta(hours=filters.upcoming_hours) or elapsed< -timedelta(hours=filters.max_age_hours):continue
            temporal_status='upcoming_announcement_only' if elapsed>=timedelta(0) else 'scheduled_time_passed_release_unconfirmed'
        else:
            if cut-winner.published_at>timedelta(hours=filters.max_age_hours):continue
            temporal_status='released_as_declared' if winner.status=='released' else 'cancelled_as_declared' if winner.status=='cancelled' else 'published_as_declared'
        if filters.mics and not set(winner.market_mics)&set(filters.mics) or filters.countries and not set(winner.countries)&set(filters.countries) or filters.categories and not set(winner.categories)&set(filters.categories) or filters.instrument_ids and not set(winner.instrument_ids)&set(filters.instrument_ids) or filters.search and filters.search not in winner.headline.casefold():continue
        selected.append({**result_payload(winner),'temporal_status':temporal_status,'source_description':src.description,'rights_reference':src.rights_reference,'source_rights_asserted':src.rights_asserted,'source_verified':False,'canonical_sources':sorted({e.source_id for e in newest})})
    selected.sort(key=lambda e:(e['temporal_status']!='upcoming_announcement_only',e['scheduled_at'] or e['published_at'],e['story_id']))
    exclusions.sort(key=lambda e:(e['story_id'],e['source_id'],e['item_id'],e['revision'],e['reason']))
    doc={'schema':SCHEMA,'as_of':cut,'synthetic':synthetic,'persisted':False,'provider_verified':False,'calendar_verified':False,'as_observed':False,'source_mode':'synthetic' if synthetic else 'caller_declared_metadata','universe_digest':universe_digest,'rights_scope':'transient_caller_assertion_not_verified_grant' if not synthetic else 'fixture_only','dedup_basis':'explicit canonical story ID and visible revision; no inferred cross-source identity','duplicate_count':duplicates,'events':selected,'exclusions':exclusions,'interpretation':'context only, no causal or sentiment inference, no trading decision or actual macro release verification'}
    result=result_payload(doc);result['context_digest']=content_digest(result)
    if len(canonical_json(result).encode())>MAX_RESULT:raise ValueError('news response budget exceeded')
    return result

def caller_news(raw,filters,as_of):
    cut=_utc(as_of);d=_shape(raw,{'universe','sources','events'},'caller news metadata')
    universe=parse_universe(d['universe']);members,_,digest=resolve_universe(universe,cut)
    mappings={}
    for m in members.values():mappings.setdefault(m.mic,set()).add(m.country)
    bindings={mic:next(iter(c)) if len(c)==1 else None for mic,c in mappings.items()}
    inst={k:m.mic for k,m in members.items()}
    return _news_context(parse_sources(d['sources']),parse_events(d['events']),bindings,inst,filters,cut,synthetic=False,universe_digest=digest)

def synthetic_news(filters,as_of):
    cut=_utc(as_of);observations=[]
    for j,(mic,country,source_id) in enumerate((('XNAS','US','trade-x:fixture:news-us-v1'),('XMIL','IT','trade-x:fixture:news-europe-v1'),('XETR','DE','trade-x:fixture:news-europe-v1'),('XHKG','HK','trade-x:fixture:news-hong-kong-v1'),('XSHG','CN','trade-x:fixture:news-china-v1'))):
        t=cut-timedelta(minutes=30+j);observations.append(NewsObservation('fixture-story-'+str(j),'fixture-item-'+str(j),1,source_id,t,t,'https://example.invalid/fixture/'+str(j),'Esempio sintetico '+mic+' · non notizia reale',(mic,),(country,),(),(NewsCategory.GENERAL,),fixture_provenance(source_id)))
    normalized=normalize_news(tuple(observations),as_of=cut,max_age=timedelta(days=1),allow_synthetic_fixtures=True)
    scopes={};events=[]
    for x in normalized.events:
        c,m=scopes.setdefault(x.source_id,(set(),set()));c.update(x.countries);m.update(x.market_mics)
        events.append(Event(x.story_id,x.item_id,x.revision,x.source_id,x.published_at,x.available_at,x.headline,x.url,x.market_mics,x.countries,x.instrument_ids,tuple(y.value for y in x.categories),'news','published',None,None))
    us='trade-x:fixture:news-us-v1';events.append(Event('fixture-macro','fixture-calendar-item',1,us,cut-timedelta(hours=1),cut-timedelta(hours=1),'Evento macro sintetico programmato · nessun rilascio reale',None,('XNAS',),('US',),(),('macro',),'macro','scheduled',cut+timedelta(hours=2),None))
    sources=tuple(Source(k,'server synthetic fixture','fixture_only',True,tuple(sorted(v[0])),tuple(sorted(v[1]))) for k,v in sorted(scopes.items()))
    return _news_context(sources,tuple(events),{k:v.country for k,v in MARKETS.items()},{},filters,cut,synthetic=True,universe_digest=None)
