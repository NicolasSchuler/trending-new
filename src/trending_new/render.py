"""Turning entries into terminal output and JSON."""

import json
import re
from collections.abc import Callable, Sequence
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
    RANGE_SUFFIXES,
    STARS_GLYPH,
    display_name,
    format_count,
)
from trending_new.models import Entry, Kind, Page, Source, github_url

MAX_WIDTH = 100
"""Widest the output gets, so names and their metrics stay close on wide terminals."""

COLUMN_GAP = "   "
LANGUAGE_DOT = "●"

RANGE_PERIODS = {"daily": "today", "weekly": "this week", "monthly": "this month"}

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
            and any(e.gained_stars is not None and e.trending_range for e in entries),
        )


class EntryList:
    """Repositories as a list: name and metrics on one line, the description beneath.

    The metrics are the language with GitHub's colour dot, the total stars, and the stars
    gained. They are padded to shared widths so they line up across entries, and sit at the
    right edge when every name fits beside them; otherwise they move to their own line.
    Columns that no entry has a value for are left out.

    Args:
        entries: The repositories to list.
        with_range: Whether each gain names its range, as in "↑ 1.2k / wk". Use it when the
            entries come from different ranges.
        columns: Optional measurements shared by the sections of a listing.
    """

    def __init__(
        self,
        entries: Sequence[Entry],
        *,
        with_range: bool = False,
        columns: RepositoryColumns | None = None,
    ) -> None:
        """Reuse the listing's measurements or size a standalone list."""
        self.entries = entries
        self.columns = columns or RepositoryColumns.measure(entries, with_range=with_range)

    def _metrics(self, entry: Entry) -> Text:
        """Build the padded language, stars, and gain cells of one entry."""
        cells: list[Text] = []
        if self.columns.language:
            cell = Text()
            if entry.language:
                cell.append(f"{LANGUAGE_DOT} ", style=_language_style(entry.language_color))
                cell.append(entry.language, style="dim")
            cell.align("left", self.columns.language + 2)
            cells.append(cell)
        if self.columns.stars:
            cell = Text()
            if entry.stars is not None:
                cell.append(f"{STARS_GLYPH} ", style="dim")
                cell.append(format_count(entry.stars).rjust(self.columns.stars), style="dim")
            cell.align("left", self.columns.stars + 2)
            cells.append(cell)
        if self.columns.gain:
            cell = Text()
            if entry.gained_stars is not None:
                cell.append(f"{GAIN_GLYPH} ", style="green")
                cell.append(
                    format_count(entry.gained_stars).rjust(self.columns.gain), style="bold green"
                )
                suffix = RANGE_SUFFIXES.get(entry.trending_range or "", "")
                if self.columns.has_suffix and suffix:
                    cell.append(f" / {suffix}", style="dim")
            cell.align(
                "left",
                self.columns.gain + 2 + (_WIDEST_RANGE_SUFFIX if self.columns.has_suffix else 0),
            )
            cells.append(cell)
        return Text(COLUMN_GAP).join(cells)

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        """Yield the lines of the list for the width available."""
        width = options.max_width
        for index, entry in enumerate(self.entries):
            if index:
                yield Text()
            name = Text(entry.identifier, style=_name_style(entry.url))
            metrics = self._metrics(entry)
            if not metrics.plain.strip():
                yield name
            elif self.columns.name + len(COLUMN_GAP) + metrics.cell_len <= width:
                padding = " " * (width - name.cell_len - metrics.cell_len)
                yield Text.assemble(name, padding, metrics, no_wrap=True)
            else:
                yield name
                metrics.rstrip()
                yield metrics
            if entry.description:
                yield Text(entry.description)


@dataclass(frozen=True)
class DeveloperColumns:
    """Shared column measurements for all developer sections in an output."""

    login: int
    name: int
    repository: int

    @classmethod
    def measure(cls, entries: Sequence[Entry]) -> "DeveloperColumns":
        """Size each column for the widest displayed value."""
        return cls(
            login=max((cell_len(e.identifier) for e in entries), default=0),
            name=max((cell_len(display_name(e)) for e in entries), default=0),
            repository=max((cell_len(e.popular_repo or "") for e in entries), default=0),
        )


class DeveloperList:
    """Display developers side by side or stack the details when space is limited."""

    def __init__(
        self, entries: Sequence[Entry], *, columns: DeveloperColumns | None = None
    ) -> None:
        """Reuse the listing's measurements or size a standalone list."""
        self.entries = entries
        self.columns = columns or DeveloperColumns.measure(entries)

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
        widths = [width for width in (columns.name, columns.repository) if width]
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
    kind: Kind, entries: Sequence[Entry], *, with_range: bool
) -> RepositoryColumns | DeveloperColumns:
    """Measure once across every group in the output."""
    if kind == "developer":
        return DeveloperColumns.measure(entries)
    return RepositoryColumns.measure(entries, with_range=with_range)


