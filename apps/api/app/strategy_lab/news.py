from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import StrEnum
import re
from types import MappingProxyType
from typing import Mapping, Sequence
from urllib.parse import urlsplit

from app.strategy_lab.markets import (
    INSTRUMENTS,
    MARKETS,
    DataOrigin,
    GateState,
    Provenance,
    Verification,
)


NEWS_FIXTURE_UNIVERSES: Mapping[str, tuple[str, ...]] = MappingProxyType({
    "USA": ("XNAS",),
    "EUROPE": ("XMIL", "XETR"),
    "CHINA_HK": ("XHKG", "XSHG", "XSHE"),
})

NEWS_FIXTURE_SOURCES: Mapping[str, frozenset[str]] = MappingProxyType({
    "trade-x:fixture:news-us-v1": frozenset({"US"}),
    "trade-x:fixture:news-europe-v1": frozenset({"DE", "IT"}),
    "trade-x:fixture:news-hong-kong-v1": frozenset({"HK"}),
    "trade-x:fixture:news-china-v1": frozenset({"CN"}),
    "trade-x:fixture:news-cross-border-v1": frozenset({"CN", "DE", "HK", "IT", "US"}),
})


class NewsCategory(StrEnum):
    EARNINGS = "earnings"
    REGULATORY = "regulatory"
    MACRO = "macro"
    GEOPOLITICS = "geopolitics"
    CORPORATE_ACTION = "corporate_action"
    GENERAL = "general"


class NewsExclusionReason(StrEnum):
    FIXTURE_MODE_REQUIRED = "fixture_mode_required"
    RIGHTS_DENIED = "rights_denied"
    RIGHTS_UNKNOWN = "rights_unknown"
    PROVIDER_DISABLED = "provider_disabled"
    SOURCE_UNDECLARED = "source_undeclared"
    PROVENANCE_MISMATCH = "provenance_mismatch"
    SOURCE_SCOPE_MISMATCH = "source_scope_mismatch"
    UNKNOWN_MARKET = "unknown_market"
    COUNTRY_BINDING_MISMATCH = "country_binding_mismatch"
    UNKNOWN_INSTRUMENT = "unknown_instrument"
    INSTRUMENT_MARKET_MISMATCH = "instrument_market_mismatch"
    STALE = "stale"


NEWS_FIXTURE_PROVENANCE = Provenance(
    source_id="trade-x:fixture:news-cross-border-v1",
    origin=DataOrigin.SYNTHETIC,
    verification=Verification.UNVERIFIED,
    rights=GateState.UNKNOWN,
)


def fixture_provenance(source_id: str) -> Provenance:
    """Build an explicitly synthetic provenance value for a declared fixture source."""
    if source_id not in NEWS_FIXTURE_SOURCES:
        raise ValueError("fixture source is not declared")
    return Provenance(
        source_id=source_id,
        origin=DataOrigin.SYNTHETIC,
        verification=Verification.UNVERIFIED,
        rights=GateState.UNKNOWN,
    )


def _utc(value: datetime, name: str) -> datetime:
    if type(value) is not datetime or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be a timezone-aware datetime")
    return value.astimezone(timezone.utc)


