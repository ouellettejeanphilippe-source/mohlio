"""Tests for the feed builder.

They pin down the guarantees the feeds depend on: an episode keeps its GUID
for life, the two renditions of one broadcast are a single episode, a feed
never shrinks because a source failed, and an unchanged run rewrites nothing.

Run with: python -m unittest -v
"""

import os
import tempfile
import unittest
import xml.etree.ElementTree as ET
from unittest import mock
from datetime import datetime, timedelta, timezone

import main

UTC = timezone.utc
# The two renditions of one and the same broadcast: note the shared stamp.
MP3 = "https://media.example.com/mp3/abc/2026-09-11_05_06_00_alaunebalado_0000.mp3"
HLS = "https://media.example.com/hls/def/2026-09-11_05_06_00_alaune_0000_master.m3u8"
# A different broadcast, on the previous day.
HLS_PREVIOUS = (
    "https://media.example.com/hls/ghi/2026-09-10_05_06_00_alaune_0000_master.m3u8"
)


def episode(**kwargs) -> main.Episode:
    base = dict(
        title="Un titre",
        published=datetime(2026, 9, 11, 9, 6, tzinfo=UTC),
        duration=1380,
        origin="page",
    )
    base.update(kwargs)
    return main.Episode(**base)


class TitleNormalisationTests(unittest.TestCase):
    def test_strips_the_broadcast_date_prefix_added_by_the_page(self):
        self.assertEqual(
            main.normalize_title("Vendredi 11 septembre 2026 - 9/11 : 25 ans"),
            main.normalize_title("9/11 : 25 ans"),
        )

    def test_accepts_a_colon_separator_and_a_missing_space(self):
        self.assertEqual(
            main.normalize_title("Lundi 31 août 2026: Cinquième jour"),
            main.normalize_title("Cinquième jour"),
        )

    def test_non_breaking_spaces_and_curly_quotes_do_not_split_an_episode(self):
        self.assertEqual(
            main.normalize_title("L’avenue Trump, et nos billets de 20&nbsp;$"),
            main.normalize_title("L'avenue Trump, et nos billets de 20 $"),
        )

    def test_keeps_distinct_titles_distinct(self):
        self.assertNotEqual(
            main.normalize_title("Le bêtisier 2025"),
            main.normalize_title("Le bêtisier 2024"),
        )


class BroadcastStampTests(unittest.TestCase):
    def test_both_renditions_of_one_broadcast_share_a_stamp(self):
        self.assertEqual(main.broadcast_stamp(MP3), main.broadcast_stamp(HLS))
        self.assertEqual(main.broadcast_stamp(MP3), "2026-09-11_05_06_00")

    def test_absent_stamp_is_empty(self):
        self.assertEqual(main.broadcast_stamp("https://example.com/audio.mp3"), "")


class EpisodeIdTests(unittest.TestCase):
    def test_reads_the_id_from_both_address_shapes(self):
        self.assertEqual(
            main.episode_id(
                "https://ici.radio-canada.ca/ohdio/balados/6108/ca-sexplique"
                "/1271565/campagne-electorale-demystifions-les-sondages"
            ),
            "1271565",
        )
        self.assertEqual(
            main.episode_id(
                "/premiere/emissions/nouvelles-info/episodes/1235980/vendredi-11"
            ),
            "1235980",
        )

    def test_a_show_address_carries_no_episode_id(self):
        self.assertEqual(
            main.episode_id("https://ici.radio-canada.ca/ohdio/balados/6108"), ""
        )
        self.assertEqual(main.episode_id(""), "")


class SharedPublicationInstantTests(unittest.TestCase):
    """Two episodes of one show can share a publication instant.

    The podcast feed stamps its MP3s on a fixed daily slot, so an unrelated
    episode published the same day carries the same timestamp. Matching on
    the instant merged them and silently dropped one from the feed.
    """

    OTHER = (
        "https://ici.radio-canada.ca/ohdio/balados/6108/ca-sexplique"
        "/1272343/attentats-du-11-septembre"
    )
    POLLS = (
        "https://ici.radio-canada.ca/ohdio/balados/6108/ca-sexplique"
        "/1271565/campagne-electorale-demystifions-les-sondages"
    )

    def test_a_shared_instant_alone_does_not_merge_two_episodes(self):
        instant = datetime(2026, 9, 10, 9, 0, tzinfo=UTC)
        index = main.EpisodeIndex()
        index.add(
            episode(
                title="Campagne électorale : démystifions les sondages",
                published=instant,
                url=MP3,
                link=self.POLLS,
                origin="rss",
            )
        )
        index.add(
            episode(
                title="Attentats du 11 Septembre : que reste-t-il d’Al-Qaïda",
                published=instant,
                url="",
                link=self.OTHER,
                origin="page",
            )
        )
        self.assertEqual(len(index), 2, "both episodes must survive")

    def test_the_episode_id_matches_across_differing_titles(self):
        # The page and the podcast feed word titles differently; the id in the
        # address is what proves they are the same episode.
        index = main.EpisodeIndex()
        known = index.add(
            episode(
                title="Christine Fréchette appelle au vote stratégique",
                url=MP3,
                link=self.POLLS,
                origin="rss",
            )
        )
        found = index.find(
            episode(title="Appel au vote stratégique", url="", link=self.POLLS)
        )
        self.assertIs(found, known)


