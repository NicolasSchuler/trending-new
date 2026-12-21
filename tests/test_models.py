"""Test the domain rules shared by the external adapters."""

import unittest
from dataclasses import replace

from tests.support import developer, repository
from trending_new.models import (
    RANGES,
    SOURCE_NAMES,
    SOURCES,
    FailedPage,
    FetchedPages,
    Page,
    entry_key,
    language_key,
    typed_identifier,
    valid_identifier,
)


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

    def test_page_rejects_unsupported_bestgithubrepos_combinations(self):
        with self.assertRaises(ValueError):
            Page("repository", "daily", spoken_language="en", source="bestgithubrepos-trending")
        with self.assertRaises(ValueError):
            Page("repository", "daily", spoken_language="en", source="bestgithubrepos-picks")
        with self.assertRaises(ValueError):
            Page("developer", "weekly", source="bestgithubrepos-picks")
        with self.assertRaises(ValueError):
            Page("developer", "daily", source="bestgithubrepos-trending")

    def test_a_page_is_named_after_its_source_list_and_language(self):
        cases = (
            (Page("repository", "daily"), "GitHub Trending (daily)", "GitHub"),
            (Page("repository", "weekly", "rust"), "GitHub Trending (weekly rust)", "GitHub"),
            (
                Page("developer", "monthly", source="bestgithubrepos-trending"),
                "Best GitHub Repos trending (monthly)",
                "Best GitHub Repos",
            ),
            (
                Page("repository", "daily", source="bestgithubrepos-picks"),
                "Best GitHub Repos picks (daily)",
                "Best GitHub Repos",
            ),
        )
        for page, label, site in cases:
            with self.subTest(label=label):
                self.assertEqual((page.label, page.site), (label, site))
        self.assertEqual(tuple(SOURCE_NAMES), SOURCES, "every source has names")

    def test_a_page_has_one_outcome(self):
        daily, weekly, _ = (Page("repository", time_range) for time_range in RANGES)
        failed = FailedPage(weekly, "the server answered HTTP 503")

        self.assertEqual(FetchedPages({daily: []}, (failed,)).failed, (failed,))
        with self.assertRaises(ValueError):
            FetchedPages({daily: [], weekly: []}, (failed,))


class SpellingTests(unittest.TestCase):
    """Tests for reading what people type or paste."""

    def test_a_language_has_one_key_however_it_is_spelled(self):
        cases = (
            (("C++", "cpp", "CPP"), "c++"),
            (("C#", "csharp"), "c#"),
            (("F#", "fsharp"), "f#"),
            (("Shell", "bash"), "shell"),
            (("Jupyter Notebook", "jupyter-notebook", "Jupyter-notebook"), "jupyter-notebook"),
            (("", None), None),
        )
        for spellings, key in cases:
            for spelling in spellings:
                with self.subTest(spelling=spelling):
                    self.assertEqual(language_key(spelling), key)

    def test_an_address_on_github_stands_for_its_name(self):
        cases = (
            ("repository", "owner/repo", "owner/repo"),
            ("repository", " /owner/repo/ ", "owner/repo"),
            ("repository", "https://github.com/owner/repo", "owner/repo"),
            ("repository", "http://www.GitHub.com/owner/repo/", "owner/repo"),
            ("repository", "github.com/owner/repo.git", "owner/repo"),
            ("repository", "https://github.com/owner/repo/issues/12", "owner/repo"),
            ("repository", "https://github.com/owner/repo?tab=readme-ov-file#usage", "owner/repo"),
            ("repository", "https://github.com/owner", "owner"),
            ("repository", "https://example.com/owner/repo", "https://example.com/owner/repo"),
            ("developer", "https://github.com/alice", "alice"),
            ("developer", "alice", "alice"),
            ("developer", "https://github.com/alice?tab=repositories", "alice"),
        )
        for kind, text, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(typed_identifier(kind, text), expected)


if __name__ == "__main__":
    unittest.main()
