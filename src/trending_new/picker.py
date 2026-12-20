"""Choosing entries interactively and opening them in the browser."""

import os
import shutil
import subprocess
import sys
import webbrowser
from collections.abc import Generator, Iterable, Sequence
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


def _pick_by_number(names: Sequence[str]) -> list[int]:
    """List the names with numbers, ask which ones to open, and return the chosen positions.

    The list and the prompt go to stderr, so that stdout carries results only and the prompt
    stays visible when stdout is redirected. "a" chooses everything; an empty answer or end
    of input chooses nothing. Numbers outside the list are ignored.

    Raises:
        TrendingError: If the answer cannot be read or understood.
    """
    width = len(str(len(names)))
    for number, name in enumerate(names, start=1):
        print(f"{number:>{width}}  {name}", file=sys.stderr)
    print(
        "Enter numbers separated by commas, 'a' for all, or press Enter to cancel.",
        file=sys.stderr,
    )
    print("Open> ", end="", file=sys.stderr, flush=True)
    try:
        line = sys.stdin.readline()
    except OSError as error:
        raise TrendingError("Could not read the selection from the terminal.") from error
    if not line:  # end of input
        print(file=sys.stderr)
        return []
    answer = line.strip().casefold()
    if answer == "a":
        return list(range(len(names)))
    try:
        numbers = {int(value) for value in answer.replace(",", " ").split()}
    except ValueError as error:
        raise TrendingError("Enter numbers separated by commas, for example 1,3.") from error
    return [number - 1 for number in numbers]


def select_entries(entries: Sequence[Entry], *, with_range: bool) -> list[Entry]:
    """Let the user pick entries interactively.

    A multi-select `fzf` picker is used when `fzf` is installed; cancelling it with Esc or
    Ctrl-C selects nothing. Otherwise the entries are listed with numbers and the user types
    the ones to open.

    Args:
        entries: The entries to choose from; they must share one kind.
        with_range: Whether picker gains name their range.

    Returns:
        The chosen entries in their original order; empty when nothing was chosen.

    Raises:
        TrendingError: If `fzf` fails or the typed answer cannot be understood.
    """
    fzf = shutil.which("fzf")
    if fzf:
        chosen = _pick_with_fzf(fzf, picker_labels(entries, with_range=with_range))
    else:
        _check_kind(entries)
        chosen = _pick_by_number([entry.identifier for entry in entries])
    return [entries[position] for position in sorted(set(chosen)) if 0 <= position < len(entries)]


def open_entries(entries: Iterable[Entry]) -> None:
    """Open each entry's page in a new browser tab, printing its URL to stdout first.

    A page for which no browser could be started is reported on stderr.
    """
    for entry in entries:
        print(f"Opening {entry.url}")
        try:
            with system_library_path():
                opened = webbrowser.open_new_tab(entry.url)
        except (OSError, webbrowser.Error):
            opened = False
        if not opened:
            print(f"trending-new: no browser could be opened for {entry.url}", file=sys.stderr)
