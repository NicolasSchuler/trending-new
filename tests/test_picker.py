"""Tests for the interactive picker and for opening entries in the browser."""

import os
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from unittest.mock import patch

from tests.support import developer, repository
from trending_new import picker
from trending_new.errors import TrendingError

FZF = "/opt/tools/bin/fzf"
BUNDLE = "/run/bundle/lib"


class LabelTests(unittest.TestCase):
    """Tests for the one-line labels the picker shows."""

    def test_repository_labels_are_aligned_and_hold_the_whole_name(self):
        long_name = "an-organisation-with-a-long-name/and-a-repository-with-a-longer-one"
        entries = [
            repository(long_name, language="TypeScript", stars=123_800, gained_stars=1_234),
            repository("a/b", language="C", stars=7, gained_stars=3, description="Tiny."),
        ]

        first, second = picker.picker_labels(entries, with_range=False)

        padding = " " * (len(long_name) - len("a/b"))
        self.assertEqual(first, long_name + "  TypeScript  ★ 123.8k  ↑ 1.2k  A project.")
        self.assertEqual(second, "a/b" + padding + "  C           ★ 7       ↑ 3     Tiny.")

    def test_gains_name_their_range_when_asked(self):
        entry = repository("a/b", trending_range="weekly")

        self.assertIn("↑ 100 / wk", picker.picker_labels([entry], with_range=True)[0])
        self.assertNotIn("/ wk", picker.picker_labels([entry], with_range=False)[0])

    def test_a_curated_pick_says_so_in_place_of_its_gain(self):
        pick = repository("a/b", gained_stars=None, source="bestgithubrepos-picks")

        self.assertEqual(
            picker.picker_labels([pick], with_range=True),
            ["a/b  Python  ★ 1k  pick / day  A project."],
        )
        self.assertEqual(
            picker.picker_labels([pick], with_range=False), ["a/b  Python  ★ 1k  pick  A project."]
        )

    def test_columns_that_are_empty_for_every_entry_are_left_out(self):
        entry = repository("a/b", language=None, stars=None, gained_stars=None)

        self.assertEqual(picker.picker_labels([entry], with_range=True), ["a/b  A project."])

    def test_developer_labels_hold_login_name_and_popular_repository(self):
        entries = [developer("alice", "Alice A.", "alice/widget"), developer("bob-b", "Bob B.")]

        self.assertEqual(
            picker.picker_labels(entries, with_range=False),
            ["alice  Alice A.  alice/widget", "bob-b  Bob B."],
        )

    def test_developer_name_that_repeats_the_login_is_left_out(self):
        entries = [developer("alice", "Alice", "alice/widget")]

        self.assertEqual(picker.picker_labels(entries, with_range=False), ["alice  alice/widget"])

    def test_no_entries_give_no_labels(self):
        self.assertEqual(picker.picker_labels([], with_range=True), [])


