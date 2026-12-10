"""The command line: parsing arguments and running the commands."""

import argparse
import contextlib
import os
import sqlite3
import sys
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from trending_new import PROJECT_URL, __version__, fetch, motion, picker, render, store
from trending_new.errors import TrendingError
from trending_new.models import RANGES, Entry, Kind, Page, TimeRange

PROGRAM = "trending-new"
FETCH_COMMANDS = ("all", *RANGES)
COMMANDS = (*FETCH_COMMANDS, "history", "forget")

EXIT_FAILURE = 1
EXIT_INTERRUPTED = 130
"""Exit status after Ctrl-C: 128 plus the number of the interrupt signal, as shells report it."""

CommandGroup = Literal["fetch", "history", "forget"]
"""Commands that share one set of options; the four fetch commands form one group."""

_GROUP_COMMANDS: dict[CommandGroup, tuple[str, ...]] = {
    "fetch": FETCH_COMMANDS,
    "history": ("history",),
    "forget": ("forget",),
}


def _positive_int(value: str) -> int:
    """Convert an option value to a whole number above zero, for argparse."""
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{value!r} is not a whole number") from None
    if number < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return number


def _filter_value(value: str) -> str:
    """Accept the value of a filter option unless it is blank, for argparse.

    A blank value, for example from an unset shell variable, would otherwise select
    everything without saying so.
    """
    if not value.strip():
        raise argparse.ArgumentTypeError("must not be empty")
    return value


@dataclass(frozen=True)
class _Option:
    """A command-line option and the commands that accept it.

    Attributes:
        flag: The long option name.
        help: The help text for each command group that accepts the option.
        settings: Further keyword arguments for `ArgumentParser.add_argument`.
    """

    flag: str
    help: Mapping[CommandGroup, str]
    settings: Mapping[str, Any] = field(default_factory=dict)

    @property
    def takes_value(self) -> bool:
        """Whether the option is followed by a value rather than being a switch."""
        return self.settings.get("action") != "store_true"


_JSON_HELP = "print a JSON array instead of the listing"

_OPTIONS = (
    _Option(
        "--language",
        {
            "fetch": "only repositories in this language, e.g. python or rust; repeat to combine",
            "history": (
                "only entries in this language, ignoring case; spaces match hyphens;"
                " repeat to combine"
            ),
        },
        {"action": "append", "metavar": "NAME", "type": _filter_value},
    ),
    _Option(
        "--spoken-language",
        {"fetch": "only repositories described in this spoken language, e.g. en or zh"},
        {"metavar": "CODE", "type": _filter_value},
    ),
    _Option(
        "--developers",
        {
            "fetch": "check Trending Developers instead of repositories",
            "history": "list developers instead of repositories",
            "forget": "the identifiers are developer logins",
        },
        {"action": "store_true"},
    ),
    _Option(
        "--peek",
        {"fetch": "show new entries without recording them, so they stay new"},
        {"action": "store_true"},
    ),
    _Option(
        "--open",
        {
            "fetch": "afterwards, pick entries to open in the browser",
            "history": "afterwards, pick entries to open in the browser",
        },
        {"action": "store_true"},
    ),
    _Option(
        "--json",
        {
            "fetch": f"{_JSON_HELP}; entries are still recorded unless --peek",
            "history": f"{_JSON_HELP}; --limit applies too",
        },
        {"action": "store_true"},
    ),
    _Option(
        "--search",
        {"history": "only entries whose name or description contains TEXT, ignoring case"},
        {"metavar": "TEXT"},
    ),
    _Option(
        "--limit",
        {"history": "show at most N entries (default: %(default)s)"},
        {"metavar": "N", "type": _positive_int, "default": 50},
    ),
)

_FETCH_USAGE = f"""{PROGRAM} [all | daily | weekly | monthly] [options]
       {PROGRAM} history [options]
       {PROGRAM} forget IDENTIFIER [IDENTIFIER ...]"""

_DESCRIPTIONS: dict[CommandGroup, str] = {
    "fetch": f"""\
Show GitHub Trending repositories or developers that have not been shown before.

commands:
  all                      check the daily, weekly, and monthly lists (the default)
  daily, weekly, monthly   check one list
  history                  list what was shown before; see `{PROGRAM} history --help`
  forget                   make entries new again; see `{PROGRAM} forget --help`""",
    "history": """\
List the entries that were shown before, newest first, grouped by day. Stars and gains
are the values recorded when an entry was first shown, not current ones.""",
    "forget": """\
Remove entries from the history so that they are shown again when they next trend.""",
}

