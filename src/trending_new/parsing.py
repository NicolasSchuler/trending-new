"""Read upstream HTML pages and verify requested filters before accepting rows."""

import re
from collections.abc import Callable
from dataclasses import replace
from decimal import Decimal
from urllib.parse import parse_qs, unquote, urlsplit

from bs4 import BeautifulSoup, Tag

from trending_new import PROJECT_URL
from trending_new.errors import TrendingError
from trending_new.models import (
    MAX_SQLITE_INTEGER,
    Entry,
    Page,
    Source,
    github_url,
    normalize_language,
    valid_identifier,
    without_control_characters,
)

_HEX_COLOR = re.compile(r"#(?:[0-9a-fA-F]{3}){1,2}")
_COMPACT_COUNT = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*([kmb])?\b", re.ASCII | re.IGNORECASE)
_COMPACT_MULTIPLIERS = {"k": 1_000, "m": 1_000_000, "b": 1_000_000_000}
_SHORT_HEX_COLOR_LENGTH = 4
_UNFILTERED = "Any"
_LANGUAGE_ALIASES = {
    "cpp": "c++",
    "csharp": "c#",
    "fsharp": "f#",
    "bash": "shell",
}


def _clean_text(node: Tag | None) -> str:
    """Return a node's text on one line without control characters; empty for a missing node.

    Runs of whitespace, including line breaks and tabs, collapse into single spaces. Control
    characters such as escape are dropped so that scraped text cannot drive the terminal.
    """
    if node is None:
        return ""
    return without_control_characters(" ".join(node.get_text(" ").split()))


def _parse_count(text: str) -> int | None:
    """Return the first count, ignoring commas and discarding values too large to record."""
    match = re.search(r"\d[\d,]*", text)
    if not match:
        return None
    digits = match.group().replace(",", "").lstrip("0") or "0"
    if len(digits) > len(str(MAX_SQLITE_INTEGER)):
        return None
    value = int(digits)
    return value if value <= MAX_SQLITE_INTEGER else None


def _parse_compact_count(text: str) -> int | None:
    """Return a plain or compact count such as "950", "18.2k", or "+3.1k", or None."""
    match = _COMPACT_COUNT.search(text)
    if not match:
        return None
    raw_number, suffix = match.group(1).replace(",", ""), match.group(2)
    if not suffix and "." not in raw_number:
        return _parse_count(raw_number)
    whole, _, fraction = raw_number.partition(".")
    digits = whole.lstrip("0") or "0"
    if len(digits) > len(str(MAX_SQLITE_INTEGER)):
        return None
    number = Decimal(f"{digits}.{fraction}" if fraction else digits)
    scaled = number * _COMPACT_MULTIPLIERS.get((suffix or "").lower(), 1)
    value = int(scaled.to_integral_value())
    return value if value <= MAX_SQLITE_INTEGER else None


def _link_path(link: Tag | None, *, allowed_hosts: tuple[str, ...] = ()) -> str:
    """Return a link's `href` path without surrounding slashes; empty for disallowed hosts."""
    href = link.get("href") if link is not None else None
    if not isinstance(href, str):
        return ""
    if not allowed_hosts:
        return href.strip("/")
    try:
        parsed = urlsplit(href)
    except ValueError:
        return ""
    if parsed.scheme and parsed.scheme.lower() not in ("http", "https"):
        return ""
    if (parsed.scheme or parsed.netloc) and parsed.netloc.lower() not in allowed_hosts:
        return ""
    return parsed.path.strip("/")


_BGR_HOSTS = ("bestgithubrepositories.com", "www.bestgithubrepositories.com")


def _hex_color(element: Tag | None) -> str | None:
    """Return the first hex colour in an element's inline `style` as `#rrggbb`, or None."""
    style = element.get("style") if element is not None else None
    match = _HEX_COLOR.search(style) if isinstance(style, str) else None
    if match is None:
        return None
    color = match.group().lower()
    if len(color) == _SHORT_HEX_COLOR_LENGTH:
        color = "#" + "".join(digit * 2 for digit in color[1:])
    return color


