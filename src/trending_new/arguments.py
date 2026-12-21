"""Command grammar, help text, and conversion to typed commands."""

import argparse
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal, NoReturn

from trending_new import PROJECT_URL, __version__, motion
from trending_new.application import FetchFilters, FetchRequest, plan_fetch
from trending_new.formatting import join_words
from trending_new.models import MAX_SQLITE_INTEGER, RANGES, Kind, Source

PROGRAM = "trending-new"

Shell = Literal["bash", "zsh", "fish"]
SHELLS: tuple[Shell, ...] = ("bash", "zsh", "fish")

FETCH_COMMANDS = ("all", *RANGES)
COMMAND_HELP = {
    "all": "check the daily, weekly, and monthly lists (the default)",
    "daily": "check the daily list",
    "weekly": "check the weekly list",
    "monthly": "check the monthly list",
    "history": "list what was shown before",
    "forget": "make entries new again",
    "completion": "print a script that completes commands with Tab",
    "help": "explain a command, such as history",
}
"""Every command word and what it does, in the order in which they are listed."""

COMMANDS = tuple(COMMAND_HELP)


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


@dataclass(frozen=True)
class ForgetLastRunCommand:
    """The kind of history in which to undo the most recent check that recorded entries."""

    kind: Kind


@dataclass(frozen=True)
class CompletionCommand:
    """The shell to print a completion script for."""

    shell: Shell


Command = FetchCommand | HistoryCommand | ForgetCommand | ForgetLastRunCommand | CompletionCommand

CommandGroup = Literal["fetch", "history", "forget", "completion"]
"""Commands that share one set of options; the four fetch commands form one group."""

GROUP_COMMANDS: dict[CommandGroup, tuple[str, ...]] = {
    "fetch": FETCH_COMMANDS,
    "history": ("history",),
    "forget": ("forget",),
    "completion": ("completion",),
}
_GROUPS: dict[str, CommandGroup] = {
    command: group for group, commands in GROUP_COMMANDS.items() for command in commands
}

SOURCE_CHOICES: dict[str, tuple[Source, ...]] = {
    "github": ("github",),
    "bestgithubrepos": ("bestgithubrepos-trending", "bestgithubrepos-picks"),
    "bestgithubrepos-trending": ("bestgithubrepos-trending",),
    "bestgithubrepos-picks": ("bestgithubrepos-picks",),
}
"""The names `--source` accepts and the sources each one stands for."""


def _closest(word: str, choices: Sequence[str]) -> str | None:
    """Return the choice that a mistyped word most likely stands for, if one comes close."""
    import difflib  # noqa: PLC0415 - only a mistake needs it, so other runs start faster

    # The dashes would make every pair of options look alike.
    names = {choice.lstrip("-"): choice for choice in choices}
    matches = difflib.get_close_matches(word.lstrip("-").casefold(), names, n=1, cutoff=0.7)
    return names[matches[0]] if matches else None


def _way_out(word: str, choices: Sequence[str]) -> str:
    """Suggest the choice closest to a mistyped word, or else name them all."""
    closest = _closest(word, choices)
    return f"did you mean {closest}?" if closest else f"choose {join_words(choices, 'or')}"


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


def _source_name(value: str) -> str:
    """Accept a name from `SOURCE_CHOICES`, for argparse."""
    if value not in SOURCE_CHOICES:
        raise argparse.ArgumentTypeError(
            f'unknown source "{value}"; {_way_out(value, tuple(SOURCE_CHOICES))}'
        )
    return value


def _shell_name(value: str) -> str:
    """Accept a name from `SHELLS`, for argparse."""
    if value not in SHELLS:
        raise argparse.ArgumentTypeError(f'unknown shell "{value}"; {_way_out(value, SHELLS)}')
    return value


@dataclass(frozen=True)
class Option:
    """A command-line option and the commands that accept it.

    The parsers, the help, the completion scripts, and `docs/options.md` all follow from
    these, so an option is described only here.

    Attributes:
        flag: The long option name.
        help: The help text for each command group that accepts the option.
        short: The one-letter form, such as "-l", or None when there is none.
        action: What argparse does for a switch; "help" and "version" print and exit.
        value: What the help calls the value, such as "NAME", or None for a switch.
        convert: Checks and converts a typed value; it raises `ArgumentTypeError`.
        choices: The accepted values, or nothing when any value may be right.
        repeatable: Whether the option can be repeated to combine values.
        defaults: The default value in the command groups that have one.
    """

    flag: str
    help: Mapping[CommandGroup, str]
    short: str | None = None
    action: Literal["store_true", "help", "version"] = "store_true"
    value: str | None = None
    convert: Callable[[str], object] = str
    choices: tuple[str, ...] = ()
    repeatable: bool = False
    defaults: Mapping[CommandGroup, int] = field(default_factory=dict)

    @property
    def names(self) -> tuple[str, ...]:
        """The spellings of the option, the short one first."""
        return (self.short, self.flag) if self.short else (self.flag,)