_EPILOGS: dict[CommandGroup, str] = {
    "fetch": f"""\
examples:
  {PROGRAM}                                 everything you have not been shown yet
  {PROGRAM} daily --language python --open  new Python repositories; pick some to open
  {PROGRAM} --peek --json                   look without recording, as JSON
  {PROGRAM} history --search agent          find something that was shown earlier
  {PROGRAM} forget owner/repo               make a repository new again

environment:
  {motion.MOTION_VARIABLE}   "off" hides the progress line; "reveal" also eases results in
  NO_COLOR              any non-empty value turns colour off
  XDG_DATA_HOME         base directory for the history (default: ~/.local/share)

documentation and bug reports:
  {PROJECT_URL}/blob/v{__version__}/docs/guide.md
  {PROJECT_URL}/issues""",
    "history": f"""\
examples:
  {PROGRAM} history --limit 10
  {PROGRAM} history --language python --search agent
  {PROGRAM} history --developers --open""",
    "forget": f"""\
examples:
  {PROGRAM} forget owner/repo other/repo
  {PROGRAM} forget --developers some-login""",
}


def _group_of(command: str) -> CommandGroup:
    """Return the group whose options the command accepts."""
    if command == "history":
        return "history"
    if command == "forget":
        return "forget"
    return "fetch"


def split_command(argv: Sequence[str]) -> tuple[str, list[str]]:
    """Separate the command word from the other arguments.

    The command may stand anywhere, as in `--developers history`: the first argument that
    names a command and is not the value of an option is taken. Later command names are
    left in place, so `forget --developers daily` forgets the login "daily".

    Args:
        argv: The arguments after the program name.

    Returns:
        The command, "all" when none is given, and the remaining arguments in order.
    """
    value_flags = [option.flag for option in _OPTIONS if option.takes_value]
    is_value = False
    for position, argument in enumerate(argv):
        if argument == "--":
            break
        if is_value:
            is_value = False
        elif argument.startswith("--"):
            # An abbreviated or full option written without "=" takes the next argument.
            is_value = "=" not in argument and any(
                flag.startswith(argument) for flag in value_flags
            )
        elif argument in COMMANDS:
            return argument, [*argv[:position], *argv[position + 1 :]]
    return "all", list(argv)


def build_parser(command: str) -> argparse.ArgumentParser:
    """Create the argument parser for a command, with only the options that apply to it.

    The fetch commands share one parser whose help also serves as the overview of all
    commands; `history` and `forget` each have their own, so `history --help` shows only
    what `history` understands.

    Args:
        command: One of `COMMANDS`.

    Returns:
        A parser for the arguments that follow the command word.
    """
    group = _group_of(command)
    parser = argparse.ArgumentParser(
        prog=PROGRAM if group == "fetch" else f"{PROGRAM} {command}",
        usage=_FETCH_USAGE if group == "fetch" else None,
        description=_DESCRIPTIONS[group],
        epilog=_EPILOGS[group],
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=f"{PROGRAM} {__version__}")
    if group == "forget":
        parser.add_argument(
            "identifiers",
            nargs="+",
            metavar="IDENTIFIER",
            help="owner/repo, or a developer login with --developers",
        )
    for option in _OPTIONS:
        if group in option.help:
            parser.add_argument(option.flag, help=option.help[group], **option.settings)
    return parser


def _any_of(names: Sequence[str]) -> str:
    """Join names as an English alternative: "a", "a or b", or "a, b, or c"."""
    if len(names) <= 2:  # noqa: PLR2004 - two names need no comma
        return " or ".join(names)
    return f"{', '.join(names[:-1])}, or {names[-1]}"


def _reject_misplaced_options(
    parser: argparse.ArgumentParser, group: CommandGroup, arguments: Sequence[str]
) -> None:
    """Fail with a usage error that says where an option of another command belongs.

    Without this, argparse would only call the option unrecognized.
    """
    for argument in arguments:
        if argument == "--":
            break
        if not argument.startswith("--"):
            continue
        name = argument.split("=", 1)[0]
        matches = [option for option in _OPTIONS if option.flag.startswith(name)]
        if len(matches) == 1 and group not in matches[0].help:
            commands = [
                command for accepting in matches[0].help for command in _GROUP_COMMANDS[accepting]
            ]
            parser.error(f"{matches[0].flag} can only be used with {_any_of(commands)}")


