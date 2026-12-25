"""Owner/scope-specific data permission contract; no source is enabled here.

A provider flag or a caller assertion is not a licensed grant. Durable
provider research remains denied until an actual retention/purge contract is
implemented and verified. Do not put credentials in this registry.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
from enum import StrEnum
import re
from typing import Mapping
from uuid import UUID


class Right(StrEnum):
    PREVIEW='preview'
    COMPUTE='compute'
    RAW='raw'
    DERIVED='derived'
    REPLAY='replay'
    EXPORT='export'
    BACKUP='backup'


class GrantState(StrEnum):
    VERIFIED='verified'
    REVOKED='revoked'
    UNKNOWN='unknown'


def utc(value:datetime)->datetime:
    if type(value) is not datetime or value.tzinfo is None or value.utcoffset() is None:raise ValueError('aware timestamp required')
    return value.astimezone(timezone.utc)


def token(value:str,limit=96)->str:
    if type(value) is not str or not 1<=len(value)<=limit or not re.fullmatch(r'[A-Za-z0-9._:/-]+',value):
        raise ValueError('bounded source identity required')
    return value


@dataclass(frozen=True,slots=True)
class SourceScope:
    provider:str
    feed:str
    market:str
    use_case:str='personal_retrospective'
    def __post_init__(self):
        for name in ('provider','feed','market'):token(getattr(self,name))
        if self.use_case!='personal_retrospective':raise ValueError('only personal retrospective scope supported')


@dataclass(frozen=True,slots=True)
class Entitlement:
    right:Right
    ttl_seconds:int
    def __post_init__(self):
        if type(self.right) is not Right or type(self.ttl_seconds) is not int or not 1<=self.ttl_seconds<=366*86400:
            raise ValueError('explicit bounded right and TTL required')


@dataclass(frozen=True,slots=True)
class SourceGrant:
    owner_id:UUID
    scope:SourceScope
    rights_ref:str
    state:GrantState
    issued_at:datetime
    expires_at:datetime
    entitlements:tuple[Entitlement,...]
    def __post_init__(self):
        if type(self.owner_id) is not UUID or type(self.scope) is not SourceScope or type(self.state) is not GrantState:
            raise ValueError('trusted owner, scope and grant state required')
        token(self.rights_ref,128)
        start,end=utc(self.issued_at),utc(self.expires_at)
        if not start<end or end-start>timedelta(days=366):raise ValueError('invalid grant validity interval')
        if type(self.entitlements) is not tuple or len(self.entitlements)>len(Right) or any(type(x) is not Entitlement for x in self.entitlements):
            raise ValueError('invalid rights list')
        if len({x.right for x in self.entitlements})!=len(self.entitlements):raise ValueError('duplicate right')
        object.__setattr__(self,'issued_at',start);object.__setattr__(self,'expires_at',end)


@dataclass(frozen=True,slots=True)
class GrantDecision:
    allowed:bool
    reason:str
    expires_at:datetime|None=None


def authorize(grant:SourceGrant|None,owner:UUID,scope:SourceScope,right:Right,*,now:datetime,retention_enforced:bool=False)->GrantDecision:
    """No inheritance across feeds, owners or rights, and no global flags."""
    now=utc(now)
    if type(grant) is not SourceGrant:return GrantDecision(False,'source_grant_missing')
    if grant.owner_id!=owner or grant.scope!=scope:return GrantDecision(False,'source_scope_mismatch')
    if grant.state is not GrantState.VERIFIED:return GrantDecision(False,'source_grant_unverified_or_revoked')
    if not grant.issued_at<=now<grant.expires_at:return GrantDecision(False,'source_grant_expired_or_not_yet_valid')
    if type(right) is not Right:return GrantDecision(False,'source_right_unknown')
    item=next((x for x in grant.entitlements if x.right is right),None)
    if item is None:return GrantDecision(False,'source_right_missing')
    # A finite permission cannot be stored indefinitely. G08 owns actual
    # expiry/purge/replay/backup enforcement. No live owner path passes True.
    if right in (Right.RAW,Right.DERIVED,Right.REPLAY,Right.EXPORT,Right.BACKUP) and retention_enforced is not True:
        return GrantDecision(False,'source_retention_not_enforced')
    return GrantDecision(True,'source_grant_verified',min(grant.expires_at,now+timedelta(seconds=item.ttl_seconds)))


def source_policy_status(legacy_preview:Mapping[str,object])->dict:
    """Report facts about implemented capabilities without claiming a grant."""
    return {'scope':'personal_retrospective','grant_registry':'typed_contract_no_external_grants_loaded',
            'provider_preview':legacy_preview.get('live_read_enabled') is True,
            'provider_raw_retention':False,'provider_derived_retention':False,
            'provider_replay':False,'provider_export':False,'provider_backup':False,
            'retention_enforced':False,'continuous_forward':False,
            'reason':'provider_durable_research_requires_verified_per_source_grant_and_enforced_retention'}


def require_provider_durable_research()->None:
    from app.strategy_lab.provider_preview import ProviderPreviewError
    # Deliberately fail closed independent of legacy global storage flags.
    # No trusted durable grant or enforceable purge operator exists in G02.
    raise ProviderPreviewError('provider_retention_not_enforced')


@dataclass(frozen=True,slots=True)
class RightsRegistry:
    """Trusted in-memory registry contract, not an external license database."""
    grants:tuple[SourceGrant,...]=()
    def __post_init__(self):
        if type(self.grants) is not tuple or len(self.grants)>128 or any(type(g) is not SourceGrant for g in self.grants):
            raise ValueError('invalid trusted grant registry')
        keys=[(g.owner_id,g.scope) for g in self.grants]
        if len(set(keys))!=len(keys):raise ValueError('ambiguous owner/source grant')
    def decide(self,owner:UUID,scope:SourceScope,right:Right,*,now:datetime,retention_enforced:bool=False):
        grant=next((x for x in self.grants if x.owner_id==owner and x.scope==scope),None)
        return authorize(grant,owner,scope,right,now=now,retention_enforced=retention_enforced)
