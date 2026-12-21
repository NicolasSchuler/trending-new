"""Compose command operations with the terminal, browser, and process environment."""

import contextlib
import io
import os
import sqlite3
import sys
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from functools import singledispatch
from pathlib import Path

from trending_new import application, completion, motion, picker, render, store
from trending_new.arguments import (
    PROGRAM,
    SOURCE_CHOICES,
    Command,
    CompletionCommand,
    FetchCommand,
    ForgetCommand,
    ForgetLastRunCommand,
    HistoryCommand,
    parse_arguments,
)
from trending_new.errors import TrendingError
from trending_new.formatting import join_words
from trending_new.models import Entry, EntryKey, FetchedPages, Page

EXIT_FAILURE = 1
EXIT_INTERRUPTED = 130
"""Exit status after Ctrl-C: 128 plus the number of the interrupt signal, as shells report it."""


def _report(message: str) -> None:
    """Print a one-line message about a problem to stderr."""
    print(f"{PROGRAM}: {message}", file=sys.stderr)


def _fail(message: str) -> int:
    """Report a problem and return the failure status."""
    _report(message)
    return EXIT_FAILURE


def _require_terminal() -> None:
    """Reject a picker that nobody could answer before doing any other work."""
    if sys.stdin is None or not sys.stdin.isatty():
        raise TrendingError("--open needs an interactive terminal.")


def _write_json(
    entries: Sequence[Entry], also_listed: Mapping[EntryKey, Sequence[Page]] | None = None
) -> None:
    """Write entries to stdout as JSON and flush, so a closed pipe fails here, not at exit."""
    sys.stdout.write(render.json_text(entries, also_listed=also_listed) + "\n")
    sys.stdout.flush()


def _write_result(
    result: application.FetchResult, *, recorded: bool, as_json: bool, reveal: bool
) -> None:
    """Finish writing the entire result before returning to the recording operation."""
    if as_json:
        _write_json(result.entries, result.also_listed)
        return
    console = render.make_console()
    if result.batches:
        view = render.fetched_view(
            result.batches,
            also_listed=result.also_listed,
            withheld=result.withheld,
            recorded=recorded,
            first_check=result.last_new is None,
        )
        motion.print_result(console, view, reveal=reveal)
    else:
        console.print(render.nothing_new_line(result.pages, result.checked, result.last_new))
    console.file.flush()


def _report_missing(requested: Sequence[Page], fetched: FetchedPages) -> None:
    """Say which pages are missing from the results, what that means, and what to do."""
    for line in render.failure_lines(requested, fetched.failed):
        _report(line)
    if not fetched.entries:
        return
    message = "Everything else was checked, and what is missing stays new."
    missing_sites = {page.site for page in requested} - {page.site for page in fetched.entries}
    others = [page for page in requested if page.site not in missing_sites]
    working = {page.source for page in others}
    choice = next((name for name, sources in SOURCE_CHOICES.items() if {*sources} == working), None)
    # Not every source has every list, and a list that is asked for by name needs one.
    covered = {page.time_range for page in others} == {page.time_range for page in requested}
    if missing_sites and choice and covered:
        without = join_words(sorted(missing_sites), "and")
        message += f" Use only --source {choice} to check without {without}."
    _report(message)


@singledispatch
def _run(command: Command) -> int:
    """Carry out one command and return its exit status."""
    raise NotImplementedError(f"There is no runner for {type(command).__name__}.")


@_run.register
def _run_fetch(command: FetchCommand) -> int:
    """Fetch before taking a write lock, then offer the delivered entries to the picker.

    Pages that could not be fetched are named after the results. They do not make the status
    a failure: the results are complete in themselves and already recorded, so a script that
    discards the output of a failed command would lose them.
    """
    if command.open_entries:
        _require_terminal()
    from trending_new import fetch  # noqa: PLC0415 - local commands need no HTTP client or parser

    request = command.request
    setting = motion.motion_setting()
    error_console = render.make_console(stderr=True)
    animate = not command.as_json and setting != "off" and motion.is_interactive(error_console)

    def write(result: application.FetchResult) -> None:
        _write_result(
            result,
            recorded=request.record,
            as_json=command.as_json,
            reveal=setting == "reveal",
        )

    connection = (
        contextlib.closing(store.connect_database()) if request.record else store.peek_database()
    )
    with connection as database:
        with motion.FetchProgress(error_console, request.pages, animate=animate) as progress:
            fetched = fetch.fetch_pages(
                request.pages, on_done=progress.page_done, on_retry=progress.retrying
            )
        if not fetched.entries:
            _report_missing(request.pages, fetched)
            return EXIT_FAILURE
        result = application.show_new_entries(database, request, fetched, write)
    if command.as_json and result.withheld:
        # The listing says this in its summary; an array cannot.
        print(
            f"{result.withheld} more new {render.kind_noun(request.kind, result.withheld)} "
            "not shown because of --limit.",
            file=sys.stderr,
        )
    if fetched.failed:
        _report_missing(request.pages, fetched)
    if command.open_entries and result.batches:
        multiple_ranges = len({page.time_range for page in request.pages}) > 1
        picker.open_entries(picker.select_entries(result.entries, with_range=multiple_ranges))
    return 0