def parse_arguments(argv: Sequence[str]) -> tuple[str, argparse.Namespace]:
    """Parse the command line.

    Options and positional arguments may be mixed, as in `forget --developers alice`.
    Invalid input ends the process through argparse: the usage and the error are printed to
    stderr and the exit status is 2.

    Args:
        argv: The arguments after the program name.

    Returns:
        The command and its parsed options.
    """
    command, rest = split_command(argv)
    group = _group_of(command)
    parser = build_parser(command)
    _reject_misplaced_options(parser, group, rest)
    arguments, unknown = parser.parse_known_intermixed_args(rest)
    if unknown:
        word = unknown[0]
        if word.startswith("-"):
            parser.error(f"unrecognized option: {word}")
        if len(rest) < len(argv):
            # A command word was found, so this one is surplus rather than misspelled.
            parser.error(f'unexpected argument "{word}" (the command is "{command}")')
        parser.error(f'unknown command "{word}"; choose {_any_of(COMMANDS)}')
    if group != "forget":
        if arguments.json and arguments.open:
            parser.error("--json cannot be combined with --open")
        for flag in ("--language", "--spoken-language"):
            given = getattr(arguments, flag.removeprefix("--").replace("-", "_"), None)
            if arguments.developers and given:
                parser.error(f"{flag} cannot be used with --developers")
    return command, arguments


def unseen_batches(
    fetched: Mapping[Page, Sequence[Entry]], seen: Collection[tuple[str, str]]
) -> list[tuple[Page, list[Entry]]]:
    """Return, page by page, the entries that are new.

    An entry is new when it is neither recorded as seen nor listed by an earlier page of the
    same run, so a repository that trends daily and weekly appears under daily only. Names
    are compared without regard to case, as GitHub does.

    Args:
        fetched: The entries each page lists, in display order.
        seen: The `store.entry_key` of every recorded entry.

    Returns:
        The pages that have new entries, each with those entries in page order.
    """
    known = set(seen)
    batches: list[tuple[Page, list[Entry]]] = []
    for page, entries in fetched.items():
        new_entries: list[Entry] = []
        for entry in entries:
            key = store.entry_key(entry)
            if key not in known:
                known.add(key)
                new_entries.append(entry)
        if new_entries:
            batches.append((page, new_entries))
    return batches


def _write_json(entries: Sequence[Entry]) -> None:
    """Write entries to stdout as JSON and flush, so a closed pipe fails here, not at exit."""
    sys.stdout.write(render.json_text(entries) + "\n")
    sys.stdout.flush()


def _show_unseen(
    database: sqlite3.Connection,
    fetched: Mapping[Page, Sequence[Entry]],
    *,
    as_json: bool,
    record: bool,
    reveal: bool,
) -> list[Entry]:
    """Show the fetched entries that were not shown before, and record them as seen.

    Looking up, recording, and showing share one write transaction, which is committed only
    after the output was written. Entries are therefore recorded exactly when they were
    shown: a state file that cannot be written fails before anything is shown, a failure or
    an interrupt while printing records nothing, and two runs at the same time cannot both
    show the same entry.

    Args:
        database: The state database, with no transaction in progress.
        fetched: The entries each page lists, in display order; at least one page.
        as_json: Whether to print one JSON array instead of the listing.
        record: Whether to record what is shown. When false, no write lock is taken.
        reveal: Whether a listing may ease in line by line.

    Returns:
        The entries that were shown.
    """
    transaction = store.immediate_transaction(database) if record else contextlib.nullcontext()
    with transaction:
        batches = unseen_batches(fetched, store.seen_keys(database))
        new_entries = [entry for _, entries in batches for entry in entries]
        if record:
            store.record_seen(database, new_entries)
        if as_json:
            _write_json(new_entries)
        elif batches:
            motion.print_result(render.make_console(), render.fetched_view(batches), reveal=reveal)
        else:
            pages = list(fetched)
            checked = {store.entry_key(entry) for entries in fetched.values() for entry in entries}
            last_new = store.latest_first_seen(database, pages[0].kind)
            render.make_console().print(render.nothing_new_line(pages, len(checked), last_new))
    return new_entries


def _distinct_languages(languages: Sequence[str] | None) -> list[str | None]:
    """Return the requested languages without repeats, or `[None]` for no language filter.

    Two spellings of one language, such as "Python" and "python", count as a repeat; the
    first spelling is kept.
    """
    distinct: dict[str | None, str] = {}
    for language in languages or ():
        distinct.setdefault(store.normalize_language(language), language)
    return [*distinct.values()] if distinct else [None]


def _require_terminal_for_open(arguments: argparse.Namespace) -> None:
    """Fail before any work is done when `--open` could not ask the user anything."""
    if arguments.open and (sys.stdin is None or not sys.stdin.isatty()):
        raise TrendingError("--open needs an interactive terminal.")


