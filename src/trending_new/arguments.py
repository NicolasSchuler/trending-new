"""Command grammar, help text, and conversion to typed commands."""

import argparse
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from trending_new import PROJECT_URL, __version__, motion
from trending_new.application import FetchFilters, FetchRequest, plan_fetch
from trending_new.models import MAX_SQLITE_INTEGER, RANGES, Kind, Source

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

_SOURCE_CHOICES: dict[str, tuple[Source, ...]] = {
    "github": ("github",),
    "bestgithubrepos": ("bestgithubrepos-trending", "bestgithubrepos-picks"),
    "bestgithubrepos-trending": ("bestgithubrepos-trending",),
    "bestgithubrepos-picks": ("bestgithubrepos-picks",),
}
"""The names `--source` accepts and the sources each one stands for."""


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
        short: The one-letter form, such as "-l", or None when there is none.
        defaults: The default value in the command groups that have one.
    """

    flag: str
    help: Mapping[CommandGroup, str]
    settings: Mapping[str, Any] = field(default_factory=dict)
    takes_value: bool = True
    short: str | None = None
    defaults: Mapping[CommandGroup, Any] = field(default_factory=dict)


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
        short="-l",
    ),
    _Option(
        "--spoken-language",
        {"fetch": "only repositories described in this spoken language, e.g. en or zh"},
        {"metavar": "CODE", "type": _filter_value},
    ),
    _Option(
        "--source",
        {
            "fetch": (
                "only check this source: github, bestgithubrepos (its trending lists and"
                " curated picks), bestgithubrepos-trending, or bestgithubrepos-picks;"
                " repeat to combine"
            )
        },
        {"action": "append", "metavar": "NAME", "choices": tuple(_SOURCE_CHOICES)},
    ),
    _Option(
        "--developers",
        {
            "fetch": "check Trending Developers instead of repositories",
            "history": "list developers instead of repositories",
            "forget": "the identifiers are developer logins",
        },
        takes_value=False,
        short="-d",
    ),
    _Option(
        "--peek",
        {"fetch": "show new entries without recording them, so they stay new"},
        takes_value=False,
        short="-p",
    ),
    _Option(
        "--open",
        {
            "fetch": "afterwards, pick entries to open in the browser",
            "history": "afterwards, pick entries to open in the browser",
        },
        takes_value=False,
        short="-o",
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
        {
            "fetch": "show and record at most N new entries; the rest stay new",
            "history": "show at most N entries (default: %(default)s)",
        },
        {"metavar": "N", "type": _positive_int},
        short="-n",
        defaults={"history": 50},
    ),
)

_SHORT_OPTIONS = {option.short: option for option in _OPTIONS if option.short}

_FETCH_USAGE = f"""{PROGRAM} [all | daily | weekly | monthly ...] [options]
       {PROGRAM} history [options]
       {PROGRAM} forget IDENTIFIER [IDENTIFIER ...]"""

_DESCRIPTIONS: dict[CommandGroup, str] = {
    "fetch": f"""\
Show trending repositories or developers from GitHub Trending and Best GitHub Repos
that have not been shown before.

commands:
  all                      check the daily, weekly, and monthly lists (the default)
  daily, weekly, monthly   check one list, or several, as in `{PROGRAM} daily weekly`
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
  {PROGRAM} daily weekly --limit 20         the first 20; the rest stay new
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


def _takes_next_argument(argument: str) -> bool:
    """Return whether an option consumes the argument that follows it as its value.

    A long option does when it names, in full or abbreviated, an option with a value and
    carries none after "=". A group of short options does when it ends in one with a value,
    as in "-pl"; in "-lrust" the value is attached.
    """
    if argument.startswith("--"):
        return "=" not in argument and any(
            option.flag.startswith(argument) for option in _OPTIONS if option.takes_value
        )
    for position, letter in enumerate(argument[1:], start=1):
        option = _SHORT_OPTIONS.get(f"-{letter}")
        if option is None:
            return False
        if option.takes_value:
            return position == len(argument) - 1
    return False


def _words(argv: Sequence[str]) -> Iterator[tuple[int, str]]:
    """Yield the arguments before "--" that are neither options nor their values."""
    is_value = False
    for position, argument in enumerate(argv):
        if argument == "--":
            return
        if is_value:
            is_value = False
        elif argument.startswith("-") and argument != "-":
            is_value = _takes_next_argument(argument)
        else:
            yield position, argument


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
    for position, argument in _words(argv):
        if argument in COMMANDS:
            return argument, [*argv[:position], *argv[position + 1 :]]
    return "all", list(argv)


