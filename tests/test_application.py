"""Exercise selection and delivery directly, independently of terminal and CLI behaviour."""

import unittest
from unittest.mock import Mock

from tests.support import StateTestCase, developer, repository
from trending_new import application, store
from trending_new.models import Page


class PlanningTests(unittest.TestCase):
    """The requested page order gives priority to the first occurrence of an entry."""

    def test_plan_preserves_first_spelling_and_range_priority(self):
        request = application.plan_fetch(
            "repository",
            ("daily", "weekly"),
            ("Jupyter Notebook", "rust", "jupyter-notebook"),
            "en",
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
        request = application.plan_fetch("repository", ("daily", "weekly"), record=True)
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

    def test_failed_writer_preserves_the_original_error_and_rolls_back(self):
        db = self.connect()
        request = application.plan_fetch("repository", ("daily",), record=True)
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
        request = application.plan_fetch("repository", ("daily",), record=True)
        writer = Mock()
        db = self.connect()
        for fetched in ({}, {request.pages[0]: [developer("alice")]}):
            with self.assertRaises(ValueError):
                application.show_new_entries(db, request, fetched, writer)
        writer.assert_not_called()
        self.assertFalse(db.in_transaction)

    def test_recording_without_a_database_fails_before_delivery(self):
        request = application.plan_fetch("repository", ("daily",), record=True)
        writer = Mock()
        with self.assertRaisesRegex(ValueError, "Recording requires a database"):
            application.show_new_entries(
                None, request, {request.pages[0]: [repository("a/b")]}, writer
            )
        writer.assert_not_called()


if __name__ == "__main__":
    unittest.main()