_JSON_HELP = "print a JSON array instead of the listing"
_HISTORY_LIMIT = 50

OPTIONS = (
    Option(
        "--help",
        dict.fromkeys(GROUP_COMMANDS, "show this help and exit"),
        short="-h",
        action="help",
    ),
    Option(
        "--version",
        dict.fromkeys(GROUP_COMMANDS, "show the version and exit"),
        action="version",
    ),
    Option(
        "--language",
        {
            "fetch": "only repositories in this language, e.g. python or rust; repeat to combine",
            "history": "only entries in this language, however it is spelled; repeat to combine",
        },
        short="-l",
        value="NAME",
        convert=_filter_value,
        repeatable=True,
    ),
    Option(
        "--spoken-language",
        {"fetch": "only repositories described in this spoken language, e.g. en or zh"},
        value="CODE",
        convert=_filter_value,
    ),
    Option(
        "--source",
        {
            "fetch": (
                "only check this source: github, bestgithubrepos (both of the next),"
                " bestgithubrepos-trending, or bestgithubrepos-picks; repeat to combine"
            )
        },
        value="NAME",
        convert=_source_name,
        choices=tuple(SOURCE_CHOICES),
        repeatable=True,
    ),
    Option(
        "--developers",
        {
            "fetch": "check trending developers instead of repositories",
            "history": "list developers instead of repositories",
            "forget": "forget developers instead of repositories",
        },
        short="-d",
    ),
    Option(
        "--peek",
        {"fetch": "show new entries without recording them, so they stay new"},
        short="-p",
    ),
    Option(
        "--open",
        {
            "fetch": "afterwards, pick entries to open in the browser",
            "history": "afterwards, pick entries to open in the browser",
        },
        short="-o",
    ),
    Option(
        "--json",
        {
            "fetch": f"{_JSON_HELP}; entries are still recorded unless --peek",
            "history": f"{_JSON_HELP}; --limit applies too",
        },
    ),
    Option(
        "--search",
        {"history": "only entries whose name or description contains TEXT, ignoring case"},
        value="TEXT",
    ),
    Option(
        "--limit",
        {
            "fetch": (
                "show and record at most N new entries, taking turns between the lists and"
                " sources; the rest stay new"
            ),
            "history": f"show at most N entries (default: {_HISTORY_LIMIT})",
        },
        short="-n",
        value="N",
        convert=_positive_int,
        defaults={"history": _HISTORY_LIMIT},
    ),
    Option(
        "--last-run",
        {
            "forget": (
                "undo the last check that recorded entries; run it again to undo the one before it"
            )
        },
    ),
)

_SHORT_OPTIONS = {option.short: option for option in OPTIONS if option.short}


@dataclass(frozen=True)
class Operand:
    """What a command takes besides options.

    Attributes:
        name: What the help calls it, such as "IDENTIFIER".
        help: The help text.
        convert: Checks and converts a typed value; it raises `ArgumentTypeError`.
        repeatable: Whether any number of values can be given, including none.
    """

    name: str
    help: str
    convert: Callable[[str], object] = str
    repeatable: bool = False


OPERANDS: dict[CommandGroup, Operand] = {
    "forget": Operand(
        "IDENTIFIER",
        "a repository as owner/repo, or its address on GitHub; with --developers, a login",
        repeatable=True,
    ),
    "completion": Operand("SHELL", f"the shell: {join_words(SHELLS, 'or')}", convert=_shell_name),
}
"""The command groups that take something besides options."""

_USAGE = f"""{PROGRAM} [all | daily | weekly | monthly ...] [options]
       {PROGRAM} history [options]
       {PROGRAM} forget IDENTIFIER [IDENTIFIER ...]
       {PROGRAM} forget --last-run
       {PROGRAM} completion {{{" | ".join(SHELLS)}}}
       {PROGRAM} help [COMMAND]"""

_COMMAND_LIST = "\n".join(f"  {command:<10}  {text}" for command, text in COMMAND_HELP.items())