def _listing(
    entries: Sequence[Entry], columns: RepositoryColumns | DeveloperColumns
) -> RenderableType:
    """Reuse the shared measurements for one section."""
    if isinstance(columns, DeveloperColumns):
        return DeveloperList(entries, columns=columns)
    return EntryList(entries, columns=columns)


def _heading(title: str, subtitle: str, short_subtitle: str) -> list[RenderableType]:
    """Return the heading lines of a section followed by a blank line.

    Args:
        title: The first line.
        subtitle: The second line.
        short_subtitle: What the second line says instead when `subtitle` does not fit.
    """
    subtitles = _FirstThatFits(Text(subtitle, style="dim"), Text(short_subtitle, style="dim"))
    return [Text(title, style="bold"), subtitles, Text()]


def _github_heading(page: Page, count: str) -> tuple[str, str, str]:
    """Build title, subtitle, and short subtitle for a GitHub Trending section."""
    if page.kind == "developer":
        return f"GitHub Trending Developers · {page.time_range.title()}", count, count
    title = f"GitHub Trending · {page.time_range.title()} · {page.language or 'all languages'}"
    if page.spoken_language:
        title += f" · spoken language {page.spoken_language}"
    period = RANGE_PERIODS[page.time_range]
    subtitle = f"{count} · {STARS_GLYPH} total stars · {GAIN_GLYPH} gained {period}"
    short_subtitle = f"{count} · {STARS_GLYPH} total · {GAIN_GLYPH} {period}"
    return title, subtitle, short_subtitle


def _bgr_trending_heading(page: Page, count: str) -> tuple[str, str, str]:
    """Build title, subtitle, and short subtitle for a Best GitHub Repos trending section."""
    if page.kind == "developer":
        return f"Best GitHub Repos Developers · {page.time_range.title()}", count, count
    title = (
        f"Best GitHub Repos · Trending · {page.time_range.title()} · "
        f"{page.language or 'all languages'}"
    )
    period = RANGE_PERIODS[page.time_range]
    subtitle = f"{count} · {STARS_GLYPH} total stars · {GAIN_GLYPH} gained {period}"
    short_subtitle = f"{count} · {STARS_GLYPH} total · {GAIN_GLYPH} {period}"
    return title, subtitle, short_subtitle


def _bgr_picks_heading(page: Page, count: str) -> tuple[str, str, str]:
    """Build title, subtitle, and short subtitle for a Best GitHub Repos picks section."""
    title = (
        f"Best GitHub Repos · Picks · {page.time_range.title()} · "
        f"{page.language or 'all languages'}"
    )
    return title, f"{count} · {STARS_GLYPH} total stars", f"{count} · {STARS_GLYPH} total"


_SECTION_HEADINGS: dict[Source, Callable[[Page, str], tuple[str, str, str]]] = {
    "github": _github_heading,
    "bestgithubrepos-trending": _bgr_trending_heading,
    "bestgithubrepos-picks": _bgr_picks_heading,
}


def fetched_view(batches: Sequence[tuple[Page, Sequence[Entry]]]) -> RenderableType:
    """Build the output of a fetch: one headed section per page that has new entries.

    Each section names its source, range, and filters, counts its entries, and explains the
    star glyphs for that range, so the gains carry no range of their own. The explanation is
    shortened when it would not fit on one line.

    Args:
        batches: The pages with their new entries, in display order.

    Returns:
        The sections, separated by blank lines and limited to `MAX_WIDTH` columns.
    """
    if not batches:
        return Group()
    shown = [entry for _, entries in batches for entry in entries]
    columns = _columns(batches[0][0].kind, shown, with_range=False)
    sections: list[RenderableType] = []
    for page, entries in batches:
        if sections:
            sections.append(Text())
        count = f"{len(entries)} new {kind_noun(page.kind, len(entries))}"
        title, subtitle, short_subtitle = _SECTION_HEADINGS[page.source](page, count)
        sections.extend(_heading(title, subtitle, short_subtitle))
        sections.append(_listing(entries, columns))
    return Constrain(Group(*sections), MAX_WIDTH)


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

    columns = _columns(kind, entries, with_range=True)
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
        sources = {page.source for page in pages}
        if sources <= {"github"}:
            detail = f"GitHub lists no {nouns} for these filters right now"
        elif "github" not in sources:
            detail = f"Best GitHub Repos lists no {nouns} for these filters right now"
        else:
            detail = f"no {nouns} listed for these filters right now"
        return _FirstThatFits(
            _status_line("Nothing trending", [detail]),
            _status_line("Nothing trending", [f"no {nouns} for these filters"]),
        )
    counted = f"{checked} {kind_noun(kind, checked)} checked"
    lists = list(dict.fromkeys((page.source, page.time_range) for page in pages))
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


def json_text(entries: Sequence[Entry]) -> str:
    """Serialize entries as an indented JSON array.

    The public fields are listed explicitly so adding an internal field cannot change
    the output consumed by scripts.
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
        }
        for entry in entries
    ]
    return json.dumps(records, ensure_ascii=False, indent=2)
