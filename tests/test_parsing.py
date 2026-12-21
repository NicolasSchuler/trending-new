"""Contract tests for the GitHub HTML adapter."""

import unittest

from bs4 import BeautifulSoup

from tests.support import saved_page
from trending_new import PROJECT_URL, parsing
from trending_new.errors import PageError, TrendingError
from trending_new.models import Page

DAILY = Page("repository", "daily")
# The wording, including the typographic apostrophe, is GitHub's.
BLANK_STATE = (
    '<div class="blankslate"><h2 class="blankslate-heading">It looks like we don’t have any '  # noqa: RUF001 - as on GitHub
    "trending repositories for your choices.</h2></div>"
)


def filter_menu(menu_id: str, selected: str) -> str:
    """Return the markup of a filter menu that shows `selected` as its current value."""
    return (
        f'<details id="{menu_id}"><summary class="select-menu-button btn-link">Filter: '
        f'<span class="text-bold" data-menu-button=""> {selected} </span></summary></details>'
    )


def document(*parts: str) -> BeautifulSoup:
    """Parse a page made of the given pieces of markup."""
    return BeautifulSoup("<main>" + "".join(parts) + "</main>", "html.parser")


def repository_row(path: str, extra: str = "") -> str:
    """Return a minimal repository row whose heading links to `path`."""
    return f'<article class="Box-row"><h2><a href="{path}">name</a></h2>{extra}</article>'


