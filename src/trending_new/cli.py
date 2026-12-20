"""Compose command operations with the terminal, browser, and process environment."""

import contextlib
import os
import sqlite3
import sys
from collections.abc import Sequence
from pathlib import Path

from trending_new import application, motion, picker, render, store
from trending_new.arguments import (
    PROGRAM,
    FetchCommand,
    ForgetCommand,
    HistoryCommand,
    parse_arguments,
)
from trending_new.errors import TrendingError
from trending_new.models import Entry

EXIT_FAILURE = 1
EXIT_INTERRUPTED = 130
"""Exit status after Ctrl-C: 128 plus the number of the interrupt signal, as shells report it."""


def _write_json(entries: Sequence[Entry]) -> None:
    """Write entries to stdout as JSON and flush, so a closed pipe fails here, not at exit."""
    sys.stdout.write(render.json_text(entries) + "\n")
    sys.stdout.flush()


def _write_result(result: application.FetchResult, *, as_json: bool, reveal: bool) -> None:
    """Finish writing the entire result before returning to the recording operation."""
    if as_json:
        _write_json(result.entries)
        return
    console = render.make_console()
    if result.batches:
        view = render.fetched_view(
            result.batches, also_listed=result.also_listed, withheld=result.withheld
        )
        motion.print_result(console, view, reveal=reveal)
    else:
        console.print(render.nothing_new_line(result.pages, result.checked, result.last_new))
    console.file.flush()


def _run_fetch(command: FetchCommand) -> int:
    """Fetch before taking a write lock, then offer the delivered entries to the picker."""
    # Local commands need neither the HTTP client nor the HTML parser.
    from trending_new import fetch  # noqa: PLC0415

    request = command.request
    setting = motion.motion_setting()
    error_console = render.make_console(stderr=True)
    animate = not command.as_json and setting != "off" and motion.is_interactive(error_console)

    def write(result: application.FetchResult) -> None:
        _write_result(result, as_json=command.as_json, reveal=setting == "reveal")

    connection = (
        contextlib.closing(store.connect_database()) if request.record else store.peek_database()
    )
    with connection as database:
        with motion.FetchProgress(error_console, request.pages, animate=animate) as progress:
            fetched = fetch.fetch_pages(
                request.pages, on_done=progress.page_done, on_retry=progress.retrying
            )
        result = application.show_new_entries(database, request, fetched, write)
    if command.as_json and result.withheld:
        # The listing says this in its summary; an array cannot.
        print(
            f"{result.withheld} more new {render.kind_noun(request.kind, result.withheld)} "
            "not shown because of --limit.",
            file=sys.stderr,
        )
    if command.open_entries and result.batches:
        multiple_ranges = len({page.time_range for page in request.pages}) > 1
        picker.open_entries(picker.select_entries(result.entries, with_range=multiple_ranges))
    return 0


def _run_history(command: HistoryCommand) -> int:
    """Read one consistent page, then render or reopen its entries with the database closed."""
    if command.as_json:
        with contextlib.closing(store.connect_database()) as database:
            entries = store.load_history_entries(
                database,
                command.kind,
                limit=command.limit,
                languages=command.languages,
                search=command.search,
            )
        _write_json(entries)
        return 0

    with contextlib.closing(store.connect_database()) as database:
        history = store.load_history(
            database,
            command.kind,
            limit=command.limit,
            languages=command.languages,
            search=command.search,
        )
    if not history.entries:
        print(
            f"No {command.kind} entries match the filters."
            if command.languages or command.search
            else f"No {command.kind} entries have been recorded yet."
        )
    else:
        render.make_console().print(
            render.history_view(command.kind, history.entries, history.total)
        )
        if command.open_entries:
            picker.open_entries(picker.select_entries(history.entries, with_range=True))
    return 0


def _run_forget(command: ForgetCommand) -> int:
    """Report removals on stdout and missing names on stderr, including partial success."""
    with contextlib.closing(store.connect_database()) as database:
        result = store.forget_entries(database, command.kind, command.identifiers)
    if result.removed:
        count = len(result.removed)
        noun = "entry" if count == 1 else "entries"
        print(f"Forgot {count} {command.kind} {noun}: {', '.join(result.removed)}")
    if result.missing:
        return _fail(f"not found in {command.kind} history: {', '.join(result.missing)}")
    return 0


def run(argv: Sequence[str]) -> int:
    """Parse and dispatch one command, rejecting an unusable picker before any work."""
    command = parse_arguments(argv)
    if isinstance(command, ForgetCommand):
        return _run_forget(command)
    if command.open_entries and (sys.stdin is None or not sys.stdin.isatty()):
        raise TrendingError("--open needs an interactive terminal.")
    if isinstance(command, HistoryCommand):
        return _run_history(command)
    return _run_fetch(command)


def _fail(message: str) -> int:
    """Print a one-line error to stderr and return the failure status."""
    print(f"{PROGRAM}: {message}", file=sys.stderr)
    return EXIT_FAILURE


def _run_reporting_failures(argv: Sequence[str]) -> int:
    """Run the command line and turn each expected failure into one line on stderr.

    Returns:
        The exit status: that of the command, 1 after a reported failure, or 130 after Ctrl-C,
        which is not reported.
    """
    try:
        return run(argv)
    except TrendingError as error:
        return _fail(str(error))
    except sqlite3.Error as error:
        return _fail(store.database_error_message(error))
    except UnicodeEncodeError as error:
        return _fail(
            f"The output could not be written because {error.encoding} cannot represent it. "
            "Use a UTF-8 locale such as en_US.UTF-8."
        )
    except KeyboardInterrupt:
        return EXIT_INTERRUPTED


def main(argv: Sequence[str] | None = None) -> None:
    """Run the command-line tool and exit with its status.

    Expected failures end with one line on stderr instead of a traceback: problems with the
    network, GitHub's pages, the state database, a closed standard output, or an output
    encoding that cannot represent the text give status 1, Ctrl-C gives 130 without a message,
    and a reader that closed the output pipe gives 1 without a message. Usage errors give 2
    through argparse.

    Args:
        argv: The arguments after the program name; `sys.argv[1:]` when None.
    """
    stdout = sys.stdout
    if stdout is None:
        # Python leaves the stream out when its descriptor was closed. Printing would then
        # do nothing, and a fetch would record entries that were never shown.
        sys.exit(_fail("Standard output is closed, so results cannot be shown."))
    try:
        status = _run_reporting_failures(sys.argv[1:] if argv is None else argv)
        # Flushed here rather than at exit, where a reader that went away could no longer be
        # handled quietly.
        stdout.flush()
    except OSError as error:
        # Python flushes stdout once more at exit; point it at the null device so that the
        # flush cannot fail again and print a second error.
        with contextlib.suppress(OSError, ValueError):
            descriptor = stdout.fileno()
            with Path(os.devnull).open("wb") as sink:
                os.dup2(sink.fileno(), descriptor)
        if not isinstance(error, BrokenPipeError):
            _fail(f"Could not write standard output ({error.strerror or type(error).__name__}).")
        status = EXIT_FAILURE
    sys.exit(status)