class SelectionTests(unittest.TestCase):
    """Tests for picking entries with `fzf` or by typing numbers."""

    def setUp(self):
        """Create three repositories to choose from."""
        self.entries = [
            repository("first/one"),
            repository("second/two"),
            repository("third/three"),
        ]

    def select_with_fzf(self, returncode: int, stdout: str = ""):
        """Run the selection with `fzf` replaced by a stub.

        Args:
            returncode: The exit status the stub reports.
            stdout: What the stub prints, i.e. the lines the user selected.

        Returns:
            A tuple of the selected entries and the mock that replaced `subprocess.run`.
        """
        finished = subprocess.CompletedProcess([FZF], returncode, stdout=stdout)
        with (
            patch.object(picker.shutil, "which", return_value=FZF),
            patch.object(picker.subprocess, "run", return_value=finished) as run,
        ):
            return picker.select_entries(self.entries, with_range=False), run

    def test_fzf_selection_comes_back_in_listing_order(self):
        labels = picker.picker_labels(self.entries, with_range=False)

        selected, run = self.select_with_fzf(0, f"2\t{labels[2]}\n0\t{labels[0]}\n")

        self.assertEqual(selected, [self.entries[0], self.entries[2]])
        self.assertEqual(
            run.call_args.kwargs["input"].splitlines(),
            [f"{position}\t{label}" for position, label in enumerate(labels)],
        )

    def test_fzf_opens_below_the_listing_in_the_same_order(self):
        _, run = self.select_with_fzf(0)
        command = run.call_args.args[0]

        self.assertEqual(command[0], FZF)
        for option in ("--multi", "--height=60%", "--layout=reverse", "--with-nth=2.."):
            self.assertIn(option, command)

    def test_only_exact_submitted_records_can_be_selected(self):
        labels = picker.picker_labels(self.entries, with_range=False)
        defaults = {"FZF_DEFAULT_OPTS": "--print-query", "FZF_DEFAULT_OPTS_FILE": "options"}
        with patch.dict(os.environ, defaults):
            selected, run = self.select_with_fzf(0, f"2\n0\t{labels[2]}\n1\t{labels[1]}\n")
        self.assertEqual(selected, [self.entries[1]])
        self.assertTrue(defaults.keys().isdisjoint(run.call_args.kwargs["env"]))

    def test_fzf_startup_error_is_reported(self):
        with (
            patch.object(picker.shutil, "which", return_value=FZF),
            patch.object(subprocess, "run", side_effect=FileNotFoundError),
            self.assertRaisesRegex(TrendingError, "Could not run fzf"),
        ):
            picker.select_entries(self.entries, with_range=False)

    def test_mixed_kinds_are_rejected_before_selection(self):
        with self.assertRaises(ValueError):
            picker.select_entries([self.entries[0], developer("alice")], with_range=False)

    def test_only_the_selection_is_captured_so_fzf_can_draw_and_report_errors(self):
        _, run = self.select_with_fzf(0)

        self.assertEqual(run.call_args.kwargs["stdout"], subprocess.PIPE)
        self.assertNotIn("stderr", run.call_args.kwargs)
        self.assertNotIn("capture_output", run.call_args.kwargs)

    def test_cancelling_fzf_or_matching_nothing_selects_nothing(self):
        for returncode in (130, 1):
            with self.subTest(returncode=returncode):
                self.assertEqual(self.select_with_fzf(returncode)[0], [])

    def test_failing_fzf_is_an_error(self):
        with self.assertRaisesRegex(TrendingError, "fzf failed with status 2"):
            self.select_with_fzf(2)

    def select_by_number(self, *answers: str) -> tuple[list, str, str]:
        """Run the selection without `fzf`, typing `answers` at the prompt.

        Args:
            *answers: The typed lines without their line breaks; the input ends after them.

        Returns:
            A tuple of the selected entries, what was printed to stdout, and what was printed
            to stderr.
        """
        typed = StringIO("".join(f"{answer}\n" for answer in answers))
        output, prompt = StringIO(), StringIO()
        with (
            patch.object(picker.shutil, "which", return_value=None),
            patch.object(sys, "stdin", typed),
            redirect_stdout(output),
            redirect_stderr(prompt),
        ):
            selected = picker.select_entries(self.entries, with_range=False)
        return selected, output.getvalue(), prompt.getvalue()

    def test_without_fzf_the_entries_are_numbered_and_chosen_by_number(self):
        selected, output, prompt = self.select_by_number(" 3, 1 ")

        self.assertEqual(selected, [self.entries[0], self.entries[2]])
        self.assertEqual(
            prompt.splitlines(),
            [
                "1  first/one",
                "2  second/two",
                "3  third/three",
                "Enter numbers such as 1,3-5, a for all, or q to cancel.",
                "Open> ",
            ],
        )
        self.assertEqual(output, "", "the prompt is not a result, so it stays off stdout")

    def test_typed_answers(self):
        cases = (
            ("a", [0, 1, 2]),
            ("ALL", [0, 1, 2]),
            ("", []),
            ("q", []),
            ("Quit", []),
            ("2", [1]),
            ("2 3", [1, 2]),
            ("2,2,1", [0, 1]),
            ("1-3", [0, 1, 2]),
            ("3 - 2", [1, 2]),
            ("1, 2-3", [0, 1, 2]),
        )
        for answer, positions in cases:
            with self.subTest(answer=answer):
                selected, _, _ = self.select_by_number(answer)
                self.assertEqual(selected, [self.entries[position] for position in positions])

    def test_end_of_input_selects_nothing_and_ends_the_prompt_line(self):
        selected, _, prompt = self.select_by_number()

        self.assertEqual(selected, [])
        self.assertTrue(prompt.endswith("Open> \n"), prompt)

    def test_an_answer_that_cannot_be_used_is_explained_and_asked_for_again(self):
        cases = (
            ("first", '"first" is not a number or a range such as 3-5.'),
            ("1,-2", '"-2" is not a number or a range such as 3-5.'),
            ("2-", '"2-" is not a number or a range such as 3-5.'),
            (",", '"," is not a number or a range such as 3-5.'),
            ("999", "There is no number 999. Choose from 1 to 3."),
            ("0", "There is no number 0. Choose from 1 to 3."),
            ("2-9", "There is no number 9. Choose from 1 to 3."),
            ("9" * 5000, "is not a number or a range such as 3-5."),
        )
        for answer, explanation in cases:
            with self.subTest(answer=answer[:10]):
                selected, _, prompt = self.select_by_number(answer, "2")

                self.assertEqual(selected, [self.entries[1]], "the second answer counts")
                self.assertIn(explanation, prompt)
                self.assertEqual(prompt.count("Open> "), 2)

    def test_input_failure_is_reported_as_a_picker_error(self):
        with (
            patch.object(picker.shutil, "which", return_value=None),
            patch.object(sys, "stdin") as terminal,
            redirect_stderr(StringIO()),
            self.assertRaisesRegex(TrendingError, "Could not read the answer"),
        ):
            terminal.readline.side_effect = OSError("input unavailable")
            picker.select_entries(self.entries, with_range=False)