class ParseRepositoriesTests(unittest.TestCase):
    """Tests for reading repositories from a Trending page."""

    def test_populated_pages_must_confirm_the_requested_language(self):
        requested = Page("repository", "daily", "python")
        for markup in (
            "",
            '<link rel="canonical" href="https://github.com/trending/python">',
            filter_menu("select-menu-language", "Go"),
            '<link rel="canonical" href="https://github.com/trending/go">'
            + filter_menu("select-menu-language", "Go"),
            '<link rel="canonical" href="https://github.com/explore">'
            + filter_menu("select-menu-language", "Go"),
            '<link rel="canonical" href="https://[broken">'
            + filter_menu("select-menu-language", "Go"),
        ):
            with self.subTest(markup=markup), self.assertRaisesRegex(PageError, "does not confirm"):
                parsing.parse_repositories(document(markup, repository_row("/a/b")), requested)

    def test_language_aliases_are_confirmed_by_their_canonical_link(self):
        for alias, display in (("cpp", "C++"), ("csharp", "C#"), ("bash", "Shell")):
            markup = (
                f'<link rel="canonical" href="https://github.com/trending/{alias}">'
                + filter_menu("select-menu-language", display)
            )
            requested = Page("repository", "daily", alias)
            with self.subTest(alias=alias):
                result = parsing.parse_repositories(
                    document(markup, repository_row("/a/b")), requested
                )
                self.assertEqual(result[0].identifier, "a/b")

    def test_empty_page_rejects_contradictory_filter_menus(self):
        wrong_language = document(filter_menu("select-menu-language", "Go"), BLANK_STATE)
        with self.assertRaisesRegex(PageError, "does not confirm"):
            parsing.parse_repositories(wrong_language, Page("repository", "daily", "python"))

        wrong_spoken = document(
            filter_menu("select-menu-spoken-language", "Chinese").replace(
                "</details>",
                '<a aria-checked="true" href="/trending?spoken_language_code=zh">Chinese</a>'
                "</details>",
            ),
            BLANK_STATE,
        )
        with self.assertRaisesRegex(PageError, "does not confirm"):
            parsing.parse_repositories(
                wrong_spoken, Page("repository", "daily", spoken_language="en")
            )

    def test_display_names_and_url_spellings_match(self):
        for url, display in (
            ("jupyter-notebook", "Jupyter Notebook"),
            ("c++", "C++"),
            ("unknown", "Unknown languages"),
        ):
            menu = filter_menu("select-menu-language", display)
            requested = Page("repository", "daily", url)
            with self.subTest(url=url):
                result = parsing.parse_repositories(
                    document(menu, repository_row("/a/b")), requested
                )
                self.assertEqual(result[0].identifier, "a/b")

    def test_spoken_language_uses_the_selected_code_and_requires_confirmation(self):
        requested = Page("repository", "daily", spoken_language="en")
        menu = filter_menu("select-menu-spoken-language", "English")
        link = '<a aria-checked="true" href="/trending?spoken_language_code=en">English</a>'
        valid = menu.replace("</details>", link + "</details>")
        row = repository_row("/a/b")
        self.assertEqual(len(parsing.parse_repositories(document(valid, row), requested)), 1)
        for markup in (
            "",
            menu,
            valid.replace("=en", "=zh"),
            valid.replace(link, link + link),
            valid.replace("/trending?", "https://[broken/?"),
        ):
            with self.subTest(markup=markup), self.assertRaisesRegex(PageError, "does not confirm"):
                parsing.parse_repositories(document(markup, row), requested)

    def test_reads_every_field_of_a_saved_page(self):
        first, second, third = parsing.parse_repositories(saved_page("repositories"), DAILY)

        self.assertEqual(first.kind, "repository")
        self.assertEqual(first.identifier, "acme/rocket-engine")
        self.assertEqual(first.url, "https://github.com/acme/rocket-engine")
        self.assertEqual(
            first.description,
            "A fast engine for rockets & other things: one-click install for every platform.",
        )
        self.assertEqual(first.language, "C++")
        self.assertEqual(first.language_color, "#f34b7d")
        self.assertEqual(first.stars, 52_509)
        self.assertEqual(first.gained_stars, 804)
        self.assertEqual(first.trending_range, "daily")
        self.assertIsNone(first.popular_repo)
        self.assertIsNone(first.first_seen_at)

        self.assertEqual(second.identifier, "beta-org/handbook")
        self.assertIsNone(second.language)
        self.assertIsNone(second.language_color)
        self.assertEqual(second.stars, 1_204)

        self.assertEqual(third.identifier, "gamma/notes.v2_draft")
        self.assertEqual(third.description, "")
        self.assertEqual(third.language, "Jupyter Notebook")
        self.assertEqual(third.language_color, "#da5b0b")
        self.assertEqual(third.gained_stars, 1)

    def test_entries_carry_the_range_of_the_page(self):
        entries = parsing.parse_repositories(
            saved_page("repositories"), Page("repository", "monthly")
        )

        self.assertEqual({entry.trending_range for entry in entries}, {"monthly"})

    def test_counts_must_fit_the_history_even_when_the_page_has_thousands_of_digits(self):
        largest = 9_223_372_036_854_775_807
        for text, expected in (
            (f"{largest:,}", largest),
            (str(largest + 1), None),
            ("9" * 5000, None),
            ("0" * 5000 + "42", 42),
            ("0", 0),
        ):
            with self.subTest(expected=expected):
                metrics = (
                    f'<a href="/a/b/stargazers">{text}</a>'
                    f'<span class="float-sm-right">{text} stars today</span>'
                )
                page = document(repository_row("/a/b", metrics))
                [entry] = parsing.parse_repositories(page, DAILY)
                self.assertEqual((entry.stars, entry.gained_stars), (expected, expected))

    def test_rows_without_a_repository_link_are_skipped(self):
        page = document(
            repository_row("/orgs/acme/people"),
            repository_row("/acme/rocket"),
            '<article class="Box-row"><h2>no link</h2></article>',
        )

        entries = parsing.parse_repositories(page, DAILY)

        self.assertEqual([entry.identifier for entry in entries], ["acme/rocket"])

    def test_language_colour_is_normalised_or_dropped(self):
        cases = (
            ("background-color: #ABC", "#aabbcc"),
            ("background-color:#3572A5;", "#3572a5"),
            ("background-color: red", None),
            ("", None),
        )
        for style, expected in cases:
            with self.subTest(style=style):
                dot = f'<span class="repo-language-color" style="{style}"></span>'
                [entry] = parsing.parse_repositories(document(repository_row("/a/b", dot)), DAILY)
                self.assertEqual(entry.language_color, expected)

    def test_text_is_put_on_one_line_without_control_characters(self):
        description = "<p>Clears\x1b[2J the\tscreen\n  and rings\x07 the bell</p>"

        [entry] = parsing.parse_repositories(document(repository_row("/a/b", description)), DAILY)

        self.assertEqual(entry.description, "Clears[2J the screen and rings the bell")

    def test_nothing_trending_for_a_known_language_is_an_empty_result(self):
        named_blank_state = (
            '<div class="blankslate"><h2 class="blankslate-heading">It looks like we don’t '  # noqa: RUF001 - as on GitHub
            "have any trending repositories for COBOL.</h2></div>"
        )
        for blank in (BLANK_STATE, named_blank_state):
            with self.subTest(blank=blank):
                page = document(filter_menu("select-menu-language", "COBOL"), blank)
                self.assertEqual(
                    parsing.parse_repositories(page, Page("repository", "daily", "cobol")), []
                )

    def test_blank_state_without_filter_menus_is_an_empty_result(self):
        self.assertEqual(
            parsing.parse_repositories(document(BLANK_STATE), Page("repository", "daily", "cobol")),
            [],
        )

    def test_unknown_language_is_reported_by_name(self):
        page = document(filter_menu("select-menu-language", "Any"), BLANK_STATE)

        with self.assertRaisesRegex(TrendingError, 'does not know the language "pythn"') as raised:
            parsing.parse_repositories(page, Page("repository", "daily", "pythn"))
        self.assertNotIsInstance(raised.exception, PageError, "the whole check is mistaken")

    def test_unknown_spoken_language_is_reported_even_when_rows_are_listed(self):
        page = document(
            filter_menu("select-menu-spoken-language", "Any"),
            filter_menu("select-menu-language", "Python"),
            repository_row("/acme/rocket"),
        )

        with self.assertRaisesRegex(TrendingError, 'spoken language code "zz"') as raised:
            parsing.parse_repositories(page, Page("repository", "daily", "python", "zz"))
        self.assertNotIsInstance(raised.exception, PageError, "the whole check is mistaken")

    def test_unfiltered_page_is_not_mistaken_for_an_unknown_filter(self):
        entries = parsing.parse_repositories(saved_page("repositories"), DAILY)

        self.assertEqual(len(entries), 3)

    def test_page_without_rows_or_blank_state_is_a_structure_error(self):
        with self.assertRaisesRegex(PageError, "its structure may have changed") as raised:
            parsing.parse_repositories(document("<h2>Unexpected response</h2>"), DAILY)
        self.assertRegex(
            raised.exception.advice, f"^Check for an update .* report it at {PROJECT_URL}/issues"
        )


