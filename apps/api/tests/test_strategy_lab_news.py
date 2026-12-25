from dataclasses import replace
from datetime import datetime, timedelta, timezone
import unittest

from app.strategy_lab.markets import (
    DataOrigin,
    GateState,
    INSTRUMENTS,
    MARKETS,
    Provenance,
    Verification,
)
from app.strategy_lab.news import (
    NEWS_FIXTURE_SOURCES,
    NEWS_FIXTURE_UNIVERSES,
    NewsCategory,
    NewsExclusionReason,
    NewsObservation,
    fixture_provenance,
    normalize_news,
)


UTC = timezone.utc
AS_OF = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)
MAX_AGE = timedelta(days=3)
US_SOURCE = "trade-x:fixture:news-us-v1"
EU_SOURCE = "trade-x:fixture:news-europe-v1"
HK_SOURCE = "trade-x:fixture:news-hong-kong-v1"
CN_SOURCE = "trade-x:fixture:news-china-v1"
CROSS_SOURCE = "trade-x:fixture:news-cross-border-v1"


def observation(
    story_id="story-us-1",
    item_id="source-item-1",
    revision=1,
    source_id=US_SOURCE,
    published_at=AS_OF - timedelta(minutes=20),
    available_at=AS_OF - timedelta(minutes=19),
    market_mics=("XNAS",),
    countries=("US",),
    instrument_ids=("XNAS:SYNUS",),
    categories=(NewsCategory.REGULATORY,),
    headline="Synthetic filing notice",
    url="https://fixture.invalid/us/story-us-1",
    provenance=None,
):
    return NewsObservation(
        story_id=story_id,
        item_id=item_id,
        revision=revision,
        source_id=source_id,
        published_at=published_at,
        available_at=available_at,
        url=url,
        headline=headline,
        market_mics=market_mics,
        countries=countries,
        instrument_ids=instrument_ids,
        categories=categories,
        provenance=(
            fixture_provenance(source_id) if provenance is None else provenance
        ),
    )