def _split_lists(command: str, rest: Sequence[str]) -> tuple[list[str], list[str]]:
    """Take the further list names that follow a fetch command, as in `daily weekly`.

    Returns:
        Every list named, starting with `command`, and the arguments that remain.
    """
    extra = {position: word for position, word in _words(rest) if word in FETCH_COMMANDS}
    remaining = [argument for position, argument in enumerate(rest) if position not in extra]
    return [command, *extra.values()], remaining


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
            names = [option.short, option.flag] if option.short else [option.flag]
            settings = dict(option.settings) if option.takes_value else {"action": "store_true"}
            if group in option.defaults:
                settings["default"] = option.defaults[group]
            parser.add_argument(*names, help=option.help[group], **settings)
    return parser


def _any_of(names: Sequence[str]) -> str:
    """Join names as an English alternative: "a", "a or b", or "a, b, or c"."""
    if len(names) <= 2:  # noqa: PLR2004 - two names need no comma
        return " or ".join(names)
    return f"{', '.join(names[:-1])}, or {names[-1]}"


def _clustered_options(argument: str) -> list[_Option]:
    """Return the options in a group of short ones such as "-po", up to the first value.

    Letters after an option that takes a value are that value, as in "-lrust".
    """
    options: list[_Option] = []
    for letter in argument[1:]:
        option = _SHORT_OPTIONS.get(f"-{letter}")
        if option is None:
            break
        options.append(option)
        if option.takes_value:
            break
    return options


def _reject_misplaced_options(
    parser: argparse.ArgumentParser, group: CommandGroup, arguments: Sequence[str]
) -> None:
    """Fail with a usage error that says where an option of another command belongs.

    Without this, argparse would only call the option unrecognized.
    """
    for argument in arguments:
        if argument == "--":
            break
        if argument.startswith("--"):
            name = argument.split("=", 1)[0]
            matches = [option for option in _OPTIONS if option.flag.startswith(name)]
        elif argument.startswith("-"):
            matches = _clustered_options(argument)
        else:
            continue
        misplaced = [option for option in matches if group not in option.help]
        if misplaced and (len(matches) == 1 or not argument.startswith("--")):
            option = misplaced[0]
            commands = [
                command for accepting in option.help for command in _GROUP_COMMANDS[accepting]
            ]
            parser.error(f"{option.flag} can only be used with {_any_of(commands)}")


def _build_fetch_command(
    parser: argparse.ArgumentParser,
    lists: Sequence[str],
    kind: Kind,
    languages: tuple[str, ...],
    arguments: argparse.Namespace,
) -> FetchCommand:
    """Validate fetch-only option combinations and plan the requested pages."""
    named = list(dict.fromkeys(lists))
    if "all" in named and len(named) > 1:
        parser.error('"all" already includes the daily, weekly, and monthly lists')
    ranges = [period for period in RANGES if "all" in named or period in named]
    if arguments.developers and arguments.spoken_language:
        parser.error("--spoken-language cannot be used with --developers")
    chosen = arguments.source or ("github", "bestgithubrepos")
    sources = tuple(dict.fromkeys(source for name in chosen for source in _SOURCE_CHOICES[name]))
    if arguments.spoken_language and "github" not in sources:
        parser.error("--spoken-language is only available with --source github")
    if kind == "developer" and sources == ("bestgithubrepos-picks",):
        parser.error("--developers cannot be used with --source bestgithubrepos-picks")
    # "all" leaves out a list that no chosen source publishes; a list asked for by name is
    # not dropped without saying so.
    if kind == "developer" and "github" not in sources and "daily" in named:
        parser.error("daily developers are only available with --source github")
    request = plan_fetch(
        kind,
        ranges,
        FetchFilters(languages, arguments.spoken_language),
        sources,
        record=not arguments.peek,
        limit=arguments.limit,
    )
    return FetchCommand(request, as_json=arguments.json, open_entries=arguments.open)


def parse_arguments(argv: Sequence[str]) -> FetchCommand | HistoryCommand | ForgetCommand:
    """Parse the command line.

    Options and positional arguments may be mixed, as in `forget --developers alice`, and
    several lists may be named, as in `daily weekly`.
    Invalid input ends the process through argparse: the usage and the error are printed to
    stderr and the exit status is 2.

    Args:
        argv: The arguments after the program name.

    Returns:
        A validated command. Argparse namespaces stay inside this module.
    """
    command, rest = split_command(argv)
    group = _group_of(command)
    lists = [command]
    if group == "fetch" and len(rest) < len(argv):
        lists, rest = _split_lists(command, rest)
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
    return _build_fetch_command(parser, lists, kind, languages, arguments)
