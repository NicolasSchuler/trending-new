"""Tests for requesting pages, for retries and failures, and for the scheduling of a check."""

import os
import tempfile
import threading
import time
import unittest
from collections.abc import Callable, Sequence
from pathlib import Path
from unittest.mock import patch

import requests

from tests.support import repository, saved_page
from trending_new import PROJECT_URL, __version__, fetch
from trending_new.errors import PageError, TrendingError
from trending_new.models import Entry, FailedPage, Page, Retry

DAILY, WEEKLY, MONTHLY = GITHUB_PAGES = tuple(
    Page("repository", time_range) for time_range in ("daily", "weekly", "monthly")
)
PICKS = Page("repository", "daily", source="bestgithubrepos-picks")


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


class AddressTests(unittest.TestCase):
    """Tests for the address of each page."""

    def test_urls_and_query_parameters(self):
        github, best = "https://github.com/trending", "https://bestgithubrepositories.com"
        cases = (
            (DAILY, github, {"since": "daily"}),
            (
                Page("repository", "weekly", "c++", "zh"),
                f"{github}/c%2B%2B",
                {"since": "weekly", "spoken_language_code": "zh"},
            ),
            (
                Page("repository", "monthly", "Jupyter Notebook"),
                f"{github}/Jupyter%20Notebook",
                {"since": "monthly"},
            ),
            (Page("developer", "daily"), f"{github}/developers", {"since": "daily"}),
        )
        trending: dict[Page, str] = {
            Page("repository", "daily", source="bestgithubrepos-trending"): "/trending/today",
            Page("repository", "weekly", "go", source="bestgithubrepos-trending"): "/trending",
            Page("repository", "monthly", source="bestgithubrepos-trending"): "/trending/month",
            Page("developer", "weekly", source="bestgithubrepos-trending"): "/trending/developers",
            Page(
                "developer", "monthly", source="bestgithubrepos-trending"
            ): "/trending/developers/month",
        }
        for page, url, params in (
            *cases,
            *((page, best + path, {}) for page, path in trending.items()),
            (PICKS, f"{best}/search", {"period": "day"}),
        ):
            with self.subTest(page=page):
                self.assertEqual(fetch.page_request(page), (url, params))

    def test_picks_are_asked_for_by_the_name_that_the_site_knows(self):
        cases = (
            ("rust", "rust"),
            ("bash", "shell"),
            ("cpp", "c++"),
            ("jupyter-notebook", "jupyter notebook"),
            ("Vim-Script", "vim script"),
            ("Objective-C", "objective-c"),
        )
        for typed, known in cases:
            with self.subTest(typed=typed):
                page = Page("repository", "weekly", typed, source="bestgithubrepos-picks")
                _, params = fetch.page_request(page)
                self.assertEqual(params, {"period": "week", "language": known})


