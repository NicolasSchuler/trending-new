"""Value types and text rules shared by fetching, storage, rendering, and the command line."""

import unicodedata
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

Kind = Literal["repository", "developer"]
TimeRange = Literal["daily", "weekly", "monthly"]

RANGES: tuple[TimeRange, ...] = ("daily", "weekly", "monthly")


def without_control_characters(text: str) -> str:
    """Return `text` without control characters such as escape.

    Text that people wrote on GitHub passes through this before it is shown, so that it
    cannot drive the terminal.
    """
    return "".join(character for character in text if unicodedata.category(character) != "Cc")


@dataclass(frozen=True)
class Entry:
    """A repository or developer from GitHub Trending or from the local history.

    Entries loaded from history carry the values stored when they were first shown.

    Attributes:
        kind: Whether this is a repository or a developer.
        identifier: `owner/repo` for repositories, or the login for developers.
        url: The GitHub page of the repository or developer.
        description: The repository description, or the developer's display name. Empty when
            the page shows none, or when a developer's display name equals the login.
        language: The repository language as GitHub displays it, or None when absent.
            Always None for developers.
        stars: Total repository stars at fetch time, or None when absent or unparseable.
        gained_stars: Stars gained during `trending_range`, or None when absent or
            unparseable.
        trending_range: The range the repository was fetched for. Always None for developers.
        popular_repo: The developer's "Popular repo" as `owner/repo`, or None when GitHub
            omits it. Always None for repositories.
        language_color: GitHub's colour for `language` as `#rrggbb`, or None when unknown.
        first_seen_at: When the entry was recorded as seen. None for freshly fetched entries.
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


@dataclass(frozen=True)
class Page:
    """One GitHub Trending page: what it lists, for which range, and with which filters.

    Attributes:
        kind: Whether the page lists repositories or developers.
        time_range: The trending range of the page.
        language: A programming-language filter such as "python", or None for all languages.
            Always None for developer pages.
        spoken_language: A spoken-language code such as "en" that filters repositories by the
            language of their descriptions, or None for any.
    """

    kind: Kind
    time_range: TimeRange
    language: str | None = None
    spoken_language: str | None = None

    @property
    def label(self) -> str:
        """A short name for progress output and messages, e.g. "daily" or "daily python"."""
        return f"{self.time_range} {self.language}" if self.language else self.time_range