class ParseDevelopersTests(unittest.TestCase):
    """Tests for reading developers from a Trending developers page."""

    def test_reads_login_display_name_and_popular_repository(self):
        alice, bob, carol = parsing.parse_developers(saved_page("developers"))

        self.assertEqual(alice.kind, "developer")
        self.assertEqual(alice.identifier, "alice")
        self.assertEqual(alice.url, "https://github.com/alice")
        self.assertEqual(alice.description, "Alice A.")
        self.assertEqual(alice.popular_repo, "alice/widget")
        self.assertIsNone(alice.trending_range)

        self.assertEqual(bob.identifier, "bob-b")
        self.assertEqual(bob.description, "Bob B.")
        self.assertIsNone(bob.popular_repo)

        self.assertEqual(carol.identifier, "carol")
        self.assertEqual(carol.description, "", "a heading that repeats the login is no name")
        self.assertEqual(carol.popular_repo, "carol/garden")

    def test_rows_without_a_profile_link_are_skipped(self):
        rows = (
            '<article class="Box-row"><h1 class="h3"><a href="/alice">Alice A.</a></h1></article>'
            '<article class="Box-row"><h1 class="h3">No link</h1></article>'
            '<article class="Box-row"><h1 class="h3"><a href="/orgs/acme/people">Acme</a></h1>'
            "</article>"
        )

        developers = parsing.parse_developers(document(rows))

        self.assertEqual([entry.identifier for entry in developers], ["alice"])

    def test_page_without_developers_is_a_structure_error(self):
        with self.assertRaisesRegex(PageError, "its structure may have changed") as raised:
            parsing.parse_developers(document("<h2>Unexpected response</h2>"))
        self.assertRegex(
            raised.exception.advice, f"^Check for an update .* report it at {PROJECT_URL}/issues"
        )


