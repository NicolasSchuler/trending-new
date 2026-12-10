"""Tests for fetching and parsing GitHub Trending pages."""

import threading
import unittest
from unittest.mock import patch

import requests
from bs4 import BeautifulSoup

from tests.support import repository, saved_page
from trending_new import PROJECT_URL, __version__, fetch
from trending_new.errors import TrendingError
from trending_new.models import Page

DAILY = Page("repository", "daily")
# The wording, including the typographic apostrophe, is GitHub's.
BLANK_STATE = (
    '<div class="blankslate"><h2 class="blankslate-heading">It looks like we don’t have any '  # noqa: RUF001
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

    def test_reads_every_field_of_a_saved_page(self):
        first, second, third = fetch.parse_repositories(saved_page("repositories"), DAILY)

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
        entries = fetch.parse_repositories(
            saved_page("repositories"), Page("repository", "monthly")
        )

        self.assertEqual({entry.trending_range for entry in entries}, {"monthly"})

    def test_rows_without_a_repository_link_are_skipped(self):
        page = document(
            repository_row("/orgs/acme/people"),
            repository_row("/acme/rocket"),
            '<article class="Box-row"><h2>no link</h2></article>',
        )

        entries = fetch.parse_repositories(page, DAILY)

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
                [entry] = fetch.parse_repositories(document(repository_row("/a/b", dot)), DAILY)
                self.assertEqual(entry.language_color, expected)

    def test_text_is_put_on_one_line_without_control_characters(self):
        description = "<p>Clears\x1b[2J the\tscreen\n  and rings\x07 the bell</p>"

        [entry] = fetch.parse_repositories(document(repository_row("/a/b", description)), DAILY)

        self.assertEqual(entry.description, "Clears[2J the screen and rings the bell")

    def test_nothing_trending_for_a_known_language_is_an_empty_result(self):
        page = document(filter_menu("select-menu-language", "COBOL"), BLANK_STATE)

        self.assertEqual(fetch.parse_repositories(page, Page("repository", "daily", "cobol")), [])

    def test_blank_state_without_filter_menus_is_an_empty_result(self):
        self.assertEqual(
            fetch.parse_repositories(document(BLANK_STATE), Page("repository", "daily", "cobol")),
            [],
        )

    def test_unknown_language_is_reported_by_name(self):
        page = document(filter_menu("select-menu-language", "Any"), BLANK_STATE)

        with self.assertRaisesRegex(TrendingError, 'does not know the language "pythn"'):
            fetch.parse_repositories(page, Page("repository", "daily", "pythn"))

    def test_unknown_spoken_language_is_reported_even_when_rows_are_listed(self):
        page = document(
            filter_menu("select-menu-spoken-language", "Any"),
            filter_menu("select-menu-language", "Python"),
            repository_row("/acme/rocket"),
        )

        with self.assertRaisesRegex(TrendingError, 'spoken language code "zz"'):
            fetch.parse_repositories(page, Page("repository", "daily", "python", "zz"))

    def test_unfiltered_page_is_not_mistaken_for_an_unknown_filter(self):
        entries = fetch.parse_repositories(saved_page("repositories"), DAILY)

        self.assertEqual(len(entries), 3)

    def test_page_without_rows_or_blank_state_is_a_structure_error(self):
        with self.assertRaisesRegex(TrendingError, "page structure may have changed") as raised:
            fetch.parse_repositories(document("<h2>Unexpected response</h2>"), DAILY)
        self.assertIn(f"{PROJECT_URL}/issues", str(raised.exception))


class ParseDevelopersTests(unittest.TestCase):
    """Tests for reading developers from a Trending developers page."""

    def test_reads_login_display_name_and_popular_repository(self):
        alice, bob, carol = fetch.parse_developers(saved_page("developers"))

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

        developers = fetch.parse_developers(document(rows))

        self.assertEqual([entry.identifier for entry in developers], ["alice"])

    def test_page_without_developers_is_a_structure_error(self):
        with self.assertRaisesRegex(TrendingError, "page structure may have changed") as raised:
            fetch.parse_developers(document("<h2>Unexpected response</h2>"))
        self.assertIn(f"{PROJECT_URL}/issues", str(raised.exception))


def response(
    status: int, headers: dict[str, str] | None = None, body: str = ""
) -> requests.Response:
    """Build a `requests.Response` without a network request.

    Args:
        status: The HTTP status code to report.
        headers: Response headers, such as `Retry-After`.
        body: The response body text.
    """
    result = requests.Response()
    result.status_code = status
    result._content = body.encode()
    result.headers.update(headers or {})
    result.url = fetch.TRENDING_URL
    return result


class RequestTests(unittest.TestCase):
    """Tests for the requests that are sent and for how failures are retried.

    `requests.get` is replaced by a scripted sequence of outcomes, and the `sleep` hook records
    the requested delays instead of waiting.
    """

    def fetch(self, outcomes, page=DAILY) -> BeautifulSoup:
        """Call `fetch_document` with `requests.get` scripted to produce `outcomes` in order.

        Afterwards `self.sleeps` holds the delays passed to `sleep`, `self.retries` the retries
        reported through `on_retry`, and `self.get` the mock that replaced `requests.get`,
        also when fetching failed.

        Args:
            outcomes: Responses to return or exceptions to raise, one per attempt.
            page: The page to request.

        Returns:
            The parsed page.

        Raises:
            TrendingError: If fetching fails.
        """
        self.sleeps: list[float] = []
        self.retries: list[fetch.Retry] = []
        with patch.object(fetch.requests, "get", side_effect=outcomes) as self.get:
            return fetch.fetch_document(
                page, on_retry=self.retries.append, sleep=self.sleeps.append
            )

    def test_urls_and_query_parameters(self):
        cases = (
            (DAILY, "https://github.com/trending", {"since": "daily"}),
            (
                Page("repository", "weekly", "c++", "zh"),
                "https://github.com/trending/c%2B%2B",
                {"since": "weekly", "spoken_language_code": "zh"},
            ),
            (
                Page("repository", "monthly", "Jupyter Notebook"),
                "https://github.com/trending/Jupyter%20Notebook",
                {"since": "monthly"},
            ),
            (
                Page("developer", "daily"),
                "https://github.com/trending/developers",
                {"since": "daily"},
            ),
        )
        for page, url, params in cases:
            with self.subTest(page=page):
                self.assertEqual(fetch.page_request(page), (url, params))

    def test_request_has_separate_connect_and_read_timeouts_and_names_the_version(self):
        page = self.fetch([response(200, body="<p>ok</p>")])

        self.assertEqual(page.get_text(), "ok")
        self.assertEqual(self.get.call_args.kwargs["timeout"], (5, 20))
        self.assertEqual(
            self.get.call_args.kwargs["headers"]["User-Agent"], f"trending-new/{__version__}"
        )

    def test_transient_failures_are_retried_with_backoff(self):
        page = self.fetch(
            [
                requests.ConnectionError("connection reset"),
                response(503),
                response(200, body="<p>ok</p>"),
            ]
        )

        self.assertEqual(page.get_text(), "ok")
        self.assertEqual(self.sleeps, [1, 2])
        self.assertEqual(self.get.call_count, 3)
        self.assertEqual(
            [(retry.page, retry.reason, retry.delay, retry.next_attempt) for retry in self.retries],
            [
                (DAILY, "the connection failed (ConnectionError)", 1, 2),
                (DAILY, "GitHub answered HTTP 503", 2, 3),
            ],
        )

    def test_retry_after_is_honored_and_capped(self):
        self.fetch(
            [
                response(429, {"Retry-After": "7"}),
                response(429, {"Retry-After": "3600"}),
                response(200),
            ]
        )

        self.assertEqual(self.sleeps, [7, fetch.MAX_RETRY_DELAY_SECONDS])

    def test_retry_after_that_is_not_a_plain_number_is_ignored(self):
        for value in ("²", "soon", "Wed, 21 Oct 2026 07:28:00 GMT", "-5", "1.5"):
            with self.subTest(value=value):
                self.assertEqual(fetch.retry_delay(2, response(429, {"Retry-After": value})), 2)

    def test_last_failed_attempt_ends_with_a_short_message(self):
        dump = "HTTPSConnectionPool(host='github.com', port=443): Max retries exceeded " * 4

        with self.assertRaises(TrendingError) as raised:
            self.fetch([requests.ConnectionError(dump)] * 3)

        self.assertEqual(
            str(raised.exception),
            "Could not fetch GitHub Trending (daily): the connection failed (ConnectionError). "
            "Check your network connection.",
        )
        self.assertEqual(self.sleeps, [1, 2])
        self.assertEqual(self.get.call_count, 3)

    def test_timeout_is_retried_and_named(self):
        with self.assertRaisesRegex(TrendingError, r"the request timed out \(Timeout\)"):
            self.fetch([requests.Timeout("slow")] * 3)

        self.assertEqual(self.sleeps, [1, 2])

    def test_failures_without_a_response_are_named_by_their_cause(self):
        cases = (
            (requests.exceptions.ProxyError("unreachable"), "the proxy could not be reached"),
            (requests.exceptions.SSLError("bad certificate"), "the secure connection could not"),
            (requests.exceptions.TooManyRedirects("a loop"), "the request failed"),
        )
        for error, summary in cases:
            with self.subTest(error=error):
                reason = fetch.failure_reason(error)

                self.assertTrue(reason.startswith(summary), reason)
                self.assertTrue(reason.endswith(f"({type(error).__name__})"), reason)

    def test_client_error_fails_immediately_and_names_the_page(self):
        with self.assertRaises(TrendingError) as raised:
            self.fetch([response(404)], page=Page("repository", "weekly", "rust"))

        self.assertEqual(
            str(raised.exception),
            "Could not fetch GitHub Trending (weekly rust): GitHub answered HTTP 404.",
        )
        self.assertEqual((self.sleeps, self.retries), ([], []))
        self.assertEqual(self.get.call_count, 1)


class FetchEntriesTests(unittest.TestCase):
    """Tests that a fetched page is read by the parser for its kind."""

    def test_page_kind_selects_the_parser(self):
        saved = {"repository": saved_page("repositories"), "developer": saved_page("developers")}

        def fetch_document(page, **options):
            return saved[page.kind]

        with patch.object(fetch, "fetch_document", side_effect=fetch_document):
            repositories = fetch.fetch_entries(Page("repository", "weekly"))
            developers = fetch.fetch_entries(Page("developer", "daily"))

        self.assertEqual(repositories[0].identifier, "acme/rocket-engine")
        self.assertEqual({entry.trending_range for entry in repositories}, {"weekly"})
        self.assertEqual([entry.identifier for entry in developers], ["alice", "bob-b", "carol"])


class FetchPagesTests(unittest.TestCase):
    """Tests for fetching several pages at once, with `fetch_entries` replaced by stubs."""

    PAGES = tuple(Page("repository", time_range) for time_range in ("daily", "weekly", "monthly"))

    def test_results_keep_the_order_of_the_pages_whatever_arrives_first(self):
        daily, weekly, monthly = self.PAGES
        weekly_arrived = threading.Event()
        arrived: list[Page] = []

        def entries(page, on_retry=None):
            """Hold the daily page back until the weekly one has been handed over."""
            if page == daily:
                weekly_arrived.wait(timeout=5)
            return [repository(f"owner/{page.time_range}")]

        def arrival(page):
            """Record the arrival and release the daily page once weekly is in."""
            arrived.append(page)
            if page == weekly:
                weekly_arrived.set()

        with patch.object(fetch, "fetch_entries", side_effect=entries):
            fetched = fetch.fetch_pages(self.PAGES, on_done=arrival)

        self.assertEqual(list(fetched), [daily, weekly, monthly])
        self.assertEqual(fetched[daily][0].identifier, "owner/daily")
        self.assertLess(arrived.index(weekly), arrived.index(daily))
        self.assertCountEqual(arrived, self.PAGES)

    def test_a_repeated_page_is_fetched_once(self):
        with patch.object(fetch, "fetch_entries", return_value=[]) as fetch_entries:
            fetched = fetch.fetch_pages([DAILY, DAILY])

        self.assertEqual(fetched, {DAILY: []})
        self.assertEqual(fetch_entries.call_count, 1)

    def test_a_failure_is_raised_without_waiting_for_slower_pages(self):
        daily, weekly, monthly = self.PAGES
        release = threading.Event()
        self.addCleanup(release.set)

        def entries(page, on_retry=None):
            """Fail for the weekly page and block the others until the test is over."""
            if page == weekly:
                raise TrendingError("weekly failed")
            release.wait(timeout=5)
            return []

        with (
            patch.object(fetch, "fetch_entries", side_effect=entries),
            self.assertRaisesRegex(TrendingError, "weekly failed"),
        ):
            fetch.fetch_pages([daily, weekly, monthly])

    def test_retries_are_reported_through_the_callback(self):
        retry = fetch.Retry(DAILY, "GitHub answered HTTP 503", 1, 2)
        reported: list[fetch.Retry] = []

        def entries(page, on_retry):
            """Report one retry, as a failed first attempt would."""
            on_retry(retry)
            return []

        with patch.object(fetch, "fetch_entries", side_effect=entries):
            fetch.fetch_pages([DAILY], on_retry=reported.append)

        self.assertEqual(reported, [retry])

    def test_no_more_than_the_allowed_number_of_requests_run_at_once(self):
        limit = fetch.MAX_PARALLEL_FETCHES
        pages = [Page("repository", "daily", f"language-{number}") for number in range(limit + 3)]
        lock = threading.Lock()
        running = 0
        most_running = 0
        all_slots_busy = threading.Event()
        too_many = threading.Event()

        def entries(page, on_retry=None):
            """Count the calls in progress, lingering so that one call too many would overlap."""
            nonlocal running, most_running
            with lock:
                running += 1
                most_running = max(most_running, running)
                if running >= limit:
                    all_slots_busy.set()
                if running > limit:
                    too_many.set()
            all_slots_busy.wait(timeout=5)
            too_many.wait(timeout=0.05)
            with lock:
                running -= 1
            return []

        with patch.object(fetch, "fetch_entries", side_effect=entries):
            fetch.fetch_pages(pages)

        self.assertEqual(most_running, limit)

    def test_a_worker_that_ends_abnormally_ends_the_fetch_too(self):
        class Abort(BaseException):
            """Stands in for an exception that is not an ordinary error."""

        raised: list[BaseException] = []

        def run() -> None:
            try:
                fetch.fetch_pages([DAILY])
            except BaseException as error:  # noqa: BLE001 - the test inspects what was raised
                raised.append(error)

        with patch.object(fetch, "fetch_entries", side_effect=Abort):
            caller = threading.Thread(target=run, daemon=True)
            caller.start()
            caller.join(timeout=5)

        self.assertFalse(caller.is_alive(), "the fetch is still waiting for its worker")
        self.assertIsInstance(raised[0], Abort)


if __name__ == "__main__":
    unittest.main()