class OpenTests(unittest.TestCase):
    """Tests for opening entries in the browser."""

    def test_browser_startup_error_is_a_warning(self):
        errors = StringIO()
        with (
            patch.object(picker.webbrowser, "open_new_tab", side_effect=OSError),
            redirect_stderr(errors),
            redirect_stdout(StringIO()),
        ):
            picker.open_entries([repository("owner/project")])
        self.assertIn("no browser could be opened", errors.getvalue())

    def open(self, *, opened: bool) -> tuple[str, str, list]:
        """Open two entries with the browser replaced by a stub that reports `opened`.

        Returns:
            A tuple of what was printed to stdout, what was printed to stderr, and the URLs
            handed to the browser.
        """
        entries = [repository("owner/project"), developer("alice")]
        output, errors = StringIO(), StringIO()
        with (
            patch.object(picker.webbrowser, "open_new_tab", return_value=opened) as browser,
            redirect_stdout(output),
            redirect_stderr(errors),
        ):
            picker.open_entries(entries)
        urls = [call.args[0] for call in browser.call_args_list]
        return output.getvalue(), errors.getvalue(), urls

    def test_each_entry_is_announced_and_opened(self):
        output, errors, urls = self.open(opened=True)

        self.assertEqual(urls, ["https://github.com/owner/project", "https://github.com/alice"])
        self.assertEqual(
            output, "Opening https://github.com/owner/project\nOpening https://github.com/alice\n"
        )
        self.assertEqual(errors, "")

    def open_many(self, count: int, answer: str = "") -> tuple[int, str]:
        """Open `count` entries, typing `answer` if there is a question.

        Returns:
            A tuple of how many pages were opened and what was printed to stderr.
        """
        entries = [repository(f"owner/project-{number}") for number in range(count)]
        prompt = StringIO()
        with (
            patch.object(picker.webbrowser, "open_new_tab", return_value=True) as browser,
            patch.object(sys, "stdin", StringIO(f"{answer}\n")),
            redirect_stdout(StringIO()),
            redirect_stderr(prompt),
        ):
            picker.open_entries(entries)
        return browser.call_count, prompt.getvalue()

    def test_many_pages_are_opened_only_after_a_confirmation(self):
        many = picker.MANY_PAGES + 1
        question = f"Open {many} pages in your browser? [y/N] "

        self.assertEqual(self.open_many(picker.MANY_PAGES), (picker.MANY_PAGES, ""))
        for answer in ("y", "YES"):
            self.assertEqual(self.open_many(many, answer), (many, question))
        for answer in ("", "n", "a"):
            self.assertEqual(self.open_many(many, answer), (0, f"{question}Nothing was opened.\n"))

    def test_browser_that_could_not_be_started_is_reported(self):
        _, errors, _ = self.open(opened=False)

        self.assertEqual(
            errors.splitlines(),
            [
                "trending-new: no browser could be opened for https://github.com/owner/project",
                "trending-new: no browser could be opened for https://github.com/alice",
            ],
        )


class LibraryPathTests(unittest.TestCase):
    """Tests for hiding the standalone executable's library path from other programs."""

    def inside(self, environment: dict[str, str], *, frozen: bool) -> tuple[str | None, str | None]:
        """Return `LD_LIBRARY_PATH` as seen inside the block and after it.

        Args:
            environment: The variables the process starts with.
            frozen: Whether to pretend to be the standalone executable.
        """
        with (
            patch.dict(os.environ, environment, clear=True),
            patch.object(sys, "frozen", new=frozen, create=True),
        ):
            with picker.system_library_path():
                during = os.environ.get("LD_LIBRARY_PATH")
            return during, os.environ.get("LD_LIBRARY_PATH")

    def test_standalone_executable_restores_the_original_path_for_the_block(self):
        environment = {"LD_LIBRARY_PATH": BUNDLE, "LD_LIBRARY_PATH_ORIG": "/usr/local/lib"}

        self.assertEqual(self.inside(environment, frozen=True), ("/usr/local/lib", BUNDLE))

    def test_standalone_executable_removes_a_path_that_was_not_set_before(self):
        self.assertEqual(self.inside({"LD_LIBRARY_PATH": BUNDLE}, frozen=True), (None, BUNDLE))

    def test_path_comes_back_when_the_block_fails(self):
        with (
            patch.dict(os.environ, {"LD_LIBRARY_PATH": BUNDLE}, clear=True),
            patch.object(sys, "frozen", new=True, create=True),
        ):
            with self.assertRaises(RuntimeError), picker.system_library_path():
                raise RuntimeError
            self.assertEqual(os.environ["LD_LIBRARY_PATH"], BUNDLE)

    def test_ordinary_installation_leaves_the_path_alone(self):
        environment = {"LD_LIBRARY_PATH": "/opt/lib", "LD_LIBRARY_PATH_ORIG": "/usr/local/lib"}

        self.assertEqual(self.inside(environment, frozen=False), ("/opt/lib", "/opt/lib"))
        self.assertEqual(self.inside({}, frozen=True), (None, None))


if __name__ == "__main__":
    unittest.main()
