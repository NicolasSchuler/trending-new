"""Plan a Trending run and coordinate selection, delivery, and recording."""

import sqlite3
from collections import Counter
from collections.abc import Callable, Hashable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from operator import itemgetter

from trending_new import store
from trending_new.errors import TrendingError
from trending_new.models import (
    RANGES,
    SOURCES,
    Entry,
    EntryKey,
    FetchedPages,
    Kind,
    Page,
    Source,
    TimeRange,
    language_key,
)


@dataclass(frozen=True)
class FetchRequest:
    """Distinct pages in display order, sharing a kind and spoken language.

    Attributes:
        pages: The pages to fetch. An entry on several of them belongs to the first.
        record: Whether the entries that are shown are added to the history.
        limit: The most new entries to show and record, or None for all of them. The lists
            take turns in filling it, and entries beyond it stay new.
    """

    pages: tuple[Page, ...]
    record: bool
    limit: int | None = None

    def __post_init__(self) -> None:
        """Reject ambiguous display order and inconsistent filters."""
        if self.limit is not None and self.limit < 1:
            raise ValueError("A limit must be at least 1.")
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


_HAS_LIST: dict[Source, Callable[[Kind, TimeRange, FetchFilters], bool]] = {
    "github": lambda _kind, _period, _filters: True,
    "bestgithubrepos-trending": lambda kind, period, filters: (
        filters.spoken_language is None and (kind == "repository" or period != "daily")
    ),
    "bestgithubrepos-picks": lambda kind, _period, filters: (
        filters.spoken_language is None and kind == "repository"
    ),
}
"""Whether a source publishes a list of this kind and range that honours the filters."""


def plan_fetch(  # noqa: PLR0913 - one keyword per independent choice of a run
    kind: Kind,
    ranges: Sequence[TimeRange] = RANGES,
    filters: FetchFilters = FetchFilters(),
    sources: Sequence[Source] = SOURCES,
    *,
    record: bool,
    limit: int | None = None,
) -> FetchRequest:
    """Plan one page per list, source, and language, preserving first filter spellings.

    Pages are ordered by list first, so everything from the daily lists comes before the
    weekly ones, and within a list by source in the order given. Lists that a source does
    not publish for the kind or filters are left out.

    Raises:
        ValueError: If a source is unknown or no source publishes a requested list.
    """
    distinct: dict[str | None, str] = {}
    for language in filters.languages:
        distinct.setdefault(language_key(language), language)
    language_filters = tuple(distinct.values()) or (None,)
    selected = tuple(dict.fromkeys(sources))
    if any(source not in _HAS_LIST for source in selected):
        raise ValueError("Unknown source.")
    pages = tuple(
        Page(kind, period, language, filters.spoken_language, source=source)
        for period in ranges
        for source in selected
        if _HAS_LIST[source](kind, period, filters)
        for language in language_filters
    )
    return FetchRequest(pages, record=record, limit=limit)


@dataclass(frozen=True)
class FetchResult:
    """The new entries grouped by page, with the information for the empty state.

    Attributes:
        pages: Every page that was checked. A page that could not be fetched is not among them.
        batches: The pages that have new entries to show, with those entries.
        checked: How many distinct entries the pages listed.
        last_new: When an earlier check last recorded an entry of this kind, or None if the
            history held none.
        also_listed: For shown entries that sit on several pages, the pages after the one
            they are shown under.
        withheld: How many new entries the request's limit left out; they stay new.
    """

    pages: tuple[Page, ...]
    batches: tuple[tuple[Page, tuple[Entry, ...]], ...]
    checked: int
    last_new: datetime | None
    also_listed: Mapping[EntryKey, tuple[Page, ...]] = field(default_factory=dict)
    withheld: int = 0

    @property
    def entries(self) -> tuple[Entry, ...]:
        """Return entries in listing order for recording, JSON, or selection."""
        return tuple(entry for _, batch in self.batches for entry in batch)


@dataclass(frozen=True, slots=True)
class _Candidate:
    """An entry as its first page lists it, with every requested page it sits on."""

    entry: Entry
    pages: tuple[Page, ...]


