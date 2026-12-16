"""Plan a Trending run and coordinate selection, delivery, and recording."""

import sqlite3
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime

from trending_new import store
from trending_new.errors import TrendingError
from trending_new.models import (
    RANGES,
    SOURCE_GROUPS,
    Entry,
    EntryKey,
    Kind,
    Page,
    SourceGroup,
    TimeRange,
    normalize_language,
)


@dataclass(frozen=True)
class FetchRequest:
    """Distinct pages in display order, sharing a kind and spoken language."""

    pages: tuple[Page, ...]
    record: bool

    def __post_init__(self) -> None:
        """Reject ambiguous display order and inconsistent filters."""
        if not self.pages or len(set(self.pages)) != len(self.pages):
            raise ValueError("A fetch requires one or more distinct pages.")
        if len({(page.kind, page.spoken_language) for page in self.pages}) != 1:
            raise ValueError("Pages must share a kind and spoken language.")

    @property
    def kind(self) -> Kind:
        """Return the common kind of every page."""
        return self.pages[0].kind


@dataclass(frozen=True, slots=True)
class FetchFilters:
    """Optional language filters for a repository fetch."""

    languages: tuple[str, ...] = ()
    spoken_language: str | None = None


def plan_fetch(
    kind: Kind,
    ranges: Sequence[TimeRange] = RANGES,
    filters: FetchFilters = FetchFilters(),
    sources: Sequence[SourceGroup] = SOURCE_GROUPS,
    *,
    record: bool,
) -> FetchRequest:
    """Plan one page per source, list, and language, preserving first filter spellings."""
    distinct: dict[str | None, str] = {}
    for language in filters.languages:
        distinct.setdefault(normalize_language(language), language)
    language_filters = tuple(distinct.values()) or (None,)
    pages: list[Page] = []
    for source in dict.fromkeys(sources):
        if source == "github":
            pages.extend(
                Page(kind, period, language, filters.spoken_language, source="github")
                for period in ranges
                for language in language_filters
            )
            continue
        if source != "bestgithubrepos":
            raise ValueError("Unknown source.")
        if filters.spoken_language is not None:
            continue
        trending_ranges = tuple(
            period for period in ranges if kind == "repository" or period != "daily"
        )
        pages.extend(
            Page(kind, period, language, source="bestgithubrepos-trending")
            for period in trending_ranges
            for language in language_filters
        )
        if kind == "repository":
            pages.extend(
                Page(kind, period, language, source="bestgithubrepos-picks")
                for period in ranges
                for language in language_filters
            )
    return FetchRequest(tuple(pages), record=record)


@dataclass(frozen=True)
class FetchResult:
    """The new entries grouped by page, with the information for the empty state."""

    pages: tuple[Page, ...]
    batches: tuple[tuple[Page, tuple[Entry, ...]], ...]
    checked: int
    last_new: datetime | None

    @property
    def entries(self) -> tuple[Entry, ...]:
        """Return entries in listing order for recording, JSON, or selection."""
        return tuple(entry for _, batch in self.batches for entry in batch)


def _candidates(
    request: FetchRequest, fetched: Mapping[Page, Sequence[Entry]]
) -> dict[EntryKey, tuple[Page, Entry]]:
    """Deduplicate before locking. The first requested page wins, regardless of arrival."""
    if set(request.pages) != fetched.keys():
        raise ValueError("The fetched pages do not match the request.")
    unique: dict[EntryKey, tuple[Page, Entry]] = {}
    for page in request.pages:
        for entry in fetched[page]:
            if entry.kind != request.kind:
                raise ValueError("Entry kind does not match the requested page.")
            unique.setdefault(entry.key, (page, entry))
    return unique


def _select(
    database: sqlite3.Connection | None,
    request: FetchRequest,
    candidates: dict[EntryKey, tuple[Page, Entry]],
) -> FetchResult:
    """Filter candidates using one history snapshot, with no history on the first peek."""
    known = set()
    if database is not None:
        known = store.seen_keys(database, request.kind, [name for _, name in candidates])
    groups: dict[Page, list[Entry]] = {}
    for key, (page, entry) in candidates.items():
        if key not in known:
            groups.setdefault(page, []).append(entry)
    last_new = None
    if not groups and candidates and database is not None:
        last_new = store.latest_first_seen(database, request.kind)
    batches = tuple((page, tuple(group)) for page, group in groups.items())
    return FetchResult(request.pages, batches, len(candidates), last_new)


def show_new_entries(
    database: sqlite3.Connection | None,
    request: FetchRequest,
    fetched: Mapping[Page, Sequence[Entry]],
    write: Callable[[FetchResult], None],
) -> FetchResult:
    """Deliver one result and record it only if the writer returns successfully.

    The writer must flush before returning. Recording serializes selection and delivery.
    A failure during delivery rolls back the insert. A failed commit can leave a printed
    result eligible for a later run. A peek releases its read snapshot before delivery.
    """
    candidates = _candidates(request, fetched)
    if not request.record:
        if database is None:
            result = _select(None, request, candidates)
        else:
            with store.read_snapshot(database):
                result = _select(database, request, candidates)
        write(result)
        return result

    if database is None:
        raise ValueError("Recording requires a database.")
    delivered = False
    try:
        with store.immediate_transaction(database):
            result = _select(database, request, candidates)
            if result.batches:
                store.record_seen(database, result.entries)
            write(result)
            delivered = bool(result.batches)
    except sqlite3.Error as error:
        if not delivered:
            raise
        raise TrendingError(
            f"{store.database_error_message(error)} "
            "Results were printed but could not be recorded. They may appear again."
        ) from error
    return result
