"""Tests for fetching and parsing GitHub Trending pages."""

import threading
import unittest
from unittest.mock import patch

import requests

from tests.support import repository, saved_page
from trending_new import __version__, fetch
from trending_new.errors import TrendingError
from trending_new.models import Page, Retry

DAILY = Page("repository", "daily")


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

    def fetch(self, outcomes, page=DAILY) -> str:
        """Call `_fetch_html` with `requests.get` scripted to produce `outcomes` in order.

        Afterwards `self.sleeps` holds the delays passed to `sleep`, `self.retries` the retries
        reported through `on_retry`, and `self.get` the mock that replaced `requests.get`,
        also when fetching failed.

        Args:
            outcomes: Responses to return or exceptions to raise, one per attempt.
            page: The page to request.

        Returns:
            The response body.

        Raises:
            TrendingError: If fetching fails.
        """
        self.sleeps: list[float] = []
        self.retries: list[Retry] = []
        with patch.object(fetch.requests, "get", side_effect=outcomes) as self.get:
            return fetch._fetch_html(page, on_retry=self.retries.append, sleep=self.sleeps.append)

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
            (
                Page("repository", "daily", source="bestgithubrepos-trending"),
                "https://bestgithubrepositories.com/trending/today",
                {},
            ),
            (
                Page("repository", "weekly", "python", source="bestgithubrepos-trending"),
                "https://bestgithubrepositories.com/trending",
                {},
            ),
            (
                Page("repository", "monthly", source="bestgithubrepos-trending"),
                "https://bestgithubrepositories.com/trending/month",
                {},
            ),
            (
                Page("developer", "weekly", source="bestgithubrepos-trending"),
                "https://bestgithubrepositories.com/trending/developers",
                {},
            ),
            (
                Page("developer", "monthly", source="bestgithubrepos-trending"),
                "https://bestgithubrepositories.com/trending/developers/month",
                {},
            ),
            (
                Page("repository", "daily", source="bestgithubrepos-picks"),
                "https://bestgithubrepositories.com/search",
                {"period": "day"},
            ),
            (
                Page("repository", "daily", "bash", source="bestgithubrepos-picks"),
                "https://bestgithubrepositories.com/search",
                {"period": "day", "language": "Shell"},
            ),
            (
                Page("repository", "weekly", "cpp", source="bestgithubrepos-picks"),
                "https://bestgithubrepositories.com/search",
                {"period": "week", "language": "C++"},
            ),
            (
                Page("repository", "monthly", "jupyter-notebook", source="bestgithubrepos-picks"),
                "https://bestgithubrepositories.com/search",
                {"period": "month", "language": "Jupyter Notebook"},
            ),
        )
        for page, url, params in cases:
            with self.subTest(page=page):
                self.assertEqual(fetch.page_request(page), (url, params))

    def test_request_has_separate_connect_and_read_timeouts_and_names_the_version(self):
        page = self.fetch([response(200, body="<p>ok</p>")])

        self.assertEqual(page, "<p>ok</p>")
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

        self.assertEqual(page, "<p>ok</p>")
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

    def test_retry_without_a_callback_still_waits_and_returns_the_page(self):
        waits = []
        with patch.object(
            fetch.requests, "get", side_effect=[response(503), response(200, body="ok")]
        ):
            html = fetch._fetch_html(DAILY, sleep=waits.append)

        self.assertEqual((waits, html), ([1], "ok"))

    def test_retry_after_that_is_not_a_plain_number_is_ignored(self):
        for value in ("²", "soon", "Wed, 21 Oct 2026 07:28:00 GMT", "-5", "1.5"):
            with self.subTest(value=value):
                self.assertEqual(fetch.retry_delay(2, response(429, {"Retry-After": value})), 2)

    def test_very_long_retry_after_values_are_bounded_before_conversion(self):
        for value, expected in (("9" * 5000, fetch.MAX_RETRY_DELAY_SECONDS), ("0" * 5000 + "7", 7)):
            with self.subTest(expected=expected):
                self.assertEqual(
                    fetch.retry_delay(1, response(429, {"Retry-After": value})), expected
                )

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

    def test_bestgithubrepos_error_names_best_github_repos(self):
        page = Page("repository", "daily", source="bestgithubrepos-picks")
        with self.assertRaises(TrendingError) as raised:
            self.fetch([response(404)], page=page)

        self.assertEqual(
            str(raised.exception),
            "Could not fetch Best GitHub Repos (bestgithubrepos picks daily): "
            "Best GitHub Repos answered HTTP 404.",
        )

    def test_unavailable_certificate_bundle_is_reported_without_raw_os_details(self):
        with self.assertRaisesRegex(TrendingError, "REQUESTS_CA_BUNDLE") as raised:
            self.fetch([OSError("private settings")])
        self.assertNotIn("private settings", str(raised.exception))
        self.assertEqual(self.sleeps, [])
        self.assertEqual(self.get.call_count, 1)


