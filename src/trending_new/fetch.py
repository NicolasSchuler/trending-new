"""Fetching and parsing GitHub Trending pages."""

import queue
import re
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from urllib.parse import quote

import requests
from bs4 import BeautifulSoup, Tag

from trending_new import PROJECT_URL, __version__
from trending_new.errors import TrendingError
from trending_new.models import Entry, Page, without_control_characters

TRENDING_URL = "https://github.com/trending"
USER_AGENT = f"trending-new/{__version__}"
CONNECT_TIMEOUT_SECONDS = 5
READ_TIMEOUT_SECONDS = 20
FETCH_ATTEMPTS = 3
RETRY_BACKOFF_SECONDS = 1
MAX_RETRY_DELAY_SECONDS = 30
MAX_PARALLEL_FETCHES = 4

_HTTP_TOO_MANY_REQUESTS = 429
_HTTP_SERVER_ERRORS = 500
_REPOSITORY_PATH = re.compile(r"[\w.-]+/[\w.-]+", re.ASCII)
_LOGIN = re.compile(r"[\w-]+", re.ASCII)
_HEX_COLOR = re.compile(r"#(?:[0-9a-fA-F]{3}){1,2}")
_SHORT_HEX_COLOR_LENGTH = 4
_UNFILTERED = "Any"


@dataclass(frozen=True)
class Retry:
    """A failed request that is about to be repeated.

    Attributes:
        page: The page being fetched.
        reason: Why the last attempt failed, e.g. "HTTP 503".
        delay: Seconds until the next attempt.
        next_attempt: The 1-based number of the next attempt.
    """

    page: Page
    reason: str
    delay: float
    next_attempt: int


RetryCallback = Callable[[Retry], None]


def page_request(page: Page) -> tuple[str, dict[str, str]]:
    """Return the URL and query parameters that fetch `page`."""
    url = TRENDING_URL
    if page.kind == "developer":
        url += "/developers"
    elif page.language:
        url += "/" + quote(page.language, safe="")
    params = {"since": page.time_range}
    if page.spoken_language:
        params["spoken_language_code"] = page.spoken_language
    return url, params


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
        delay = int(retry_after)
    return min(delay, MAX_RETRY_DELAY_SECONDS)


def failure_reason(error: requests.RequestException) -> str:
    """Describe a failed request in a few words, naming the exception type for diagnosis."""
    if error.response is not None:
        return f"GitHub answered HTTP {error.response.status_code}"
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


