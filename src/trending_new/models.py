"""Value types and text rules shared by fetching, storage, rendering, and the command line."""

import re
import string
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

Kind = Literal["repository", "developer"]
TimeRange = Literal["daily", "weekly", "monthly"]
Source = Literal["github", "bestgithubrepos-trending", "bestgithubrepos-picks"]
EntryKey = tuple[Kind, str]

RANGES: tuple[TimeRange, ...] = ("daily", "weekly", "monthly")
SOURCES: tuple[Source, ...] = ("github", "bestgithubrepos-trending", "bestgithubrepos-picks")


@dataclass(frozen=True, slots=True)
class SourceNames:
    """What a source is called wherever it is mentioned.

    Attributes:
        listing: The listing itself, such as "Best GitHub Repos picks".
        site: The site that publishes it, such as "Best GitHub Repos". Listings of one site
            share its workers, and they fail together when it is down.
    """

    listing: str
    site: str


SOURCE_NAMES: dict[Source, SourceNames] = {
    "github": SourceNames("GitHub Trending", "GitHub"),
    "bestgithubrepos-trending": SourceNames("Best GitHub Repos trending", "Best GitHub Repos"),
    "bestgithubrepos-picks": SourceNames("Best GitHub Repos picks", "Best GitHub Repos"),
}
"""The only place that names the sources, so that headings, progress, and errors agree."""

MAX_SQLITE_INTEGER = (1 << 63) - 1
"""Largest count the history can store or accept as a query limit."""

_ASCII_LOWER = str.maketrans(string.ascii_uppercase, string.ascii_lowercase)
_IDENTIFIERS = {
    "repository": re.compile(r"[\w.-]+/[\w.-]+", re.ASCII),
    "developer": re.compile(r"[\w-]+", re.ASCII),
}
_GITHUB_ADDRESS = re.compile(r"(?:https?://)?(?:www\.)?github\.com/", re.IGNORECASE)
_LANGUAGE_ALIASES = {"bash": "shell", "cpp": "c++", "csharp": "c#", "fsharp": "f#"}
"""Other spellings that the addresses of GitHub Trending accept."""


def valid_identifier(kind: Kind, identifier: str) -> bool:
    """Accept only a login or a plain owner/repository path from GitHub."""
    pattern = _IDENTIFIERS.get(kind)
    if pattern is None or not pattern.fullmatch(identifier):
        return False
    return all(part not in {".", ".."} for part in identifier.split("/"))


def github_url(identifier: str) -> str:
    """Return the GitHub page for a validated identifier."""
    return f"https://github.com/{identifier}"


def typed_identifier(kind: Kind, text: str) -> str:
    """Return the name in what a user typed or pasted, which may be a github.com address.

    An address may lead to a page within a repository, such as its issues, and may end in
    ".git". Anything else loses only the whitespace and slashes around it.
    """
    text = text.strip()
    address = _GITHUB_ADDRESS.match(text)
    if address is None:
        return text.strip("/")
    path = re.split(r"[?#]", text[address.end() :], maxsplit=1)[0].strip("/")
    if kind == "repository":
        path = "/".join(path.split("/")[:2]).removesuffix(".git")
    return path


def entry_key(kind: Kind, identifier: str) -> EntryKey:
    """Identify a GitHub name ignoring ASCII case, as SQLite NOCASE does."""
    return kind, identifier.translate(_ASCII_LOWER)


def language_key(value: str | None) -> str | None:
    """Identify a language however it is spelled, or return None without one.

    Case does not matter, a space equals a hyphen as in "Jupyter Notebook" and
    "jupyter-notebook", and an alias such as "cpp" stands for its language.
    """
    if not value:
        return None
    key = value.casefold().replace(" ", "-")
    return _LANGUAGE_ALIASES.get(key, key)


def without_control_characters(text: str) -> str:
    """Return `text` without control characters such as escape.

    Text that people wrote on GitHub passes through this before it is shown, so that it
    cannot drive the terminal.
    """
    return "".join(character for character in text if unicodedata.category(character) != "Cc")