_DESCRIPTIONS: dict[CommandGroup, str] = {
    "fetch": f"""\
Show repositories or developers from GitHub Trending and Best GitHub Repos that
you have not been shown before.

commands:
{_COMMAND_LIST}

Several lists can be checked together, as in `{PROGRAM} daily weekly`.""",
    "history": """\
List the entries that were shown before, newest first, grouped by day. Stars and
gains are the values recorded when an entry was first shown, not current ones.""",
    "forget": """\
Remove entries from the history, so that they are shown again when they next
trend.""",
    "completion": """\
Print a script that completes commands, options, and sources when you press Tab.
An installation with Homebrew already includes it.""",
}

_GUIDE_REF = f"v{__version__}"
"""Use the published guide during development and f"v{__version__}" for a dated release."""

_EPILOGS: dict[CommandGroup, str] = {
    "fetch": f"""\
examples:
  {PROGRAM}                          everything you have not been shown yet
  {PROGRAM} daily weekly --limit 20  the top of both; the rest stays new
  {PROGRAM} daily -l python --open   new Python repositories; open some
  {PROGRAM} --peek --json            look without recording, as JSON
  {PROGRAM} --source github          leave out Best GitHub Repos
  {PROGRAM} history --search agent   find something that was shown earlier
  {PROGRAM} forget owner/repo        make a repository new again
  {PROGRAM} forget --last-run        undo the last check that recorded

environment:
  {motion.MOTION_VARIABLE}  off hides the progress line; reveal eases results in
  NO_COLOR             any non-empty value turns colour off
  XDG_DATA_HOME        base directory of the history (default: ~/.local/share)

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
  {PROGRAM} forget https://github.com/owner/repo
  {PROGRAM} forget --developers some-login
  {PROGRAM} forget --last-run""",
    "completion": f"""\
bash, in ~/.bashrc:
  eval "$({PROGRAM} completion bash)"

zsh, in ~/.zshrc after compinit:
  eval "$({PROGRAM} completion zsh)"

fish, once:
  {PROGRAM} completion fish > ~/.config/fish/completions/{PROGRAM}.fish""",
}


def _is_option(argument: str) -> bool:
    """Return whether an argument looks like an option; "-" alone is an ordinary word."""
    return argument.startswith("-") and argument != "-"


def _clustered_options(argument: str) -> tuple[list[Option], str | None]:
    """Read a group of short options such as "-po".

    Returns:
        The options up to the first one that takes a value, as the letters after it are that
        value in "-lrust", and the first letter that names no option, with its dash.
    """
    options: list[Option] = []
    for letter in argument[1:]:
        option = _SHORT_OPTIONS.get(f"-{letter}")
        if option is None:
            return options, f"-{letter}"
        options.append(option)
        if option.value:
            break
    return options, None


def _takes_next_argument(argument: str) -> bool:
    """Return whether an option consumes the argument that follows it as its value.

    A long option does when it names, in full or abbreviated, an option with a value and
    carries none after "=". A group of short options does when it ends in one with a value,
    as in "-pl"; in "-lrust" the value is attached.
    """
    if argument.startswith("--"):
        return "=" not in argument and any(
            option.flag.startswith(argument) for option in OPTIONS if option.value
        )
    options, unknown = _clustered_options(argument)
    return unknown is None and len(options) == len(argument) - 1 and bool(options[-1].value)


def _without_values(argv: Sequence[str]) -> Iterator[tuple[int, str]]:
    """Yield the arguments before "--" with their positions, leaving out option values."""
    is_value = False
    for position, argument in enumerate(argv):
        if argument == "--":
            return
        if is_value:
            is_value = False
            continue
        is_value = _is_option(argument) and _takes_next_argument(argument)
        yield position, argument


def _words(argv: Sequence[str]) -> Iterator[tuple[int, str]]:
    """Yield the arguments before "--" that are neither options nor their values."""
    return (
        (position, argument)
        for position, argument in _without_values(argv)
        if not _is_option(argument)
    )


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


class _HelpFormatter(argparse.RawDescriptionHelpFormatter):
    """Keep names such as "bestgithubrepos-trending" in one piece, so that they can be copied."""

    # pyrefly: ignore[missing-override-decorator] - `typing.override` needs Python 3.12
    def _split_lines(self, text: str, width: int) -> list[str]:
        """Wrap the text of an option between words only, never at a hyphen."""
        import textwrap  # noqa: PLC0415 - only the help needs it, as in argparse itself

        return textwrap.wrap(" ".join(text.split()), width, break_on_hyphens=False)


