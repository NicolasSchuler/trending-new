"""Tests for command placement, option arity, typed requests, help, and suggestions."""

import os
import re
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from unittest.mock import patch

from trending_new import arguments as grammar
from trending_new.models import Page


def answer(*arguments: str, columns: int = 80) -> tuple[int | str | None, str, str]:
    """Return the exit status, stdout, and stderr of a command line that ends the program."""
    output, errors = StringIO(), StringIO()
    with (
        patch.dict(os.environ, {"COLUMNS": str(columns)}),
        redirect_stdout(output),
        redirect_stderr(errors),
    ):
        try:
            grammar.parse_arguments(arguments)
        except SystemExit as stop:
            return stop.code, output.getvalue(), errors.getvalue()
    raise AssertionError(f"{arguments} was accepted")


class SplitCommandTests(unittest.TestCase):
    """Tests for finding the command word among the arguments."""

    def test_command_may_stand_anywhere_and_defaults_to_all(self):
        cases = (
            ([], ("all", [])),
            (["--peek"], ("all", ["--peek"])),
            (["weekly", "--json"], ("weekly", ["--json"])),
            (
                ["--developers", "history", "--limit", "5"],
                ("history", ["--developers", "--limit", "5"]),
            ),
            (["forget", "owner/repo"], ("forget", ["owner/repo"])),
            (["owner/repo", "forget"], ("forget", ["owner/repo"])),
        )
        for arguments, expected in cases:
            with self.subTest(arguments=arguments):
                self.assertEqual(grammar.split_command(arguments), expected)

    def test_option_values_and_later_words_are_not_commands(self):
        cases = (
            (["--language", "history"], ("all", ["--language", "history"])),
            (["--lang", "daily", "weekly"], ("weekly", ["--lang", "daily"])),
            (["--language=daily", "monthly"], ("monthly", ["--language=daily"])),
            (["history", "--search", "forget"], ("history", ["--search", "forget"])),
            (["forget", "--developers", "daily"], ("forget", ["--developers", "daily"])),
            (["--", "daily"], ("all", ["--", "daily"])),
            (["-l", "daily", "weekly"], ("weekly", ["-l", "daily"])),
            (["-ldaily", "weekly"], ("weekly", ["-ldaily"])),
            (["-pl", "daily", "weekly"], ("weekly", ["-pl", "daily"])),
            (["-n", "5", "history"], ("history", ["-n", "5"])),
            (["-p", "daily"], ("daily", ["-p"])),
        )
        for arguments, expected in cases:
            with self.subTest(arguments=arguments):
                self.assertEqual(grammar.split_command(arguments), expected)