@dataclass(frozen=True)
class Entry:
    """A repository or developer from an upstream trending listing or from the local history.

    Entries loaded from history carry the values stored when they were first shown.

    Attributes:
        kind: Whether this is a repository or a developer.
        identifier: `owner/repo` for repositories, or the login for developers.
        url: The GitHub page of the repository or developer.
        description: The repository description, or the developer's display name. Empty when
            the page shows none, or when a developer's display name equals the login.
        language: The repository language as listed upstream, or None when absent.
            Always None for developers.
        stars: Total repository stars at fetch time, or None when absent or unparseable.
        gained_stars: Stars gained during `trending_range`, or None when absent or
            unparseable.
        trending_range: The range the repository was fetched for. Always None for developers.
        popular_repo: The developer's "Popular repo" as `owner/repo`, or None when omitted.
            Always None for repositories.
        language_color: The colour for `language` as `#rrggbb`, or None when unknown.
        first_seen_at: When the entry was recorded as seen. None for freshly fetched entries.
        source: The upstream listing the entry was first found on. None for entries that
            were built without a page, and for history recorded before sources were stored.
    """

    kind: Kind
    identifier: str
    url: str
    description: str = ""
    language: str | None = None
    stars: int | None = None
    gained_stars: int | None = None
    trending_range: TimeRange | None = None
    popular_repo: str | None = None
    language_color: str | None = None
    first_seen_at: datetime | None = None
    source: Source | None = None

    def __post_init__(self) -> None:
        """Ensure that names, links, and kind-specific data agree."""
        if self.source is not None and self.source not in SOURCES:
            raise ValueError("Unknown source.")
        if not valid_identifier(self.kind, self.identifier) or self.url != github_url(
            self.identifier
        ):
            raise ValueError("Invalid GitHub identifier or URL.")
        if self.kind == "repository" and self.popular_repo is not None:
            raise ValueError("A repository cannot have a popular repository.")
        if self.trending_range is not None and self.trending_range not in RANGES:
            raise ValueError("Unknown Trending range.")
        if self.kind == "developer" and any(
            value is not None
            for value in (
                self.language,
                self.stars,
                self.gained_stars,
                self.trending_range,
                self.language_color,
            )
        ):
            raise ValueError("A developer cannot have repository metrics.")
        if self.popular_repo is not None and not valid_identifier("repository", self.popular_repo):
            raise ValueError("Invalid popular repository.")

    @property
    def key(self) -> EntryKey:
        """Return this entry's identity across pages and runs."""
        return entry_key(self.kind, self.identifier)


@dataclass(frozen=True)
class Page:
    """One upstream listing page: what it lists, for which range, filters, and source.

    Attributes:
        kind: Whether the page lists repositories or developers.
        time_range: The trending range or pick window of the page.
        language: A programming-language filter such as "python", or None for all languages.
            Always None for developer pages.
        spoken_language: A spoken-language code such as "en" that filters repositories by the
            language of their descriptions, or None for any. GitHub Trending only.
        source: Which upstream listing this page comes from.
    """

    kind: Kind
    time_range: TimeRange
    language: str | None = None
    spoken_language: str | None = None
    source: Source = "github"

    def __post_init__(self) -> None:
        """Reject invalid pages before constructing a request."""
        if (
            self.time_range not in RANGES
            or self.kind not in _IDENTIFIERS
            or self.source not in SOURCES
        ):
            raise ValueError("Unknown Trending page, list, or source.")
        for value in (self.language, self.spoken_language):
            if value is not None and (self.kind == "developer" or not value.strip()):
                raise ValueError("Only repository pages accept nonempty language filters.")
        if self.spoken_language is not None and self.source != "github":
            raise ValueError("Only GitHub Trending pages accept spoken-language filters.")
        if self.kind == "developer" and self.source == "bestgithubrepos-picks":
            raise ValueError("Best GitHub Repos picks only list repositories.")
        if (
            self.kind == "developer"
            and self.source == "bestgithubrepos-trending"
            and self.time_range == "daily"
        ):
            raise ValueError("Best GitHub Repos has no daily developers list.")

    @property
    def site(self) -> str:
        """The name of the site that serves this page."""
        return SOURCE_NAMES[self.source].site

    @property
    def label(self) -> str:
        """The name of this page in messages, e.g. "GitHub Trending (weekly rust)"."""
        scope = f"{self.time_range} {self.language}" if self.language else self.time_range
        return f"{SOURCE_NAMES[self.source].listing} ({scope})"


@dataclass(frozen=True)
class Retry:
    """An upcoming attempt for a page that could not be fetched.

    Attributes:
        page: The page to try again.
        reason: What went wrong, as in `FailedPage`.
        delay: The seconds until the attempt.
        next_attempt: The number of the attempt; the first one of a page is 1.
        max_attempts: How many attempts a page gets.
        advice: What the user can do if no attempt succeeds, as in `FailedPage`.
    """

    page: Page
    reason: str
    delay: float
    next_attempt: int
    max_attempts: int
    advice: str = ""


@dataclass(frozen=True, slots=True)
class FailedPage:
    """A requested page that could not be fetched or read.

    Attributes:
        page: The page that is missing from the results.
        reason: What went wrong, as a clause such as "the server answered HTTP 503".
        advice: What the user can do about it, as one or more sentences, or an empty string.
    """

    page: Page
    reason: str
    advice: str = ""


@dataclass(frozen=True, slots=True)
class FetchedPages:
    """What became of the pages of one check.

    Attributes:
        entries: The entries of each page that arrived.
        failed: The pages that did not, in the order they were requested.
    """

    entries: Mapping[Page, Sequence[Entry]]
    failed: tuple[FailedPage, ...] = ()

    def __post_init__(self) -> None:
        """Ensure that every page has one outcome."""
        if any(failure.page in self.entries for failure in self.failed):
            raise ValueError("A page cannot both arrive and fail.")