@dataclass(frozen=True, slots=True)
class NewsObservation:
    """Bounded metadata for one source observation; it never stores article body text."""

    story_id: str
    item_id: str
    revision: int
    source_id: str
    published_at: datetime
    available_at: datetime
    url: str
    headline: str
    market_mics: tuple[str, ...]
    countries: tuple[str, ...]
    instrument_ids: tuple[str, ...]
    categories: tuple[NewsCategory, ...]
    provenance: Provenance

    def __post_init__(self) -> None:
        for name, maximum in (("story_id", 128), ("item_id", 128), ("source_id", 128)):
            value = getattr(self, name)
            if type(value) is not str or not value.strip() or len(value) > maximum:
                raise ValueError(f"{name} must be bounded non-empty text")
            object.__setattr__(self, name, value.strip())
        if type(self.revision) is not int or self.revision < 1:
            raise ValueError("revision must be a positive integer")
        published = _utc(self.published_at, "published_at")
        available = _utc(self.available_at, "available_at")
        if available < published:
            raise ValueError("available_at cannot precede published_at")
        object.__setattr__(self, "published_at", published)
        object.__setattr__(self, "available_at", available)
        if type(self.url) is not str or not self.url or len(self.url) > 2048:
            raise ValueError("url must be bounded non-empty text")
        if any(character.isspace() or ord(character) < 0x20 or ord(character) == 0x7f
               for character in self.url):
            raise ValueError("url cannot contain whitespace or control characters")
        try:
            parsed = urlsplit(self.url)
            parsed.port
        except ValueError:
            raise ValueError("url contains malformed authority or port") from None
        if (
            parsed.scheme.lower() != "https"
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.fragment
        ):
            raise ValueError("url must be an https URL without user info or fragment")
        if type(self.headline) is not str or not self.headline.strip() or len(self.headline) > 240:
            raise ValueError("headline must be bounded non-empty text")
        object.__setattr__(self, "headline", self.headline.strip())

        for name in ("market_mics", "countries", "instrument_ids", "categories"):
            values = getattr(self, name)
            if type(values) is not tuple:
                raise ValueError(f"{name} must be an immutable tuple")
            if name == "categories":
                if any(type(value) is not NewsCategory for value in values):
                    raise ValueError("categories must use NewsCategory")
            elif any(type(value) is not str or not value.strip() for value in values):
                raise ValueError(f"{name} contains an invalid value")
            if len(values) != len(set(values)):
                raise ValueError(f"{name} cannot contain duplicates")
            object.__setattr__(self, name, tuple(sorted(values)))

        if not self.market_mics or not self.countries or not self.categories:
            raise ValueError("market, country, and category bindings are required")
        if any(not re.fullmatch(r"[A-Z0-9]{4}", mic) for mic in self.market_mics):
            raise ValueError("market_mics must contain four-character MIC codes")
        if any(not re.fullmatch(r"[A-Z]{2}", country) for country in self.countries):
            raise ValueError("countries must contain uppercase two-letter codes")
        if type(self.provenance) is not Provenance:
            raise ValueError("provenance must use the shared Provenance type")


@dataclass(frozen=True, slots=True)
class NormalizedNewsEvent:
    story_id: str
    item_id: str
    revision: int
    source_id: str
    published_at: datetime
    available_at: datetime
    as_of: datetime
    url: str
    headline: str
    market_mics: tuple[str, ...]
    countries: tuple[str, ...]
    instrument_ids: tuple[str, ...]
    categories: tuple[NewsCategory, ...]
    provenance: Provenance


@dataclass(frozen=True, slots=True)
class NewsExclusion:
    story_id: str
    item_id: str
    source_id: str
    reason: NewsExclusionReason


@dataclass(frozen=True, slots=True)
class NewsBatch:
    as_of: datetime
    events: tuple[NormalizedNewsEvent, ...]
    exclusions: tuple[NewsExclusion, ...]


def _rights_reason(
    item: NewsObservation, *, allow_synthetic_fixtures: bool
) -> NewsExclusionReason | None:
    provenance = item.provenance
    if provenance.rights is GateState.DENIED:
        return NewsExclusionReason.RIGHTS_DENIED
    if provenance.origin is DataOrigin.PROVIDER:
        if provenance.rights is not GateState.APPROVED or provenance.verification is not Verification.VERIFIED:
            return NewsExclusionReason.RIGHTS_UNKNOWN
        return NewsExclusionReason.PROVIDER_DISABLED
    if provenance.source_id != item.source_id:
        return NewsExclusionReason.PROVENANCE_MISMATCH
    if item.source_id not in NEWS_FIXTURE_SOURCES:
        return NewsExclusionReason.SOURCE_UNDECLARED
    if not allow_synthetic_fixtures:
        return NewsExclusionReason.FIXTURE_MODE_REQUIRED
    return None


