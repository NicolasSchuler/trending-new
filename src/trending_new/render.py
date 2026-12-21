"""Turning entries into terminal output and JSON."""

import json
import re
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from itertools import groupby

from rich.cells import cell_len
from rich.console import Console, ConsoleOptions, Group, RenderableType, RenderResult
from rich.constrain import Constrain
from rich.rule import Rule
from rich.style import Style
from rich.table import Table
from rich.text import Text

from trending_new.formatting import (
    GAIN_GLYPH,
    PICK_TAG,
    RANGE_SUFFIXES,
    STARS_GLYPH,
    display_name,
    format_count,
    join_words,
)
from trending_new.models import (
    RANGES,
    SOURCE_NAMES,
    SOURCES,
    Entry,
    EntryKey,
    FailedPage,
    Kind,
    Page,
    Source,
    TimeRange,
    github_url,
)

MAX_WIDTH = 100
"""Widest the output gets, so names and their metrics stay close on wide terminals."""

COLUMN_GAP = "   "
LANGUAGE_DOT = "●"

LIST_RULE = "━"
"""Draws the rule that starts a list, heavier than the one that starts a source."""

LONG_FIRST_CHECK = 40
"""A first check with more entries than this explains how to start over with fewer."""

NAMED_AT_MOST = 3
"""How many pages or entries a message names before it counts the rest."""

_WIDEST_RANGE_SUFFIX = max(len(f" / {suffix}") for suffix in RANGE_SUFFIXES.values())
_HEX_COLOR = re.compile(r"#[0-9a-f]{6}")
_SECONDS_PER_MINUTE = 60
_SECONDS_PER_HOUR = 3_600
_SECONDS_PER_DAY = 86_400


def make_console(*, stderr: bool = False) -> Console:
    """Create a Rich console for stdout, or for stderr when `stderr` is true.

    Rich decides what the stream supports: text sent to a pipe or file carries no styling,
    and a non-empty `NO_COLOR` removes colour while keeping bold, dim, and hyperlinks.
    Automatic highlighting is always disabled.

    Returns:
        The configured console.
    """
    console = Console(stderr=stderr, highlight=False)
    # Rich silently emits no text at width zero. A fetch would still record those entries.
    if console.width < 1:
        console.width = 80
    return console


def plural(count: int, singular: str, several: str) -> str:
    """Return the count followed by the form of the noun that fits it."""
    return f"{count} {singular if count == 1 else several}"


def kind_noun(kind: Kind, count: int) -> str:
    """Return "repository" or "developer" in the grammatical number that fits `count`."""
    if kind == "developer":
        return "developer" if count == 1 else "developers"
    return "repository" if count == 1 else "repositories"