class EnclosureTests(unittest.TestCase):
    def test_hls_playlists_are_not_progressive(self):
        self.assertFalse(main.is_progressive(HLS))
        self.assertTrue(main.is_progressive(MP3))

    def test_declared_mime_is_honoured(self):
        self.assertFalse(main.is_progressive("https://x/a", "application/x-mpegURL"))

    def test_a_playlist_is_recognised_even_when_declared_as_audio(self):
        # Feeds declare every enclosure audio/mpeg so that podcast apps accept
        # the shows that exist only as HLS. The playlist must still be
        # recognised as one, from the URL, so an MP3 can replace it later.
        self.assertFalse(main.is_progressive(HLS, "audio/mpeg"))
        self.assertEqual(main.HLS_DECLARED_MIME, "audio/mpeg")

    def test_an_hls_enclosure_is_still_replaced_by_an_mp3(self):
        index = main.EpisodeIndex()
        kept = index.add(
            episode(url=HLS, mime=main.HLS_DECLARED_MIME, guid="guid-hls")
        )
        index.add(episode(url=MP3, mime="audio/mpeg", origin="rss"))
        self.assertEqual(kept.url, MP3)
        self.assertEqual(kept.guid, "guid-hls")


class MergeTests(unittest.TestCase):
    def test_the_mp3_replaces_the_hls_url_but_the_guid_survives(self):
        index = main.EpisodeIndex()
        first = index.add(
            episode(url=HLS, mime="application/x-mpegURL", guid=f"{HLS}?v=2")
        )
        index.add(
            episode(
                title="9/11 : 25 ans",
                url=MP3,
                mime="audio/mpeg",
                length=33_094_844,
                origin="rss",
            )
        )
        self.assertEqual(len(index), 1, "the two renditions must be one episode")
        self.assertEqual(first.url, MP3)
        self.assertEqual(first.guid, f"{HLS}?v=2")
        self.assertEqual(first.length, 33_094_844)

    def test_an_hls_url_never_replaces_an_mp3(self):
        index = main.EpisodeIndex()
        kept = index.add(episode(url=MP3, mime="audio/mpeg", origin="rss"))
        index.add(episode(url=HLS, mime="application/x-mpegURL", origin="page"))
        self.assertEqual(kept.url, MP3)

    def test_the_page_title_and_the_rss_title_are_one_episode(self):
        index = main.EpisodeIndex()
        index.add(episode(title="Jeudi 10 septembre 2026 : L’entrevue", url=HLS))
        index.add(episode(title="L'entrevue", url=MP3, origin="rss"))
        self.assertEqual(len(index), 1)

    def test_a_shared_instant_is_not_enough_to_match(self):
        # This used to match on the publication instant alone, which merged
        # two unrelated episodes that the podcast feed had stamped on the same
        # daily slot. An episode with no url, no link and an unrelated title
        # is now treated as new: it gets resolved, and the broadcast stamp in
        # the resolved url is what merges it if it really is the same episode.
        index = main.EpisodeIndex()
        index.add(episode(title="Titre du flux", url=MP3, origin="rss"))
        found = index.find(episode(title="Un tout autre titre", url=""))
        self.assertIsNone(found)

    def test_the_resolved_url_still_merges_it_afterwards(self):
        index = main.EpisodeIndex()
        known = index.add(episode(title="Titre du flux", url=MP3, origin="rss"))
        # Same broadcast, resolved to the HLS rendition: the shared stamp in
        # the file name proves they are one episode.
        index.add(episode(title="Un tout autre titre", url=HLS))
        self.assertEqual(len(index), 1)
        self.assertEqual(known.url, MP3)

    def test_same_title_one_year_apart_stays_two_episodes(self):
        index = main.EpisodeIndex()
        index.add(episode(title="Le tournoi : la finale", url=MP3, origin="rss"))
        index.add(
            episode(
                title="Le tournoi : la finale",
                published=datetime(2025, 9, 11, 9, 6, tzinfo=UTC),
                url="https://media.example.com/mp3/x/2025-09-11_05_06_00_a_0000.mp3",
                origin="rss",
            )
        )
        self.assertEqual(len(index), 2)

    def test_episodes_come_out_newest_first(self):
        index = main.EpisodeIndex()
        older = datetime(2026, 9, 1, tzinfo=UTC)
        for offset in (0, 5, 2):
            index.add(
                episode(
                    title=f"Episode {offset}",
                    published=older + timedelta(days=offset),
                    url=f"https://media.example.com/mp3/{offset}/a.mp3",
                )
            )
        dates = [ep.published for ep in index.sorted_episodes()]
        self.assertEqual(dates, sorted(dates, reverse=True))


