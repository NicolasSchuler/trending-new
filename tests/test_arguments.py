"""Tests for command placement, option arity, and typed requests."""

import unittest

from trending_new import arguments as grammar
from trending_new.models import Page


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
        for option in grammar._OPTIONS:
            for group in option.help:
                command = grammar._GROUP_COMMANDS[group][0]
                sample_values = {"--limit": "5", "--source": "github"}
                value = sample_values.get(option.flag, "weekly")
                positionals = ["alice"] if group == "forget" else []
                for flag in (option.flag, option.flag[:-1], option.short):
                    if flag is None:
                        continue
                    forms = [[flag]]
                    if option.takes_value:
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


if __name__ == "__main__":
    unittest.main()