def _language_color(row: Tag) -> str | None:
    """Return the colour of a GitHub row's language dot as lower-case `#rrggbb`, or None."""
    return _hex_color(row.select_one("span.repo-language-color"))


def _canonical_language_key(value: str | None) -> str | None:
    """Normalise a language name and fold common GitHub URL aliases such as `cpp` -> `c++`."""
    normalized = normalize_language(value)
    if normalized is None:
        return None
    return _LANGUAGE_ALIASES.get(normalized, normalized)


def _selected_filter(document: BeautifulSoup, menu_id: str) -> str:
    """Return the value a filter menu shows as selected; empty if the menu is not found."""
    return _clean_text(document.select_one(f"details#{menu_id} summary [data-menu-button]"))


def _canonical_language(document: BeautifulSoup) -> str | None:
    """Return the language path from the page's canonical link, if present."""
    link = document.select_one('link[rel="canonical"][href]')
    href = link.get("href") if link is not None else None
    if not isinstance(href, str):
        return None
    try:
        path = urlsplit(href).path
    except ValueError:
        return None
    prefix = "/trending/"
    if not path.startswith(prefix):
        return None
    slug = unquote(path.removeprefix(prefix)).strip("/")
    return normalize_language(slug) if slug and "/" not in slug else None


def _selected_spoken_language(document: BeautifulSoup) -> str | None:
    """Read the unique language code from the selected option, if verifiable."""
    links = document.select('details#select-menu-spoken-language a[aria-checked="true"][href]')
    if len(links) != 1:
        return None
    href = links[0].get("href")
    if not isinstance(href, str):
        return None
    try:
        query = urlsplit(href).query
    except ValueError:
        return None
    codes = parse_qs(query, keep_blank_values=True).get("spoken_language_code", [])
    return codes[0] if len(codes) == 1 else None


def _language_matches(document: BeautifulSoup, requested: str, language: str) -> bool:
    """Confirm that the selected language menu or canonical link matches `requested`."""
    expected = normalize_language(requested)
    selected = normalize_language(language)
    if selected == "unknown-languages":
        selected = "unknown"
    return selected == expected or _canonical_language(document) == expected


def _verify_filters(document: BeautifulSoup, page: Page, *, populated: bool) -> None:
    """Check selected menu labels and the code behind the selected spoken language.

    GitHub can omit the menus on an explicitly empty page. With rows present,
    accepting an unverified filter would mark unrelated repositories as seen.
    """
    if page.language:
        language = _selected_filter(document, "select-menu-language")
        if language == _UNFILTERED:
            raise TrendingError(
                f'GitHub does not know the language "{page.language}". Check the spelling.'
            )
        if (populated and not language) or (
            language and not _language_matches(document, page.language, language)
        ):
            raise TrendingError(
                f'Could not verify the language "{page.language}" on GitHub Trending. '
                f"Please report it at {PROJECT_URL}/issues."
            )
    if page.spoken_language:
        spoken = _selected_filter(document, "select-menu-spoken-language")
        if spoken == _UNFILTERED:
            raise TrendingError(
                f'GitHub does not know the spoken language code "{page.spoken_language}". '
                "Use a code such as en or zh."
            )
        code = _selected_spoken_language(document)
        if (populated and (not spoken or code != page.spoken_language)) or (
            not populated and code is not None and code != page.spoken_language
        ):
            raise TrendingError(
                f'Could not verify the spoken language code "{page.spoken_language}" '
                f"on GitHub Trending. Please report it at {PROJECT_URL}/issues."
            )