class CommandTests(unittest.TestCase):
    """The pre-parser and argparse must agree on every registered option."""

    def test_every_switch_and_value_option_can_precede_its_command(self):
        sample_values = {"--limit": "5", "--source": "github"}
        for option in grammar.OPTIONS:
            if option.action != "store_true":
                continue  # --help and --version end the program
            for group in option.help:
                command = grammar.GROUP_COMMANDS[group][0]
                value = sample_values.get(option.flag, "weekly")
                needs_name = group == "forget" and option.flag != "--last-run"
                positionals = ["alice"] if needs_name else []
                for flag in (option.flag, option.flag[:-1], option.short):
                    if flag is None:
                        continue
                    forms = [[flag]]
                    if option.value:
                        joined = f"{flag}={value}" if flag.startswith("--") else f"{flag}{value}"
                        forms = [[flag, value], [joined]]
                    for options in forms:
                        with self.subTest(command=command, options=options):
                            args = [*options, command, *positionals]
                            self.assertEqual(
                                grammar.split_command(args), (command, [*options, *positionals])
                            )
                            self.assertEqual(
                                grammar.parse_arguments(args),
                                grammar.parse_arguments([command, *options, *positionals]),
                            )

    def test_history_and_forget_have_distinct_typed_values(self):
        self.assertEqual(
            grammar.parse_arguments(["history", "--search", "forget", "--limit", "3"]),
            grammar.HistoryCommand(
                "repository", 3, (), "forget", as_json=False, open_entries=False
            ),
        )
        self.assertEqual(
            grammar.parse_arguments(["--developers", "forget", "daily"]),
            grammar.ForgetCommand("developer", ("daily",)),
        )

    def test_the_last_check_is_forgotten_only_without_names(self):
        self.assertEqual(
            grammar.parse_arguments(["forget", "--last-run"]),
            grammar.ForgetLastRunCommand("repository"),
        )
        self.assertEqual(
            grammar.parse_arguments(["-d", "forget", "--last-run"]),
            grammar.ForgetLastRunCommand("developer"),
        )
        for arguments, message in (
            (["forget", "--last-run", "a/b"], "--last-run cannot be combined with an IDENTIFIER"),
            (["forget"], "name at least one IDENTIFIER, or use --last-run"),
        ):
            with self.subTest(arguments=arguments):
                status, _, errors = answer(*arguments)
                self.assertEqual(status, 2)
                self.assertTrue(errors.endswith(f"error: {message}\n"), errors)

    def test_completion_takes_a_known_shell(self):
        for shell in grammar.SHELLS:
            self.assertEqual(
                grammar.parse_arguments(["completion", shell]), grammar.CompletionCommand(shell)
            )

    def test_forget_treats_words_after_the_terminator_as_identifiers(self):
        self.assertEqual(
            grammar.parse_arguments(["forget", "--", "--json", "daily"]),
            grammar.ForgetCommand("repository", ("--json", "daily")),
        )
        self.assertEqual(
            grammar.parse_arguments(["forget", "--", "--developers", "alice"]),
            grammar.ForgetCommand("repository", ("--developers", "alice")),
        )
        self.assertEqual(
            grammar.parse_arguments(["forget", "alice", "--developers", "bob", "--", "--json"]),
            grammar.ForgetCommand("developer", ("alice", "bob", "--json")),
        )

    def test_fetch_distinguishes_recording_from_output_format(self):
        command = grammar.parse_arguments(["--lang=Python", "weekly", "--json", "--peek"])
        if not isinstance(command, grammar.FetchCommand):
            self.fail("expected a fetch command")
        self.assertEqual(
            command.request.pages,
            (
                Page("repository", "weekly", "Python", source="github"),
                Page("repository", "weekly", "Python", source="bestgithubrepos-trending"),
                Page("repository", "weekly", "Python", source="bestgithubrepos-picks"),
            ),
        )
        self.assertFalse(command.request.record)
        self.assertTrue(command.as_json)

    def test_short_options_mean_the_same_as_the_long_ones(self):
        cases = (
            (
                ["daily", "-l", "rust", "-p", "-n", "5"],
                ["daily", "--language", "rust", "--peek", "--limit", "5"],
            ),
            (["-pol", "rust"], ["--peek", "--open", "--language", "rust"]),
            (["weekly", "-d"], ["weekly", "--developers"]),
            (["history", "-d", "-o", "-n3"], ["history", "--developers", "--open", "--limit", "3"]),
            (["forget", "-d", "alice"], ["forget", "--developers", "alice"]),
        )
        for short, long in cases:
            with self.subTest(short=short):
                self.assertEqual(grammar.parse_arguments(short), grammar.parse_arguments(long))

    def test_several_lists_are_checked_in_daily_weekly_monthly_order(self):
        def ranges(*arguments: str) -> list[str]:
            command = grammar.parse_arguments([*arguments, "--source", "github"])
            if not isinstance(command, grammar.FetchCommand):
                self.fail("expected a fetch command")
            return [page.time_range for page in command.request.pages]

        self.assertEqual(ranges("monthly", "daily"), ["daily", "monthly"])
        self.assertEqual(
            ranges("--peek", "weekly", "--json", "daily", "weekly"), ["daily", "weekly"]
        )
        self.assertEqual(ranges("--language", "weekly", "daily"), ["daily"])
        self.assertEqual(ranges("all"), ["daily", "weekly", "monthly"])
        self.assertEqual(ranges(), ["daily", "weekly", "monthly"])

    def test_fetch_limit_is_optional_and_history_keeps_its_default(self):
        unlimited = grammar.parse_arguments(["daily"])
        limited = grammar.parse_arguments(["daily", "--limit", "20"])
        history = grammar.parse_arguments(["history"])
        if not (
            isinstance(unlimited, grammar.FetchCommand)
            and isinstance(limited, grammar.FetchCommand)
            and isinstance(history, grammar.HistoryCommand)
        ):
            self.fail("expected two fetch commands and a history command")
        self.assertIsNone(unlimited.request.limit)
        self.assertEqual(limited.request.limit, 20)
        self.assertEqual(history.limit, 50)

    def test_one_part_of_bestgithubrepos_can_be_chosen(self):
        def sources(*names: str) -> list[str]:
            options = [argument for name in names for argument in ("--source", name)]
            command = grammar.parse_arguments(["daily", *options])
            if not isinstance(command, grammar.FetchCommand):
                self.fail("expected a fetch command")
            return [page.source for page in command.request.pages]

        self.assertEqual(sources("bestgithubrepos-picks"), ["bestgithubrepos-picks"])
        self.assertEqual(sources("bestgithubrepos-trending"), ["bestgithubrepos-trending"])
        self.assertEqual(
            sources("github", "bestgithubrepos-trending"), ["github", "bestgithubrepos-trending"]
        )
        self.assertEqual(
            sources("bestgithubrepos-picks", "bestgithubrepos"),
            ["bestgithubrepos-picks", "bestgithubrepos-trending"],
        )

    def test_source_option_filters_and_combines_sources(self):
        github_only = grammar.parse_arguments(["daily", "--source", "github"])
        bgr_only = grammar.parse_arguments(["daily", "--source", "bestgithubrepos"])
        combined = grammar.parse_arguments(
            ["daily", "--source", "bestgithubrepos", "--source", "github"]
        )
        if not (
            isinstance(github_only, grammar.FetchCommand)
            and isinstance(bgr_only, grammar.FetchCommand)
            and isinstance(combined, grammar.FetchCommand)
        ):
            self.fail("expected fetch commands")

        self.assertEqual(github_only.request.pages, (Page("repository", "daily", source="github"),))
        self.assertEqual(
            bgr_only.request.pages,
            (
                Page("repository", "daily", source="bestgithubrepos-trending"),
                Page("repository", "daily", source="bestgithubrepos-picks"),
            ),
        )
        self.assertEqual(
            combined.request.pages,
            (
                Page("repository", "daily", source="bestgithubrepos-trending"),
                Page("repository", "daily", source="bestgithubrepos-picks"),
                Page("repository", "daily", source="github"),
            ),
        )