class DurationTests(unittest.TestCase):
    def test_parses_seconds_and_both_clock_shapes(self):
        self.assertEqual(main.parse_duration(1380), 1380)
        self.assertEqual(main.parse_duration("23:00"), 1380)
        self.assertEqual(main.parse_duration("00:22:58"), 1378)
        self.assertIsNone(main.parse_duration(""))
        self.assertIsNone(main.parse_duration("pas une durée"))

    def test_always_written_as_hours_minutes_seconds(self):
        self.assertEqual(main.format_duration(1380), "00:23:00")
        self.assertEqual(main.format_duration(None), "")


class DescriptionTests(unittest.TestCase):
    def test_an_escaped_description_is_unescaped_once(self):
        self.assertEqual(main.clean_text("&lt;p&gt;Bonjour&lt;/p&gt;"), "<p>Bonjour</p>")

    def test_raw_html_is_left_alone(self):
        self.assertEqual(main.clean_text("<p>Bonjour</p>"), "<p>Bonjour</p>")


class FeedRoundTripTests(unittest.TestCase):
    def setUp(self):
        self.show = main.SHOWS[0]
        self.meta = main.ChannelMeta(
            title="Une émission",
            description="Une description",
            image="https://images.example.com/a.jpg",
        )
        self.episodes = [
            episode(title="Deuxième", url=MP3, length=1234, guid="guid-2"),
            episode(
                title="Premier",
                published=datetime(2026, 9, 10, 9, 6, tzinfo=UTC),
                url=HLS_PREVIOUS,
                mime="application/x-mpegURL",
                guid="guid-1",
            ),
        ]

    def test_the_generated_feed_is_valid_xml_with_every_episode(self):
        xml = main.build_feed_xml(self.show, self.meta, self.episodes)
        channel = ET.fromstring(xml).find("channel")
        self.assertEqual(len(channel.findall("item")), 2)
        self.assertEqual(channel.findtext("title"), "Une émission")

    def test_building_twice_gives_the_same_bytes(self):
        # Nothing derived from "now" may end up in the file, otherwise every
        # scheduled run would produce a commit.
        first = main.build_feed_xml(self.show, self.meta, self.episodes)
        second = main.build_feed_xml(self.show, self.meta, self.episodes)
        self.assertEqual(first, second)

    def test_reading_back_preserves_guids_urls_and_durations(self):
        xml = main.build_feed_xml(self.show, self.meta, self.episodes)
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, self.show.filename)
            self.assertTrue(main.write_if_changed(path, xml))
            self.assertFalse(
                main.write_if_changed(path, xml),
                "identical content must not be rewritten",
            )
            meta, episodes = main.read_existing_feed(path)

        self.assertEqual(meta.title, "Une émission")
        self.assertEqual(meta.image, "https://images.example.com/a.jpg")
        self.assertEqual({ep.guid for ep in episodes}, {"guid-1", "guid-2"})
        self.assertEqual({ep.url for ep in episodes}, {MP3, HLS_PREVIOUS})
        self.assertEqual({ep.duration for ep in episodes}, {1380})

    def test_a_reread_feed_merges_with_a_fresh_source_without_duplicating(self):
        xml = main.build_feed_xml(self.show, self.meta, self.episodes)
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, self.show.filename)
            main.write_if_changed(path, xml)
            _, stored = main.read_existing_feed(path)

        index = main.EpisodeIndex()
        for stored_episode in stored:
            index.add(stored_episode)
        # The same two episodes, seen again on the next run.
        for fresh in self.episodes:
            index.add(
                episode(
                    title=fresh.title,
                    published=fresh.published,
                    url=fresh.url,
                    mime=fresh.mime,
                )
            )
        self.assertEqual(len(index), 2)
        self.assertEqual({ep.guid for ep in index.sorted_episodes()}, {"guid-1", "guid-2"})

    def test_a_damaged_feed_is_reported_as_empty_rather_than_raising(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "feed_1.xml")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("<rss><channel><item>")
            with self.assertLogs(main.LOG, level="WARNING"):
                meta, episodes = main.read_existing_feed(path)
        self.assertEqual(episodes, [])
        self.assertEqual(meta.title, "")

    def test_the_placeholder_length_is_not_carried_forward(self):
        xml = (
            '<?xml version="1.0" encoding="utf-8"?><rss version="2.0"><channel>'
            "<title>T</title><item><title>A</title>"
            f'<enclosure url="{MP3}" length="100000000" type="audio/mpeg"/>'
            "</item></channel></rss>"
        )
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "feed_1.xml")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(xml)
            _, episodes = main.read_existing_feed(path)
        self.assertEqual(episodes[0].length, 0)


