"""Scripts that let a shell complete commands, options, and their values with Tab."""

import re
import shlex
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from string import Template

from trending_new.arguments import (
    COMMAND_HELP,
    COMMANDS,
    OPTIONS,
    SHELLS,
    CommandGroup,
    Option,
    Shell,
)
from trending_new.models import RANGES


@dataclass(frozen=True, slots=True)
class _Situation:
    """What can be completed once one of some commands is on the line.

    Attributes:
        commands: The commands, or "none" while there is no command yet.
        group: The command group whose options apply, or None when there are none.
        words: What can follow besides options.
    """

    commands: tuple[str, ...]
    group: CommandGroup | None
    words: tuple[str, ...] = ()

    @property
    def options(self) -> list[Option]:
        """The options that apply."""
        return [option for option in OPTIONS if self.group in option.help]


_SITUATIONS = (
    _Situation(("none",), "fetch", COMMANDS),
    _Situation(("all",), "fetch"),
    _Situation(RANGES, "fetch", RANGES),
    _Situation(("history",), "history"),
    _Situation(("forget",), "forget"),
    _Situation(("completion",), "completion", SHELLS),
    _Situation(("help",), None, COMMANDS),
)


class _Script(Template):
    """A shell script with fields such as "@commands", because "$" belongs to the shell."""

    delimiter = "@"


_BASH = _Script("""\
# Completes trending-new with Tab in bash 3.2 or newer.
# shellcheck disable=SC2207 # bash 3.2 has no mapfile, and no word holds a space
_trending_new() {
    local IFS=$' \\t\\n'
    local current=${COMP_WORDS[COMP_CWORD]} previous=${COMP_WORDS[COMP_CWORD-1]}
    local command=none position words="" options=""
    COMPREPLY=()

    # "--source=github" is one word in bash 3.2 and three words in newer versions.
    if [[ $current == --*=* ]]; then
        previous=${current%%=*}
        current=${current#*=}
    elif [[ $current == "=" ]]; then
        current=""
    elif [[ $previous == "=" ]]; then
        previous=${COMP_WORDS[COMP_CWORD-2]}
    fi
    case $previous in
@choices
        @unlisted) return ;;
    esac

    for ((position = 1; position < COMP_CWORD; position++)); do
        case ${COMP_WORDS[position]} in
            @valued) ((position++)) ;;
            @commands)
                command=${COMP_WORDS[position]}
                break
                ;;
        esac
    done
    case $command in
@situations
    esac
    if [[ $current == -* || -z $words ]]; then
        words=$options
    fi
    COMPREPLY=($(compgen -W "$words" -- "$current"))
}
complete -F _trending_new trending-new
""")

_ZSH = _Script("""\
#compdef trending-new
# Completes trending-new with Tab in zsh.

_trending-new_commands() {
    local -a choices
    choices=(
@described
    )
    _describe command choices
}

_trending-new() {
    local command=none
    integer position=2
    while (( position < CURRENT )); do
        case $words[position] in
            (@valued) (( position += 2 )) ;;
            (@commands) command=$words[position]; break ;;
            (*) (( position += 1 )) ;;
        esac
    done
    case $command in
@situations
    esac
}

# Zsh calls the function in a file that it loads by itself; evaluated code has to register it.
if [[ $funcstack[1] == _trending-new ]]; then
    _trending-new "$@@"
else
    compdef _trending-new trending-new
fi
""")

_FISH = _Script("""\
# Completes trending-new with Tab in fish.
function __trending_new_using --description 'Test which command is on the line'
    set -l words (commandline -opc)
    set -e words[1]
    for word in $words
        if contains -- $word @commands
            contains -- $word $argv
            return
        end
    end
    contains -- none $argv
end

complete -c trending-new -f
@completions
""")


def _summary(text: str) -> str:
    """Return the first part of a help text, which is short enough to stand beside a name."""
    return re.split(r"[;:(]", text, maxsplit=1)[0].rstrip()


def _names(options: Iterable[Option]) -> list[str]:
    """Return every spelling of the options."""
    return [name for option in options for name in option.names]


_VALUED = [option for option in OPTIONS if option.value]
"""The options whose next word is their value."""


def _bash() -> str:
    """Build the script for bash, which cannot show what a word means."""
    return _BASH.substitute(
        valued="|".join(_names(_VALUED)),
        unlisted="|".join(_names(option for option in _VALUED if not option.choices)),
        commands="|".join(COMMANDS),
        choices="\n".join(
            f"        {'|'.join(option.names)})\n"
            f'            COMPREPLY=($(compgen -W "{" ".join(option.choices)}" -- "$current"))\n'
            "            return\n"
            "            ;;"
            for option in _VALUED
            if option.choices
        ),
        situations="\n".join(
            f"        {'|'.join(situation.commands)})\n"
            f'            words="{" ".join(situation.words)}"\n'
            f'            options="{" ".join(_names(situation.options))}"\n'
            "            ;;"
            for situation in _SITUATIONS
        ),
    )