def _candidates(
    request: FetchRequest, fetched: Mapping[Page, Sequence[Entry]]
) -> dict[EntryKey, _Candidate]:
    """Deduplicate before locking. The first requested page wins, regardless of arrival."""
    first: dict[EntryKey, Entry] = {}
    pages: dict[EntryKey, dict[Page, None]] = {}
    for page in request.pages:
        for entry in fetched.get(page, ()):
            if entry.kind != request.kind:
                raise ValueError("Entry kind does not match the requested page.")
            first.setdefault(entry.key, entry)
            pages.setdefault(entry.key, {})[page] = None
    return {key: _Candidate(entry, tuple(pages[key])) for key, entry in first.items()}


def _in_turns(
    candidates: Iterable[_Candidate], group: Callable[[Page], Hashable]
) -> list[_Candidate]:
    """Order candidates so that each group contributes its first before any its second."""
    turns: Counter[Hashable] = Counter()
    ranked: list[tuple[int, _Candidate]] = []
    for candidate in candidates:
        name = group(candidate.pages[0])
        ranked.append((turns[name], candidate))
        turns[name] += 1
    return [candidate for _, candidate in sorted(ranked, key=itemgetter(0))]


def _limited(candidates: Sequence[_Candidate], limit: int) -> list[_Candidate]:
    """Fill a limit from the top of every list and keep the order of the candidates.

    The lists take turns, and within a list its pages do. Otherwise the daily lists alone
    would use up a small limit on every check, and the others would never be reached.
    """
    by_page = _in_turns(candidates, lambda page: page)
    by_list = _in_turns(by_page, lambda page: page.time_range)
    chosen = {candidate.entry.key for candidate in by_list[:limit]}
    return [candidate for candidate in candidates if candidate.entry.key in chosen]


def _select(
    database: sqlite3.Connection | None,
    request: FetchRequest,
    pages: tuple[Page, ...],
    candidates: dict[EntryKey, _Candidate],
) -> FetchResult:
    """Filter candidates using one history snapshot, with no history on the first peek."""
    known = set()
    last_new = None
    if database is not None:
        known = store.seen_keys(database, request.kind, [name for _, name in candidates])
        last_new = store.latest_first_seen(database, request.kind)
    new = [candidate for key, candidate in candidates.items() if key not in known]
    shown = new if request.limit is None else _limited(new, request.limit)
    groups: dict[Page, list[Entry]] = {}
    for candidate in shown:
        groups.setdefault(candidate.pages[0], []).append(candidate.entry)
    return FetchResult(
        pages=pages,
        # Entries are grouped under their first page, so the pages keep the requested order.
        batches=tuple((page, tuple(groups[page])) for page in pages if page in groups),
        checked=len(candidates),
        last_new=last_new,
        also_listed={
            candidate.entry.key: candidate.pages[1:]
            for candidate in shown
            if len(candidate.pages) > 1
        },
        withheld=len(new) - len(shown),
    )


def show_new_entries(
    database: sqlite3.Connection | None,
    request: FetchRequest,
    fetched: FetchedPages,
    write: Callable[[FetchResult], None],
) -> FetchResult:
    """Deliver one result and record it only if the writer returns successfully.

    The result covers the pages that arrived. Entries that only a failed page lists are
    neither shown nor recorded, so they stay new.

    The writer must flush before returning. Recording serializes selection and delivery.
    A failure during delivery rolls back the insert. A failed commit can leave a printed
    result eligible for a later run. A peek releases its read snapshot before delivery.
    """
    if {*fetched.entries, *(failure.page for failure in fetched.failed)} != set(request.pages):
        raise ValueError("The fetched pages do not match the request.")
    pages = tuple(page for page in request.pages if page in fetched.entries)
    candidates = _candidates(request, fetched.entries)
    if not request.record:
        if database is None:
            result = _select(None, request, pages, candidates)
        else:
            with store.read_snapshot(database):
                result = _select(database, request, pages, candidates)
        write(result)
        return result

    if database is None:
        raise ValueError("Recording requires a database.")
    delivered = False
    try:
        with store.immediate_transaction(database):
            result = _select(database, request, pages, candidates)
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