def eastern(year, month, day, hour, minute=0):
    return datetime(year, month, day, hour, minute, tzinfo=main.EASTERN)


class ScheduleTests(unittest.TestCase):
    # 2026-09-11 is a Friday, 2026-09-12 a Saturday.
    SHOW = main.Show(
        1, "test", "Test", (main.Schedule((main.FRIDAY,), 19, 0, window_minutes=120),)
    )

    def test_not_watched_before_the_expected_time(self):
        self.assertFalse(
            main.awaiting_episode(self.SHOW, None, eastern(2026, 9, 11, 18, 30))
        )

    def test_a_run_with_time_left_waits_for_an_imminent_publication(self):
        # 18:30, the show is due at 19:00, and the run still has 45 minutes:
        # it should stay rather than leave the episode to the next run.
        self.assertTrue(
            main.awaiting_episode(
                self.SHOW, None, eastern(2026, 9, 11, 18, 30), lookahead_minutes=45
            )
        )

    def test_a_publication_beyond_the_remaining_time_is_not_waited_for(self):
        self.assertFalse(
            main.awaiting_episode(
                self.SHOW, None, eastern(2026, 9, 11, 17, 0), lookahead_minutes=45
            )
        )

    def test_looking_ahead_never_resurrects_a_closed_window(self):
        self.assertFalse(
            main.awaiting_episode(
                self.SHOW, None, eastern(2026, 9, 11, 21, 30), lookahead_minutes=45
            )
        )

    def test_watched_once_the_episode_is_due_and_missing(self):
        self.assertTrue(
            main.awaiting_episode(self.SHOW, None, eastern(2026, 9, 11, 19, 10))
        )

    def test_not_watched_once_todays_episode_is_in_the_feed(self):
        newest = eastern(2026, 9, 11, 19, 6)
        self.assertFalse(
            main.awaiting_episode(self.SHOW, newest, eastern(2026, 9, 11, 19, 10))
        )

    def test_yesterdays_episode_does_not_satisfy_today(self):
        newest = eastern(2026, 9, 4, 19, 6)
        self.assertTrue(
            main.awaiting_episode(self.SHOW, newest, eastern(2026, 9, 11, 19, 10))
        )

    def test_the_window_closes_so_a_skipped_day_is_not_watched_forever(self):
        self.assertFalse(
            main.awaiting_episode(self.SHOW, None, eastern(2026, 9, 11, 21, 30))
        )

    def test_a_show_is_not_watched_on_a_day_it_never_publishes(self):
        self.assertFalse(
            main.awaiting_episode(self.SHOW, None, eastern(2026, 9, 12, 19, 10))
        )

    def test_a_show_without_a_schedule_is_never_watched(self):
        show = main.Show(2, "irregular", "Irregular")
        self.assertFalse(
            main.awaiting_episode(show, None, eastern(2026, 9, 11, 19, 10))
        )

    def test_the_schedule_follows_eastern_time_across_daylight_saving(self):
        # 2026-01-09 is a Friday on EST, 2026-09-11 a Friday on EDT. The same
        # local 19:00 is a different UTC hour, and both must be recognised.
        for moment in (eastern(2026, 1, 9, 19, 10), eastern(2026, 9, 11, 19, 10)):
            self.assertTrue(
                main.awaiting_episode(self.SHOW, None, moment.astimezone(UTC))
            )

    def test_one_missing_publication_is_not_yet_a_warning(self):
        newest = eastern(2026, 9, 4, 19, 6)
        self.assertEqual(
            main.missed_publications(self.SHOW, newest, eastern(2026, 9, 11, 22, 0)), 1
        )

    def test_several_missing_publications_are_counted(self):
        newest = eastern(2026, 8, 14, 19, 6)
        self.assertGreaterEqual(
            main.missed_publications(self.SHOW, newest, eastern(2026, 9, 11, 22, 0)), 2
        )

    def test_an_up_to_date_feed_reports_nothing_missing(self):
        newest = eastern(2026, 9, 11, 19, 6)
        self.assertEqual(
            main.missed_publications(self.SHOW, newest, eastern(2026, 9, 11, 22, 0)), 0
        )

    def test_every_configured_schedule_is_well_formed(self):
        for show in main.SHOWS:
            claimed: set[int] = set()
            for schedule in show.schedules:
                with self.subTest(show=show.slug, hour=schedule.hour):
                    self.assertTrue(schedule.weekdays)
                    self.assertTrue(0 <= schedule.hour <= 23)
                    self.assertTrue(0 <= schedule.minute <= 59)
                    self.assertTrue(0 < schedule.window_minutes <= 24 * 60)
                    self.assertTrue(all(0 <= d <= 6 for d in schedule.weekdays))
                    # One time per weekday, otherwise which one applies is
                    # decided by declaration order rather than by intent.
                    self.assertFalse(claimed & set(schedule.weekdays))
                    claimed |= set(schedule.weekdays)

    def test_a_weekend_time_does_not_use_the_weekday_one(self):
        # La journée airs at 14:25 on weekdays but at 07:00 on Saturdays.
        # Treating both as 14:25 made the Saturday episode wait two hours.
        journee = main.SHOWS_BY_ID[9887]
        saturday = eastern(2026, 9, 12, 7, 10)
        weekday = eastern(2026, 9, 11, 7, 10)
        self.assertTrue(main.awaiting_episode(journee, None, saturday))
        self.assertFalse(main.awaiting_episode(journee, None, weekday))

    def test_each_show_with_a_schedule_covers_its_published_days(self):
        for show in main.SHOWS:
            if not show.schedules:
                continue
            days = {day for schedule in show.schedules for day in schedule.weekdays}
            with self.subTest(show=show.slug):
                self.assertTrue(days, "a schedule must name at least one day")