def _repository_from_row(row: Tag, page: Page) -> Entry | None:
    """Build a repository only when the heading identifies a plain GitHub path."""
    identifier = _link_path(row.select_one("h2 a[href]"))
    if not valid_identifier("repository", identifier):
        return None
    return Entry(
        kind="repository",
        identifier=identifier,
        url=github_url(identifier),
        description=_clean_text(row.select_one("p")),
        language=_clean_text(row.select_one('[itemprop="programmingLanguage"]')) or None,
        stars=_parse_count(_clean_text(row.select_one('a[href$="/stargazers"]'))),
        gained_stars=_parse_count(_clean_text(row.select_one("span.float-sm-right"))),
        trending_range=page.time_range,
        language_color=_language_color(row),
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
        TrendingError: If a requested filter cannot be verified, or if the page
            lists no repositories without saying that nothing is trending, which suggests
            its structure has changed.
    """
    entries = [
        entry
        for row in document.select("article.Box-row")
        if (entry := _repository_from_row(row, page)) is not None
    ]
    _verify_filters(document, page, populated=bool(entries))
    if not entries:
        page_text = _clean_text(document).casefold()
        if "have any trending repositories for " not in page_text:
            raise TrendingError(
                "GitHub returned no repositories; its page structure may have changed."
                f" Please report it at {PROJECT_URL}/issues."
            )
    return entries


def _developer_from_row(row: Tag) -> Entry | None:
    """Build a developer only when a profile link identifies a login."""
    profile_link = row.select_one("h1.h3 a[href]")
    login = _link_path(profile_link)
    if not valid_identifier("developer", login):
        return None
    name = _clean_text(profile_link)
    popular_repo = _link_path(row.select_one("h1.h4 a[href]"))
    return Entry(
        kind="developer",
        identifier=login,
        url=github_url(login),
        description="" if name.casefold() == login.casefold() else name,
        popular_repo=popular_repo if valid_identifier("repository", popular_repo) else None,
    )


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
    entries = [
        entry
        for row in document.select("article.Box-row")
        if (entry := _developer_from_row(row)) is not None
    ]
    if not entries:
        raise TrendingError(
            "GitHub returned no developers; its page structure may have changed."
            f" Please report it at {PROJECT_URL}/issues."
        )
    return entries


def _bgr_trending_repository_from_row(row: Tag, page: Page) -> Entry | None:
    """Build a repository from a Best GitHub Repos trending row."""
    identifier = _link_path(row.select_one("a.row__name[href]"), allowed_hosts=_BGR_HOSTS)
    if not valid_identifier("repository", identifier):
        return None
    return Entry(
        kind="repository",
        identifier=identifier,
        url=github_url(identifier),
        description=_clean_text(row.select_one("p.toprow__desc")),
        language=_clean_text(row.select_one("span.toprow__lang")) or None,
        stars=_parse_compact_count(_clean_text(row.select_one("span.trendrow__total"))),
        gained_stars=_parse_compact_count(_clean_text(row.select_one("strong.gain"))),
        trending_range=page.time_range,
        language_color=_hex_color(row.select_one("i.top-dot")),
    )


def parse_bestgithubrepos_trending_repositories(document: BeautifulSoup, page: Page) -> list[Entry]:
    """Read repositories from a Best GitHub Repos trending page, filtering language client-side."""
    entries = [
        entry
        for row in document.select("li.trendrow")
        if (entry := _bgr_trending_repository_from_row(row, page)) is not None
    ]
    if not entries:
        raise TrendingError(
            "Best GitHub Repos returned no repositories; its page structure may have changed."
            f" Please report it at {PROJECT_URL}/issues."
        )
    if page.language:
        wanted = _canonical_language_key(page.language)
        return [entry for entry in entries if _canonical_language_key(entry.language) == wanted]
    return entries


def _bgr_developer_from_row(row: Tag) -> Entry | None:
    """Build a developer from a Best GitHub Repos trending developer row."""
    profile_link = row.select_one("a.row__name[href]")
    path = _link_path(profile_link, allowed_hosts=_BGR_HOSTS)
    if not path.startswith("developers/"):
        return None
    login = path.removeprefix("developers/")
    if not valid_identifier("developer", login):
        return None
    owner_span = profile_link.select_one("span.row__owner") if profile_link is not None else None
    handle = _clean_text(owner_span)
    full_name = _clean_text(profile_link)
    name = full_name.removesuffix(handle).strip() if handle else full_name
    popular_repo = _link_path(row.select_one("p.toprow__desc a[href]"), allowed_hosts=_BGR_HOSTS)
    return Entry(
        kind="developer",
        identifier=login,
        url=github_url(login),
        description="" if name.casefold() == login.casefold() else name,
        popular_repo=popular_repo if valid_identifier("repository", popular_repo) else None,
    )


def parse_bestgithubrepos_developers(document: BeautifulSoup) -> list[Entry]:
    """Read developers from a Best GitHub Repos trending developers page."""
    entries = [
        entry
        for row in document.select("li.devtrendrow")
        if (entry := _bgr_developer_from_row(row)) is not None
    ]
    if not entries:
        raise TrendingError(
            "Best GitHub Repos returned no developers; its page structure may have changed."
            f" Please report it at {PROJECT_URL}/issues."
        )
    return entries


def _bgr_pick_from_row(row: Tag, page: Page) -> Entry | None:
    """Build a repository from a Best GitHub Repos curated picks row."""
    identifier = _link_path(row.select_one("a.row__name[href]"), allowed_hosts=_BGR_HOSTS)
    if not valid_identifier("repository", identifier):
        return None
    language = None
    for meta in row.select("div.row__meta span.meta"):
        if meta.find("time") is None:
            language = _clean_text(meta) or None
            break
    return Entry(
        kind="repository",
        identifier=identifier,
        url=github_url(identifier),
        description=_clean_text(row.select_one("p.row__desc")),
        language=language,
        stars=_parse_compact_count(_clean_text(row.select_one("span.row__stars"))),
        gained_stars=None,
        trending_range=page.time_range,
        language_color=None,
    )


def parse_bestgithubrepos_picks(document: BeautifulSoup, page: Page) -> list[Entry]:
    """Read repositories from a Best GitHub Repos curated picks search page."""
    entries = [
        entry
        for row in document.select("li.row")
        if (entry := _bgr_pick_from_row(row, page)) is not None
    ]
    if not entries:
        if document.select_one("div.empty") is not None:
            return []
        raise TrendingError(
            "Best GitHub Repos returned no repositories; its page structure may have changed."
            f" Please report it at {PROJECT_URL}/issues."
        )
    if page.language:
        wanted = _canonical_language_key(page.language)
        if any(_canonical_language_key(entry.language) != wanted for entry in entries):
            raise TrendingError(
                f'Could not verify the language "{page.language}" on Best GitHub Repos. '
                f"Please report it at {PROJECT_URL}/issues."
            )
    return entries


def _parse_github(document: BeautifulSoup, page: Page) -> list[Entry]:
    """Parse a GitHub Trending repositories or developers page."""
    if page.kind == "developer":
        return parse_developers(document)
    return parse_repositories(document, page)


def _parse_bgr_trending(document: BeautifulSoup, page: Page) -> list[Entry]:
    """Parse a Best GitHub Repos trending repositories or developers page."""
    if page.kind == "developer":
        return parse_bestgithubrepos_developers(document)
    return parse_bestgithubrepos_trending_repositories(document, page)


_PAGE_PARSERS: dict[Source, Callable[[BeautifulSoup, Page], list[Entry]]] = {
    "github": _parse_github,
    "bestgithubrepos-trending": _parse_bgr_trending,
    "bestgithubrepos-picks": parse_bestgithubrepos_picks,
}


def parse_page(html: str, page: Page) -> list[Entry]:
    """Interpret one fetched page according to its source and requested entry kind.

    Every entry is stamped with the source of the page, so that later output and the history
    can say where it came from.
    """
    document = BeautifulSoup(html, "html.parser")
    entries = _PAGE_PARSERS[page.source](document, page)
    return [replace(entry, source=page.source) for entry in entries]
