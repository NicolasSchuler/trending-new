"""HTTP requests, retries, and scheduling for GitHub Trending and Best GitHub Repos pages."""

import queue
import threading
import time
from collections.abc import Callable, Sequence
from concurrent.futures import CancelledError
from urllib.parse import quote

import requests

from trending_new import __version__, parsing
from trending_new.errors import TrendingError
from trending_new.models import Entry, Page, Retry, Source, normalize_language

TRENDING_URL = "https://github.com/trending"
BEST_GITHUB_REPOS_URL = "https://bestgithubrepositories.com"
USER_AGENT = f"trending-new/{__version__}"
CONNECT_TIMEOUT_SECONDS = 5
READ_TIMEOUT_SECONDS = 20
FETCH_ATTEMPTS = 3
RETRY_BACKOFF_SECONDS = 1
MAX_RETRY_DELAY_SECONDS = 30
MAX_PARALLEL_FETCHES = 4

_HTTP_TOO_MANY_REQUESTS = 429
_HTTP_SERVER_ERRORS = 500
_BGR_PERIODS = {"daily": "day", "weekly": "week", "monthly": "month"}
_BGR_LANGUAGE_QUERIES = {
    "bash": "Shell",
    "cpp": "C++",
    "csharp": "C#",
    "fsharp": "F#",
    "jupyter-notebook": "Jupyter Notebook",
}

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
    """Return the Best GitHub Repos trending URL and query parameters for `page`."""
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
    """Return the Best GitHub Repos curated picks URL and query parameters for `page`."""
    params: dict[str, str] = {"period": _BGR_PERIODS[page.time_range]}
    if page.language:
        normalized = normalize_language(page.language) or ""
        params["language"] = _BGR_LANGUAGE_QUERIES.get(normalized, page.language)
    return f"{BEST_GITHUB_REPOS_URL}/search", params


_REQUEST_BUILDERS: dict[Source, Callable[[Page], tuple[str, dict[str, str]]]] = {
    "github": _github_request,
    "bestgithubrepos-trending": _bgr_trending_request,
    "bestgithubrepos-picks": _bgr_picks_request,
}
_SOURCE_LABELS: dict[Source, tuple[str, str]] = {
    "github": ("GitHub Trending", "GitHub"),
    "bestgithubrepos-trending": ("Best GitHub Repos", "Best GitHub Repos"),
    "bestgithubrepos-picks": ("Best GitHub Repos", "Best GitHub Repos"),
}


def page_request(page: Page) -> tuple[str, dict[str, str]]:
    """Return the URL and query parameters that fetch `page`."""
    return _REQUEST_BUILDERS[page.source](page)


def retry_delay(attempt: int, response: requests.Response | None) -> float:
    """Return how long to wait before retrying a failed request.

    The delay starts at `RETRY_BACKOFF_SECONDS` and doubles with each attempt. A
    `Retry-After` header holding a whole number of seconds replaces it; the HTTP-date form
    is ignored. The result is capped at `MAX_RETRY_DELAY_SECONDS`.

    Args:
        attempt: The 1-based number of the attempt that just failed.
        response: The failed response, or None when no response was received.

    Returns:
        The delay in seconds.
    """
    delay = RETRY_BACKOFF_SECONDS * 2 ** (attempt - 1)
    retry_after = response.headers.get("Retry-After", "").strip() if response is not None else ""
    # `isdigit` alone also accepts characters such as "²" that `int` rejects.
    if retry_after.isascii() and retry_after.isdigit():
        seconds = retry_after.lstrip("0") or "0"
        # A long header can exceed Python's digit limit before the delay is capped.
        if len(seconds) > len(str(MAX_RETRY_DELAY_SECONDS)):
            return MAX_RETRY_DELAY_SECONDS
        delay = int(seconds)
    return min(delay, MAX_RETRY_DELAY_SECONDS)


def failure_reason(error: requests.RequestException, *, host: str = "GitHub") -> str:
    """Describe a failed request in a few words, naming the exception type for diagnosis."""
    if error.response is not None:
        return f"{host} answered HTTP {error.response.status_code}"
    if isinstance(error, requests.exceptions.ProxyError):
        summary = "the proxy could not be reached"
    elif isinstance(error, requests.exceptions.SSLError):
        summary = "the secure connection could not be set up"
    elif isinstance(error, requests.Timeout):
        summary = "the request timed out"
    elif isinstance(error, requests.ConnectionError):
        summary = "the connection failed"
    else:
        summary = "the request failed"
    return f"{summary} ({type(error).__name__})"


def _is_transient(error: requests.RequestException) -> bool:
    """Return whether repeating the request could succeed."""
    if error.response is not None:
        status = error.response.status_code
        return status == _HTTP_TOO_MANY_REQUESTS or status >= _HTTP_SERVER_ERRORS
    return isinstance(error, (requests.ConnectionError, requests.Timeout))


