"""HTTP requests, retries, and scheduling for GitHub Trending and Best GitHub Repos pages."""

import queue
import threading
import time
from collections.abc import Callable, Sequence
from concurrent.futures import CancelledError
from urllib.parse import quote, urlencode

import requests

from trending_new import __version__, parsing
from trending_new.errors import PageError
from trending_new.models import (
    Entry,
    FailedPage,
    FetchedPages,
    Page,
    Retry,
    Source,
    language_key,
)

TRENDING_URL = "https://github.com/trending"
BEST_GITHUB_REPOS_URL = "https://bestgithubrepositories.com"
USER_AGENT = f"trending-new/{__version__}"
CONNECT_TIMEOUT_SECONDS = 5
READ_TIMEOUT_SECONDS = 10
FETCH_ATTEMPTS = 3
RETRY_BACKOFF_SECONDS = 1
MAX_RETRY_DELAY_SECONDS = 10
"""Longest pause that a server can ask for; a page that needs a longer one is given up.

The pauses between all attempts have to leave time for the last answer. Otherwise the deadline
passes first, and its message hides what the server said.
"""

FETCH_DEADLINE_SECONDS = 30
"""Longest time that a check waits for its pages, whatever the servers do."""

MAX_PARALLEL_FETCHES = 4
"""How many requests run at once for each site."""

_HTTP_TOO_MANY_REQUESTS = 429
_HTTP_SERVER_ERRORS = 500
_LONGEST_NAMED_DELAY_SECONDS = 86_400
_BGR_PERIODS = {"daily": "day", "weekly": "week", "monthly": "month"}
_HYPHENATED_LANGUAGES = frozenset({"objective-c", "objective-c++", "objective-j", "tl-verilog"})
"""Languages whose name has a hyphen; elsewhere, addresses on GitHub use it for a space."""

RetryCallback = Callable[[Retry], None]


def _github_request(page: Page) -> tuple[str, dict[str, str]]:
    """Return the GitHub Trending URL and query parameters for `page`."""
    url = TRENDING_URL
    if page.kind == "developer":
        url += "/developers"
    elif page.language:
        url += "/" + quote(page.language, safe="")
    params: dict[str, str] = {"since": page.time_range}
    if page.spoken_language:
        params["spoken_language_code"] = page.spoken_language
    return url, params


def _bgr_trending_request(page: Page) -> tuple[str, dict[str, str]]:
    """Return the Best GitHub Repos trending URL and query parameters for `page`.

    The site has no language filter for these lists, so the parser applies it.
    """
    if page.kind == "developer":
        suffix = (
            "/trending/developers/month" if page.time_range == "monthly" else "/trending/developers"
        )
        return f"{BEST_GITHUB_REPOS_URL}{suffix}", {}
    paths = {
        "daily": "/trending/today",
        "weekly": "/trending",
        "monthly": "/trending/month",
    }
    return f"{BEST_GITHUB_REPOS_URL}{paths[page.time_range]}", {}


def _bgr_picks_request(page: Page) -> tuple[str, dict[str, str]]:
    """Return the Best GitHub Repos curated picks URL and query parameters for `page`.

    The site looks a language up by its name in any case, but knows neither GitHub's aliases
    nor the hyphens that stand for spaces in GitHub's addresses.
    """
    params: dict[str, str] = {"period": _BGR_PERIODS[page.time_range]}
    language = language_key(page.language)
    if language:
        hyphenated = language in _HYPHENATED_LANGUAGES
        params["language"] = language if hyphenated else language.replace("-", " ")
    return f"{BEST_GITHUB_REPOS_URL}/search", params


_REQUEST_BUILDERS: dict[Source, Callable[[Page], tuple[str, dict[str, str]]]] = {
    "github": _github_request,
    "bestgithubrepos-trending": _bgr_trending_request,
    "bestgithubrepos-picks": _bgr_picks_request,
}


def page_request(page: Page) -> tuple[str, dict[str, str]]:
    """Return the URL and query parameters that fetch `page`."""
    return _REQUEST_BUILDERS[page.source](page)


