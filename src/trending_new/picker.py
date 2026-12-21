"""Choosing entries interactively and opening them in the browser."""

import os
import re
import shutil
import subprocess
import sys
import webbrowser
from collections.abc import Generator, Sequence
from contextlib import contextmanager

from rich.cells import cell_len

from trending_new.errors import TrendingError
from trending_new.formatting import (
    GAIN_GLYPH,
    PICK_TAG,
    RANGE_SUFFIXES,
    STARS_GLYPH,
    display_name,
    format_count,
)
from trending_new.models import Entry

FZF_OPTIONS = (
    "--multi",
    "--delimiter=\\t",
    "--with-nth=2..",
    # Open below the results that were just printed, in the same top-to-bottom order.
    "--height=60%",
    "--layout=reverse",
    "--border",
    "--info=inline",
    "--prompt=Open on GitHub> ",
    "--header=Type to filter · Tab to mark · Enter to open · Esc to cancel",
)

MANY_PAGES = 10
"""Opening more pages than this at once needs a confirmation."""

_NUMBERS = re.compile(r"(\d{1,9})(?:-(\d{1,9}))?")
_FZF_NO_MATCH = 1
_FZF_CANCELLED = 130
_LIBRARY_PATH = "LD_LIBRARY_PATH"


@contextmanager
def system_library_path() -> Generator[None, None, None]:
    """Let programs started inside the block load the system's own shared libraries.

    The standalone executable is built with PyInstaller, whose loader on Linux and the BSDs
    points `LD_LIBRARY_PATH` at the bundled libraries and keeps the previous value in
    `LD_LIBRARY_PATH_ORIG`. A browser or `fzf` that inherits the bundled path can fail to
    start, so the variable is put back for the duration of the block and restored afterwards.
    Outside a standalone executable nothing changes.

    Yields:
        None; the `with` block runs with the original library path.
    """
    bundled = os.environ.get(_LIBRARY_PATH)
    if bundled is None or not getattr(sys, "frozen", False):
        yield
        return
    original = os.environ.get(f"{_LIBRARY_PATH}_ORIG")
    if original is None:
        del os.environ[_LIBRARY_PATH]
    else:
        os.environ[_LIBRARY_PATH] = original
    try:
        yield
    finally:
        os.environ[_LIBRARY_PATH] = bundled


def _columns(entry: Entry, *, with_range: bool) -> list[str]:
    """Return the cells of one picker label; the kind decides which cells there are."""
    if entry.kind == "developer":
        return [entry.identifier, display_name(entry), entry.popular_repo or ""]
    stars = f"{STARS_GLYPH} {format_count(entry.stars)}" if entry.stars is not None else ""
    gain = ""
    if entry.gained_stars is not None:
        gain = f"{GAIN_GLYPH} {format_count(entry.gained_stars)}"
    elif entry.source == "bestgithubrepos-picks":
        gain = PICK_TAG
    if gain and with_range and entry.trending_range:
        gain += f" / {RANGE_SUFFIXES[entry.trending_range]}"
    return [entry.identifier, entry.language or "", stars, gain, entry.description]


def picker_labels(entries: Sequence[Entry], *, with_range: bool) -> list[str]:
    """Format one aligned, single-line label per entry.

    Repository labels hold the name, language, stars, gain, and description, with "pick" in
    place of the gain for a curated pick; developer labels the login, display name, and
    popular repository. Each column is as wide as its
    longest value, so names are never cut off and can be searched in full. Columns that are
    empty for every entry are left out.

    Args:
        entries: The entries to describe; they must share one kind.
        with_range: Whether each gain names its range, as in "↑ 1.2k / wk".

    Returns:
        The labels, in the order of `entries`.
    """
    _check_kind(entries)
    rows = [_columns(entry, with_range=with_range) for entry in entries]
    if not rows:
        return []
    widths = [max(cell_len(cell) for cell in column) for column in zip(*rows, strict=True)]
    return [
        "  ".join(
            cell + " " * (width - cell_len(cell))
            for cell, width in zip(row, widths, strict=True)
            if width
        ).rstrip()
        for row in rows
    ]


def _check_kind(entries: Sequence[Entry]) -> None:
    """Reject mixed listings before presenting any choices."""
    if any(entry.kind != entries[0].kind for entry in entries):
        raise ValueError("The picker requires entries of one kind.")


