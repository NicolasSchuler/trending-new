"""Exercise selection and delivery directly, independently of terminal and CLI behaviour."""

import unittest
from unittest.mock import Mock

from tests.support import StateTestCase, developer, repository
from trending_new import application, store
from trending_new.models import Page


class PlanningTests(unittest.TestCase):
    """The requested page order gives priority to the first occurrence of an entry."""

    def test_pages_are_ordered_by_list_before_source(self):
        request = application.plan_fetch("repository", record=True)
        self.assertEqual(
            [(page.time_range, page.source) for page in request.pages],
            [
                (period, source)
                for period in ("daily", "weekly", "monthly")
                for source in ("github", "bestgithubrepos-trending", "bestgithubrepos-picks")
            ],
        )

    def test_sources_keep_the_order_they_were_given_in_within_each_list(self):
        request = application.plan_fetch(
            "repository",
            ("daily", "weekly"),
            sources=("bestgithubrepos-picks", "github", "bestgithubrepos-picks"),
            record=True,
        )
        self.assertEqual(
            [(page.time_range, page.source) for page in request.pages],
            [
                ("daily", "bestgithubrepos-picks"),
                ("daily", "github"),
                ("weekly", "bestgithubrepos-picks"),
                ("weekly", "github"),
            ],
        )

    def test_a_plan_without_a_published_list_or_with_a_limit_below_one_is_rejected(self):
        with self.assertRaises(ValueError):
            application.plan_fetch("developer", sources=("bestgithubrepos-picks",), record=True)
        with self.assertRaises(ValueError):
            application.plan_fetch("repository", ("daily",), record=True, limit=0)

    def test_plan_preserves_first_spelling_and_range_priority(self):
        request = application.plan_fetch(
            "repository",
            ("daily", "weekly"),
            application.FetchFilters(("Jupyter Notebook", "rust", "jupyter-notebook"), "en"),
            record=True,
        )
        self.assertEqual(
            request.pages,
            tuple(
                Page("repository", period, language, "en")
                for period in ("daily", "weekly")
                for language in ("Jupyter Notebook", "rust")
            ),
        )

    def test_default_plan_orders_github_before_bestgithubrepos_trending_and_picks(self):
        request = application.plan_fetch("repository", ("daily",), record=True)
        self.assertEqual(
            request.pages,
            (
                Page("repository", "daily", source="github"),
                Page("repository", "daily", source="bestgithubrepos-trending"),
                Page("repository", "daily", source="bestgithubrepos-picks"),
            ),
        )

    def test_developer_plan_skips_daily_and_picks_on_bestgithubrepos(self):
        request = application.plan_fetch("developer", ("daily", "weekly", "monthly"), record=True)
        self.assertEqual(
            request.pages,
            (
                Page("developer", "daily", source="github"),
                Page("developer", "weekly", source="github"),
                Page("developer", "weekly", source="bestgithubrepos-trending"),
                Page("developer", "monthly", source="github"),
                Page("developer", "monthly", source="bestgithubrepos-trending"),
            ),
        )

        with self.assertRaisesRegex(ValueError, "Unknown source"):
            application.plan_fetch(
                "repository",
                ("daily",),
                sources=("reddit",),  # pyrefly: ignore[bad-argument-type] - runtime test
                record=True,
            )

    def test_rejects_empty_repeated_or_mixed_pages(self):
        daily = Page("repository", "daily")
        for pages in (
            (),
            (daily, daily),
            (daily, Page("developer", "weekly")),
            (daily, Page("repository", "weekly", spoken_language="en")),
        ):
            with self.subTest(pages=pages), self.assertRaises(ValueError):
                application.FetchRequest(pages, record=True)


