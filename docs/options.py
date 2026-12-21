"""Write `docs/options.md`, the page that lists every command and option.

Run `uv run python docs/options.py docs/options.md` after changing the command grammar. The
text comes from `src/trending_new/arguments.py`, which the parsers and the help use as well.
A test fails while the page says something else.
"""

import re
import sys
from collections.abc import Iterable
from pathlib import Path

from trending_new.arguments import COMMAND_HELP, GROUP_COMMANDS, OPERANDS, OPTIONS, CommandGroup

INTRODUCTION = """\
# Commands and options

[Install](install.md) · [Guide](guide.md) · **Options** · [Automation](automation.md) · \
[Troubleshooting](troubleshooting.md) · [Reference](reference.md)

<!-- docs/options.py writes this page from the command grammar. Run `just options` to update it. -->

This page describes the code on this branch. For the version you have installed, run \
`trending-new --help`, or `trending-new help history` for a single command.

The command word can come before or after options. `--help` goes with every command, and \
`trending-new --version` shows the version. The [guide](guide.md) shows the options at work, and \
the [reference](reference.md#combining-options) says which ones exclude each other.
"""

SECTIONS: dict[CommandGroup, str] = {
    "fetch": """\
## Checking lists

These go with `all`, `daily`, `weekly`, and `monthly`. Several lists can be checked together, \
as in `trending-new daily weekly`.
""",
    "history": """\
## Reading your history

These go with `history`.
""",
    "forget": """\
## Forgetting entries

These go with `forget`.
""",
    "completion": """\
## Completing commands with Tab

This goes with `completion`. You need it once, to \
[set up your shell](install.md#complete-commands-with-tab).
""",
}


def table(heading: str, rows: Iterable[tuple[str, str]]) -> str:
    """Lay out names and help texts as a Markdown table.

    Args:
        heading: The heading of the first column.
        rows: The name, already marked up as code, and the help text of each row.
    """
    lines = [f"| {heading} | What it does |", "|---|---|"]
    for name, text in rows:
        marked_up = re.sub(r"--[a-z-]+", r"`\g<0>`", text)
        # Help texts start in lower case and have no full stop.
        lines.append(f"| {name} | {marked_up[0].upper()}{marked_up[1:]}. |")
    return "\n".join(lines) + "\n"


def group_rows(group: CommandGroup) -> Iterable[tuple[str, str]]:
    """Yield what the commands of a group take, leaving out what every command accepts."""
    if operand := OPERANDS.get(group):
        yield f"`{operand.name}`", operand.help
    for option in OPTIONS:
        if group in option.help and option.help.keys() != GROUP_COMMANDS.keys():
            value = f" {option.value}" if option.value else ""
            yield ", ".join(f"`{name}{value}`" for name in option.names), option.help[group]


def page() -> str:
    """Return the text of `docs/options.md`."""
    commands = ((f"`{command}`", text) for command, text in COMMAND_HELP.items())
    parts = [INTRODUCTION, "## Commands\n", table("Command", commands)]
    for group, introduction in SECTIONS.items():
        parts += introduction, table("Option", group_rows(group))
    return "\n".join(parts)


if __name__ == "__main__":
    Path(sys.argv[1]).write_text(page(), encoding="utf-8")
