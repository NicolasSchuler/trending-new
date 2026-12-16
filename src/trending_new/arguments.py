"""Command grammar, help text, and conversion to typed commands."""

import argparse
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from trending_new import PROJECT_URL, __version__, motion
from trending_new.application import FetchFilters, FetchRequest, plan_fetch
from trending_new.models import MAX_SQLITE_INTEGER, RANGES, SOURCE_GROUPS, Kind

PROGRAM = "trending-new"
FETCH_COMMANDS = ("all", *RANGES)
COMMANDS = (*FETCH_COMMANDS, "history", "forget")


@dataclass(frozen=True)
class FetchCommand:
    """The operation to perform and how to present the new entries."""

    request: FetchRequest
    as_json: bool
    open_entries: bool


@dataclass(frozen=True)
class HistoryCommand:
    """The history query and presentation choices."""

    kind: Kind
    limit: int
    languages: tuple[str, ...]
    search: str | None
    as_json: bool
    open_entries: bool


@dataclass(frozen=True)
class ForgetCommand:
    """Names to remove from one kind of history."""

    kind: Kind
    identifiers: tuple[str, ...]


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
    if number > MAX_SQLITE_INTEGER:
        raise argparse.ArgumentTypeError(f"must be at most {MAX_SQLITE_INTEGER}")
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
        takes_value: Whether this option consumes one value. Switches store True.
        settings: Further keyword arguments for `ArgumentParser.add_argument`.
    """

    flag: str
    help: Mapping[CommandGroup, str]
    settings: Mapping[str, Any] = field(default_factory=dict)
    takes_value: bool = True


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
        "--source",
        {"fetch": "only check this source: github or bestgithubrepos; repeat to combine"},
        {"action": "append", "metavar": "NAME", "choices": SOURCE_GROUPS},
    ),
    _Option(
        "--developers",
        {
            "fetch": "check Trending Developers instead of repositories",
            "history": "list developers instead of repositories",
            "forget": "the identifiers are developer logins",
        },
        takes_value=False,
    ),
    _Option(
        "--peek",
        {"fetch": "show new entries without recording them, so they stay new"},
        takes_value=False,
    ),
    _Option(
        "--open",
        {
            "fetch": "afterwards, pick entries to open in the browser",
            "history": "afterwards, pick entries to open in the browser",
        },
        takes_value=False,
    ),
    _Option(
        "--json",
        {
            "fetch": f"{_JSON_HELP}; entries are still recorded unless --peek",
            "history": f"{_JSON_HELP}; --limit applies too",
        },
        takes_value=False,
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
Show trending repositories or developers from GitHub Trending and Best GitHub Repos
that have not been shown before.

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

_GUIDE_REF = f"v{__version__}"
"""Use the published guide during development and f"v{__version__}" for a dated release."""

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
  {PROJECT_URL}/blob/{_GUIDE_REF}/docs/guide.md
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
            settings = option.settings if option.takes_value else {"action": "store_true"}
            parser.add_argument(option.flag, help=option.help[group], **settings)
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


def _build_fetch_command(
    parser: argparse.ArgumentParser,
    command: str,
    kind: Kind,
    languages: tuple[str, ...],
    arguments: argparse.Namespace,
) -> FetchCommand:
    """Validate fetch-only option combinations and plan the requested pages."""
    if arguments.developers and arguments.spoken_language:
        parser.error("--spoken-language cannot be used with --developers")
    sources = tuple(arguments.source or SOURCE_GROUPS)
    if arguments.spoken_language and "github" not in sources:
        parser.error("--spoken-language cannot be used with --source bestgithubrepos")
    if kind == "developer" and "github" not in sources and command == "daily":
        parser.error("daily developers are only available with --source github")
    request = plan_fetch(
        kind,
        [period for period in RANGES if command in ("all", period)],
        FetchFilters(languages, arguments.spoken_language),
        sources,
        record=not arguments.peek,
    )
    return FetchCommand(request, as_json=arguments.json, open_entries=arguments.open)


def parse_arguments(argv: Sequence[str]) -> FetchCommand | HistoryCommand | ForgetCommand:
    """Parse the command line.

    Options and positional arguments may be mixed, as in `forget --developers alice`.
    Invalid input ends the process through argparse: the usage and the error are printed to
    stderr and the exit status is 2.

    Args:
        argv: The arguments after the program name.

    Returns:
        A validated command. Argparse namespaces stay inside this module.
    """
    command, rest = split_command(argv)
    group = _group_of(command)
    parser = build_parser(command)
    _reject_misplaced_options(parser, group, rest)
    # Older argparse versions lose a leading "--" between the two passes of
    # intermixed parsing. Only forget can have identifiers mixed with options.
    before_terminator = rest[: rest.index("--")] if "--" in rest else rest
    if group == "forget" and any(not word.startswith("-") for word in before_terminator):
        arguments, unknown = parser.parse_known_intermixed_args(rest)
    else:
        arguments, unknown = parser.parse_known_args(rest)
    if unknown:
        word = unknown[0]
        if word.startswith("-"):
            parser.error(f"unrecognized option: {word}")
        if len(rest) < len(argv):
            # A command word was found, so this one is surplus rather than misspelled.
            parser.error(f'unexpected argument "{word}" (the command is "{command}")')
        parser.error(f'unknown command "{word}"; choose {_any_of(COMMANDS)}')
    kind: Kind = "developer" if arguments.developers else "repository"
    if group == "forget":
        return ForgetCommand(kind, tuple(arguments.identifiers))
    if arguments.json and arguments.open:
        parser.error("--json cannot be combined with --open")
    languages = tuple(arguments.language or ())
    if arguments.developers and languages:
        parser.error("--language cannot be used with --developers")
    if group == "history":
        return HistoryCommand(
            kind,
            arguments.limit,
            languages,
            arguments.search,
            as_json=arguments.json,
            open_entries=arguments.open,
        )
    return _build_fetch_command(parser, command, kind, languages, arguments)