def build_parser(command: str) -> argparse.ArgumentParser:
    """Create the argument parser for a command, with only the options that apply to it.

    The fetch commands share one parser whose help also serves as the overview of all
    commands; the others each have their own, so `history --help` shows only what `history`
    understands.

    Args:
        command: One of `COMMANDS` except "help".

    Returns:
        A parser for the arguments that follow the command word.
    """
    group = _GROUPS[command]
    parser = argparse.ArgumentParser(
        prog=PROGRAM if group == "fetch" else f"{PROGRAM} {command}",
        usage=_USAGE if group == "fetch" else None,
        description=_DESCRIPTIONS[group],
        epilog=_EPILOGS[group],
        formatter_class=_HelpFormatter,
        add_help=False,
    )
    if operand := OPERANDS.get(group):
        parser.add_argument(
            operand.name.lower(),
            nargs="*" if operand.repeatable else None,
            type=operand.convert,
            metavar=operand.name,
            help=operand.help,
        )
    for option in OPTIONS:
        if group not in option.help:
            continue
        if option.action == "version":
            version = f"{PROGRAM} {__version__}"
            parser.add_argument(
                *option.names, action="version", version=version, help=option.help[group]
            )
        elif option.value is None:
            parser.add_argument(*option.names, action=option.action, help=option.help[group])
        else:
            parser.add_argument(
                *option.names,
                action="append" if option.repeatable else "store",
                type=option.convert,
                metavar=option.value,
                default=option.defaults.get(group),
                help=option.help[group],
            )
    return parser


def _requested_answer(arguments: Sequence[str]) -> Option | None:
    """Return the first option that prints an answer and exits, `--help` or `--version`, if any.

    It counts whatever else is wrong on the line, so that the help is there for someone who has
    just mistyped another option. Argparse itself would stop at a mistake in front of it.
    """
    for _, argument in _without_values(arguments):
        options: list[Option] = []
        if argument.startswith("--"):
            options = [option for option in OPTIONS if option.flag.startswith(argument)]
            if len(options) > 1:
                continue  # argparse calls the abbreviation ambiguous
        elif _is_option(argument):
            options, _ = _clustered_options(argument)
        for option in options:
            if option.action in {"help", "version"}:
                return option
    return None


def _check_options(
    parser: argparse.ArgumentParser, group: CommandGroup, arguments: Sequence[str]
) -> None:
    """Fail with a helpful usage error for an option that this command does not accept.

    Argparse would only call the option unrecognized, whether it is misspelled or belongs to
    another command, and only after it has complained about anything that is missing.
    """
    for _, argument in _without_values(arguments):
        if not _is_option(argument):
            continue
        unknown: str | None = None
        if argument.startswith("--"):
            name = argument.partition("=")[0]
            options = [option for option in OPTIONS if option.flag.startswith(name)]
            if any(group in option.help for option in options):
                continue  # argparse completes the abbreviation or calls it ambiguous
            if len(options) != 1:
                options.clear()
                unknown = name
        else:
            options, unknown = _clustered_options(argument)
        for option in options:
            if group not in option.help:
                commands = [name for accepts in option.help for name in GROUP_COMMANDS[accepts]]
                parser.error(f"{option.flag} can only be used with {join_words(commands, 'or')}")
        if unknown is not None:
            closest = _closest(unknown, [option.flag for option in OPTIONS if group in option.help])
            hint = f"did you mean {closest}?" if closest else f"see {parser.prog} --help"
            parser.error(f"unrecognized option: {unknown}; {hint}")


def _reject_word(
    parser: argparse.ArgumentParser, word: str, command: str, *, surplus: bool
) -> NoReturn:
    """Fail with a usage error for a word that is left over.

    Args:
        parser: The parser whose usage to show.
        word: The word that has no meaning where it stands.
        command: The command that the arguments are for.
        surplus: Whether the word is one too many, because the command is known, rather than
            a misspelled command.
    """
    if surplus:
        # A check can name several lists, so the word may be another one.
        closest = _closest(word, FETCH_COMMANDS) if command in FETCH_COMMANDS else None
        hint = f"; did you mean {closest}?" if closest not in {None, word} else ""
        parser.error(f'unexpected argument "{word}" (the command is "{command}"){hint}')
    parser.error(f'unknown command "{word}"; {_way_out(word, COMMANDS)}')


def _show_help(arguments: Sequence[str]) -> NoReturn:
    """Print the help of the command named after `help`, or the overview, and exit."""
    words = [argument for argument in arguments if argument not in {"-h", "--help"}]
    topic, rest = split_command(words)
    overview = build_parser("all")
    if rest:
        surplus = len(rest) < len(words) or _is_option(rest[0])
        _reject_word(overview, rest[0], "help", surplus=surplus)
    parser = overview if topic == "help" else build_parser(topic)
    parser.print_help()
    parser.exit()