def relative_time(then: datetime, now: datetime) -> str:
    """Describe how long before `now` the moment `then` was, e.g. "3 hours ago"."""
    seconds = max((now - then).total_seconds(), 0)
    if seconds < _SECONDS_PER_MINUTE:
        return "just now"
    if seconds < _SECONDS_PER_HOUR:
        return plural(int(seconds // _SECONDS_PER_MINUTE), "minute", "minutes") + " ago"
    if seconds < _SECONDS_PER_DAY:
        return plural(int(seconds // _SECONDS_PER_HOUR), "hour", "hours") + " ago"
    days = int(seconds // _SECONDS_PER_DAY)
    return "yesterday" if days == 1 else f"{days} days ago"


def day_label(day: date | None, today: date) -> str:
    """Name a calendar day relative to `today`, e.g. "Today", "Thu 3 Dec", "Wed 3 Dec 2025"."""
    if day is None:
        return "Unknown date"
    if day == today:
        return "Today"
    if day == today - timedelta(days=1):
        return "Yesterday"
    label = f"{day:%a} {day.day} {day:%b}"
    return label if day.year == today.year else f"{label} {day.year}"


def _name_style(url: str) -> Style:
    """Return the style of an entry's name: bold, accented, and linked to its page."""
    return Style(bold=True, color="cyan", link=url)


_LIST_STYLE = Style(bold=True, color="magenta")
"""Style of a list name, in a colour that neither the names nor the gains use."""


def _is_pick(entry: Entry) -> bool:
    """Return whether the entry is a curated pick, which is listed without a gain."""
    return entry.source == "bestgithubrepos-picks" and entry.gained_stars is None


def _language_style(color: str | None) -> Style:
    """Return the style of a language dot: GitHub's colour when it is a valid `#rrggbb`."""
    if color and _HEX_COLOR.fullmatch(color):
        return Style(color=color)
    return Style(dim=True)


@dataclass(frozen=True)
class RepositoryColumns:
    """Shared column measurements for all repository sections in an output."""

    name: int
    language: int
    stars: int
    gain: int
    has_suffix: bool
    has_pick: bool = False

    @property
    def gain_cell(self) -> int:
        """Width of the gain cell before any range: a gain with its glyph, or the pick tag."""
        return max(self.gain + 2 if self.gain else 0, len(PICK_TAG) if self.has_pick else 0)

    @property
    def cells(self) -> tuple[int, int, int]:
        """Widths of the language, stars, and gain cells; zero for one that is left out."""
        suffix = _WIDEST_RANGE_SUFFIX if self.has_suffix else 0
        return (
            self.language + 2 if self.language else 0,
            self.stars + 2 if self.stars else 0,
            self.gain_cell + suffix if self.gain_cell else 0,
        )

    @property
    def metrics(self) -> int:
        """Width of a line that holds every cell, padded so that it lines up with others."""
        widths = [width for width in self.cells if width]
        return sum(widths) + len(COLUMN_GAP) * max(len(widths) - 1, 0)

    @classmethod
    def measure(cls, entries: Sequence[Entry], *, with_range: bool = False) -> "RepositoryColumns":
        """Measure rendered cell widths, omitting columns with no values."""
        return cls(
            name=max((cell_len(e.identifier) for e in entries), default=0),
            language=max((cell_len(e.language or "") for e in entries), default=0),
            stars=max(
                (len(format_count(e.stars)) for e in entries if e.stars is not None), default=0
            ),
            gain=max(
                (len(format_count(e.gained_stars)) for e in entries if e.gained_stars is not None),
                default=0,
            ),
            has_suffix=with_range
            and any(
                (e.gained_stars is not None or _is_pick(e)) and e.trending_range for e in entries
            ),
            has_pick=any(_is_pick(e) for e in entries),
        )


def _fill_lines(cells: Sequence[Text], width: int) -> Iterator[Text]:
    """Put one or more cells side by side, with a new line before one that no longer fits."""
    line = Text()
    for cell in cells:
        if line.plain and line.cell_len + len(COLUMN_GAP) + cell.cell_len > width:
            yield line
            line = Text()
        if line.plain:
            line.append(COLUMN_GAP)
        line.append_text(cell)
    yield line


class EntryList:
    """Repositories as a list: name and metrics on one line, the description beneath.

    The metrics are the language with GitHub's colour dot, the total stars, and the stars
    gained. A curated pick has no gain and says "pick" in its place. The metrics are padded
    to shared widths so they line up across entries. They sit at the right edge of each row
    whose name fits beside them; a row with a longer name has them on a line of their own.
    When the padded metrics are too wide even for that, they give up the padding, and a line
    only ever breaks between them. Columns that no entry has a value for are left out.

    Args:
        entries: The repositories to list.
        with_range: Whether each gain names its range, as in "↑ 1.2k / wk".
        columns: Optional measurements shared by the sections of a listing.
        notes: A dimmed line to add below an entry, by entry key.
    """

    def __init__(
        self,
        entries: Sequence[Entry],
        *,
        with_range: bool = False,
        columns: RepositoryColumns | None = None,
        notes: Mapping[EntryKey, str] | None = None,
    ) -> None:
        """Reuse the listing's measurements or size a standalone list."""
        self.entries = entries
        self.columns = columns or RepositoryColumns.measure(entries, with_range=with_range)
        self.notes = notes or {}

    def _cells(self, entry: Entry, *, padded: bool) -> list[Text]:
        """Build the language, stars, and gain of one entry; empty ones only if `padded`."""
        language, stars, gain = Text(), Text(), Text()
        columns = self.columns
        stars_width = columns.stars if padded else 0
        gain_width = columns.gain_cell if padded else 0
        if entry.language:
            language.append(f"{LANGUAGE_DOT} ", style=_language_style(entry.language_color))
            language.append(entry.language, style="dim")
        if entry.stars is not None:
            stars.append(f"{STARS_GLYPH} ", style="dim")
            stars.append(format_count(entry.stars).rjust(stars_width), style="dim")
        if entry.gained_stars is not None:
            gain.append(f"{GAIN_GLYPH} ", style="green")
            gain.append(format_count(entry.gained_stars).rjust(gain_width - 2), style="bold green")
        elif _is_pick(entry):
            gain.append(PICK_TAG.rjust(gain_width), style="dim")
        suffix = RANGE_SUFFIXES.get(entry.trending_range or "", "")
        if gain.plain and columns.has_suffix and suffix:
            gain.append(f" / {suffix}", style="dim")
        if not padded:
            return [cell for cell in (language, stars, gain) if cell.plain]
        cells: list[Text] = []
        for cell, width in zip((language, stars, gain), columns.cells, strict=True):
            if width:
                cell.align("left", width)
                cells.append(cell)
        return cells

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        """Yield the lines of the list for the width available."""
        width = options.max_width
        # Decided once, so that the metrics below the names either all line up or none do.
        padded_below = self.columns.metrics <= width
        for index, entry in enumerate(self.entries):
            if index:
                yield Text()
            name = Text(entry.identifier, style=_name_style(entry.url))
            metrics = Text(COLUMN_GAP).join(self._cells(entry, padded=True))
            if not metrics.plain.strip():
                yield name
            elif name.cell_len + len(COLUMN_GAP) + metrics.cell_len <= width:
                padding = " " * (width - name.cell_len - metrics.cell_len)
                row = Text.assemble(name, padding, metrics, no_wrap=True)
                # The last cell is padded to the widest range, which only matters between cells.
                row.rstrip()
                yield row
            elif padded_below:
                yield name
                metrics.rstrip()
                yield metrics
            else:
                yield name
                yield from _fill_lines(self._cells(entry, padded=False), width)
            if entry.description:
                yield Text(entry.description)
            if entry.key in self.notes:
                yield Text(self.notes[entry.key], style="dim")


@dataclass(frozen=True)
class DeveloperColumns:
    """Shared column measurements for all developer sections in an output."""

    login: int
    name: int
    repository: int
    note: int = 0

    @classmethod
    def measure(
        cls, entries: Sequence[Entry], notes: Mapping[EntryKey, str] | None = None
    ) -> "DeveloperColumns":
        """Size each column for the widest displayed value."""
        return cls(
            login=max((cell_len(e.identifier) for e in entries), default=0),
            name=max((cell_len(display_name(e)) for e in entries), default=0),
            repository=max((cell_len(e.popular_repo or "") for e in entries), default=0),
            note=max((cell_len((notes or {}).get(e.key, "")) for e in entries), default=0),
        )


class DeveloperList:
    """Display developers side by side or stack the details when space is limited.

    Args:
        entries: The developers to list.
        columns: Optional measurements shared by the sections of a listing.
        notes: A dimmed remark to add after a developer's details, by entry key.
    """

    def __init__(
        self,
        entries: Sequence[Entry],
        *,
        columns: DeveloperColumns | None = None,
        notes: Mapping[EntryKey, str] | None = None,
    ) -> None:
        """Reuse the listing's measurements or size a standalone list."""
        self.entries = entries
        self.notes = notes or {}
        self.columns = columns or DeveloperColumns.measure(entries, self.notes)

    def _details(self, entry: Entry) -> list[Text]:
        """Keep an empty cell when another entry needs that column."""
        details: list[Text] = []
        if self.columns.name:
            details.append(Text(display_name(entry)))
        if self.columns.repository:
            repository = Text()
            if entry.popular_repo:
                link = github_url(entry.popular_repo)
                repository.append(entry.popular_repo, style=Style(dim=True, link=link))
            details.append(repository)
        if self.columns.note:
            details.append(Text(self.notes.get(entry.key, ""), style="dim"))
        return details

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        """Wrap long logins and use all available width for details on very narrow screens."""
        columns = self.columns
        if columns.login + len(COLUMN_GAP) >= options.max_width:
            for index, entry in enumerate(self.entries):
                if index:
                    yield Text()
                yield Text(entry.identifier, style=_name_style(entry.url))
                yield from (detail for detail in self._details(entry) if detail.plain)
            return
        widths = [width for width in (columns.name, columns.repository, columns.note) if width]
        beside = columns.login + sum(widths) + len(COLUMN_GAP) * len(widths) <= options.max_width
        grid = Table.grid(padding=(0, len(COLUMN_GAP)))
        grid.add_column(no_wrap=True, min_width=columns.login)
        if beside:
            for width in widths:
                grid.add_column(no_wrap=True, min_width=width)
        else:
            grid.add_column(overflow="fold")
        for entry in self.entries:
            details = self._details(entry)
            if not beside:
                details = [Text("\n").join(detail for detail in details if detail.plain)]
            grid.add_row(Text(entry.identifier, style=_name_style(entry.url)), *details)
        yield grid


class _FirstThatFits:
    """The first of several texts that fits the available width, or else the last one.

    It lets a line say more on a wide terminal and still stay on one line on a narrow one.
    """

    def __init__(self, *choices: Text) -> None:
        """Remember the texts, the preferred one first."""
        self._choices = choices

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        """Yield the text chosen for the width available."""
        fitting = (choice for choice in self._choices if choice.cell_len <= options.max_width)
        yield next(fitting, self._choices[-1])


def _columns(
    kind: Kind, entries: Sequence[Entry], notes: Mapping[EntryKey, str] | None = None
) -> RepositoryColumns | DeveloperColumns:
    """Measure once across every group in the output."""
    if kind == "developer":
        return DeveloperColumns.measure(entries, notes)
    return RepositoryColumns.measure(entries, with_range=True)


def _listing(
    entries: Sequence[Entry],
    columns: RepositoryColumns | DeveloperColumns,
    notes: Mapping[EntryKey, str] | None = None,
) -> RenderableType:
    """Reuse the shared measurements for one section."""
    if isinstance(columns, DeveloperColumns):
        return DeveloperList(entries, columns=columns, notes=notes)
    return EntryList(entries, columns=columns, notes=notes)


def _heading(title: str, subtitle: str, short_subtitle: str) -> list[RenderableType]:
    """Return the heading lines of a section followed by a blank line.

    Args:
        title: The first line.
        subtitle: The second line.
        short_subtitle: What the second line says instead when `subtitle` does not fit.
    """
    subtitles = _FirstThatFits(Text(subtitle, style="dim"), Text(short_subtitle, style="dim"))
    return [Text(title, style="bold"), subtitles, Text()]


def _list_rule(time_range: TimeRange, kind: Kind, count: int) -> Rule:
    """Start a list with its name, which stands out, and how many new entries it has."""
    title = Text.assemble(
        (time_range.title(), _LIST_STYLE), f" · {count} new {kind_noun(kind, count)}"
    )
    return Rule(title, characters=LIST_RULE, align="left", style=_LIST_STYLE)


def _source_rule(page: Page, count: int | None) -> Rule:
    """Start the entries of one page with its source and filters.

    Args:
        page: The page the entries come from.
        count: How many entries follow, or None when the list rule above already says so.
    """
    title = Text(SOURCE_NAMES[page.source].listing, style="bold")
    if page.language:
        title.append(f" · {page.language}", style="not bold")
    if page.spoken_language:
        title.append(f" · spoken language {page.spoken_language}", style="not bold")
    if count is not None:
        title.append(f" · {count} new", style="not bold dim")
    return Rule(title, align="left", style="dim")


def _also_note(page: Page, others: Sequence[Page]) -> str:
    """Say which further lists and sources have an entry that is shown under `page`.

    The lists come first and the sources after them, as in "also weekly · monthly · Best
    GitHub Repos picks". Which source has it on which list is left to the JSON output: every
    combination would make the longest line of an entry out of its least important part.

    Returns:
        The remark, or an empty string when the other pages differ from `page` only in
        their language filter.
    """
    ranges = {other.time_range for other in others} - {page.time_range}
    sources = {other.source for other in others} - {page.source}
    names: list[str] = [period for period in RANGES if period in ranges]
    names += [SOURCE_NAMES[source].listing for source in SOURCES if source in sources]
    return f"also {' · '.join(names)}" if names else ""


def _history_lines(
    kind: Kind, shown: int, *, recorded: bool, first_check: bool
) -> list[RenderableType]:
    """Say what a check did to the history, and how to undo a first one that was too much."""
    if not recorded:
        return [Text("preview · nothing was recorded")]
    lines: list[RenderableType] = [Text("recorded in your history")]
    if first_check and shown > LONG_FIRST_CHECK:
        option = " -d" if kind == "developer" else ""
        lines += [
            Text(
                f"There was no history of {kind_noun(kind, 2)} yet, so everything listed was new.",
                style="dim",
            ),
            Text(
                f"Too many? Undo with trending-new forget{option} --last-run, then use --limit 20.",
                style="dim",
            ),
        ]
    return lines


def _summary(
    batches: Sequence[tuple[Page, Sequence[Entry]]],
    withheld: int,
    *,
    recorded: bool,
    first_check: bool,
) -> list[RenderableType]:
    """Close a fetch with what was found where, and the legend of the glyphs.

    The summary comes last because a long listing leaves the reader at its end.
    """
    kind = batches[0][0].kind
    by_range: Counter[str] = Counter()
    by_source: Counter[Source] = Counter()
    for page, entries in batches:
        by_range[page.time_range] += len(entries)
        by_source[page.source] += len(entries)
    shown = sum(by_range.values())
    total = shown + withheld
    counted = f"{shown} of {total} new" if withheld else f"{shown} new"
    lists = [f"{period} {by_range[period]}" for period in RANGES if by_range[period]]
    lines: list[RenderableType] = [
        _status_line(f"{counted} {kind_noun(kind, total)}", lists if len(lists) > 1 else [])
    ]
    if withheld:
        lines.append(Text(f"{withheld} more not shown · they stay new", style="dim"))
    if len(by_source) > 1:
        names = [
            f"{SOURCE_NAMES[source].listing} {by_source[source]}"
            for source in SOURCES
            if by_source[source]
        ]
        lines.append(Text(" · ".join(names), style="dim"))
    if kind == "repository":
        shown_entries = [entry for _, entries in batches for entry in entries]
        legend: list[tuple[str, str]] = []
        if any(entry.stars is not None for entry in shown_entries):
            legend.append((f"{STARS_GLYPH} total stars", f"{STARS_GLYPH} total"))
        if any(entry.gained_stars is not None for entry in shown_entries):
            legend.append((f"{GAIN_GLYPH} gained in the list's period", f"{GAIN_GLYPH} gained"))
        if any(_is_pick(entry) for entry in shown_entries):
            legend.append((f"{PICK_TAG}: curated, no gain", f"{PICK_TAG}: curated"))
        if legend:
            full, short = (" · ".join(parts) for parts in zip(*legend, strict=True))
            lines.append(_FirstThatFits(Text(full, style="dim"), Text(short, style="dim")))
    lines += _history_lines(kind, shown, recorded=recorded, first_check=first_check)
    return [Text(), Rule(style="dim"), *lines]


def fetched_view(
    batches: Sequence[tuple[Page, Sequence[Entry]]],
    *,
    also_listed: Mapping[EntryKey, Sequence[Page]] | None = None,
    withheld: int = 0,
    recorded: bool,
    first_check: bool = False,
) -> RenderableType:
    """Build the output of a fetch: the new entries by list, then by source, and a summary.

    Each list starts with a heavy rule that names it and counts its new entries. Under it,
    every page with new entries starts with a lighter rule that names its source and
    filters. Rows repeat the list, so a row says where it comes from even when its headings
    have scrolled away: a repository after its gain, a developer after its details. An
    entry that sits on further lists says so, a repository below its description and a
    developer beside its list. The summary at the end counts the new entries by list and by
    source, explains the glyphs once, and says whether the entries were recorded.

    Args:
        batches: The pages with their new entries, in display order. The pages of one list
            must follow each other, as `application.plan_fetch` orders them; a list whose
            pages are apart gets a rule for each run of them.
        also_listed: For entries that sit on several pages, the pages after the one they are
            shown under.
        withheld: How many new entries a limit left out.
        recorded: Whether the check adds the entries to the history.
        first_check: Whether the history held nothing of this kind before.

    Returns:
        The listing, limited to `MAX_WIDTH` columns, or nothing when `batches` is empty.
    """
    if not batches:
        return Group()
    kind = batches[0][0].kind
    notes: dict[EntryKey, str] = {}
    for page, entries in batches:
        for entry in entries:
            also = _also_note(page, (also_listed or {}).get(entry.key, ()))
            # A developer has no gain to carry the list, so the note names it.
            labels = [page.time_range, also] if kind == "developer" else [also]
            note = " · ".join(label for label in labels if label)
            if note:
                notes[entry.key] = note
    shown = [entry for _, entries in batches for entry in entries]
    columns = _columns(kind, shown, notes)
    parts: list[RenderableType] = []
    for time_range, group in groupby(batches, key=lambda batch: batch[0].time_range):
        sections = list(group)
        if parts:
            parts.extend([Text(), Text()])
        parts.append(_list_rule(time_range, kind, sum(len(entries) for _, entries in sections)))
        for page, entries in sections:
            parts.append(Text())
            parts.append(_source_rule(page, len(entries) if len(sections) > 1 else None))
            parts.append(_listing(entries, columns, notes))
    parts.extend(_summary(batches, withheld, recorded=recorded, first_check=first_check))
    return Constrain(Group(*parts), MAX_WIDTH)


def history_view(
    kind: Kind, entries: Sequence[Entry], total: int, *, today: date | None = None
) -> RenderableType:
    """Build the history output: a heading, then the entries grouped by the day they appeared.

    Args:
        kind: The kind of the entries.
        entries: The entries to show, newest first.
        total: How many recorded entries match the filters, which may exceed `entries`.
        today: The local date that "Today" and "Yesterday" are relative to; the current date
            when None.

    Returns:
        The heading, shortened when it would not fit on one line, and the dated groups,
        limited to `MAX_WIDTH` columns.
    """
    today = today or datetime.now(UTC).astimezone().date()
    shown = len(entries)
    counted = f"showing {shown} of {total}" if total > shown else plural(shown, "entry", "entries")
    legend = f" · {STARS_GLYPH} and {GAIN_GLYPH} as first shown" if kind == "repository" else ""
    subtitle = f"{counted} · newest first{legend} · --open to revisit"
    short_subtitle = f"{counted}{legend or ' · newest first'}"
    parts = _heading(f"Previously shown {kind_noun(kind, 2)}", subtitle, short_subtitle)

    def local_day(entry: Entry) -> date | None:
        return entry.first_seen_at.astimezone().date() if entry.first_seen_at else None

    columns = _columns(kind, entries)
    for index, (day, group) in enumerate(groupby(entries, key=local_day)):
        if index:
            parts.append(Text())
        parts.append(Rule(Text(day_label(day, today), style="bold"), align="left", style="dim"))
        parts.append(_listing(list(group), columns))
    return Constrain(Group(*parts), MAX_WIDTH)


def _status_line(verdict: str, details: Sequence[str]) -> Text:
    """Build a one-line result: the verdict in bold, then the details, dimmed."""
    line = Text()
    line.append(verdict, style="bold")
    line.append("".join(f" · {detail}" for detail in details), style="dim")
    return line


def nothing_new_line(
    pages: Sequence[Page], checked: int, last_new: datetime | None, *, now: datetime | None = None
) -> RenderableType:
    """Build the one-line result of a fetch that found nothing unseen.

    Args:
        pages: The pages that were checked; they must share one kind and one spoken language.
        checked: How many distinct entries those pages listed.
        last_new: When an entry of that kind was last recorded, or None if never.
        now: The moment `last_new` is compared with; the current time when None.

    Returns:
        A line saying what was checked and how long ago something new last appeared, or that
        the checked sources list nothing for the filters when `checked` is zero. It leaves out
        the lists and filters, and then the count, when it would not fit on one line otherwise.
    """
    kind = pages[0].kind
    if not checked:
        nouns = kind_noun(kind, 2)
        sites = {page.site for page in pages}
        subject = f"{sites.pop()} lists no {nouns}" if len(sites) == 1 else f"no {nouns} listed"
        detail = f"{subject} for these filters right now"
        return _FirstThatFits(
            _status_line("Nothing trending", [detail]),
            _status_line("Nothing trending", [f"no {nouns} for these filters"]),
        )
    counted = f"{checked} {kind_noun(kind, checked)} checked"
    lists = {page.time_range for page in pages}
    scope = [counted + (f" across {len(lists)} lists" if len(lists) > 1 else "")]
    languages = list(dict.fromkeys(page.language for page in pages if page.language))
    if languages:
        scope.append(", ".join(languages))
    if pages[0].spoken_language:
        scope.append(f"spoken language {pages[0].spoken_language}")
    latest: list[str] = []
    if last_new is not None:
        latest.append(f"last new entry {relative_time(last_new, now or datetime.now(UTC))}")
    return _FirstThatFits(
        _status_line("Nothing new", [*scope, *latest]),
        _status_line("Nothing new", [counted, *latest]),
        _status_line("Nothing new", latest or [counted]),
    )


def _page_names(requested: Sequence[Page], missing: Sequence[Page]) -> str:
    """Name missing pages, or just their site when it delivered none of several pages."""
    names: list[str] = []
    for site in dict.fromkeys(page.site for page in missing):
        lost = [page.label for page in missing if page.site == site]
        wanted = sum(page.site == site for page in requested)
        names += [site] if len(lost) == wanted > 1 else lost
    return join_words(names, "and", most=NAMED_AT_MOST)


def failure_lines(requested: Sequence[Page], failed: Sequence[FailedPage]) -> list[str]:
    """Say what could not be checked, why, and what to do, in one line for each cause.

    Args:
        requested: Every page of the check.
        failed: The pages that could not be fetched or read.
    """
    causes: dict[tuple[str, str], list[Page]] = {}
    for failure in failed:
        causes.setdefault((failure.reason, failure.advice), []).append(failure.page)
    return [
        f"Could not check {_page_names(requested, missing)}: {reason}. {advice}".rstrip()
        for (reason, advice), missing in causes.items()
    ]


def _also_listed_records(entry: Entry, others: Sequence[Page]) -> list[dict[str, str]]:
    """Describe the further lists of an entry with the field names the entry itself uses."""
    own = (entry.trending_range, entry.source)
    lists = dict.fromkeys((other.time_range, other.source) for other in others)
    return [
        {"trending_range": time_range, "source": source}
        for time_range, source in lists
        # The same list under another language filter is not a further one.
        if (time_range, source) != own
    ]


def json_text(
    entries: Sequence[Entry], *, also_listed: Mapping[EntryKey, Sequence[Page]] | None = None
) -> str:
    """Serialize entries as an indented JSON array.

    The public fields are listed explicitly so adding an internal field cannot change
    the output consumed by scripts.

    Args:
        entries: The entries, in output order.
        also_listed: For entries that sit on several pages, the pages after the first. None
            when that is unknown, as it is for the history, which makes the field null.
    """
    records = [
        {
            "kind": entry.kind,
            "identifier": entry.identifier,
            "url": entry.url,
            "description": entry.description or None,
            "language": entry.language,
            "stars": entry.stars,
            "gained_stars": entry.gained_stars,
            "trending_range": entry.trending_range,
            "popular_repo": entry.popular_repo,
            "language_color": entry.language_color,
            "first_seen_at": entry.first_seen_at.isoformat() if entry.first_seen_at else None,
            "source": entry.source,
            "also_listed": None
            if also_listed is None
            else _also_listed_records(entry, also_listed.get(entry.key, ())),
        }
        for entry in entries
    ]
    return json.dumps(records, ensure_ascii=False, indent=2)
