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
                value = "5" if option.flag == "--limit" else "weekly"
                positionals = ["alice"] if group == "forget" else []
                for flag in (option.flag, option.flag[:-1]):
                    forms = [[flag, value], [f"{flag}={value}"]] if option.takes_value else [[flag]]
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
        self.assertEqual(command.request.pages, (Page("repository", "weekly", "Python"),))
        self.assertFalse(command.request.record)
        self.assertTrue(command.as_json)


if __name__ == "__main__":
    unittest.main()