class WatchLoopTests(unittest.TestCase):
    """The loop must never burn its window when there is nothing to wait for."""

    def setUp(self):
        self.slept = []
        self.real_sleep = main.time.sleep
        main.time.sleep = self.slept.append
        self.addCleanup(setattr, main.time, "sleep", self.real_sleep)

    def test_returns_at_once_when_no_show_is_due(self):
        show = main.Show(1, "irregular", "Irregular")
        results = {"irregular": main.ShowResult(show=show)}
        with self.assertLogs(main.LOG, level="INFO"):
            main.watch_for_episodes([show], results, ".", minutes=45, poll_seconds=180)
        self.assertEqual(self.slept, [], "it must not sleep with nothing pending")

    @staticmethod
    def _due_show():
        return main.Show(
            1, "test", "Test", (main.Schedule((main.FRIDAY,), 19, 0, window_minutes=120),)
        )

    def _stub_process(self, episode_arrives_after=None):
        """Replace the network pass with a counter, optionally simulating the
        episode showing up after a given number of checks."""
        calls = []

        def fake_process(target, out_dir, dry_run=False):
            calls.append(target.slug)
            newest = None
            if (
                episode_arrives_after is not None
                and len(calls) >= episode_arrives_after
            ):
                newest = eastern(2026, 9, 11, 19, 6)
            return main.ShowResult(
                show=target,
                newest=newest,
                changed=newest is not None,
                written=newest is not None,
            )

        original = main.process_show
        main.process_show = fake_process
        self.addCleanup(setattr, main, "process_show", original)
        return calls

    def test_gives_up_when_the_window_closes(self):
        show = self._due_show()
        results = {"test": main.ShowResult(show=show)}
        calls = self._stub_process()
        # Friday 19:10 ET: the episode is due and missing, but no time is left.
        with self.assertLogs(main.LOG, level="INFO") as logs:
            main.watch_for_episodes(
                [show],
                results,
                ".",
                minutes=0,
                poll_seconds=180,
                now_provider=lambda: eastern(2026, 9, 11, 19, 10).astimezone(UTC),
            )
        self.assertEqual(calls, [], "an exhausted window must not re-check")
        self.assertTrue(any("Watch window closed" in line for line in logs.output))

    def test_waits_through_a_publication_that_has_not_happened_yet(self):
        show = self._due_show()
        results = {"test": main.ShowResult(show=show)}
        calls = self._stub_process(episode_arrives_after=1)
        # 18:40 ET, twenty minutes before the show is due at 19:00.
        with self.assertLogs(main.LOG, level="INFO"):
            main.watch_for_episodes(
                [show],
                results,
                ".",
                minutes=45,
                poll_seconds=30,
                now_provider=lambda: eastern(2026, 9, 11, 18, 40).astimezone(UTC),
            )
        self.assertEqual(len(calls), 1, "it must wait instead of exiting early")

    def test_it_sleeps_to_the_window_instead_of_polling_for_hours(self):
        # A run delivered hours before a publication must not poll an
        # unchanged page every three minutes until it airs.
        show = self._due_show()   # Friday 19:00
        results = {"test": main.ShowResult(show=show)}
        self._stub_process(episode_arrives_after=1)
        with self.assertLogs(main.LOG, level="INFO"):
            main.watch_for_episodes(
                [show],
                results,
                ".",
                minutes=240,
                poll_seconds=180,
                now_provider=lambda: eastern(2026, 9, 11, 16, 0).astimezone(UTC),
            )
        # 16:00 to 19:00 is three hours; the first sleep must cover almost all
        # of it rather than being one poll interval.
        self.assertGreater(self.slept[0], 3 * 3600 - 300)

    def test_it_polls_normally_once_a_show_is_actually_due(self):
        show = self._due_show()
        results = {"test": main.ShowResult(show=show)}
        self._stub_process(episode_arrives_after=1)
        with self.assertLogs(main.LOG, level="INFO"):
            main.watch_for_episodes(
                [show],
                results,
                ".",
                minutes=240,
                poll_seconds=180,
                now_provider=lambda: eastern(2026, 9, 11, 19, 10).astimezone(UTC),
            )
        self.assertEqual(self.slept, [180])

    def test_the_watch_publishes_the_pass_that_captured_an_episode(self):
        show = self._due_show()
        results = {"test": main.ShowResult(show=show)}
        self._stub_process(episode_arrives_after=1)
        published = []
        original = main.publish_now
        main.publish_now = lambda command, slugs: published.append((command, list(slugs)))
        self.addCleanup(setattr, main, "publish_now", original)
        original_readme = main.update_readme_log
        main.update_readme_log = lambda results, readme_path="README.md": False
        self.addCleanup(setattr, main, "update_readme_log", original_readme)

        with self.assertLogs(main.LOG, level="INFO"):
            main.watch_for_episodes(
                [show],
                results,
                ".",
                minutes=240,
                poll_seconds=30,
                now_provider=lambda: eastern(2026, 9, 11, 19, 10).astimezone(UTC),
                on_change="publish",
            )
        self.assertEqual(published, [("publish", ["test"])])

    def test_stops_as_soon_as_the_episode_arrives(self):
        show = self._due_show()
        results = {"test": main.ShowResult(show=show)}
        calls = self._stub_process(episode_arrives_after=2)
        with self.assertLogs(main.LOG, level="INFO"):
            main.watch_for_episodes(
                [show],
                results,
                ".",
                minutes=45,
                poll_seconds=30,
                now_provider=lambda: eastern(2026, 9, 11, 19, 10).astimezone(UTC),
            )
        self.assertEqual(len(calls), 2, "it must stop at the first sighting")
        self.assertTrue(results["test"].changed)
        self.assertEqual(self.slept, [30, 30])