def _zsh_text(text: str) -> str:
    """Escape what would end a description in the arguments of zsh's completion functions."""
    return re.sub(r"([\\\[\]:])", r"\\\1", text)


def _zsh_option(option: Option, help_text: str) -> Iterator[str]:
    """Describe each spelling of an option as `_arguments` expects it."""
    # In front of a name stand the options that rule it out, or "*" if it can be repeated.
    if option.action != "store_true":
        rivals = "(- *)"
    elif option.repeatable:
        rivals = "*"
    else:
        rivals = f"({' '.join(option.names)})"
    value = ""
    if option.value:
        # A space instead of the choices shows only what the value is called.
        action = f"({' '.join(option.choices)})" if option.choices else " "
        value = f":{option.value}:{action}"
    for name in option.names:
        # The sign allows the value in the same word as well as in the next one.
        sign = "" if not option.value else "=" if name.startswith("--") else "+"
        yield f"{rivals}{name}{sign}[{_zsh_text(_summary(help_text))}]{value}"


def _zsh_words(situation: _Situation) -> Iterator[str]:
    """Describe what can stand at each position; the command itself is the first word."""
    if situation.words == RANGES:
        yield f"*:list:({' '.join(RANGES)})"
        return
    position = 1
    if situation.commands != ("none",):
        yield f"1: :({' '.join(situation.commands)})"
        position = 2
    if situation.words == COMMANDS:
        yield f"{position}: :_trending-new_commands"
    elif situation.words:
        yield f"{position}: :({' '.join(situation.words)})"


def _zsh() -> str:
    """Build the script for zsh, which shows each word with what it means."""
    situations: list[str] = []
    for situation in _SITUATIONS:
        specifications = [
            specification
            for option in situation.options
            if situation.group is not None
            for specification in _zsh_option(option, option.help[situation.group])
        ]
        specifications += _zsh_words(situation)
        situations += [
            f"        ({'|'.join(situation.commands)})",
            "            _arguments -s -S \\",
            *(f"                {shlex.quote(text)} \\" for text in specifications[:-1]),
            f"                {shlex.quote(specifications[-1])}",
            "            ;;",
        ]
    return _ZSH.substitute(
        valued="|".join(_names(_VALUED)),
        commands="|".join(COMMANDS),
        described="\n".join(
            f"        {shlex.quote(f'{command}:{_zsh_text(text)}')}"
            for command, text in COMMAND_HELP.items()
        ),
        situations="\n".join(situations),
    )


def _fish_quote(text: str) -> str:
    """Quote a word for fish, which reads quotes differently than other shells."""
    return "'" + text.replace("\\", "\\\\").replace("'", "\\'") + "'"


def _fish_line(situations: Iterable[_Situation], *arguments: str) -> str:
    """Complete something while one of the situations applies."""
    commands = " ".join(command for situation in situations for command in situation.commands)
    condition = _fish_quote(f"__trending_new_using {commands}")
    return " ".join(["complete -c trending-new -n", condition, *arguments])


def _fish() -> str:
    """Build the script for fish, which shows each word with what it means."""
    lines: list[str] = []
    for situation in _SITUATIONS:
        for word in situation.words:
            meaning = ["-d", _fish_quote(COMMAND_HELP[word])] if word in COMMAND_HELP else []
            lines.append(_fish_line([situation], "-a", word, *meaning))
    for option in OPTIONS:
        for group, help_text in option.help.items():
            arguments = ["-s", option.short.removeprefix("-")] if option.short else []
            arguments += ["-l", option.flag.removeprefix("--")]
            if option.value:
                arguments.append("-x")
            if option.choices:
                arguments += ["-a", _fish_quote(" ".join(option.choices))]
            arguments += ["-d", _fish_quote(_summary(help_text))]
            lines.append(
                _fish_line((item for item in _SITUATIONS if item.group == group), *arguments)
            )
    return _FISH.substitute(commands=" ".join(COMMANDS), completions="\n".join(lines))


_BUILDERS: dict[Shell, Callable[[], str]] = {"bash": _bash, "zsh": _zsh, "fish": _fish}


def completion_script(shell: Shell) -> str:
    """Return the completion script for a shell, ready to be evaluated by it."""
    return _BUILDERS[shell]()