def _pick_with_fzf(fzf: str, labels: Sequence[str]) -> list[int]:
    """Run a multi-select `fzf` over the labels and return the chosen positions.

    Only stdout is captured: `fzf` reports its own errors on stderr, and older releases
    draw their interface there.

    Raises:
        TrendingError: If `fzf` exits with a status other than success, "no match", or
            "cancelled".
    """
    choices = {f"{position}\t{label}": position for position, label in enumerate(labels)}
    with system_library_path():
        # User defaults can change the record separator or print a numeric query as a choice.
        environment = os.environ.copy()
        environment.pop("FZF_DEFAULT_OPTS", None)
        environment.pop("FZF_DEFAULT_OPTS_FILE", None)
        try:
            result = subprocess.run(  # noqa: S603 - fixed options; labels travel on stdin
                [fzf, *FZF_OPTIONS],
                input="\n".join(choices),
                text=True,
                stdout=subprocess.PIPE,
                env=environment,
                check=False,
            )
        except OSError as error:
            raise TrendingError("Could not run fzf. Check its installation or PATH.") from error
    if result.returncode in (_FZF_NO_MATCH, _FZF_CANCELLED):
        return []
    if result.returncode:
        raise TrendingError(f"fzf failed with status {result.returncode}.")
    return [choices[line] for line in result.stdout.split("\n") if line in choices]


def _ask(question: str) -> str:
    """Ask on stderr and return the typed answer in lower case, empty at the end of input.

    Results go to stdout, so a question stays visible when they are redirected.

    Raises:
        TrendingError: If the answer cannot be read.
    """
    print(question, end=" ", file=sys.stderr, flush=True)
    try:
        line = sys.stdin.readline()
    except OSError as error:
        raise TrendingError("Could not read the answer from the terminal.") from error
    if not line:
        print(file=sys.stderr)
    return line.strip().casefold()


def _positions(answer: str, count: int) -> list[int]:
    """Read numbers and ranges such as "1, 3-5" as positions in a list of `count` entries.

    Raises:
        ValueError: If a part is neither, or lies outside the list. The message says so.
    """
    positions: list[int] = []
    for part in re.sub(r"\s*-\s*", "-", answer).replace(",", " ").split() or [answer]:
        match = _NUMBERS.fullmatch(part)
        if match is None:
            raise ValueError(f'"{part}" is not a number or a range such as 3-5.')
        first, last = sorted(int(number or match[1]) for number in match.groups())
        if first < 1 or last > count:
            missing = first if first < 1 else last
            raise ValueError(f"There is no number {missing}. Choose from 1 to {count}.")
        positions += range(first - 1, last)
    return positions


def _pick_by_number(names: Sequence[str]) -> list[int]:
    """List the names with numbers, ask which ones to open, and return the chosen positions.

    An answer that cannot be used is explained and asked for again, so that a typing mistake
    does not end the program after the entries have been recorded.
    """
    width = len(str(len(names)))
    for number, name in enumerate(names, start=1):
        print(f"{number:>{width}}  {name}", file=sys.stderr)
    print("Enter numbers such as 1,3-5, a for all, or q to cancel.", file=sys.stderr)
    while True:
        answer = _ask("Open>")
        if answer in {"", "q", "quit"}:
            return []
        if answer in {"a", "all"}:
            return list(range(len(names)))
        try:
            return _positions(answer, len(names))
        except ValueError as error:
            print(error, file=sys.stderr)


def select_entries(entries: Sequence[Entry], *, with_range: bool) -> list[Entry]:
    """Let the user pick entries interactively.

    A multi-select `fzf` picker is used when `fzf` is installed; cancelling it with Esc or
    Ctrl-C selects nothing. Otherwise the entries are listed with numbers, and the user types
    the numbers and ranges to open, "a" for all, or "q" for none.

    Args:
        entries: The entries to choose from; they must share one kind.
        with_range: Whether picker gains name their range.

    Returns:
        The chosen entries in their original order; empty when nothing was chosen.

    Raises:
        TrendingError: If `fzf` fails or the typed answer cannot be read.
    """
    fzf = shutil.which("fzf")
    if fzf:
        chosen = _pick_with_fzf(fzf, picker_labels(entries, with_range=with_range))
    else:
        _check_kind(entries)
        chosen = _pick_by_number([entry.identifier for entry in entries])
    return [entries[position] for position in sorted(set(chosen))]


def open_entries(entries: Sequence[Entry]) -> None:
    """Open each entry's page in a new browser tab, printing its URL to stdout first.

    More than `MANY_PAGES` are opened only after a confirmation. A page for which no browser
    could be started is reported on stderr.
    """
    if len(entries) > MANY_PAGES:
        answer = _ask(f"Open {len(entries)} pages in your browser? [y/N]")
        if answer not in {"y", "yes"}:
            print("Nothing was opened.", file=sys.stderr)
            return
    for entry in entries:
        print(f"Opening {entry.url}")
        try:
            with system_library_path():
                opened = webbrowser.open_new_tab(entry.url)
        except (OSError, webbrowser.Error):
            opened = False
        if not opened:
            print(f"trending-new: no browser could be opened for {entry.url}", file=sys.stderr)