def _kind(arguments: argparse.Namespace) -> Kind:
    """Return the kind of entry the options select."""
    return "developer" if arguments.developers else "repository"


def run_fetch(command: str, arguments: argparse.Namespace) -> int:
    """Fetch the requested Trending pages, show what is new, and record it as seen.

    "all" means the daily, weekly, and monthly ranges; each range is fetched once per
    `--language`. All pages are fetched before anything is shown, so a failed request shows
    and records nothing. `--peek` skips the recording, `--json` prints one array instead of
    the listing, and `--open` afterwards lets the user pick new entries to open.

    Args:
        command: One of `FETCH_COMMANDS`.
        arguments: The parsed options of the fetch commands.

    Returns:
        The exit status, 0.

    Raises:
        TrendingError: If `--open` has no terminal to ask on, or a page or the state database
            cannot be used.
    """
    _require_terminal_for_open(arguments)
    ranges: list[TimeRange] = [
        time_range for time_range in RANGES if command in ("all", time_range)
    ]
    pages = [
        Page(_kind(arguments), time_range, language, arguments.spoken_language)
        for time_range in ranges
        for language in _distinct_languages(arguments.language)
    ]
    setting = motion.motion_setting()
    error_console = render.make_console(stderr=True)
    # Machine-readable runs stay free of terminal control sequences on both streams.
    animate = not arguments.json and setting != "off" and motion.is_interactive(error_console)
    with contextlib.closing(store.connect_database()) as database:
        with motion.FetchProgress(error_console, pages, animate=animate) as progress:
            fetched = fetch.fetch_pages(
                pages, on_done=progress.page_done, on_retry=progress.retrying
            )
        new_entries = _show_unseen(
            database,
            fetched,
            as_json=arguments.json,
            record=not arguments.peek,
            reveal=setting == "reveal",
        )
    if arguments.open and new_entries:
        picker.open_entries(picker.select_entries(new_entries, with_range=len(ranges) > 1))
    return 0


def run_history(arguments: argparse.Namespace) -> int:
    """List recorded entries, newest first, and optionally let the user reopen some.

    Args:
        arguments: The parsed options of the `history` command.

    Returns:
        The exit status, 0.

    Raises:
        TrendingError: If `--open` has no terminal to ask on, or the state database cannot
            be used.
    """
    _require_terminal_for_open(arguments)
    kind = _kind(arguments)
    with contextlib.closing(store.connect_database()) as database:
        entries, total = store.load_history(
            database,
            kind,
            limit=arguments.limit,
            languages=arguments.language or (),
            search=arguments.search,
        )
    if arguments.json:
        _write_json(entries)
        return 0
    if not entries:
        filtered = arguments.language or arguments.search
        print(
            f"No {kind} entries match the filters."
            if filtered
            else f"No {kind} entries have been recorded yet."
        )
        return 0
    render.make_console().print(render.history_view(kind, entries, total))
    if arguments.open:
        picker.open_entries(picker.select_entries(entries, with_range=True))
    return 0


def run_forget(arguments: argparse.Namespace) -> int:
    """Remove entries from the history so that they are shown again.

    Removed identifiers are reported on stdout and unknown ones on stderr.

    Args:
        arguments: The parsed options of the `forget` command.

    Returns:
        The exit status: 0, or 1 when an identifier was not in the history. Those that were
        found are removed either way.
    """
    kind = _kind(arguments)
    with contextlib.closing(store.connect_database()) as database:
        removed, missing = store.forget_entries(database, kind, arguments.identifiers)
    if removed:
        noun = "entry" if len(removed) == 1 else "entries"
        print(f"Forgot {len(removed)} {kind} {noun}: {', '.join(removed)}")
    if missing:
        print(f"{PROGRAM}: not found in {kind} history: {', '.join(missing)}", file=sys.stderr)
        return EXIT_FAILURE
    return 0


def run(argv: Sequence[str]) -> int:
    """Parse the arguments and run the command they name.

    Args:
        argv: The arguments after the program name.

    Returns:
        The exit status of the command.
    """
    command, arguments = parse_arguments(argv)
    if command == "forget":
        return run_forget(arguments)
    if command == "history":
        return run_history(arguments)
    return run_fetch(command, arguments)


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
    except BrokenPipeError:
        # Python flushes stdout once more at exit; point it at the null device so that the
        # flush cannot fail again and print a second error.
        with contextlib.suppress(OSError, ValueError):
            os.dup2(os.open(os.devnull, os.O_WRONLY), stdout.fileno())
        status = EXIT_FAILURE
    sys.exit(status)
