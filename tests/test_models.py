"""Test the domain rules shared by the external adapters."""

import unittest
from dataclasses import replace

from tests.support import developer, repository
from trending_new.models import Page, entry_key, valid_identifier


class ModelTests(unittest.TestCase):
    """Check that impossible page and entry combinations are rejected."""

    def test_only_plain_paths_are_valid(self):
        for name in ("../project", "a/..", "repo", "a/b/c", "https://github.com/x/y", "bad/\x1b"):
            self.assertFalse(valid_identifier("repository", name))
        self.assertFalse(valid_identifier("developer", "owner/project"))
        self.assertTrue(valid_identifier("repository", "org/.github"))

    def test_identity_combines_kind_and_normalized_spelling(self):
        self.assertEqual(repository("X/Project").key, repository("x/project").key)
        self.assertEqual(entry_key("repository", "Aü/Repo"), entry_key("repository", "aü/repo"))
        self.assertNotEqual(entry_key("repository", "Ü/repo"), entry_key("repository", "ü/repo"))
        self.assertNotEqual(entry_key("developer", "x"), entry_key("repository", "x"))

    def test_invalid_links_and_metrics_are_rejected(self):
        with self.assertRaises(ValueError):
            replace(repository("a/b"), url="https://github.com/a/c")
        with self.assertRaises(ValueError):
            replace(developer("alice"), stars=0)
        with self.assertRaises(ValueError):
            replace(repository("a/b"), popular_repo="a/c")
        with self.assertRaises(ValueError):
            # Intentionally invalid literals to exercise runtime __post_init__ checks.
            replace(
                repository("a/b"),
                trending_range="yearly",  # pyrefly: ignore[bad-argument-type] - runtime test
            )
        with self.assertRaises(ValueError):
            replace(
                repository("a/b"),
                kind="unrecognized",  # pyrefly: ignore[bad-argument-type] - runtime test
            )
        with self.assertRaises(ValueError):
            developer("alice", popular_repo="not-a-repository")
        with self.assertRaises(ValueError):
            replace(
                repository("a/b"),
                source="reddit",  # pyrefly: ignore[bad-argument-type] - runtime test
            )
        self.assertEqual(
            replace(developer("alice"), source="bestgithubrepos-trending").source,
            "bestgithubrepos-trending",
        )

    def test_page_rejects_empty_or_inapplicable_filters(self):
        with self.assertRaises(ValueError):
            Page("developer", "daily", "python")
        with self.assertRaises(ValueError):
            Page("developer", "weekly", spoken_language="en")
        with self.assertRaises(ValueError):
            Page("repository", "daily", "   ")

    def test_page_rejects_unknown_kinds_and_lists(self):
        daily = Page("repository", "daily")
        with self.assertRaises(ValueError):
            # Intentionally invalid literals to exercise runtime __post_init__ checks.
            replace(daily, kind="unknown")  # pyrefly: ignore[bad-argument-type] - runtime test
        with self.assertRaises(ValueError):
            replace(daily, time_range="yearly")  # pyrefly: ignore[bad-argument-type] - runtime test
        with self.assertRaises(ValueError):
            replace(daily, source="reddit")  # pyrefly: ignore[bad-argument-type] - runtime test

    def test_page_rejects_unsupported_bestgithubrepos_combinations_and_formats_labels(self):
        with self.assertRaises(ValueError):
            Page("repository", "daily", spoken_language="en", source="bestgithubrepos-trending")
        with self.assertRaises(ValueError):
            Page("repository", "daily", spoken_language="en", source="bestgithubrepos-picks")
        with self.assertRaises(ValueError):
            Page("developer", "weekly", source="bestgithubrepos-picks")
        with self.assertRaises(ValueError):
            Page("developer", "daily", source="bestgithubrepos-trending")

        self.assertEqual(Page("repository", "daily", "rust").label, "daily rust")
        self.assertEqual(
            Page("repository", "daily", "rust", source="bestgithubrepos-trending").label,
            "bestgithubrepos trending daily rust",
        )
        self.assertEqual(
            Page("repository", "weekly", source="bestgithubrepos-picks").label,
            "bestgithubrepos picks weekly",
        )


if __name__ == "__main__":
    unittest.main()