class ParseBestGitHubReposTrendingTests(unittest.TestCase):
    """Tests for reading Best GitHub Repos trending pages."""

    PAGE = Page("repository", "daily", source="bestgithubrepos-trending")

    def test_reads_every_field_of_a_saved_trending_page(self):
        first, second, third = parsing.parse_bestgithubrepos_trending_repositories(
            saved_page("bestgithubrepos_trending"), self.PAGE
        )

        self.assertEqual(first.identifier, "acme/rocket-engine")
        self.assertEqual(first.url, "https://github.com/acme/rocket-engine")
        self.assertEqual(
            first.description,
            "A fast engine for rockets & other things: one-click install for every platform.",
        )
        self.assertEqual(first.language, "C++")
        self.assertEqual(first.language_color, "#f34b7d")
        self.assertEqual(first.stars, 187_200)
        self.assertEqual(first.gained_stars, 3_100)
        self.assertEqual(first.trending_range, "daily")

        self.assertEqual(second.identifier, "beta-org/handbook")
        self.assertIsNone(second.language)
        self.assertIsNone(second.language_color)
        self.assertEqual(second.stars, 890)
        self.assertEqual(second.gained_stars, 42)

        self.assertEqual(third.identifier, "gamma/notes.v2_draft")
        self.assertEqual(third.description, "")
        self.assertEqual(third.language, "Jupyter Notebook")
        self.assertEqual(third.language_color, "#da5b0b")
        self.assertEqual(third.stars, 1_200_000)
        self.assertEqual(third.gained_stars, 12_500)

    def test_language_filter_matches_aliases_client_side_and_allows_empty_matches(self):
        saved = saved_page("bestgithubrepos_trending")
        for requested, expected in (
            ("cpp", ["acme/rocket-engine"]),
            ("c++", ["acme/rocket-engine"]),
            ("jupyter-notebook", ["gamma/notes.v2_draft"]),
            ("Jupyter Notebook", ["gamma/notes.v2_draft"]),
            ("cobol", []),
        ):
            with self.subTest(requested=requested):
                page = Page("repository", "daily", requested, source="bestgithubrepos-trending")
                entries = parsing.parse_bestgithubrepos_trending_repositories(saved, page)
                self.assertEqual([entry.identifier for entry in entries], expected)

    def test_compact_counts_and_disallowed_hosts_are_handled_safely(self):
        rows = (
            '<li class="trendrow">'
            '<a class="row__name" href="https://evil.example/a/b">a/b</a>'
            "</li>"
            '<li class="trendrow">'
            '<a class="row__name" href="javascript:evil/repo">js</a>'
            "</li>"
            '<li class="trendrow">'
            '<a class="row__name" href="https:///evil/repo">no-host</a>'
            "</li>"
            '<li class="trendrow">'
            '<a class="row__name" href="https://[broken">bad</a>'
            "</li>"
            '<li class="trendrow">'
            '<a class="row__name" href="https://bestgithubrepositories.com/acme/big">big</a>'
            '<p class="toprow__desc">Clears\x1b[2J screen</p>'
            '<strong class="gain">+1.5b</strong>'
            f'<span class="trendrow__total">{"9" * 5000}k</span>'
            "</li>"
        )
        [entry] = parsing.parse_bestgithubrepos_trending_repositories(document(rows), self.PAGE)
        self.assertEqual(entry.identifier, "acme/big")
        self.assertEqual(entry.description, "Clears[2J screen")
        self.assertEqual(entry.gained_stars, 1_500_000_000)
        self.assertIsNone(entry.stars)

    def test_page_without_rows_is_a_structure_error(self):
        with self.assertRaisesRegex(PageError, "the page lists no repositories"):
            parsing.parse_bestgithubrepos_trending_repositories(document("<p>empty</p>"), self.PAGE)


class ParseBestGitHubReposDevelopersTests(unittest.TestCase):
    """Tests for reading Best GitHub Repos trending developers pages."""

    def test_reads_login_display_name_and_popular_repository(self):
        alice, bob, carol = parsing.parse_bestgithubrepos_developers(
            saved_page("bestgithubrepos_developers")
        )

        self.assertEqual(
            (alice.identifier, alice.description, alice.popular_repo),
            ("alice", "Alice A.", "alice/widget"),
        )
        self.assertEqual(
            (bob.identifier, bob.description, bob.popular_repo), ("bob-b", "Bob B.", None)
        )
        self.assertEqual(
            (carol.identifier, carol.description, carol.popular_repo), ("carol", "", "carol/garden")
        )

    def test_skips_invalid_developer_rows_and_reports_empty_structure(self):
        rows = (
            '<li class="devtrendrow"><a class="row__name" href="/other/alice">Alice</a></li>'
            '<li class="devtrendrow">'
            '<a class="row__name" href="/developers/a/b">Bad</a></li>'
            '<li class="devtrendrow">'
            '<a class="row__name" href="/developers/alice">Alice A.'
            '<span class="row__owner">@alice</span></a>'
            '<p class="toprow__desc"><a href="/not-a-repo">bad</a></p></li>'
        )
        [entry] = parsing.parse_bestgithubrepos_developers(document(rows))
        self.assertEqual(
            (entry.identifier, entry.description, entry.popular_repo), ("alice", "Alice A.", None)
        )

        with self.assertRaisesRegex(PageError, "the page lists no developers"):
            parsing.parse_bestgithubrepos_developers(document("<p>empty</p>"))