class PublishHookTests(unittest.TestCase):
    """An episode captured early in a long watch must not wait for the end."""

    def setUp(self):
        self.calls = []
        original = main.subprocess.run

        def fake_run(command, **kwargs):
            self.calls.append((command, kwargs.get("env", {}).get("MOHLIO_CHANGED")))
            return main.subprocess.CompletedProcess(command, 0)

        main.subprocess.run = fake_run
        self.addCleanup(setattr, main.subprocess, "run", original)

    def test_it_names_the_feeds_that_were_written(self):
        main.publish_now("publish", ["journee", "recherche"])
        self.assertEqual(self.calls, [("publish", "journee, recherche")])

    def test_nothing_written_means_nothing_published(self):
        main.publish_now("publish", [])
        self.assertEqual(self.calls, [])

    def test_no_command_configured_is_a_no_op(self):
        main.publish_now("", ["journee"])
        self.assertEqual(self.calls, [])

    def test_a_failing_publish_is_reported_and_does_not_raise(self):
        def failing(command, **kwargs):
            return main.subprocess.CompletedProcess(command, 1)

        main.subprocess.run = failing
        with self.assertLogs(main.LOG, level="ERROR"):
            main.publish_now("publish", ["journee"])


class TitleMergeGuardTests(unittest.TestCase):
    def test_two_podcast_episodes_sharing_a_title_stay_separate(self):
        # Upstream never lists one episode twice, so a repeated title there is
        # a genuine second episode even a day apart.
        index = main.EpisodeIndex()
        index.add(episode(title="Le match", url=MP3, origin="rss"))
        index.add(
            episode(
                title="Le match",
                published=datetime(2026, 9, 12, 9, 6, tzinfo=UTC),
                url="https://media.example.com/mp3/z/2026-09-12_05_06_00_a_0000.mp3",
                origin="rss",
            )
        )
        self.assertEqual(len(index), 2)

    def test_a_page_episode_still_merges_into_its_podcast_twin(self):
        index = main.EpisodeIndex()
        kept = index.add(episode(title="Le match", url=MP3, origin="rss"))
        index.add(episode(title="Le match", url="", origin="page"))
        self.assertEqual(len(index), 1)
        self.assertEqual(kept.url, MP3)