def _fetch_html(
    page: Page,
    *,
    on_retry: RetryCallback | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> str:
    """Fetch the HTML of a Trending page, retrying transient failures.

    Up to `FETCH_ATTEMPTS` attempts are made: connection errors, timeouts, HTTP 429, and
    HTTP 5xx responses are retried after the delay from `retry_delay`, while any other
    request error fails immediately.

    Args:
        page: The page to fetch.
        on_retry: Called before each wait with the details of the failed attempt.
        sleep: Called with the delay in seconds between attempts; replaceable in tests.

    Returns:
        The response body as text.

    Raises:
        TrendingError: If a request fails with a non-transient error or the last attempt
            fails.
    """
    url, params = page_request(page)
    source_name, host_name = _SOURCE_LABELS[page.source]
    attempt = 0
    while True:
        attempt += 1
        try:
            response = requests.get(
                url,
                params=params,
                headers={"User-Agent": USER_AGENT},
                timeout=(CONNECT_TIMEOUT_SECONDS, READ_TIMEOUT_SECONDS),
            )
            response.raise_for_status()
        except requests.RequestException as error:
            reason = failure_reason(error, host=host_name)
            if not _is_transient(error) or attempt == FETCH_ATTEMPTS:
                hint = "" if error.response is not None else " Check your network connection."
                raise TrendingError(
                    f"Could not fetch {source_name} ({page.label}): {reason}.{hint}"
                ) from error
            delay = retry_delay(attempt, error.response)
            if on_retry is not None:
                on_retry(Retry(page, reason, delay, attempt + 1, FETCH_ATTEMPTS))
            sleep(delay)
        except OSError as error:
            # Requests can raise a plain OSError for an unreadable CA bundle.
            raise TrendingError(
                f"Could not fetch {source_name} ({page.label}). "
                "Check your network settings and certificate bundle (REQUESTS_CA_BUNDLE)."
            ) from error
        else:
            return response.text


def fetch_entries(
    page: Page,
    *,
    on_retry: RetryCallback | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> list[Entry]:
    """Fetch one Trending page and return the entries it lists, in page order.

    Args:
        page: The page to fetch.
        on_retry: Called before each wait with the details of the failed attempt.
        sleep: Called with the delay in seconds between attempts; replaceable in tests.

    Returns:
        The entries on the page, possibly none for a repositories page.

    Raises:
        TrendingError: If the page cannot be fetched or does not have the expected shape.
    """
    html = _fetch_html(page, on_retry=on_retry, sleep=sleep)
    return parsing.parse_page(html, page)


_Outcome = tuple[Page, list[Entry]] | Retry | BaseException


def _worker(
    pending: queue.SimpleQueue[Page],
    outcomes: queue.SimpleQueue[_Outcome],
    stopped: threading.Event,
) -> None:
    """Consume pending pages until the queue is empty or the run has stopped."""

    def wait_for_retry(delay: float) -> None:
        if stopped.wait(delay):
            raise CancelledError

    while not stopped.is_set():
        try:
            page = pending.get_nowait()
        except queue.Empty:
            return
        try:
            entries = fetch_entries(page, on_retry=outcomes.put, sleep=wait_for_retry)
        except BaseException as error:  # noqa: BLE001 - re-raised on the calling thread
            if not stopped.is_set():
                stopped.set()
                outcomes.put(error)
            return
        outcomes.put((page, entries))


def fetch_pages(
    pages: Sequence[Page],
    *,
    on_done: Callable[[Page], None] | None = None,
    on_retry: RetryCallback | None = None,
) -> dict[Page, list[Entry]]:
    """Fetch several Trending pages at once.

    A fixed number of daemon workers consume pending pages. On failure or
    interruption, pending work and retry waits stop. In-flight HTTP calls may
    finish in the background without keeping the process alive. Only the
    caller delivers progress events, so none can arrive after this call ends.

    Args:
        pages: Pages in display order. Repeated pages are fetched once.
        on_done: Called on the calling thread when a page arrives.
        on_retry: Called on the calling thread for each retry notification.

    Returns:
        A mapping in requested order, regardless of completion order.
    """
    unique_pages = list(dict.fromkeys(pages))
    pending: queue.SimpleQueue[Page] = queue.SimpleQueue()
    for page in unique_pages:
        pending.put(page)
    outcomes: queue.SimpleQueue[_Outcome] = queue.SimpleQueue()
    stopped = threading.Event()

    fetched: dict[Page, list[Entry]] = {}
    try:
        for _ in range(min(len(unique_pages), MAX_PARALLEL_FETCHES)):
            threading.Thread(target=_worker, args=(pending, outcomes, stopped), daemon=True).start()
        while len(fetched) < len(unique_pages):
            outcome = outcomes.get()
            if isinstance(outcome, BaseException):
                raise outcome
            if stopped.is_set():
                continue
            if isinstance(outcome, Retry):
                if on_retry is not None:
                    on_retry(outcome)
                continue
            page, entries = outcome
            fetched[page] = entries
            if on_done is not None:
                on_done(page)
    finally:
        stopped.set()
    return {page: fetched[page] for page in unique_pages}