class ParseBestGitHubReposPicksTests(unittest.TestCase):
    """Tests for reading Best GitHub Repos curated picks pages."""

    PAGE = Page("repository", "daily", source="bestgithubrepos-picks")

    def test_reads_every_field_of_a_saved_picks_page(self):
        first, second, third = parsing.parse_bestgithubrepos_picks(
            saved_page("bestgithubrepos_picks"), self.PAGE
        )

        self.assertEqual(first.identifier, "acme/rocket-engine")
        self.assertEqual(first.language, "C++")
        self.assertIsNone(first.language_color)
        self.assertEqual(first.stars, 50_600)
        self.assertIsNone(first.gained_stars)
        self.assertEqual(first.trending_range, "daily")

        self.assertEqual(second.identifier, "beta-org/handbook")
        self.assertIsNone(second.language)
        self.assertEqual(second.stars, 950)

        self.assertEqual(third.identifier, "gamma/notes.v2_draft")
        self.assertEqual(third.description, "")
        self.assertEqual(third.language, "Jupyter Notebook")
        self.assertEqual(third.stars, 1_200_000)

    def test_empty_filter_page_returns_empty_list_and_unexpected_page_raises(self):
        empty = document('<div class="empty">Nothing matches these filters</div>')
        self.assertEqual(parsing.parse_bestgithubrepos_picks(empty, self.PAGE), [])

        mixed = document(
            '<li class="row"><a class="row__name" href="/not-a-repo">bad</a></li>'
            '<li class="row"><a class="row__name" href="https://bestgithubrepositories.com/a/b">b</a></li>'
        )
        self.assertEqual(
            [entry.identifier for entry in parsing.parse_bestgithubrepos_picks(mixed, self.PAGE)],
            ["a/b"],
        )

        with self.assertRaisesRegex(PageError, "the page lists no repositories"):
            parsing.parse_bestgithubrepos_picks(document("<h2>Unexpected</h2>"), self.PAGE)

    def test_language_filter_is_verified_on_populated_picks_pages(self):
        matching = document(
            '<li class="row">'
            '<a class="row__name" href="https://bestgithubrepositories.com/acme/rocket">r</a>'
            '<div class="row__meta"><span class="meta">C++</span></div>'
            "</li>"
        )
        cpp_page = Page("repository", "daily", "cpp", source="bestgithubrepos-picks")
        self.assertEqual(
            [entry.identifier for entry in parsing.parse_bestgithubrepos_picks(matching, cpp_page)],
            ["acme/rocket"],
        )

        rust_page = Page("repository", "daily", "rust", source="bestgithubrepos-picks")
        with self.assertRaisesRegex(PageError, 'does not confirm the language "rust"'):
            parsing.parse_bestgithubrepos_picks(matching, rust_page)

    def test_parse_page_dispatches_all_sources(self):
        trending_html = str(saved_page("bestgithubrepos_trending"))
        developers_html = str(saved_page("bestgithubrepos_developers"))
        picks_html = str(saved_page("bestgithubrepos_picks"))

        self.assertEqual(
            parsing.parse_page(
                trending_html, Page("repository", "weekly", source="bestgithubrepos-trending")
            )[0].identifier,
            "acme/rocket-engine",
        )
        self.assertEqual(
            parsing.parse_page(
                developers_html, Page("developer", "weekly", source="bestgithubrepos-trending")
            )[0].identifier,
            "alice",
        )
        self.assertEqual(
            parsing.parse_page(
                picks_html, Page("repository", "monthly", source="bestgithubrepos-picks")
            )[0].identifier,
            "acme/rocket-engine",
        )

    def test_every_parsed_entry_carries_the_source_of_its_page(self):
        pages = (
            ("repositories", Page("repository", "daily")),
            ("developers", Page("developer", "daily")),
            (
                "bestgithubrepos_trending",
                Page("repository", "weekly", source="bestgithubrepos-trending"),
            ),
            (
                "bestgithubrepos_developers",
                Page("developer", "weekly", source="bestgithubrepos-trending"),
            ),
            (
                "bestgithubrepos_picks",
                Page("repository", "monthly", source="bestgithubrepos-picks"),
            ),
        )
        for fixture, page in pages:
            with self.subTest(page=page):
                entries = parsing.parse_page(str(saved_page(fixture)), page)
                self.assertTrue(entries)
                self.assertEqual({entry.source for entry in entries}, {page.source})


if __name__ == "__main__":
    unittest.main()