class HelpTests(unittest.TestCase):
    """Tests for the help texts and for the `help` command."""

    def test_every_help_fits_80_columns(self):
        for command in ("all", "history", "forget", "completion"):
            with self.subTest(command=command):
                status, output, _ = answer(command, "--help")
                self.assertEqual(status, 0)
                self.assertLessEqual(max(len(line) for line in output.splitlines()), 80)

    def test_names_are_not_broken_at_their_hyphens(self):
        for columns in range(60, 121, 5):
            with self.subTest(columns=columns):
                _, output, _ = answer("--help", columns=columns)
                self.assertNotRegex(output, r"\w-\n")
                self.assertIn("bestgithubrepos-trending", output)

    def test_the_help_command_prints_the_help_of_a_command_or_the_overview(self):
        for command in ("daily", "history", "forget", "completion"):
            self.assertEqual(answer("help", command), answer(command, "--help"))
        self.assertEqual(answer("help"), answer("--help"))
        self.assertEqual(answer("help", "help"), answer("--help"))
        self.assertEqual(answer("help", "--help"), answer("--help"))
        self.assertEqual(answer("history", "help", "-h"), answer("history", "-h"))

    def test_help_and_the_version_are_there_whatever_else_is_wrong(self):
        mistakes = (
            ["--sorce", "github"],
            ["-x"],
            ["--l", "rust"],
            ["--search", "agent"],
            ["--limit", "none"],
            ["--json", "--open"],
            ["weakly"],
            ["all", "daily"],
        )
        for mistake in mistakes:
            for question in ("--help", "-h", "--he", "-ph", "--version"):
                with self.subTest(mistake=mistake, question=question):
                    self.assertEqual(answer(*mistake, question), answer(question))
                    self.assertEqual(answer(question, *mistake), answer(question))
        self.assertEqual(answer("forget", "--all", "a/b", "-h"), answer("forget", "-h"))

    def test_a_value_or_a_name_that_reads_like_help_is_no_request_for_it(self):
        search = grammar.parse_arguments(["history", "--search=--help"])
        forget = grammar.parse_arguments(["forget", "--", "--help"])

        self.assertEqual(
            search,
            grammar.HistoryCommand(
                "repository", 50, (), "--help", as_json=False, open_entries=False
            ),
        )
        self.assertEqual(forget, grammar.ForgetCommand("repository", ("--help",)))

    def test_the_overview_names_every_command(self):
        _, output, _ = answer("help")
        for command, text in grammar.COMMAND_HELP.items():
            self.assertRegex(output, rf"(?m)^  {command} +{re.escape(text)}$")

    def test_every_option_is_described_in_its_help(self):
        for group, (command, *_) in grammar.GROUP_COMMANDS.items():
            _, output, _ = answer(command, "--help")
            for option in grammar.OPTIONS:
                with self.subTest(command=command, option=option.flag):
                    # Before Python 3.13, the short form repeats the name of the value.
                    entry = rf"(?m)^  (-\w( {option.value})?, )?{option.flag}\b"
                    listed = re.search(entry, output) is not None
                    self.assertEqual(listed, group in option.help)