def _kind(arguments: argparse.Namespace) -> Kind:
    """Return the kind of entries that the command is about."""
    return "developer" if arguments.developers else "repository"


def _check_combinations(parser: argparse.ArgumentParser, arguments: argparse.Namespace) -> None:
    """Reject option pairs that neither `history` nor a check can honour."""
    if arguments.json and arguments.open:
        parser.error("--json cannot be combined with --open")
    if arguments.developers and arguments.language:
        parser.error("--language cannot be used with --developers")


def _build_fetch(parser: argparse.ArgumentParser, arguments: argparse.Namespace) -> FetchCommand:
    """Validate fetch-only option combinations and plan the requested pages."""
    _check_combinations(parser, arguments)
    kind = _kind(arguments)
    named = list(dict.fromkeys(arguments.lists))
    if "all" in named and len(named) > 1:
        parser.error('"all" already includes the daily, weekly, and monthly lists')
    ranges = [period for period in RANGES if "all" in named or period in named]
    if arguments.developers and arguments.spoken_language:
        parser.error("--spoken-language cannot be used with --developers")
    chosen = arguments.source or ("github", "bestgithubrepos")
    sources = tuple(dict.fromkeys(source for name in chosen for source in SOURCE_CHOICES[name]))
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
        FetchFilters(tuple(arguments.language or ()), arguments.spoken_language),
        sources,
        record=not arguments.peek,
        limit=arguments.limit,
    )
    return FetchCommand(request, as_json=arguments.json, open_entries=arguments.open)


def _build_history(
    parser: argparse.ArgumentParser, arguments: argparse.Namespace
) -> HistoryCommand:
    """Validate the options of `history`."""
    _check_combinations(parser, arguments)
    return HistoryCommand(
        _kind(arguments),
        arguments.limit,
        tuple(arguments.language or ()),
        arguments.search,
        as_json=arguments.json,
        open_entries=arguments.open,
    )


def _build_forget(
    parser: argparse.ArgumentParser, arguments: argparse.Namespace
) -> ForgetCommand | ForgetLastRunCommand:
    """Decide between forgetting names and undoing a check."""
    if arguments.last_run and arguments.identifier:
        parser.error("--last-run cannot be combined with an IDENTIFIER")
    if arguments.last_run:
        return ForgetLastRunCommand(_kind(arguments))
    if not arguments.identifier:
        parser.error("name at least one IDENTIFIER, or use --last-run")
    return ForgetCommand(_kind(arguments), tuple(arguments.identifier))


def _build_completion(
    _parser: argparse.ArgumentParser, arguments: argparse.Namespace
) -> CompletionCommand:
    """Take the shell, which the parser has checked."""
    return CompletionCommand(arguments.shell)


_BUILDERS: dict[CommandGroup, Callable[[argparse.ArgumentParser, argparse.Namespace], Command]] = {
    "fetch": _build_fetch,
    "history": _build_history,
    "forget": _build_forget,
    "completion": _build_completion,
}


def parse_arguments(argv: Sequence[str]) -> Command:
    """Parse the command line.

    Options and positional arguments may be mixed, as in `forget --developers alice`, and
    several lists may be named, as in `daily weekly`.
    Invalid input ends the process through argparse: the usage and the error are printed to
    stderr and the exit status is 2. A request for help or the version is answered the same
    way, on stdout and with status 0, even if other arguments are invalid.

    Args:
        argv: The arguments after the program name.

    Returns:
        A validated command. Argparse namespaces stay inside this module.
    """
    command, rest = split_command(argv)
    named = len(rest) < len(argv)
    if command == "help":
        _show_help(rest)
    group = _GROUPS[command]
    lists = [command]
    if group == "fetch" and named:
        lists, rest = _split_lists(command, rest)
    parser = build_parser(command)
    if answer := _requested_answer(rest):
        parser.parse_args([answer.flag])  # prints the answer and exits
    _check_options(parser, group, rest)
    namespace = argparse.Namespace(lists=lists)
    # Older argparse versions lose a leading "--" between the two passes of
    # intermixed parsing. Only forget can have identifiers mixed with options.
    if group == "forget" and any(True for _ in _words(rest)):
        arguments, unknown = parser.parse_known_intermixed_args(rest, namespace)
    else:
        arguments, unknown = parser.parse_known_args(rest, namespace)
    # Some argparse versions hand back the "--" as well.
    if surplus := [word for word in unknown if word != "--"]:
        # No command can follow "--", so the word is not a misspelled one.
        _reject_word(parser, surplus[0], command, surplus=named or "--" in rest)
    return _BUILDERS[group](parser, arguments)