class RequestTests(unittest.TestCase):
    """Tests for the requests that are sent and for how failures are retried.

    `requests.Session.send` is replaced by a scripted sequence of outcomes, and the `sleep`
    hook records the requested delays instead of waiting.
    """

    def fetch(self, outcomes, page=DAILY) -> str:
        """Call `_fetch_html` with the session scripted to produce `outcomes` in order.

        Afterwards `self.sleeps` holds the delays passed to `sleep`, `self.retries` the retries
        reported through `on_retry`, and `self.send` the mock that replaced the session's
        `send`, also when fetching failed.

        Args:
            outcomes: Responses to return or exceptions to raise, one per attempt.
            page: The page to request.

        Returns:
            The response body.

        Raises:
            PageError: If fetching fails.
        """
        self.sleeps: list[float] = []
        self.retries: list[Retry] = []
        with patch.object(requests.Session, "send", side_effect=outcomes) as self.send:
            return fetch._fetch_html(page, on_retry=self.retries.append, sleep=self.sleeps.append)

    def failure(self, outcomes) -> PageError:
        """Return the error that ends a fetch with these outcomes."""
        with self.assertRaises(PageError) as raised:
            self.fetch(outcomes)
        return raised.exception

    def test_request_has_separate_connect_and_read_timeouts_and_names_the_version(self):
        page = self.fetch([response(200, body="<p>ok</p>")])

        self.assertEqual(page, "<p>ok</p>")
        [request] = self.send.call_args.args
        self.assertEqual(request.url, "https://github.com/trending?since=daily")
        self.assertEqual(request.headers["User-Agent"], f"trending-new/{__version__}")
        self.assertEqual(self.send.call_args.kwargs["timeout"], (5, 10))

    def test_a_login_stored_for_other_tools_is_not_sent(self):
        with tempfile.TemporaryDirectory() as directory:
            netrc = Path(directory) / "netrc"
            netrc.write_text("machine github.com login someone password secret\n")
            netrc.chmod(0o600)
            with patch.dict(os.environ, {"NETRC": str(netrc)}):
                self.assertEqual(
                    requests.utils.get_netrc_auth(fetch.TRENDING_URL), ("someone", "secret")
                )
                self.fetch([response(200)])

        [request] = self.send.call_args.args
        self.assertNotIn("Authorization", request.headers)

    def test_proxies_and_certificates_of_the_environment_still_apply(self):
        environment = {
            "HTTPS_PROXY": "http://proxy.example:3128",
            "REQUESTS_CA_BUNDLE": "/etc/bundle.pem",
        }
        # Cleared, because a proxy that this machine uses would take precedence.
        with patch.dict(os.environ, environment, clear=True):
            self.fetch([response(200)])

        self.assertEqual(self.send.call_args.kwargs["proxies"]["https"], environment["HTTPS_PROXY"])
        self.assertEqual(self.send.call_args.kwargs["verify"], environment["REQUESTS_CA_BUNDLE"])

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
        self.assertEqual(self.send.call_count, 3)
        self.assertEqual(
            [(retry.page, retry.reason, retry.delay, retry.next_attempt) for retry in self.retries],
            [
                (DAILY, "the connection failed (ConnectionError)", 1, 2),
                (DAILY, "the server answered HTTP 503", 2, 3),
            ],
        )

    def test_every_server_error_and_a_rate_limit_are_retried(self):
        for status in (429, 500, 502, 503, 504):
            with self.subTest(status=status):
                self.assertEqual(self.fetch([response(status), response(200, body="ok")]), "ok")
                self.assertEqual(self.sleeps, [1])

    def test_the_pause_that_a_server_asks_for_is_kept(self):
        self.fetch([response(429, {"Retry-After": "7"}), response(503), response(200)])

        self.assertEqual(self.sleeps, [7, 2])

    def test_an_error_that_names_a_pause_is_a_rate_limit(self):
        limited = response(403, {"Retry-After": "5"})

        self.assertEqual(self.fetch([limited, response(200, body="ok")]), "ok")
        self.assertEqual(self.sleeps, [5])

        error = self.failure([limited] * fetch.FETCH_ATTEMPTS)
        self.assertEqual(
            (error.reason, error.advice, error.site_is_down),
            ("the server answered HTTP 403", "Wait a few minutes before the next check.", True),
        )

    def test_a_server_that_asks_for_too_long_a_pause_is_given_up_at_once(self):
        for status in (403, 429, 503):
            with self.subTest(status=status):
                error = self.failure([response(status, {"Retry-After": "60"})])

                self.assertEqual(
                    (error.reason, error.advice),
                    (
                        f"the server answered HTTP {status} and asked to wait 60 seconds",
                        "Wait that long before the next check.",
                    ),
                )
                self.assertTrue(error.site_is_down)
                self.assertEqual((self.sleeps, self.retries, self.send.call_count), ([], [], 1))

    def test_the_longest_pauses_still_end_with_the_reason_and_not_with_the_deadline(self):
        longest = str(fetch.MAX_RETRY_DELAY_SECONDS)

        error = self.failure([response(429, {"Retry-After": longest})] * fetch.FETCH_ATTEMPTS)

        self.assertEqual(error.reason, "the server answered HTTP 429")
        self.assertLessEqual(
            sum(self.sleeps) + fetch.READ_TIMEOUT_SECONDS,
            fetch.FETCH_DEADLINE_SECONDS,
            "the last attempt starts too late to be answered in time",
        )

    def test_retry_without_a_callback_still_waits_and_returns_the_page(self):
        waits: list[float] = []
        outcomes = [response(503), response(200, body="ok")]
        with patch.object(requests.Session, "send", side_effect=outcomes):
            html = fetch._fetch_html(DAILY, sleep=waits.append)

        self.assertEqual((waits, html), ([1], "ok"))

    def test_retry_after_that_is_not_a_plain_number_is_ignored(self):
        for value in ("²", "soon", "Wed, 21 Oct 2026 07:28:00 GMT", "-5", "1.5"):
            with self.subTest(value=value):
                self.assertEqual(fetch.retry_delay(2, response(429, {"Retry-After": value})), 2)

    def test_very_long_retry_after_values_are_bounded_before_conversion(self):
        for value, expected in (("9" * 5000, 86_400), ("0" * 5000 + "7", 7), ("0", 0)):
            with self.subTest(expected=expected):
                self.assertEqual(
                    fetch.retry_delay(1, response(429, {"Retry-After": value})), expected
                )

    def test_last_failed_attempt_ends_with_a_short_message(self):
        dump = "HTTPSConnectionPool(host='github.com', port=443): Max retries exceeded " * 4

        error = self.failure([requests.ConnectionError(dump)] * 3)

        self.assertEqual(
            str(error),
            "the connection failed (ConnectionError). Check your network connection.",
        )
        self.assertEqual(self.sleeps, [1, 2])
        self.assertEqual(self.send.call_count, 3)

    def test_failures_without_a_response_are_named_by_their_cause(self):
        cases = (
            (requests.exceptions.ProxyError, "the proxy could not be reached", "HTTPS_PROXY"),
            (requests.exceptions.SSLError, "the secure connection", "REQUESTS_CA_BUNDLE"),
            (requests.exceptions.ConnectTimeout, "the request timed out", "try again later"),
            (requests.exceptions.ReadTimeout, "the request timed out", "try again later"),
            (requests.exceptions.ConnectionError, "the connection failed", "network connection"),
        )
        for kind, reason, advice in cases:
            with self.subTest(kind=kind):
                error = self.failure([kind("details for developers")] * 3)

                self.assertTrue(error.reason.startswith(reason), error.reason)
                self.assertTrue(error.reason.endswith(f"({kind.__name__})"), error.reason)
                self.assertIn(advice, error.advice)
                self.assertTrue(error.site_is_down)

    def test_a_failure_that_repeating_cannot_help_ends_at_once(self):
        error = self.failure([requests.exceptions.TooManyRedirects("a loop")])

        self.assertEqual(error.reason, "the request failed (TooManyRedirects)")
        self.assertFalse(error.site_is_down)
        self.assertEqual((self.sleeps, self.send.call_count), ([], 1))

    def test_the_advice_fits_the_answer_of_the_server(self):
        cases = (
            (404, f"{PROJECT_URL}/issues", False),
            (429, "Wait a few minutes", True),
            (503, "The site may be down", True),
        )
        for status, advice, site_is_down in cases:
            with self.subTest(status=status):
                error = self.failure([response(status)] * 3)

                self.assertEqual(error.reason, f"the server answered HTTP {status}")
                self.assertIn(advice, error.advice)
                self.assertEqual(error.site_is_down, site_is_down)
                self.assertEqual(self.send.call_count, 3 if site_is_down else 1)

    def test_unavailable_certificate_bundle_is_reported_without_raw_os_details(self):
        error = self.failure([OSError("private settings")])

        self.assertIn("REQUESTS_CA_BUNDLE", error.advice)
        self.assertNotIn("private settings", str(error))
        self.assertEqual((self.sleeps, self.send.call_count), ([], 1))