class ShowConfigurationTests(unittest.TestCase):
    def test_every_show_has_a_unique_id_slug_and_feed_name(self):
        self.assertEqual(len({show.id for show in main.SHOWS}), len(main.SHOWS))
        self.assertEqual(len({show.slug for show in main.SHOWS}), len(main.SHOWS))
        self.assertEqual(len({show.filename for show in main.SHOWS}), len(main.SHOWS))

    def test_shows_can_be_selected_by_slug_or_id(self):
        self.assertEqual(main.select_shows("une"), [main.SHOWS_BY_ID[302]])
        self.assertEqual(main.select_shows("302"), [main.SHOWS_BY_ID[302]])
        self.assertEqual(len(main.select_shows("")), len(main.SHOWS))
        with self.assertRaises(SystemExit):
            main.select_shows("inconnue")


def page_state(*programs: tuple[str, str]) -> dict:
    """A trimmed ``window._rcState_`` holding one page per (id, pattern)."""
    return {
        "pages": {
            "pages": {
                f"/ohdio/balados/{program_id}/x": {
                    "data": {
                        "program": {
                            "typename": "Program",
                            "globalId": {"id": program_id},
                            "picture": {"pattern": pattern},
                        }
                    }
                }
                for program_id, pattern in programs
            }
        }
    }


class ProgramArtworkTests(unittest.TestCase):
    """A show added without a podcast RSS must still get square artwork."""

    PATTERN = (
        "https://images.radio-canada.ca/q_auto,w_{width}/v1/audio/balado/"
        "{ratio}/lheej-visuel-moteur-balado-ohdio.jpg"
    )

    def test_the_pattern_is_filled_in_as_a_square(self):
        self.assertEqual(
            main.program_artwork(page_state(("14021", self.PATTERN)), 14021),
            "https://images.radio-canada.ca/q_auto,w_1400/v1/audio/balado/"
            "1x1/lheej-visuel-moteur-balado-ohdio.jpg",
        )

    def test_another_show_on_the_page_is_never_taken_for_this_one(self):
        other = self.PATTERN.replace("lheej", "autre")
        state = page_state(("9887", other), ("14021", self.PATTERN))
        self.assertIn("lheej", main.program_artwork(state, 14021))
        self.assertEqual(main.program_artwork(page_state(("9887", other)), 14021), "")

    def test_a_page_without_a_picture_gives_nothing(self):
        self.assertEqual(main.program_artwork({}, 14021), "")
        self.assertEqual(main.program_artwork(page_state(("14021", "")), 14021), "")


WORKFLOW =os.path.join(os.path.dirname(__file__), ".github", "workflows", "update.yml")


def cron_field(field: str, low: int, high: int) -> set[int]:
    values: set[int] = set()
    for part in field.split(","):
        if part == "*":
            values.update(range(low, high + 1))
        elif "-" in part:
            start, end = part.split("-")
            values.update(range(int(start), int(end) + 1))
        else:
            values.add(int(part))
    return values