def _requested_pause(response: requests.Response | None) -> int | None:
    """Return how many seconds a server asks to wait, or None if it doesn't say so.

    Only a `Retry-After` header holding a whole number of seconds counts; the HTTP-date form
    is ignored.
    """
    retry_after = response.headers.get("Retry-After", "").strip() if response is not None else ""
    # `isdigit` alone also accepts characters such as "²" that `int` rejects.
    if not (retry_after.isascii() and retry_after.isdigit()):
        return None
    # Six digits already exceed the cap, and a longer header could exceed Python's limit.
    digits = retry_after.lstrip("0")[:6] or "0"
    return min(int(digits), _LONGEST_NAMED_DELAY_SECONDS)


def retry_delay(attempt: int, response: requests.Response | None) -> int:
    """Return how many seconds to wait before repeating a failed request.

    The delay starts at `RETRY_BACKOFF_SECONDS` and doubles with each attempt, unless the
    server asks for a pause of its own.

    Args:
        attempt: The 1-based number of the attempt that just failed.
        response: The failed response, or None when no response was received.

    Returns:
        The delay, which exceeds `MAX_RETRY_DELAY_SECONDS` when the server asks for more
        patience than a check has.
    """
    pause = _requested_pause(response)
    return RETRY_BACKOFF_SECONDS * 2 ** (attempt - 1) if pause is None else pause


_NO_RESPONSE = (
    (
        requests.exceptions.ProxyError,
        "the proxy could not be reached",
        "Check HTTPS_PROXY and NO_PROXY.",
    ),
    (
        requests.exceptions.SSLError,
        "the secure connection could not be set up",
        "If your network uses its own certificates, set REQUESTS_CA_BUNDLE to their bundle.",
    ),
    (
        requests.Timeout,
        "the request timed out",
        "Check your network connection, or try again later.",
    ),
    (requests.ConnectionError, "the connection failed", "Check your network connection."),
    (requests.RequestException, "the request failed", "Check your network connection."),
)
"""Failures without a response: the exception, what to call it, and what to do about it.

The first match counts, so an exception stands before the one it derives from.
"""


def describe_failure(error: requests.RequestException) -> PageError:
    """Explain a failed request, naming the exception type for diagnosis.

    Connection failures, timeouts, HTTP 5xx, and rate limits are trouble with the site rather
    than with one page, so repeating the request can help.
    """
    if error.response is None:
        reason, advice = next(
            (reason, advice) for kind, reason, advice in _NO_RESPONSE if isinstance(error, kind)
        )
        transient = isinstance(error, (requests.ConnectionError, requests.Timeout))
        return PageError(f"{reason} ({type(error).__name__})", advice, site_is_down=transient)
    status = error.response.status_code
    reason = f"the server answered HTTP {status}"
    if status >= _HTTP_SERVER_ERRORS:
        return PageError(reason, "The site may be down; try again later.", site_is_down=True)
    # Some rate limits, such as those of GitHub's API, answer HTTP 403 and name a pause.
    if status == _HTTP_TOO_MANY_REQUESTS or _requested_pause(error.response) is not None:
        advice = "Wait a few minutes before the next check."
        return PageError(reason, advice, site_is_down=True)
    return PageError(reason, parsing.UPSTREAM_CHANGE_ADVICE)


def _without_credentials(request: requests.PreparedRequest) -> requests.PreparedRequest:
    """Leave a request as it is."""
    return request


class _AnonymousSession(requests.Session):
    """A session that never looks up a login.

    Requests reads `~/.netrc` for every host unless a session brings its own authentication,
    and once more after a redirect. The pages are public, so a login that is stored there for
    other tools has no place in these requests. Clearing `trust_env` would also ignore the
    proxies and certificate bundles of the environment.
    """

    def __init__(self) -> None:
        """Take the place of the login that Requests would look up."""
        super().__init__()
        self.auth = _without_credentials

    # pyrefly: ignore[missing-override-decorator] - `typing.override` needs Python 3.12
    def rebuild_auth(
        self, prepared_request: requests.PreparedRequest, response: requests.Response
    ) -> None:
        """Skip the lookup for the host that a redirect leads to."""