class DeliveryTests(StateTestCase):
    """Verify what the writer and the database observe at each stage."""

    def test_first_requested_page_wins_and_the_next_run_has_a_summary(self):
        database = self.connect()
        request = application.plan_fetch(
            "repository", ("daily", "weekly"), sources=("github",), record=True
        )
        daily, weekly = request.pages
        first = repository("org/tool")
        other = repository("org/second", trending_range="weekly")
        fetched = {weekly: [repository("Org/Tool", trending_range="weekly"), other], daily: [first]}
        written: list[application.FetchResult] = []

        def write(result):
            self.assertTrue(database.in_transaction)
            self.assertEqual(self.seen_identifiers(), set())
            written.append(result)

        result = application.show_new_entries(database, request, fetched, write)
        self.assertEqual(written, [result])
        self.assertEqual(result.entries, (first, other))
        self.assertEqual(result.batches, ((daily, (first,)), (weekly, (other,))))
        self.assertEqual(self.seen_identifiers(), {"org/tool", "org/second"})
        repeated = application.show_new_entries(database, request, fetched, written.append)
        self.assertEqual((repeated.checked, repeated.entries), (2, ()))
        self.assertEqual(repeated.last_new, store.latest_first_seen(database, "repository"))

    def test_cross_source_deduplication_prefers_github_over_bestgithubrepos(self):
        database = self.connect()
        request = application.plan_fetch("repository", ("daily",), record=True)
        gh_page, bgr_trending, bgr_picks = request.pages
        gh_entry = repository("org/shared", stars=12_345, gained_stars=321)
        bgr_dup = repository("Org/Shared", stars=12_300, gained_stars=300)
        bgr_only = repository("org/trending-only", stars=5_000, gained_stars=500)
        pick_only = repository("org/pick-only", stars=950, gained_stars=None, language_color=None)
        fetched = {
            bgr_picks: [bgr_dup, pick_only],
            bgr_trending: [bgr_dup, bgr_only],
            gh_page: [gh_entry],
        }

        result = application.show_new_entries(database, request, fetched, lambda _: None)
        self.assertEqual(result.entries, (gh_entry, bgr_only, pick_only))
        self.assertEqual(
            result.batches,
            ((gh_page, (gh_entry,)), (bgr_trending, (bgr_only,)), (bgr_picks, (pick_only,))),
        )
        self.assertEqual(result.checked, 3)

    def test_a_daily_list_of_another_source_wins_over_a_later_github_list(self):
        database = self.connect()
        request = application.plan_fetch(
            "repository",
            ("daily", "weekly"),
            sources=("github", "bestgithubrepos-picks"),
            record=True,
        )
        github_daily, picks_daily, github_weekly, picks_weekly = request.pages
        pick = repository("org/shared", gained_stars=None)
        fetched = {
            github_daily: [],
            picks_daily: [pick],
            github_weekly: [repository("Org/Shared", trending_range="weekly")],
            picks_weekly: [],
        }

        result = application.show_new_entries(database, request, fetched, lambda _: None)

        self.assertEqual(result.batches, ((picks_daily, (pick,)),))

    def test_result_names_the_other_pages_an_entry_sits_on(self):
        database = self.connect()
        request = application.plan_fetch("repository", ("daily", "weekly"), record=True)
        github_daily, trending_daily, _, github_weekly, _, picks_weekly = request.pages
        shared = repository("org/shared")
        alone = repository("org/alone")
        fetched = {page: [] for page in request.pages} | {
            github_daily: [shared, alone],
            trending_daily: [repository("Org/Shared")],
            github_weekly: [repository("org/shared", trending_range="weekly")],
            picks_weekly: [repository("org/shared", gained_stars=None)],
        }

        result = application.show_new_entries(database, request, fetched, lambda _: None)

        self.assertEqual(
            result.also_listed,
            {shared.key: (trending_daily, github_weekly, picks_weekly)},
        )

    def test_limit_shows_and_records_the_first_entries_and_leaves_the_rest_new(self):
        database = self.connect()
        request = application.plan_fetch(
            "repository", ("daily", "weekly"), sources=("github",), record=True, limit=2
        )
        daily, weekly = request.pages
        first, second, third = (repository(f"org/{name}") for name in ("one", "two", "three"))
        late = repository("org/four", trending_range="weekly")
        fetched = {daily: [first, second, third], weekly: [late, first]}

        result = application.show_new_entries(database, request, fetched, lambda _: None)

        self.assertEqual(result.batches, ((daily, (first, second)),))
        self.assertEqual(result.withheld, 2)
        self.assertEqual(result.also_listed, {first.key: (weekly,)})
        self.assertEqual(self.seen_identifiers(), {"org/one", "org/two"})

        following = application.show_new_entries(database, request, fetched, lambda _: None)

        self.assertEqual(following.batches, ((daily, (third,)), (weekly, (late,))))
        self.assertEqual(following.withheld, 0)
        self.assertEqual(self.seen_identifiers(), {"org/one", "org/two", "org/three", "org/four"})

    def test_limit_applies_to_a_peek_without_recording(self):
        request = application.plan_fetch(
            "repository", ("daily",), sources=("github",), record=False, limit=1
        )
        entries = [repository("a/b"), repository("c/d")]

        result = application.show_new_entries(
            None, request, {request.pages[0]: entries}, lambda _: None
        )

        self.assertEqual((result.entries, result.withheld), ((entries[0],), 1))

    def test_failed_writer_preserves_the_original_error_and_rolls_back(self):
        db = self.connect()
        request = application.plan_fetch("repository", ("daily",), sources=("github",), record=True)
        with self.assertRaisesRegex(RuntimeError, "writer failed"):
            application.show_new_entries(
                db,
                request,
                {request.pages[0]: [repository("a/b")]},
                Mock(side_effect=RuntimeError("writer failed")),
            )
        self.assertFalse(db.in_transaction)
        self.assertEqual(self.seen_identifiers(), set())

    def test_peek_releases_read_snapshot_before_output(self):
        db = self.connect()
        request = application.plan_fetch("developer", ("daily",), record=False)

        def write(result):
            self.assertFalse(db.in_transaction)
            self.assertEqual(result.entries, (developer("alice"),))

        application.show_new_entries(db, request, {request.pages[0]: [developer("alice")]}, write)
        self.assertEqual(self.seen_identifiers(), set())

    def test_invalid_fetch_results_are_rejected_before_delivery(self):
        request = application.plan_fetch("repository", ("daily",), sources=("github",), record=True)
        writer = Mock()
        db = self.connect()
        for fetched in ({}, {request.pages[0]: [developer("alice")]}):
            with self.assertRaises(ValueError):
                application.show_new_entries(db, request, fetched, writer)
        writer.assert_not_called()
        self.assertFalse(db.in_transaction)

    def test_recording_without_a_database_fails_before_delivery(self):
        request = application.plan_fetch("repository", ("daily",), sources=("github",), record=True)
        writer = Mock()
        with self.assertRaisesRegex(ValueError, "Recording requires a database"):
            application.show_new_entries(
                None, request, {request.pages[0]: [repository("a/b")]}, writer
            )
        writer.assert_not_called()


if __name__ == "__main__":
    unittest.main()