def scheduled_slots() -> list[tuple[int, int, set[int]]]:
    """(minute, hour, cron weekdays) for each schedule line of the workflow."""
    slots = []
    with open(WORKFLOW, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line.startswith("- cron:"):
                continue
            minute, hour, day, month, weekday = line.split("'")[1].split()
            assert (day, month) == ("*", "*"), line
            slots.append(
                (int(minute), int(hour), cron_field(weekday, 0, 6))
            )
    return slots


class WorkflowScheduleTests(unittest.TestCase):
    """Every publication time must have a scheduled run shortly before it.

    A run that starts within the four hour watch budget of a window stays for
    it. Cron is UTC, so this is checked in summer and in winter time.
    """

    BUDGET = timedelta(minutes=240)
    MARGIN = timedelta(minutes=15)
    # Mondays, one in daylight saving time and one outside it.
    WEEKS = (datetime(2026, 7, 6), datetime(2026, 1, 5))

    def test_every_schedule_has_a_slot_ahead_of_it_in_both_seasons(self):
        slots = scheduled_slots()
        self.assertTrue(slots)
        for show in main.SHOWS:
            for schedule in show.schedules:
                for week in self.WEEKS:
                    for weekday in schedule.weekdays:
                        local = (week + timedelta(days=weekday)).replace(
                            hour=schedule.hour,
                            minute=schedule.minute,
                            tzinfo=main.EASTERN,
                        )
                        expected = local.astimezone(UTC)
                        with self.subTest(show=show.slug, at=local.isoformat()):
                            self.assertTrue(
                                self._covered(expected, slots),
                                "no scheduled run within four hours before",
                            )

    def _covered(self, expected, slots) -> bool:
        for minute, hour, weekdays in slots:
            for days_back in (0, 1):
                day = expected - timedelta(days=days_back)
                start = day.replace(hour=hour, minute=minute)
                # Cron counts Sunday as 0, Python counts Monday as 0.
                if (start.weekday() + 1) % 7 not in weekdays:
                    continue
                if self.MARGIN <= expected - start <= self.BUDGET:
                    return True
        return False


class SpectacleSelectionTests(unittest.TestCase):
    SHOW = 75 * 60

    def test_one_long_episode_is_a_special(self):
        kept = main.spectacle_episodes([episode(duration=self.SHOW)])
        self.assertEqual(len(kept), 1)

    def test_a_trailer_and_a_teaser_are_left_out(self):
        special = episode(title="Le spectacle", duration=self.SHOW)
        kept = main.spectacle_episodes(
            [
                episode(title="Bande-annonce", duration=60),
                special,
                episode(title="Vous avez aimé ce spectacle?", duration=20),
            ]
        )
        self.assertEqual(kept, [special])

    def test_a_short_series_of_long_episodes_is_not_a_special(self):
        self.assertEqual(
            main.spectacle_episodes([episode(duration=self.SHOW) for _ in range(3)]),
            [],
        )

    def test_a_series_with_a_medium_length_episode_is_not_a_special(self):
        self.assertEqual(
            main.spectacle_episodes(
                [episode(duration=self.SHOW), episode(duration=30 * 60)]
            ),
            [],
        )

    def test_a_long_running_program_is_not_a_special(self):
        many = [episode(duration=60)] * 10 + [episode(duration=self.SHOW)]
        self.assertEqual(main.spectacle_episodes(many), [])

    def test_titles_lose_their_markup(self):
        self.assertEqual(
            main.plain_title("Louis-José Houde :<em> Tu n’es pas spécial</em>"),
            "Louis-José Houde : Tu n’es pas spécial",
        )

    def test_the_collection_is_selected_by_its_slug(self):
        shows, collections = main.select_feeds("spectacles")
        self.assertEqual((shows, collections), ([], [main.SPECTACLES]))
        shows, collections = main.select_feeds("")
        self.assertIn(main.SPECTACLES, collections)
        self.assertEqual(shows, list(main.SHOWS))


class CollectionTests(unittest.TestCase):
    """Specials resolved from Canada must survive runs made from elsewhere."""

    COLLECTION = main.Collection(
        slug="test-spectacles",
        title="Spectacles",
        description="Des spectacles",
        discovery_urls=(),
        programs=(1, 2),
    )

    def _page(self, show, url):
        special = episode(
            title=f"Artiste {show.id} : <em>Spectacle</em>",
            duration=75 * 60,
            link=f"https://ici.radio-canada.ca/ohdio/balados/{show.id}/x/{show.id}00/y",
            media_id=f"m{show.id}",
        )
        return [special], f"https://images.example.com/{show.id}.jpg"

    def _run(self, directory, resolvable):
        def resolve(media_id):
            if media_id in resolvable:
                return f"https://media.example.com/{media_id}.m3u8", "audio/mpeg"
            return "", ""

        with mock.patch.object(main, "fetch_page_episodes", side_effect=self._page), \
                mock.patch.object(main, "fetch_canonical_url", return_value="https://x"), \
                mock.patch.object(main, "resolve_media_url", side_effect=resolve) as calls:
            result = main.process_collection(self.COLLECTION, directory)
        return result, calls

    def _items(self, directory):
        path = os.path.join(directory, self.COLLECTION.filename)
        return ET.parse(path).getroot().find("channel").findall("item")

    def test_an_unresolved_special_is_skipped_with_a_warning(self):
        with tempfile.TemporaryDirectory() as directory:
            result, _ = self._run(directory, resolvable={"m1"})
            items = self._items(directory)
        self.assertEqual([item.findtext("title") for item in items], ["Artiste 1 : Spectacle"])
        self.assertTrue(any("Canada" in warning for warning in result.warnings))

    def test_a_special_added_from_canada_is_kept_by_later_runs(self):
        with tempfile.TemporaryDirectory() as directory:
            self._run(directory, resolvable={"m1", "m2"})  # from Canada
            result, calls = self._run(directory, resolvable=set())  # from GitHub
            items = self._items(directory)
        self.assertEqual(len(items), 2)
        self.assertEqual(result.warnings, [])
        calls.assert_not_called()
        self.assertFalse(result.written, "an unchanged run rewrites nothing")

    def test_each_special_carries_its_own_artwork(self):
        with tempfile.TemporaryDirectory() as directory:
            self._run(directory, resolvable={"m1", "m2"})
            images = {
                item.find(f"{{{main.NS['itunes']}}}image").get("href")
                for item in self._items(directory)
            }
        self.assertEqual(
            images,
            {"https://images.example.com/1.jpg", "https://images.example.com/2.jpg"},
        )


if __name__ == "__main__":
    unittest.main()
