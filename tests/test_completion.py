"""Tests for the completion scripts, run by the shells they are written for."""

import re
import shlex
import shutil
import subprocess
import tempfile
import unittest
from collections.abc import Sequence
from pathlib import Path

from trending_new.arguments import COMMANDS, OPTIONS, SHELLS, SOURCE_CHOICES, Shell
from trending_new.completion import completion_script

SYNTAX_CHECKS: dict[Shell, tuple[str, ...]] = {
    "bash": ("-n",),
    "zsh": ("-n",),
    "fish": ("--no-execute",),
}

BASH_PROBE = """
COMP_WORDS=(trending-new "$@")
COMP_CWORD=$#
_trending_new
printf '%s\\n' "${COMPREPLY[@]}"
"""

ZSH_PROBE = """
compdef() { registered=$2 }
_arguments() { printf '%s\\n' "$@" }
_describe() { : }
eval "$SCRIPT"
words=(trending-new "$@")
CURRENT=$#words
print "registered for $registered"
_trending-new
"""


def run(program: Sequence[str], script: str, *arguments: str) -> str:
    """Run a shell script given on the command line and return what it printed."""
    finished = subprocess.run(
        [*program, "-c", script, program[0], *arguments],
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    return finished.stdout


def zsh() -> tuple[str, ...]:
    """Return the command that starts zsh without anybody's startup files, or skip the test."""
    program = shutil.which("zsh")
    if program is None:
        raise unittest.SkipTest("zsh is not installed")
    return program, "-f"


class ScriptTests(unittest.TestCase):
    """Tests that hold for every shell."""

    def test_the_shell_accepts_the_syntax(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        for shell in SHELLS:
            program = shutil.which(shell)
            with self.subTest(shell=shell):
                if program is None:
                    self.skipTest(f"{shell} is not installed")
                script = Path(directory.name) / f"completion.{shell}"
                script.write_text(completion_script(shell), encoding="utf-8")
                checked = subprocess.run(
                    [program, *SYNTAX_CHECKS[shell], str(script)],
                    capture_output=True,
                    text=True,
                    timeout=30,
                    check=False,
                )
                self.assertEqual((checked.returncode, checked.stderr), (0, ""))

    def test_every_command_option_and_source_is_offered(self):
        for shell in SHELLS:
            script = completion_script(shell)
            words = set(re.findall(r"[\w-]+", script))
            with self.subTest(shell=shell):
                self.assertLessEqual({*COMMANDS, *SOURCE_CHOICES, *SHELLS}, words)
                for option in OPTIONS:
                    name = option.flag.removeprefix("--") if shell == "fish" else option.flag
                    self.assertIn(name, words)


class BashTests(unittest.TestCase):
    """Tests for what bash offers, in each version of it that is installed."""

    def offered(self, *words: str) -> list[str]:
        """Return the completions of the last of the words after the program name."""
        programs = {path for path in ("/bin/bash", shutil.which("bash")) if path}
        programs = {path for path in programs if Path(path).exists()}
        if not programs:
            self.skipTest("bash is not installed")
        script = completion_script("bash") + BASH_PROBE
        [answer] = {run([program], script, *words) for program in programs}
        return answer.split()

    def test_commands_come_first_and_options_after_a_dash(self):
        self.assertEqual(self.offered(""), list(COMMANDS))
        self.assertEqual(self.offered("hi"), ["history"])
        self.assertEqual(self.offered("--so"), ["--source"])
        self.assertEqual(self.offered("--l"), ["--language", "--limit"])

    def test_the_command_decides_what_follows(self):
        self.assertEqual(self.offered("daily", ""), ["daily", "weekly", "monthly"])
        self.assertEqual(self.offered("--developers", "history", "--s"), ["--search"])
        self.assertEqual(self.offered("history", "--p"), [])
        self.assertEqual(self.offered("forget", "--l"), ["--last-run"])
        self.assertEqual(self.offered("completion", ""), list(SHELLS))
        self.assertEqual(self.offered("help", "fo"), ["forget"])

    def test_options_are_offered_at_once_where_no_word_can_follow(self):
        for command in ("all", "history", "forget"):
            with self.subTest(command=command):
                self.assertIn("--help", self.offered(command, ""))

    def test_a_source_is_offered_as_a_value_in_either_form(self):
        self.assertEqual(self.offered("--source", ""), list(SOURCE_CHOICES))
        self.assertEqual(self.offered("--source", "gi"), ["github"])
        # Bash 3.2 passes one word here and newer versions pass three.
        self.assertEqual(self.offered("--source=gi"), ["github"])
        self.assertEqual(self.offered("--source", "=", "gi"), ["github"])
        self.assertEqual(self.offered("--source", "="), list(SOURCE_CHOICES))

    def test_other_values_are_left_to_the_user_and_are_not_commands(self):
        self.assertEqual(self.offered("--language", ""), [])
        self.assertEqual(self.offered("-n", ""), [])
        self.assertEqual(self.offered("--search", "history", "w"), ["weekly"])


class ZshTests(unittest.TestCase):
    """Tests for what the zsh script hands to zsh's own completion functions."""

    def specifications(self, *words: str) -> list[str]:
        """Return the arguments of `_arguments` for a command line whose last word is typed."""
        script = f"SCRIPT={shlex.quote(completion_script('zsh'))}\n{ZSH_PROBE}"
        registered, *lines = run(zsh(), script, *words).splitlines()
        self.assertEqual(registered, "registered for trending-new")
        return lines

    def test_the_command_decides_which_options_and_words_follow(self):
        start = self.specifications("")
        self.assertIn("1: :_trending-new_commands", start)
        self.assertTrue(any(line.startswith("*--source=[") for line in start), start)

        history = self.specifications("--developers", "history", "")
        self.assertTrue(any("--search=[" in line for line in history), history)
        self.assertFalse(any("--peek" in line for line in history), history)

        self.assertIn("*:list:(daily weekly monthly)", self.specifications("daily", ""))
        self.assertIn("2: :(bash zsh fish)", self.specifications("completion", ""))
        self.assertIn("1: :_trending-new_commands", self.specifications("-l", "history", ""))

    def test_descriptions_cannot_end_a_specification_early(self):
        for line in self.specifications(""):
            if "[" in line:
                with self.subTest(line=line):
                    self.assertRegex(
                        line, r"^(\([^)]*\)|\*)?-[\w-]+[+=]?\[[^\[\]:]+\](:[A-Z]+:.+)?$"
                    )

    def test_an_autoloaded_file_completes_at_once(self):
        """Zsh loads `_trending-new` from a directory such as the one that Homebrew fills."""
        script = completion_script("zsh")
        self.assertTrue(script.startswith("#compdef trending-new\n"), script[:40])
        probe = ZSH_PROBE.replace('eval "$SCRIPT"', 'functions[_trending-new]="$SCRIPT"')
        output = run(zsh(), f"SCRIPT={shlex.quote(script)}\n{probe}", "")

        self.assertIn("1: :_trending-new_commands", output)


if __name__ == "__main__":
    unittest.main()
