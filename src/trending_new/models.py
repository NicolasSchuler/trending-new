"""Value types and text rules shared by fetching, storage, rendering, and the command line."""

import re
import string
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

Kind = Literal["repository", "developer"]
TimeRange = Literal["daily", "weekly", "monthly"]
Source = Literal["github", "bestgithubrepos-trending", "bestgithubrepos-picks"]
EntryKey = tuple[Kind, str]

RANGES: tuple[TimeRange, ...] = ("daily", "weekly", "monthly")
SOURCES: tuple[Source, ...] = ("github", "bestgithubrepos-trending", "bestgithubrepos-picks")
MAX_SQLITE_INTEGER = (1 << 63) - 1
"""Largest count the history can store or accept as a query limit."""

_ASCII_LOWER = str.maketrans(string.ascii_uppercase, string.ascii_lowercase)
_IDENTIFIERS = {
    "repository": re.compile(r"[\w.-]+/[\w.-]+", re.ASCII),
    "developer": re.compile(r"[\w-]+", re.ASCII),
}


def valid_identifier(kind: Kind, identifier: str) -> bool:
    """Accept only a login or a plain owner/repository path from GitHub."""
    pattern = _IDENTIFIERS.get(kind)
    if pattern is None or not pattern.fullmatch(identifier):
        return False
    return all(part not in {".", ".."} for part in identifier.split("/"))


def github_url(identifier: str) -> str:
    """Return the GitHub page for a validated identifier."""
    return f"https://github.com/{identifier}"


def entry_key(kind: Kind, identifier: str) -> EntryKey:
    """Identify a GitHub name ignoring ASCII case, as SQLite NOCASE does."""
    return kind, identifier.translate(_ASCII_LOWER)


def normalize_language(value: str | None) -> str | None:
    """Match language names and URL spellings such as Jupyter Notebook and jupyter-notebook."""
    return value.casefold().replace(" ", "-") if value else None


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
    def label(self) -> str:
        """A short name for progress output and messages, e.g. "daily" or "daily python"."""
        base = f"{self.time_range} {self.language}" if self.language else self.time_range
        if self.source == "github":
            return base
        prefix = "trending" if self.source == "bestgithubrepos-trending" else "picks"
        return f"bestgithubrepos {prefix} {base}"


@dataclass(frozen=True)
class Retry:
    """An upcoming attempt for a failed page, with the delay in seconds."""

    page: Page
    reason: str
    delay: float
    next_attempt: int
    max_attempts: int