def _fetch_html(
    page: Page,
    *,
    on_retry: RetryCallback | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> str:
    """Fetch the HTML of a Trending page, retrying transient failures.

    Up to `FETCH_ATTEMPTS` attempts are made, with the delay from `retry_delay` between them.
    A failure that repeating cannot help ends the attempts, and so does a server that asks
    for a longer pause than `MAX_RETRY_DELAY_SECONDS`.

    Args:
        page: The page to fetch.
        on_retry: Called before each wait with the details of the failed attempt.
        sleep: Called with the delay in seconds between attempts; replaceable in tests.

    Returns:
        The response body as text.

    Raises:
        PageError: If the page could not be fetched.
    """
    url, params = page_request(page)
    attempt = 0
    while True:
        attempt += 1
        try:
            with _AnonymousSession() as session:
                response = session.get(
                    url,
                    params=params,
                    headers={"User-Agent": USER_AGENT},
                    timeout=(CONNECT_TIMEOUT_SECONDS, READ_TIMEOUT_SECONDS),
                )
            response.raise_for_status()
        except requests.RequestException as error:
            failure = describe_failure(error)
            delay = retry_delay(attempt, error.response)
            if delay > MAX_RETRY_DELAY_SECONDS:
                raise PageError(
                    f"{failure.reason} and asked to wait {delay} seconds",
                    "Wait that long before the next check.",
                    site_is_down=True,
                ) from error
            if not failure.site_is_down or attempt == FETCH_ATTEMPTS:
                raise failure from error
            if on_retry is not None:
                attempts = (attempt + 1, FETCH_ATTEMPTS)
                on_retry(Retry(page, failure.reason, delay, *attempts, failure.advice))
            sleep(delay)
        except OSError as error:
            # Requests can raise a plain OSError for an unreadable CA bundle.
            raise PageError(
                "the request could not be set up",
                "Check your network settings and certificate bundle (REQUESTS_CA_BUNDLE).",
                site_is_down=True,
            ) from error
        else:
            return response.text


def fetch_entries(
    pages: Sequence[Page],
    *,
    on_retry: RetryCallback | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[Page, list[Entry]]:
    """Make one request and read the entries of every page that it answers.

    Args:
        pages: One or more pages with the same address; see `page_request`.
        on_retry: Called before each wait with the details of the failed attempt.
        sleep: Called with the delay in seconds between attempts; replaceable in tests.

    Returns:
        The entries of each page in page order, possibly none for a repositories page.

    Raises:
        PageError: If the address cannot be fetched or does not have the expected shape.
        TrendingError: If the site does not know a requested filter.
    """
    html = _fetch_html(pages[0], on_retry=on_retry, sleep=sleep)
    return {page: parsing.parse_page(html, page) for page in pages}


_PageOutcomes = dict[Page, list[Entry] | PageError]
_Outcome = _PageOutcomes | Retry | BaseException
_PendingPages = queue.SimpleQueue[tuple[Page, ...]]


def _pending_by_site(pages: Sequence[Page]) -> list[_PendingPages]:
    """Queue the requests of each site, keeping pages that share an address together."""
    addresses: dict[str, list[Page]] = {}
    for page in pages:
        url, params = page_request(page)
        addresses.setdefault(f"{url}?{urlencode(params)}", []).append(page)
    sites: dict[str, _PendingPages] = {}
    for sharing in addresses.values():
        sites.setdefault(sharing[0].site, queue.SimpleQueue()).put(tuple(sharing))
    return list(sites.values())


def _take(pending: _PendingPages) -> tuple[Page, ...]:
    """Return the next pages that share an address, or none when the queue is empty."""
    try:
        return pending.get_nowait()
    except queue.Empty:
        return ()


def _worker(
    pending: _PendingPages, outcomes: queue.SimpleQueue[_Outcome], stopped: threading.Event
) -> None:
    """Fetch what is pending for one site until nothing is left or the check has stopped."""

    def wait_for_retry(delay: float) -> None:
        if stopped.wait(delay):
            raise CancelledError

    while not stopped.is_set() and (pages := _take(pending)):
        try:
            fetched = fetch_entries(pages, on_retry=outcomes.put, sleep=wait_for_retry)
            outcomes.put({**fetched})
        except PageError as error:
            # The rest would run into the same trouble, and each page would take as long.
            while error.site_is_down and (skipped := _take(pending)):
                pages += skipped
            outcomes.put(dict.fromkeys(pages, error))
        except BaseException as error:  # noqa: BLE001 - re-raised on the calling thread
            if not stopped.is_set():
                stopped.set()
                outcomes.put(error)
            return


def _late(last_failure: Retry | None) -> PageError:
    """Explain why a page did not arrive in time, by the last failure of its site if any.

    A server that takes long to send its errors would otherwise pass for a network problem.
    """
    reason = f"there was no complete answer within {FETCH_DEADLINE_SECONDS} seconds"
    if last_failure is None:
        return PageError(reason, "Check your network connection, or try again later.")
    return PageError(f"{last_failure.reason}, and {reason}", last_failure.advice)


def _collect(
    pages: Sequence[Page],
    outcomes: queue.SimpleQueue[_Outcome],
    stopped: threading.Event,
    *,
    on_done: Callable[[Page], None] | None,
    on_retry: RetryCallback | None,
) -> _PageOutcomes:
    """Gather an outcome for every page; one that takes longer than the deadline is late."""
    deadline = time.monotonic() + FETCH_DEADLINE_SECONDS
    collected: _PageOutcomes = {}
    last_failures: dict[str, Retry] = {}
    while len(collected) < len(pages):
        try:
            outcome = outcomes.get(timeout=max(deadline - time.monotonic(), 0))
        except queue.Empty:
            break
        if isinstance(outcome, BaseException):
            raise outcome
        if stopped.is_set():
            continue
        if isinstance(outcome, Retry):
            last_failures[outcome.page.site] = outcome
            if on_retry is not None:
                on_retry(outcome)
            continue
        collected.update(outcome)
        for page, found in outcome.items():
            if on_done is not None and not isinstance(found, PageError):
                on_done(page)
    late = {page: _late(last_failures.get(page.site)) for page in pages if page not in collected}
    return {**collected, **late}


def fetch_pages(
    pages: Sequence[Page],
    *,
    on_done: Callable[[Page], None] | None = None,
    on_retry: RetryCallback | None = None,
) -> FetchedPages:
    """Fetch several Trending pages at once, going on without the ones that fail.

    Every site has its own daemon workers, so a site that is slow or down cannot hold up the
    pages of another. Once a page fails because its site is in trouble, the pages still
    waiting for that site are given up as well. The call returns after
    `FETCH_DEADLINE_SECONDS` at the latest; requests in flight may finish in the background
    without keeping the process alive. Only the caller delivers progress events, so none can
    arrive after this call ends.

    Args:
        pages: Pages in display order. Repeated pages are fetched once, and so are pages that
            share an address.
        on_done: Called on the calling thread when a page arrives.
        on_retry: Called on the calling thread for each retry notification.

    Returns:
        The entries of the pages that arrived and the reasons why the others did not, both in
        requested order regardless of completion order.

    Raises:
        TrendingError: If a site does not know a requested filter. Pending work stops.
    """
    requested = tuple(dict.fromkeys(pages))
    outcomes: queue.SimpleQueue[_Outcome] = queue.SimpleQueue()
    stopped = threading.Event()
    try:
        for pending in _pending_by_site(requested):
            for _ in range(min(pending.qsize(), MAX_PARALLEL_FETCHES)):
                arguments = (pending, outcomes, stopped)
                threading.Thread(target=_worker, args=arguments, daemon=True).start()
        collected = _collect(requested, outcomes, stopped, on_done=on_done, on_retry=on_retry)
    finally:
        stopped.set()

    entries: dict[Page, list[Entry]] = {}
    failed: list[FailedPage] = []
    for page in requested:
        found = collected[page]
        if isinstance(found, PageError):
            failed.append(FailedPage(page, found.reason, found.advice))
        else:
            entries[page] = found
    return FetchedPages(entries, tuple(failed))