class FetchEntriesTests(unittest.TestCase):
    """Tests that a fetched page is read by the parser for its kind."""

    def test_page_kind_selects_the_parser(self):
        saved = {"repository": saved_page("repositories"), "developer": saved_page("developers")}

        def _fetch_html(page, **options):
            return str(saved[page.kind])

        with patch.object(fetch, "_fetch_html", side_effect=_fetch_html):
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

        def entries(page, on_retry=None, **options):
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

    def test_failure_does_not_wait_or_start_pending_pages_or_deliver_late_retries(self):
        pages = [Page("repository", "daily", str(i)) for i in range(10)]
        release = threading.Event()
        started = threading.Barrier(fetch.MAX_PARALLEL_FETCHES)
        workers: set[threading.Thread] = set()
        retries: list[Retry] = []
        slow_page_timed_out = threading.Event()

        def entries(page, on_retry, **options):
            workers.add(threading.current_thread())
            if page in pages[: fetch.MAX_PARALLEL_FETCHES]:
                started.wait(timeout=5)
            if page == pages[0]:
                raise TrendingError("first request failed")
            if not release.wait(timeout=5):
                slow_page_timed_out.set()
            on_retry(Retry(page, "late", 1, 2, 3))
            return []

        with patch.object(fetch, "fetch_entries", side_effect=entries) as get:
            try:
                with self.assertRaisesRegex(TrendingError, "first request failed"):
                    fetch.fetch_pages(pages, on_retry=retries.append)
            finally:
                release.set()
                for worker in list(workers):
                    worker.join(timeout=5)
            self.assertFalse(slow_page_timed_out.is_set())
            self.assertEqual(get.call_count, fetch.MAX_PARALLEL_FETCHES)
            self.assertEqual(retries, [])

    def test_interrupted_callback_cancels_the_wait_before_retrying(self):
        worker_finished = threading.Event()
        continued = threading.Event()
        caller = threading.current_thread()

        def entries(page, on_retry, sleep):
            try:
                on_retry(Retry(page, "timeout", 30, 2, 3))
                sleep(30)
                continued.set()
            finally:
                worker_finished.set()

        def interrupt(retry):
            self.assertIs(threading.current_thread(), caller)
            raise KeyboardInterrupt

        with patch.object(fetch, "fetch_entries", side_effect=entries):
            with self.assertRaises(KeyboardInterrupt):
                fetch.fetch_pages([DAILY], on_retry=interrupt)
            self.assertTrue(worker_finished.wait(timeout=2))
            # A stopped worker discards exceptions, including assertions in the stub.
            self.assertFalse(continued.is_set(), "worker continued after cancellation")

    def test_rate_limit_with_zero_wait_recovers_without_progress_callbacks(self):
        outcomes = [
            response(429, {"Retry-After": "0"}),
            response(
                200, body='<article class="Box-row"><h2><a href="/org/repo">repo</a></h2></article>'
            ),
        ]
        with patch.object(fetch.requests, "get", side_effect=outcomes) as get:
            fetched = fetch.fetch_pages([DAILY])

        self.assertEqual(get.call_count, 2)
        self.assertEqual([entry.identifier for entry in fetched[DAILY]], ["org/repo"])

    def test_retries_are_reported_through_the_callback(self):
        retry = Retry(DAILY, "GitHub answered HTTP 503", 1, 2, 3)
        reported: list[Retry] = []

        def entries(page, on_retry, **options):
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

        def entries(page, on_retry=None, **options):
            """Keep the first requests in flight until every slot is occupied."""
            nonlocal running, most_running
            with lock:
                running += 1
                most_running = max(most_running, running)
                if running >= limit:
                    all_slots_busy.set()
            self.assertTrue(all_slots_busy.wait(timeout=5), "workers did not fill every slot")
            with lock:
                running -= 1
            return []

        with (
            patch.object(fetch, "fetch_entries", side_effect=entries),
            patch.object(threading, "Thread", wraps=threading.Thread) as worker,
        ):
            fetched = fetch.fetch_pages(pages)

        self.assertEqual(list(fetched), pages)
        self.assertEqual(most_running, limit)
        self.assertEqual(worker.call_count, limit)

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