class DeterministicNewsTests(unittest.TestCase):
    def test_declared_fixture_universes_are_explicit_registry_mics(self):
        self.assertEqual(NEWS_FIXTURE_UNIVERSES["USA"], ("XNAS",))
        self.assertEqual(NEWS_FIXTURE_UNIVERSES["EUROPE"], ("XMIL", "XETR"))
        self.assertEqual(
            NEWS_FIXTURE_UNIVERSES["CHINA_HK"], ("XHKG", "XSHG", "XSHE")
        )
        for mics in NEWS_FIXTURE_UNIVERSES.values():
            self.assertTrue(all(mic in MARKETS for mic in mics))
        self.assertEqual(NEWS_FIXTURE_SOURCES[US_SOURCE], frozenset({"US"}))

    def test_explicit_country_market_instrument_bindings_normalize_deterministically(self):
        items = (
            observation(
                story_id="us-story", source_id=US_SOURCE, market_mics=("XNAS",),
                countries=("US",), instrument_ids=("XNAS:SYNUS",),
                categories=(NewsCategory.REGULATORY, NewsCategory.MACRO),
            ),
            observation(
                story_id="eu-story", item_id="eu-1", source_id=EU_SOURCE,
                market_mics=("XETR", "XMIL"), countries=("IT", "DE"),
                instrument_ids=("XMIL:SYNIT", "XETR:SYNDE"),
                categories=(NewsCategory.EARNINGS,),
                headline="Synthetic European results",
                url="https://fixture.invalid/eu/eu-story",
            ),
            observation(
                story_id="hk-story", item_id="hk-1", source_id=HK_SOURCE,
                market_mics=("XHKG",), countries=("HK",),
                instrument_ids=("XHKG:SYNHK",),
                categories=(NewsCategory.GEOPOLITICS,),
                headline="Synthetic Hong Kong event",
                url="https://fixture.invalid/hk/hk-story",
            ),
            observation(
                story_id="cn-story", item_id="cn-1", source_id=CN_SOURCE,
                market_mics=("XSHG", "XSHE"), countries=("CN",),
                instrument_ids=("XSHG:600000", "XSHE:000001"),
                categories=(NewsCategory.MACRO,),
                headline="Synthetic mainland notice",
                url="https://fixture.invalid/cn/cn-story",
            ),
        )
        forward = normalize_news(
            items, as_of=AS_OF, max_age=MAX_AGE, allow_synthetic_fixtures=True
        )
        reverse = normalize_news(
            tuple(reversed(items)), as_of=AS_OF, max_age=MAX_AGE,
            allow_synthetic_fixtures=True,
        )
        self.assertEqual(forward, reverse)
        self.assertEqual(len(forward.events), 4)
        self.assertEqual(forward.exclusions, ())
        self.assertEqual(
            [event.story_id for event in forward.events],
            ["cn-story", "eu-story", "hk-story", "us-story"],
        )
        self.assertEqual(
            {country for event in forward.events for country in event.countries},
            {"CN", "DE", "HK", "IT", "US"},
        )
        self.assertTrue(all(event.as_of == AS_OF for event in forward.events))
        self.assertTrue(all(not hasattr(event, "body") for event in forward.events))

    def test_duplicate_sources_collapse_and_revision_view_is_as_of_stable(self):
        original = observation()
        cross_source_duplicate = observation(
            item_id="wire-copy-1",
            source_id=CROSS_SOURCE,
            provenance=fixture_provenance(CROSS_SOURCE),
        )
        revision_2 = observation(
            item_id="source-item-2",
            revision=2,
            published_at=AS_OF - timedelta(minutes=10),
            available_at=AS_OF - timedelta(minutes=9),
            headline="Synthetic filing corrected",
            url="https://fixture.invalid/us/story-us-1/revision-2",
        )
        revision_3 = observation(
            item_id="source-item-3",
            revision=3,
            published_at=AS_OF + timedelta(hours=1),
            available_at=AS_OF + timedelta(hours=1, minutes=1),
            headline="Synthetic filing future update",
            url="https://fixture.invalid/us/story-us-1/revision-3",
        )
        pre_update = normalize_news(
            (original, original, cross_source_duplicate),
            as_of=AS_OF, max_age=MAX_AGE, allow_synthetic_fixtures=True,
        )
        visible_update = normalize_news(
            (original, cross_source_duplicate, revision_2),
            as_of=AS_OF, max_age=MAX_AGE, allow_synthetic_fixtures=True,
        )
        with_future = normalize_news(
            (original, cross_source_duplicate, revision_2, revision_3),
            as_of=AS_OF, max_age=MAX_AGE, allow_synthetic_fixtures=True,
        )
        self.assertEqual(len(pre_update.events), 1)
        self.assertEqual(pre_update.events[0].revision, 1)
        self.assertEqual(len(visible_update.events), 1)
        self.assertEqual(visible_update.events[0].revision, 2)
        self.assertEqual(visible_update.events[0].headline, "Synthetic filing corrected")
        self.assertEqual(with_future.events, visible_update.events)
        self.assertEqual(with_future.exclusions, visible_update.exclusions)

        conflicting_revision = replace(
            original, categories=(NewsCategory.MACRO,)
        )
        tie_forward = normalize_news(
            (original, conflicting_revision), as_of=AS_OF,
            max_age=MAX_AGE, allow_synthetic_fixtures=True,
        )
        tie_reverse = normalize_news(
            (conflicting_revision, original), as_of=AS_OF,
            max_age=MAX_AGE, allow_synthetic_fixtures=True,
        )
        self.assertEqual(tie_forward.events, tie_reverse.events)
        self.assertEqual(tie_forward.events[0].categories, (NewsCategory.MACRO,))

        later = normalize_news(
            (original, cross_source_duplicate, revision_2, revision_3),
            as_of=AS_OF + timedelta(hours=2), max_age=MAX_AGE,
            allow_synthetic_fixtures=True,
        )
        self.assertEqual(len(later.events), 1)
        self.assertEqual(later.events[0].revision, 3)
        self.assertEqual(later.events[0].headline, "Synthetic filing future update")

    def test_rights_source_and_fixture_gates_fail_closed(self):
        fixture = observation()
        fixture_closed = normalize_news(
            (fixture,), as_of=AS_OF, max_age=MAX_AGE
        )
        denied_provenance = Provenance(
            "provider:denied", DataOrigin.PROVIDER, Verification.VERIFIED,
            GateState.DENIED,
        )
        denied = normalize_news(
            (replace(fixture, source_id="provider:denied", provenance=denied_provenance),),
            as_of=AS_OF, max_age=MAX_AGE, allow_synthetic_fixtures=True,
        )
        unknown_provenance = Provenance(
            "provider:unknown", DataOrigin.PROVIDER, Verification.UNVERIFIED,
            GateState.UNKNOWN,
        )
        unknown = normalize_news(
            (replace(fixture, source_id="provider:unknown", provenance=unknown_provenance),),
            as_of=AS_OF, max_age=MAX_AGE, allow_synthetic_fixtures=True,
        )
        approved_provider = Provenance(
            "provider:approved", DataOrigin.PROVIDER, Verification.VERIFIED,
            GateState.APPROVED,
        )
        provider_disabled = normalize_news(
            (replace(fixture, source_id="provider:approved", provenance=approved_provider),),
            as_of=AS_OF, max_age=MAX_AGE, allow_synthetic_fixtures=True,
        )
        undeclared_source = "trade-x:fixture:news-unknown-v1"
        undeclared = normalize_news(
            (replace(
                fixture, source_id=undeclared_source,
                provenance=Provenance(
                    undeclared_source, DataOrigin.SYNTHETIC,
                    Verification.UNVERIFIED, GateState.UNKNOWN,
                ),
            ),),
            as_of=AS_OF, max_age=MAX_AGE, allow_synthetic_fixtures=True,
        )
        mismatch = normalize_news(
            (replace(
                fixture,
                provenance=fixture_provenance(CROSS_SOURCE),
            ),),
            as_of=AS_OF, max_age=MAX_AGE, allow_synthetic_fixtures=True,
        )
        self.assertEqual(
            fixture_closed.exclusions[0].reason,
            NewsExclusionReason.FIXTURE_MODE_REQUIRED,
        )
        self.assertEqual(denied.exclusions[0].reason, NewsExclusionReason.RIGHTS_DENIED)
        self.assertEqual(unknown.exclusions[0].reason, NewsExclusionReason.RIGHTS_UNKNOWN)
        self.assertEqual(
            provider_disabled.exclusions[0].reason,
            NewsExclusionReason.PROVIDER_DISABLED,
        )
        self.assertEqual(
            undeclared.exclusions[0].reason, NewsExclusionReason.SOURCE_UNDECLARED
        )
        self.assertEqual(
            mismatch.exclusions[0].reason, NewsExclusionReason.PROVENANCE_MISMATCH
        )

    def test_market_country_instrument_and_staleness_gates_are_distinct(self):
        base = observation()
        unknown_market = normalize_news(
            (replace(base, market_mics=("XBAD",)),),
            as_of=AS_OF, max_age=MAX_AGE, allow_synthetic_fixtures=True,
        )
        country_mismatch = normalize_news(
            (replace(base, countries=("IT",)),),
            as_of=AS_OF, max_age=MAX_AGE, allow_synthetic_fixtures=True,
        )
        unknown_instrument = normalize_news(
            (replace(base, instrument_ids=("XNAS:MISSING",)),),
            as_of=AS_OF, max_age=MAX_AGE, allow_synthetic_fixtures=True,
        )
        instrument_mismatch = normalize_news(
            (replace(base, instrument_ids=("XETR:SYNDE",)),),
            as_of=AS_OF, max_age=MAX_AGE, allow_synthetic_fixtures=True,
        )
        stale = normalize_news(
            (replace(
                base,
                published_at=AS_OF - timedelta(days=10),
                available_at=AS_OF - timedelta(days=10) + timedelta(minutes=1),
            ),),
            as_of=AS_OF, max_age=timedelta(days=1),
            allow_synthetic_fixtures=True,
        )
        self.assertEqual(
            unknown_market.exclusions[0].reason, NewsExclusionReason.UNKNOWN_MARKET
        )
        self.assertEqual(
            country_mismatch.exclusions[0].reason,
            NewsExclusionReason.COUNTRY_BINDING_MISMATCH,
        )
        self.assertEqual(
            unknown_instrument.exclusions[0].reason,
            NewsExclusionReason.UNKNOWN_INSTRUMENT,
        )
        self.assertEqual(
            instrument_mismatch.exclusions[0].reason,
            NewsExclusionReason.INSTRUMENT_MARKET_MISMATCH,
        )
        self.assertEqual(stale.exclusions[0].reason, NewsExclusionReason.STALE)

    def test_future_publication_and_availability_are_not_visible_as_of(self):
        future_pub = observation(
            story_id="future-publication",
            published_at=AS_OF + timedelta(seconds=1),
            available_at=AS_OF + timedelta(minutes=1),
        )
        future_available = observation(
            story_id="future-availability",
            published_at=AS_OF - timedelta(minutes=1),
            available_at=AS_OF + timedelta(seconds=1),
        )
        result = normalize_news(
            (future_pub, future_available),
            as_of=AS_OF, max_age=MAX_AGE, allow_synthetic_fixtures=True,
        )
        self.assertEqual(result.events, ())
        self.assertEqual(result.exclusions, ())

    def test_invalid_or_unbounded_metadata_is_rejected(self):
        base = observation()
        with self.assertRaises(ValueError):
            replace(base, headline="x" * 241)
        with self.assertRaises(ValueError):
            replace(base, url="http://fixture.invalid/story")
        with self.assertRaises(ValueError):
            replace(base, url="https://user@fixture.invalid/story")
        with self.assertRaises(ValueError):
            replace(base, url="https://fixture.invalid/story#fragment")
        with self.assertRaises(ValueError):
            replace(base, url="https://fixture.invalid:abc/story")
        with self.assertRaises(ValueError):
            replace(base, url="https://fixture.invalid/bad path")
        with self.assertRaises(ValueError):
            replace(base, url="https://fixture.invalid/bad\npath")
        with self.assertRaises(ValueError):
            replace(base, available_at=base.published_at - timedelta(seconds=1))
        with self.assertRaises(ValueError):
            replace(base, revision=0)
        with self.assertRaises(ValueError):
            replace(base, categories=())


if __name__ == "__main__":
    unittest.main()