class SuggestionTests(unittest.TestCase):
    """Tests for how a mistyped word or option is answered."""

    def error(self, *arguments: str) -> str:
        """Return the error of a command line that must be rejected as a usage error."""
        status, output, errors = answer(*arguments)
        self.assertEqual((status, output), (2, ""))
        return errors.splitlines()[-1].partition("error: ")[2]

    def test_a_mistyped_word_gets_the_closest_one(self):
        cases = (
            (["dayly"], 'unknown command "dayly"; did you mean daily?'),
            (["Histroy"], 'unknown command "Histroy"; did you mean history?'),
            (["help", "forgt"], 'unknown command "forgt"; did you mean forget?'),
            (
                ["daily", "wekly"],
                'unexpected argument "wekly" (the command is "daily"); did you mean weekly?',
            ),
            (["--limt", "5"], "unrecognized option: --limt; did you mean --limit?"),
            (["history", "--serach=x"], "unrecognized option: --serach; did you mean --search?"),
            (["help", "--json"], 'unexpected argument "--json" (the command is "help")'),
            (["help", "forget", "it"], 'unexpected argument "it" (the command is "help")'),
            (["--verison"], "unrecognized option: --verison; did you mean --version?"),
            (
                ["--source", "githb"],
                'argument --source: unknown source "githb"; did you mean github?',
            ),
            (["completion", "bsh"], 'argument SHELL: unknown shell "bsh"; did you mean bash?'),
        )
        for arguments, message in cases:
            with self.subTest(arguments=arguments):
                self.assertEqual(self.error(*arguments), message)

    def test_a_word_that_resembles_nothing_gets_the_choices(self):
        cases = (
            (
                ["python"],
                'unknown command "python"; choose all, daily, weekly, monthly, history, forget, '
                "completion, or help",
            ),
            (["--colour"], "unrecognized option: --colour; see trending-new --help"),
            (["history", "-x"], "unrecognized option: -x; see trending-new history --help"),
            (
                ["--source", "reddit"],
                'argument --source: unknown source "reddit"; choose github, bestgithubrepos, '
                "bestgithubrepos-trending, or bestgithubrepos-picks",
            ),
            (
                ["completion", "powershell"],
                'argument SHELL: unknown shell "powershell"; choose bash, zsh, or fish',
            ),
        )
        for arguments, message in cases:
            with self.subTest(arguments=arguments):
                self.assertEqual(self.error(*arguments), message)

    def test_a_word_after_the_terminator_is_no_command(self):
        for arguments, word, command in (
            (["--", "daily"], "daily", "all"),
            (["--", "dayly"], "dayly", "all"),
            (["history", "--", "--json"], "--json", "history"),
        ):
            with self.subTest(arguments=arguments):
                message = f'unexpected argument "{word}" (the command is "{command}")'
                self.assertTrue(self.error(*arguments).startswith(message))
        self.assertEqual(
            grammar.parse_arguments(["daily", "--"]), grammar.parse_arguments(["daily"])
        )

    def test_an_unknown_option_is_named_before_anything_that_is_missing(self):
        self.assertEqual(
            self.error("forget", "--all"),
            "unrecognized option: --all; see trending-new forget --help",
        )

    def test_an_option_of_another_command_is_not_called_unknown(self):
        self.assertEqual(
            self.error("forget", "--language", "rust", "a/b"),
            "--language can only be used with all, daily, weekly, monthly, or history",
        )
        self.assertEqual(
            self.error("history", "-op"),
            "--peek can only be used with all, daily, weekly, or monthly",
        )

    def test_a_value_that_looks_like_a_mistake_is_left_alone(self):
        command = grammar.parse_arguments(["history", "--search=--limt", "-l", "wekly"])

        self.assertEqual(
            command,
            grammar.HistoryCommand(
                "repository", 50, ("wekly",), "--limt", as_json=False, open_entries=False
            ),
        )
        self.assertEqual(
            self.error("history", "--search", "--limt"),
            "argument --search: expected one argument",
        )


if __name__ == "__main__":
    unittest.main()