class FetchEntriesTests(unittest.TestCase):
    """Tests that a fetched page is read by the parser for its kind."""

    def test_page_kind_selects_the_parser(self):
        saved = {"repository": saved_page("repositories"), "developer": saved_page("developers")}
        developers_page = Page("developer", "daily")

        def fetch_html(page, **options):
            return str(saved[page.kind])

        with patch.object(fetch, "_fetch_html", side_effect=fetch_html):
            repositories = fetch.fetch_entries([WEEKLY])[WEEKLY]
            developers = fetch.fetch_entries([developers_page])[developers_page]

        self.assertEqual(repositories[0].identifier, "acme/rocket-engine")
        self.assertEqual({entry.trending_range for entry in repositories}, {"weekly"})
        self.assertEqual([entry.identifier for entry in developers], ["alice", "bob-b", "carol"])


Stub = Callable[..., dict[Page, list[Entry]]]


def nothing(pages: Sequence[Page], **options: object) -> dict[Page, list[Entry]]:
    """Answer a request with empty pages."""
    return {page: [] for page in pages}


class FetchPagesTests(unittest.TestCase):
    """Tests for the scheduling of a check, with `fetch_entries` replaced by stubs."""

    def fetch_pages(self, stub: Stub, pages: Sequence[Page] = GITHUB_PAGES, **callbacks):
        """Fetch pages with `stub` in place of the request that answers some of them."""
        with patch.object(fetch, "fetch_entries", side_effect=stub) as self.requests:
            return fetch.fetch_pages(pages, **callbacks)

    def test_results_keep_the_order_of_the_pages_whatever_arrives_first(self):
        weekly_arrived = threading.Event()
        arrived: list[Page] = []

        def entries(pages, **options):
            """Hold the daily page back until the weekly one has been handed over."""
            if pages == (DAILY,):
                weekly_arrived.wait(timeout=5)
            return {page: [repository(f"owner/{page.time_range}")] for page in pages}

        def arrival(page):
            """Record the arrival and release the daily page once weekly is in."""
            arrived.append(page)
            if page == WEEKLY:
                weekly_arrived.set()

        fetched = self.fetch_pages(entries, on_done=arrival)

        self.assertEqual(list(fetched.entries), [DAILY, WEEKLY, MONTHLY])
        self.assertEqual(fetched.entries[DAILY][0].identifier, "owner/daily")
        self.assertLess(arrived.index(WEEKLY), arrived.index(DAILY))
        self.assertCountEqual(arrived, GITHUB_PAGES)

    def test_each_address_is_requested_once(self):
        """Best GitHub Repos has one trending page for all languages."""
        shared = tuple(
            Page("repository", "daily", language, source="bestgithubrepos-trending")
            for language in ("python", "rust")
        )
        own = Page("repository", "daily", "rust", source="bestgithubrepos-picks")

        fetched = self.fetch_pages(nothing, [shared[0], own, *shared, own])

        self.assertEqual(list(fetched.entries), [shared[0], own, shared[1]])
        self.assertCountEqual(
            [call.args[0] for call in self.requests.call_args_list], [shared, (own,)]
        )

    def test_a_failed_page_does_not_keep_the_others_from_arriving(self):
        arrived: list[Page] = []

        def entries(pages, **options):
            if WEEKLY in pages:
                raise PageError("the server answered HTTP 404", "Look for an update.")
            return nothing(pages)

        fetched = self.fetch_pages(entries, on_done=arrived.append)

        self.assertEqual(list(fetched.entries), [DAILY, MONTHLY])
        self.assertEqual(
            fetched.failed,
            (FailedPage(WEEKLY, "the server answered HTTP 404", "Look for an update."),),
        )
        self.assertCountEqual(arrived, [DAILY, MONTHLY])

    def test_a_site_that_is_down_is_given_up_without_touching_the_other_site(self):
        limit = fetch.MAX_PARALLEL_FETCHES
        down = [Page("repository", "daily", str(number)) for number in range(limit + 5)]
        everyone_is_waiting = threading.Barrier(limit)

        def entries(pages, **options):
            if pages[0].site == "GitHub":
                everyone_is_waiting.wait(timeout=5)
                raise PageError("the connection failed", site_is_down=True)
            return nothing(pages)

        fetched = self.fetch_pages(entries, [*down, PICKS])

        self.assertEqual(list(fetched.entries), [PICKS])
        self.assertEqual([failure.page for failure in fetched.failed], down)
        self.assertEqual({failure.reason for failure in fetched.failed}, {"the connection failed"})
        self.assertEqual(self.requests.call_count, limit + 1, "waiting pages were not requested")

    def test_a_check_ends_at_its_deadline_with_what_has_arrived(self):
        release, continued = threading.Event(), threading.Event()
        self.addCleanup(release.set)
        stalled = [Page("repository", "daily", str(number)) for number in range(6)]

        def entries(pages, sleep, **options):
            if pages[0].site == "GitHub":
                release.wait(timeout=5)
                sleep(0)
                continued.set()
            return nothing(pages)

        started = time.monotonic()
        with patch.object(fetch, "FETCH_DEADLINE_SECONDS", 0.2):
            fetched = self.fetch_pages(entries, [*stalled, PICKS])

        self.assertLess(time.monotonic() - started, 2)
        self.assertEqual(list(fetched.entries), [PICKS])
        self.assertEqual([failure.page for failure in fetched.failed], stalled)
        self.assertEqual(
            {failure.reason for failure in fetched.failed},
            {"there was no complete answer within 0.2 seconds"},
        )

    def test_pages_that_are_late_repeat_what_their_site_said_last(self):
        release = threading.Event()
        self.addCleanup(release.set)
        slow = [Page("repository", "daily", str(number)) for number in range(6)]

        def entries(pages, on_retry, **options):
            if pages[0].site == "GitHub":
                on_retry(
                    Retry(
                        pages[0], "the server answered HTTP 503", 1, 2, 3, "The site may be down."
                    )
                )
            release.wait(timeout=5)
            return nothing(pages)

        with patch.object(fetch, "FETCH_DEADLINE_SECONDS", 0.2):
            fetched = self.fetch_pages(entries, [*slow, PICKS])

        late = "there was no complete answer within 0.2 seconds"
        advice = "Check your network connection, or try again later."
        self.assertEqual(
            fetched.failed,
            (
                *(
                    FailedPage(
                        page, f"the server answered HTTP 503, and {late}", "The site may be down."
                    )
                    for page in slow
                ),
                FailedPage(PICKS, late, advice),
            ),
            "pages that were still waiting for their turn have the same reason",
        )

    def test_a_mistaken_request_does_not_wait_or_start_pending_pages(self):
        pages = [Page("repository", "daily", str(number)) for number in range(10)]
        release = threading.Event()
        started = threading.Barrier(fetch.MAX_PARALLEL_FETCHES)
        workers: set[threading.Thread] = set()
        retries: list[Retry] = []
        slow_page_timed_out = threading.Event()

        def entries(requested, on_retry, **options):
            workers.add(threading.current_thread())
            [page] = requested
            if page in pages[: fetch.MAX_PARALLEL_FETCHES]:
                started.wait(timeout=5)
            if page == pages[0]:
                raise TrendingError("GitHub does not know the language")
            if not release.wait(timeout=5):
                slow_page_timed_out.set()
            on_retry(Retry(page, "late", 1, 2, 3))
            return {page: []}

        try:
            with self.assertRaisesRegex(TrendingError, "does not know the language"):
                self.fetch_pages(entries, pages, on_retry=retries.append)
        finally:
            release.set()
            for worker in list(workers):
                worker.join(timeout=5)
        self.assertFalse(slow_page_timed_out.is_set())
        self.assertEqual(self.requests.call_count, fetch.MAX_PARALLEL_FETCHES)
        self.assertEqual(retries, [])

    def test_interrupted_callback_cancels_the_wait_before_retrying(self):
        worker_finished = threading.Event()
        continued = threading.Event()
        caller = threading.current_thread()

        def entries(pages, on_retry, sleep):
            try:
                on_retry(Retry(pages[0], "timeout", 30, 2, 3))
                sleep(30)
                continued.set()
                return nothing(pages)
            finally:
                worker_finished.set()

        def interrupt(retry):
            self.assertIs(threading.current_thread(), caller)
            raise KeyboardInterrupt

        with self.assertRaises(KeyboardInterrupt):
            self.fetch_pages(entries, [DAILY], on_retry=interrupt)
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
        with patch.object(requests.Session, "send", side_effect=outcomes) as send:
            fetched = fetch.fetch_pages([DAILY])

        self.assertEqual(send.call_count, 2)
        self.assertEqual([entry.identifier for entry in fetched.entries[DAILY]], ["org/repo"])

    def test_retries_are_reported_through_the_callback(self):
        retry = Retry(DAILY, "the server answered HTTP 503", 1, 2, 3)
        reported: list[Retry] = []

        def entries(pages, on_retry, **options):
            """Report one retry, as a failed first attempt would."""
            on_retry(retry)
            return nothing(pages)

        self.fetch_pages(entries, [DAILY], on_retry=reported.append)

        self.assertEqual(reported, [retry])

    def test_each_site_answers_only_so_many_requests_at_once(self):
        limit = fetch.MAX_PARALLEL_FETCHES
        pages = [
            Page("repository", "daily", f"language-{number}", source=source)
            for source in ("github", "bestgithubrepos-picks")
            for number in range(limit + 3)
        ]
        lock = threading.Lock()
        running = {"GitHub": 0, "Best GitHub Repos": 0}
        most_running = dict(running)
        all_slots_busy = threading.Barrier(2 * limit)
        first_requests = {*pages[:limit], *pages[limit + 3 : 2 * limit + 3]}

        def entries(requested, **options):
            """Keep the first requests in flight until every slot of both sites is busy."""
            [page] = requested
            with lock:
                running[page.site] += 1
                most_running[page.site] = max(most_running[page.site], running[page.site])
            if page in first_requests:
                all_slots_busy.wait(timeout=5)
            with lock:
                running[page.site] -= 1
            return {page: []}

        fetched = self.fetch_pages(entries, pages)

        self.assertEqual(list(fetched.entries), pages)
        self.assertEqual(most_running, {"GitHub": limit, "Best GitHub Repos": limit})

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
