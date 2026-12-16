"""Motion in the terminal: the progress line while fetching and the optional eased reveal."""

import math
import os
import threading
import time
from collections.abc import Callable, Collection, Mapping, Sequence
from types import TracebackType
from typing import Literal, Self

from rich.console import Console, RenderableType
from rich.live import Live
from rich.text import Text

from trending_new.models import Page, Retry

MOTION_VARIABLE = "TRENDING_NEW_MOTION"
"""Environment variable that turns motion off (`off`) or adds the eased reveal (`reveal`)."""

Motion = Literal["off", "progress", "reveal"]

SPINNER_FRAMES = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
FRAMES_PER_SECOND = 12.5
MAX_LISTED_PAGES = 4
"""Up to this many pages are named in the progress line; more are only counted."""

REVEAL_SECONDS = 0.15
REVEAL_MAX_LINES = 40
"""Output longer than this is printed at once: it scrolls, so easing it in only costs time."""


def motion_setting() -> Motion:
    """Read the motion preference from the `TRENDING_NEW_MOTION` environment variable.

    Returns:
        "off" for no animation, "reveal" for the progress line plus the eased reveal of new
        results, and "progress" (the progress line only) for any other value or none.
    """
    value = os.environ.get(MOTION_VARIABLE, "").strip().casefold()
    if value == "off":
        return "off"
    if value == "reveal":
        return "reveal"
    return "progress"


def is_interactive(console: Console) -> bool:
    """Return whether the console writes to a real terminal that can redraw a line.

    The stream itself is asked, so `FORCE_COLOR` does not turn a pipe or a file into a
    terminal here, and terminals that announce themselves as "dumb" are excluded.
    """
    try:
        return console.file.isatty() and not console.is_dumb_terminal
    except ValueError:  # the stream is closed
        return False


def progress_text(
    pages: Sequence[Page],
    done: Collection[Page],
    retry_at: Mapping[Page, float],
    now: float,
) -> Text:
    """Describe a running fetch on one line.

    A few pages are listed by name, each ticked once it has arrived and followed by a
    countdown while it waits to be requested again; more than `MAX_LISTED_PAGES` are counted
    instead.

    Args:
        pages: Every page being fetched, in display order.
        done: The pages that have arrived.
        retry_at: For pages whose request failed, the time at which it is repeated.
        now: The current time on the clock `retry_at` uses; it also picks the spinner frame.

    Returns:
        The line, cut off with an ellipsis rather than wrapped when it is too long.
    """
    frame = SPINNER_FRAMES[int(now * FRAMES_PER_SECOND) % len(SPINNER_FRAMES)]
    line = Text(no_wrap=True, overflow="ellipsis")
    line.append(f"{frame} ", style="cyan")
    sources = {page.source for page in pages}
    if sources <= {"github"}:
        label = "Checking GitHub Trending"
    elif "github" not in sources:
        label = "Checking Best GitHub Repos"
    else:
        label = "Checking Trending"
    line.append(label)
    countdowns = {
        page: math.ceil(due - now)
        for page, due in retry_at.items()
        if page not in done and due > now
    }
    if len(pages) > MAX_LISTED_PAGES:
        line.append(f"  {len(done)} of {len(pages)} pages", style="dim")
        if countdowns:
            line.append(f"  retrying in {min(countdowns.values())}s", style="yellow")
        return line
    for page in pages:
        line.append("  ")
        if page in done:
            line.append("✓ ", style="green")
            line.append(page.label)
            continue
        line.append(page.label, style="dim")
        if page in countdowns:
            line.append(f" (retrying in {countdowns[page]}s)", style="yellow")
    return line


def retry_note(retry: Retry) -> str:
    """Describe an upcoming retry in one plain line, for output that cannot redraw."""
    return (
        f"Retrying {retry.page.label} in {retry.delay:g}s "
        f"(attempt {retry.next_attempt} of {retry.max_attempts}): {retry.reason}."
    )