def fetch_document(
    page: Page,
    *,
    on_retry: RetryCallback | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> BeautifulSoup:
    """Fetch and parse the HTML of a Trending page, retrying transient failures.

    Up to `FETCH_ATTEMPTS` attempts are made: connection errors, timeouts, HTTP 429, and
    HTTP 5xx responses are retried after the delay from `retry_delay`, while any other
    request error fails immediately.

    Args:
        page: The page to fetch.
        on_retry: Called before each wait with the details of the failed attempt.
        sleep: Called with the delay in seconds between attempts; replaceable in tests.

    Returns:
        The parsed document.

    Raises:
        TrendingError: If a request fails with a non-transient error or the last attempt
            fails.
    """
    url, params = page_request(page)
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
            reason = failure_reason(error)
            if not _is_transient(error) or attempt == FETCH_ATTEMPTS:
                hint = "" if error.response is not None else " Check your network connection."
                raise TrendingError(
                    f"Could not fetch GitHub Trending ({page.label}): {reason}.{hint}"
                ) from error
            delay = retry_delay(attempt, error.response)
            if on_retry is not None:
                on_retry(Retry(page, reason, delay, attempt + 1))
            sleep(delay)
        else:
            return BeautifulSoup(response.text, "html.parser")


def clean_text(node: Tag | None) -> str:
    """Return a node's text on one line without control characters; empty for a missing node.

    Runs of whitespace, including line breaks and tabs, collapse into single spaces. Control
    characters such as escape are dropped so that scraped text cannot drive the terminal.
    """
    if node is None:
        return ""
    return without_control_characters(" ".join(node.get_text(" ").split()))


def parse_count(text: str) -> int | None:
    """Return the first number in `text` with commas removed, or None if it has no digits."""
    match = re.search(r"\d[\d,]*", text)
    return int(match.group().replace(",", "")) if match else None


def _link_path(link: Tag | None) -> str:
    """Return a link's `href` without surrounding slashes; empty when there is none."""
    href = link.get("href") if link is not None else None
    return href.strip("/") if isinstance(href, str) else ""


def _language_color(row: Tag) -> str | None:
    """Return the colour of a row's language dot as lower-case `#rrggbb`, or None."""
    dot = row.select_one("span.repo-language-color")
    style = dot.get("style") if dot is not None else None
    match = _HEX_COLOR.search(style) if isinstance(style, str) else None
    if match is None:
        return None
    color = match.group().lower()
    if len(color) == _SHORT_HEX_COLOR_LENGTH:
        color = "#" + "".join(digit * 2 for digit in color[1:])
    return color


def _selected_filter(document: BeautifulSoup, menu_id: str) -> str:
    """Return the value a filter menu shows as selected; empty if the menu is not found."""
    return clean_text(document.select_one(f"details#{menu_id} summary [data-menu-button]"))


def _reject_unknown_filters(document: BeautifulSoup, page: Page) -> None:
    """Fail when GitHub ignored a requested filter because it does not know its value.

    GitHub answers an unknown language or spoken-language code with a normal page whose
    filter menu has fallen back to "Any", which would otherwise look like an empty or
    unfiltered result.
    """
    if page.language and _selected_filter(document, "select-menu-language") == _UNFILTERED:
        raise TrendingError(
            f'GitHub does not know the language "{page.language}". Check the spelling.'
        )
    spoken_filter = _selected_filter(document, "select-menu-spoken-language")
    if page.spoken_language and spoken_filter == _UNFILTERED:
        raise TrendingError(
            f'GitHub does not know the spoken language code "{page.spoken_language}". '
            "Use a code such as en or zh."
        )


def parse_repositories(document: BeautifulSoup, page: Page) -> list[Entry]:
    """Read the repositories from a Trending repositories page.

    Rows without a link to a plain `owner/repo` path are skipped.

    Args:
        document: The parsed page.
        page: The page that was fetched; its range is stored on every entry.

    Returns:
        The repositories in page order. Empty when GitHub reports that nothing is trending
        for the chosen filters.

    Raises:
        TrendingError: If GitHub does not know a requested filter value, or if the page
            lists no repositories without saying that nothing is trending, which suggests
            its structure has changed.
    """
    _reject_unknown_filters(document, page)
    entries: list[Entry] = []
    for row in document.select("article.Box-row"):
        identifier = _link_path(row.select_one("h2 a[href]"))
        if not _REPOSITORY_PATH.fullmatch(identifier):
            continue
        entries.append(
            Entry(
                kind="repository",
                identifier=identifier,
                url=f"https://github.com/{identifier}",
                description=clean_text(row.select_one("p")),
                language=clean_text(row.select_one('[itemprop="programmingLanguage"]')) or None,
                stars=parse_count(clean_text(row.select_one('a[href$="/stargazers"]'))),
                gained_stars=parse_count(clean_text(row.select_one("span.float-sm-right"))),
                trending_range=page.time_range,
                language_color=_language_color(row),
            )
        )
    if not entries:
        page_text = clean_text(document).casefold()
        if "have any trending repositories for your choices" not in page_text:
            raise TrendingError(
                "GitHub returned no repositories; its page structure may have changed."
                f" Please report it at {PROJECT_URL}/issues."
            )
    return entries


def parse_developers(document: BeautifulSoup) -> list[Entry]:
    """Read the developers from a Trending developers page.

    Rows without a link to a profile are skipped. Each entry's description is the display
    name from the row's heading, left empty when it merely repeats the login, and
    `popular_repo` is set only when the row links to a plain `owner/repo` path.

    Args:
        document: The parsed page.

    Returns:
        The developers in page order.

    Raises:
        TrendingError: If the page yields no developers.
    """
    entries: list[Entry] = []
    for row in document.select("article.Box-row"):
        profile_link = row.select_one("h1.h3 a[href]")
        login = _link_path(profile_link)
        if not _LOGIN.fullmatch(login):
            continue
        name = clean_text(profile_link)
        popular_repo = _link_path(row.select_one("h1.h4 a[href]"))
        entries.append(
            Entry(
                kind="developer",
                identifier=login,
                url=f"https://github.com/{login}",
                description="" if name.casefold() == login.casefold() else name,
                popular_repo=popular_repo if _REPOSITORY_PATH.fullmatch(popular_repo) else None,
            )
        )
    if not entries:
        raise TrendingError(
            "GitHub returned no developers; its page structure may have changed."
            f" Please report it at {PROJECT_URL}/issues."
        )
    return entries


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
    document = fetch_document(page, on_retry=on_retry, sleep=sleep)
    if page.kind == "developer":
        return parse_developers(document)
    return parse_repositories(document, page)


def fetch_pages(
    pages: Sequence[Page],
    *,
    on_done: Callable[[Page], None] | None = None,
    on_retry: RetryCallback | None = None,
) -> dict[Page, list[Entry]]:
    """Fetch several Trending pages at once.

    At most `MAX_PARALLEL_FETCHES` requests run at a time. The first failure is raised as
    soon as it is known; the remaining requests run on daemon threads, so they cannot keep
    the process alive after an error or an interrupt.

    Args:
        pages: The pages to fetch; duplicates are fetched once.
        on_done: Called on the calling thread each time a page has been fetched.
        on_retry: Called on a worker thread before a failed request is repeated.

    Returns:
        The entries of every page, in the order of `pages`.

    Raises:
        TrendingError: If any page cannot be fetched or does not have the expected shape.
    """
    unique_pages = list(dict.fromkeys(pages))
    outcomes: queue.SimpleQueue[tuple[Page, list[Entry] | BaseException]] = queue.SimpleQueue()
    slots = threading.Semaphore(MAX_PARALLEL_FETCHES)

    def work(page: Page) -> None:
        with slots:
            try:
                outcomes.put((page, fetch_entries(page, on_retry=on_retry)))
            # Every way a request can end must reach the calling thread, which re-raises it
            # below; otherwise that thread would wait forever.
            except BaseException as error:  # noqa: BLE001
                outcomes.put((page, error))

    for page in unique_pages:
        threading.Thread(target=work, args=(page,), daemon=True).start()

    fetched: dict[Page, list[Entry]] = {}
    for _ in unique_pages:
        page, outcome = outcomes.get()
        if isinstance(outcome, BaseException):
            raise outcome
        fetched[page] = outcome
        if on_done is not None:
            on_done(page)
    return {page: fetched[page] for page in unique_pages}