def _binding_reason(item: NewsObservation) -> NewsExclusionReason | None:
    if any(mic not in MARKETS for mic in item.market_mics):
        return NewsExclusionReason.UNKNOWN_MARKET
    market_countries = {MARKETS[mic].country for mic in item.market_mics}
    if market_countries != set(item.countries):
        return NewsExclusionReason.COUNTRY_BINDING_MISMATCH
    source_countries = NEWS_FIXTURE_SOURCES.get(item.source_id)
    if source_countries is not None and not set(item.countries) <= source_countries:
        return NewsExclusionReason.SOURCE_SCOPE_MISMATCH
    for instrument_id in item.instrument_ids:
        instrument = INSTRUMENTS.get(instrument_id)
        if instrument is None:
            return NewsExclusionReason.UNKNOWN_INSTRUMENT
        if instrument.mic not in item.market_mics:
            return NewsExclusionReason.INSTRUMENT_MARKET_MISMATCH
    return None


def _normalized(item: NewsObservation, as_of: datetime) -> NormalizedNewsEvent:
    return NormalizedNewsEvent(
        story_id=item.story_id,
        item_id=item.item_id,
        revision=item.revision,
        source_id=item.source_id,
        published_at=item.published_at,
        available_at=item.available_at,
        as_of=as_of,
        url=item.url,
        headline=item.headline,
        market_mics=item.market_mics,
        countries=item.countries,
        instrument_ids=item.instrument_ids,
        categories=item.categories,
        provenance=item.provenance,
    )


def normalize_news(
    observations: Sequence[NewsObservation],
    *,
    as_of: datetime,
    max_age: timedelta,
    allow_synthetic_fixtures: bool = False,
) -> NewsBatch:
    """Normalize an as-of fixture set and deduplicate by explicit canonical story ID.

    The winner is the highest visible revision; ties use stable source and item IDs.
    There is no ranking, sentiment, causal inference, provider transport, or media body.
    """
    cutoff = _utc(as_of, "as_of")
    if type(max_age) is not timedelta or max_age <= timedelta(0):
        raise ValueError("max_age must be an explicit positive timedelta")
    if type(allow_synthetic_fixtures) is not bool:
        raise ValueError("allow_synthetic_fixtures must be bool")
    if not isinstance(observations, Sequence) or isinstance(observations, (str, bytes)):
        raise ValueError("observations must be a sequence of NewsObservation values")
    if any(type(item) is not NewsObservation for item in observations):
        raise ValueError("observations must contain NewsObservation values")

    exclusions: list[NewsExclusion] = []
    candidates: dict[str, list[NewsObservation]] = {}
    for item in observations:
        # Future revisions are absent from the as-of view, including diagnostics.
        if item.published_at > cutoff or item.available_at > cutoff:
            continue
        rights_reason = _rights_reason(
            item, allow_synthetic_fixtures=allow_synthetic_fixtures
        )
        if rights_reason is not None:
            exclusions.append(NewsExclusion(
                item.story_id, item.item_id, item.source_id, rights_reason
            ))
            continue
        binding_reason = _binding_reason(item)
        if binding_reason is not None:
            exclusions.append(NewsExclusion(
                item.story_id, item.item_id, item.source_id, binding_reason
            ))
            continue
        if cutoff - item.published_at > max_age:
            exclusions.append(NewsExclusion(
                item.story_id, item.item_id, item.source_id, NewsExclusionReason.STALE
            ))
            continue
        candidates.setdefault(item.story_id, []).append(item)

    events: list[NormalizedNewsEvent] = []
    for story_id in sorted(candidates):
        group = candidates[story_id]
        highest_revision = max(item.revision for item in group)
        latest = tuple(item for item in group if item.revision == highest_revision)
        winner = min(
            latest,
            key=lambda item: (
                item.source_id, item.item_id, item.url, item.headline,
                item.published_at, item.available_at, item.market_mics,
                item.countries, item.instrument_ids,
                tuple(category.value for category in item.categories),
                item.provenance.source_id, item.provenance.origin.value,
                item.provenance.verification.value, item.provenance.rights.value,
                item.provenance.live,
            ),
        )
        events.append(_normalized(winner, cutoff))

    return NewsBatch(
        as_of=cutoff,
        events=tuple(events),
        exclusions=tuple(sorted(
            exclusions,
            key=lambda item: (
                item.story_id, item.source_id, item.item_id, item.reason.value
            ),
        )),
    )