class FetchProgress:
    """Shows which pages have arrived while a fetch is running.

    When animated, the state is one line that redraws itself and disappears when the block
    ends, so results print on a clean screen. Otherwise nothing is drawn and each retry is
    announced with one plain line.

    Use it as a context manager around the fetch and pass `page_done` and `retrying` as the
    fetch callbacks.

    Args:
        console: The console to draw on; it should write to stderr so that stdout carries
            results only.
        pages: The pages being fetched, in display order.
        animate: Whether to draw the redrawing line. Enable it only on an interactive
            terminal.
    """

    def __init__(self, console: Console, pages: Sequence[Page], *, animate: bool) -> None:
        """Prepare the display without drawing anything yet."""
        self._console = console
        self._pages = list(dict.fromkeys(pages))
        self._done: set[Page] = set()
        self._retry_at: dict[Page, float] = {}
        self._lock = threading.Lock()
        self._live = (
            Live(
                console=console,
                get_renderable=self.line,
                refresh_per_second=FRAMES_PER_SECOND,
                transient=True,
                # Results go to stdout only after the line is gone, so stdout stays untouched.
                redirect_stdout=False,
            )
            if animate
            else None
        )

    def __enter__(self) -> Self:
        """Draw the line at once when animated, without waiting for the first refresh."""
        if self._live is not None:
            self._live.start(refresh=True)
        return self

    def __exit__(
        self,
        exception_type: type[BaseException] | None,
        exception: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Erase the line, also when the fetch failed or was interrupted."""
        if self._live is not None:
            self._live.stop()

    def page_done(self, page: Page) -> None:
        """Mark a page as fetched."""
        with self._lock:
            self._done.add(page)

    def retrying(self, retry: Retry) -> None:
        """Show that a failed request is about to be repeated. Safe to call from any thread."""
        if self._live is None:
            # A log line: it is not broken at the console width, which is a guess for a file.
            self._console.print(Text(retry_note(retry)), soft_wrap=True)
            return
        with self._lock:
            self._retry_at[retry.page] = time.monotonic() + retry.delay

    def line(self) -> Text:
        """Build the progress line for the current state. Safe to call from any thread."""
        with self._lock:
            done = set(self._done)
            retry_at = dict(self._retry_at)
        return progress_text(self._pages, done, retry_at, time.monotonic())


def reveal_offsets(count: int, duration: float) -> list[float]:
    """Return when each of `count` lines appears, in seconds after the first, easing out.

    Line `i` of `n` is due at `duration * (1 - (1 - i/n) ** (1/3))`, the inverse of a cubic
    ease-out: the first lines follow each other almost at once and the gaps widen toward the
    end, so the output settles instead of stopping abruptly.

    Args:
        count: The number of lines.
        duration: The time the curve spans; every line is due before it has passed.

    Returns:
        The offsets in ascending order, starting at zero.
    """
    return [duration * (1 - (1 - index / count) ** (1 / 3)) for index in range(count)]


def print_result(
    console: Console,
    renderable: RenderableType,
    *,
    reveal: bool,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    """Print a result, optionally letting its lines arrive on an ease-out curve.

    The reveal renders the result once and writes it line by line over `REVEAL_SECONDS`.
    It is skipped, and the result printed at once, when `reveal` is false, when the console
    is not an interactive terminal, or when the result has more than `REVEAL_MAX_LINES`
    lines.

    Args:
        console: The console to print to.
        renderable: What to print.
        reveal: Whether the reveal is wanted.
        sleep: Called with the seconds to wait between lines; replaceable in tests.
    """
    if not (reveal and is_interactive(console)):
        console.print(renderable)
        return
    with console.capture() as capture:
        console.print(renderable)
    lines = capture.get().splitlines(keepends=True)
    if len(lines) > REVEAL_MAX_LINES:
        console.file.write("".join(lines))
        console.file.flush()
        return
    started = time.monotonic()
    for line, offset in zip(lines, reveal_offsets(len(lines), REVEAL_SECONDS), strict=True):
        wait = started + offset - time.monotonic()
        if wait > 0:
            sleep(wait)
        console.file.write(line)
        console.file.flush()