@_run.register
def _run_history(command: HistoryCommand) -> int:
    """Read one consistent page, then render or reopen its entries with the database closed."""
    if command.open_entries:
        _require_terminal()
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


@_run.register
def _run_forget(command: ForgetCommand) -> int:
    """Report removals on stdout and missing names on stderr, including partial success."""
    with contextlib.closing(store.connect_database()) as database:
        result = store.forget_entries(database, command.kind, command.identifiers)
    if result.removed:
        count = render.plural(
            len(result.removed), f"{command.kind} entry", f"{command.kind} entries"
        )
        print(f"Forgot {count}: {', '.join(result.removed)}")
    if result.missing:
        return _fail(f"not found in {command.kind} history: {', '.join(result.missing)}")
    return 0


@_run.register
def _run_forget_last_run(command: ForgetLastRunCommand) -> int:
    """Report how much was undone and from when, naming only a few of the entries."""
    with contextlib.closing(store.connect_database()) as database:
        undone = store.forget_last_run(database, command.kind)
    if not undone.identifiers:
        return _fail(f"No {command.kind} entries are recorded, so there is no check to undo.")
    count = render.plural(
        len(undone.identifiers), f"{command.kind} entry", f"{command.kind} entries"
    )
    age = ""
    if undone.recorded_at is not None:
        age = f" recorded {render.relative_time(undone.recorded_at, datetime.now(UTC))}"
    names = join_words(undone.identifiers, "and", most=render.NAMED_AT_MOST)
    print(f"Forgot {count}{age}: {names}")
    return 0


@_run.register
def _run_completion(command: CompletionCommand) -> int:
    """Print the script for the shell to evaluate."""
    sys.stdout.write(completion.completion_script(command.shell))
    return 0


def run(argv: Sequence[str]) -> int:
    """Parse one command line, carry it out, and return its exit status."""
    return _run(parse_arguments(argv))


def _run_reporting_failures(argv: Sequence[str]) -> int:
    """Run the command line and turn an expected failure into one line on stderr.

    Returns:
        The exit status: that of the command, or 1 after a reported failure.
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


def _stems_from_interrupt(error: BaseException | None) -> bool:
    """Return whether an exception is a Ctrl-C or came up while one was on its way out.

    Python's own locks can answer an interrupt at the wrong moment with an error of theirs,
    for example while a thread starts.
    """
    while error is not None and not isinstance(error, KeyboardInterrupt):
        error = error.__context__
    return error is not None


def main(argv: Sequence[str] | None = None) -> None:
    """Run the command-line tool and exit with its status.

    Expected failures are explained on stderr instead of a traceback: problems with the state
    database, a closed standard output, an output encoding that cannot represent the text, or
    a check that got no page at all give status 1, Ctrl-C gives 130 without a message, and a
    reader that closed the output pipe gives 1 without a message. Usage errors give 2 through
    argparse. A check that got only some of its pages succeeds and names the missing ones.

    Args:
        argv: The arguments after the program name; `sys.argv[1:]` when None.
    """
    if sys.stderr is None:
        # Python leaves out a stream whose descriptor was closed. `print` would then write the
        # messages to stdout, among the results.
        sys.stderr = io.StringIO()
    stdout = sys.stdout
    if stdout is None:
        # Printing would do nothing, and a fetch would record entries that were never shown.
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
    except BaseException as error:
        if not _stems_from_interrupt(error):
            raise
        status = EXIT_INTERRUPTED
        # The progress line hides the cursor, and Ctrl-C can come before it is back. A new
        # console writes even if that of the line was interrupted in the middle of a write.
        console = render.make_console(stderr=True)
        if motion.is_interactive(console):
            console.show_cursor()
    sys.exit(status)
