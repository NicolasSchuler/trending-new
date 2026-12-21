"""Tests for the command line: what each command prints, records, and reports."""

import json
import os
import re
import sqlite3
import subprocess
import sys
import threading
import unittest
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from io import StringIO
from pathlib import Path
from typing import get_args
from unittest.mock import MagicMock, Mock, patch

from rich.console import Console

from tests.support import StateTestCase, TerminalStream, developer, repository
from trending_new import PROJECT_URL, __version__, cli, fetch, motion, picker, store
from trending_new.arguments import SHELLS, Command
from trending_new.completion import completion_script
from trending_new.errors import PageError, TrendingError
from trending_new.models import Entry, FetchedPages, Page, Retry

UNSET_VARIABLES = ("NO_COLOR", "FORCE_COLOR", "TTY_COMPATIBLE", motion.MOTION_VARIABLE)


@dataclass(frozen=True)
class Result:
    """What a run of the command line left behind.

    Attributes:
        status: The exit status, as passed to `sys.exit`.
        stdout: Everything printed to stdout.
        stderr: Everything printed to stderr.
    """

    status: int | str | None
    stdout: str
    stderr: str


class CliTestCase(StateTestCase):
    """A test case that runs the command line in-process against temporary state."""

    def run_cli(
        self,
        *arguments: str,
        pages: Callable[[Page], list[Entry]] | None = None,
        stdin_is_terminal: bool = True,
        stdout: StringIO | None = None,
        environment: Mapping[str, str] | None = None,
    ) -> Result:
        """Run `cli.main` and return its exit status and output.

        Args:
            *arguments: The command-line arguments, without the program name.
            pages: Stand-in for fetching one page: it is called with the page and returns its
                entries or raises. Without it, any attempt to fetch fails the test.
            stdin_is_terminal: Whether stdin reports itself as a terminal.
            stdout: The stream that stands in for stdout; a `StringIO` by default.
            environment: Extra environment variables for the run.
        """
        output = StringIO() if stdout is None else stdout
        errors = StringIO()
        stdin = Mock()
        stdin.isatty.return_value = stdin_is_terminal
        variables = {
            name: value for name, value in os.environ.items() if name not in UNSET_VARIABLES
        }
        variables.update({"COLUMNS": "100"}, **(environment or {}))

        def fetch_entries(requested: Sequence[Page], **options: object) -> dict[Page, list[Entry]]:
            if pages is None:
                self.fail(f"unexpected fetch of {requested}")
            return {page: pages(page) for page in requested}

        with ExitStack() as stack:
            stack.enter_context(patch.dict(os.environ, variables, clear=True))
            stack.enter_context(patch.object(sys, "stdin", stdin))
            stack.enter_context(patch.object(fetch, "fetch_entries", side_effect=fetch_entries))
            stack.enter_context(redirect_stdout(output))
            stack.enter_context(redirect_stderr(errors))
            raised = stack.enter_context(self.assertRaises(SystemExit))
            cli.main(list(arguments))
        value = output.getvalue() if not output.closed else ""
        return Result(raised.exception.code, value, errors.getvalue())


def one_per_range(page: Page) -> list[Entry]:
    """Return one repository named after the range of `page`."""
    return [repository(f"owner/{page.time_range}", trending_range=page.time_range)]


class FetchCommandTests(CliTestCase):
    """Tests for the commands that fetch Trending pages."""

    def test_an_unverified_page_is_reported_and_its_entries_stay_new(self):
        def html(page: Page, **options: object) -> str:
            menu = (
                ""
                if page.time_range == "weekly"
                else (
                    '<details id="select-menu-language"><summary>'
                    '<span data-menu-button="">Rust</span></summary></details>'
                )
            )
            href = f"/org/{page.time_range}"
            return f'{menu}<article class="Box-row"><h2><a href="{href}">repo</a></h2></article>'

        with patch.object(fetch, "_fetch_html", side_effect=html):
            result = self.run_cli(
                "--language",
                "rust",
                "--source",
                "github",
                pages=lambda page: fetch.parsing.parse_page(html(page), page),
            )

        self.assertEqual(result.status, 0)
        self.assertIn(
            "trending-new: Could not check GitHub Trending (weekly rust): the page does not "
            'confirm the language "rust".',
            result.stderr,
        )
        self.assertNotIn("org/weekly", result.stdout)
        self.assertEqual(self.seen_identifiers(), {"org/daily", "org/monthly"})

    def test_default_command_checks_all_ranges_and_shows_each_entry_once(self):
        def repositories(*names: str, time_range: str) -> list[Entry]:
            return [repository(f"owner/{name}", trending_range=time_range) for name in names]

        listed = {
            "daily": repositories("shared", time_range="daily"),
            "weekly": repositories("Shared", "weekly", time_range="weekly"),
            "monthly": repositories("shared", "weekly", "monthly", time_range="monthly"),
        }
        requested: list[Page] = []

        def pages(page: Page) -> list[Entry]:
            requested.append(page)
            if page.source == "bestgithubrepos-trending" and page.time_range == "daily":
                return [repository("owner/shared"), repository("owner/bgr-trending")]
            if page.source == "bestgithubrepos-picks" and page.time_range == "daily":
                return [
                    repository("owner/bgr-trending", gained_stars=None, language_color=None),
                    repository("owner/bgr-pick", gained_stars=None, language_color=None),
                ]
            if page.source != "github":
                return []
            return listed[page.time_range]

        first = self.run_cli(pages=pages)
        second = self.run_cli(pages=pages)

        self.assertEqual((first.status, first.stderr), (0, ""))
        self.assertEqual(len(requested[:9]), 9)
        self.assertCountEqual(
            [page for page in requested[:9] if page.source == "github"],
            [Page("repository", r) for r in ("daily", "weekly", "monthly")],
        )
        lines = first.stdout.splitlines()
        headings = [line.rstrip("━─ ") for line in lines if line.endswith(("━", "─"))]
        self.assertEqual(
            headings,
            [
                "Daily · 3 new repositories",
                "GitHub Trending · 1 new",
                "Best GitHub Repos trending · 1 new",
                "Best GitHub Repos picks · 1 new",
                "Weekly · 1 new repository",
                "GitHub Trending",
                "Monthly · 1 new repository",
                "GitHub Trending",
                "",
            ],
        )
        self.assertIn("also weekly · monthly · Best GitHub Repos trending", lines)
        self.assertEqual(
            lines[-4:],
            [
                "5 new repositories · daily 3 · weekly 1 · monthly 1",
                "GitHub Trending 3 · Best GitHub Repos trending 1 · Best GitHub Repos picks 1",
                "★ total stars · ↑ gained in the list's period",
                "recorded in your history",
            ],
        )
        expected_ids = {
            "owner/shared",
            "owner/weekly",
            "owner/monthly",
            "owner/bgr-trending",
            "owner/bgr-pick",
        }
        for identifier in expected_ids:
            self.assertEqual(first.stdout.casefold().count(identifier), 1, identifier)
        self.assertEqual(self.seen_identifiers(), expected_ids)
        self.assertEqual(
            second.stdout,
            "Nothing new · 5 repositories checked across 3 lists · last new entry just now\n",
        )

    def test_source_flag_restricts_which_sources_are_fetched(self):
        requested: list[Page] = []

        def pages(page: Page) -> list[Entry]:
            requested.append(page)
            return [repository(f"owner/{page.source}")]

        github = self.run_cli("daily", "--source", "github", "--peek", pages=pages)
        self.assertEqual(github.status, 0)
        self.assertEqual(requested, [Page("repository", "daily", source="github")])

        requested.clear()
        bgr = self.run_cli("daily", "--source", "bestgithubrepos", "--peek", pages=pages)
        self.assertEqual(bgr.status, 0)
        self.assertCountEqual(
            requested,
            [
                Page("repository", "daily", source="bestgithubrepos-trending"),
                Page("repository", "daily", source="bestgithubrepos-picks"),
            ],
        )
        self.assertIn("Best GitHub Repos trending · 1 new ─", bgr.stdout)
        self.assertIn("Best GitHub Repos picks · 1 new ─", bgr.stdout)

        requested.clear()
        picks = self.run_cli("daily", "--source", "bestgithubrepos-picks", "--peek", pages=pages)
        self.assertEqual(picks.status, 0)
        self.assertEqual(requested, [Page("repository", "daily", source="bestgithubrepos-picks")])

    def test_one_range_is_fetched_per_language_with_the_spoken_language(self):
        requested: list[Page] = []

        def pages(page: Page) -> list[Entry]:
            requested.append(page)
            return [repository(f"owner/{page.language}")]

        languages = ("--language", "python", "--language", "rust", "--language", "Python")
        result = self.run_cli("daily", *languages, "--spoken-language", "en", pages=pages)

        self.assertCountEqual(
            requested,
            [
                Page("repository", "daily", "python", "en"),
                Page("repository", "daily", "rust", "en"),
            ],
        )
        self.assertIn("GitHub Trending · python · spoken language en · 1 new ─", result.stdout)
        self.assertIn("GitHub Trending · rust · spoken language en · 1 new ─", result.stdout)

    def test_developers_are_tracked_separately_from_repositories(self):
        self.record(repository("alice/project"))

        result = self.run_cli(
            "weekly", "--developers", pages=lambda page: [developer("alice", "Alice A.")]
        )

        lines = result.stdout.splitlines()
        self.assertTrue(lines[0].startswith("Weekly · 1 new developer ━"), lines[0])
        self.assertIn("Alice A.", result.stdout)
        self.assertEqual(lines[-2:], ["1 new developer", "recorded in your history"])

    def test_nothing_trending_is_not_reported_as_nothing_new(self):
        result = self.run_cli("daily", "--language", "cobol", pages=lambda page: [])

        self.assertEqual(
            result.stdout,
            "Nothing trending · no repositories listed for these filters right now\n",
        )
        github_only = self.run_cli(
            "daily", "--language", "cobol", "--source", "github", pages=lambda page: []
        )
        self.assertEqual(
            github_only.stdout,
            "Nothing trending · GitHub lists no repositories for these filters right now\n",
        )

    def test_peek_records_nothing_but_shows_each_entry_once(self):
        shared = repository("owner/shared")
        listed = {"daily": [shared], "weekly": [shared, repository("owner/weekly")], "monthly": []}

        def pages(page: Page) -> list[Entry]:
            return listed[page.time_range]

        first = self.run_cli("--peek", "--json", pages=pages)
        second = self.run_cli("--peek", "--json", pages=pages)

        self.assertEqual(
            [record["identifier"] for record in json.loads(first.stdout)],
            ["owner/shared", "owner/weekly"],
        )
        self.assertEqual(first.stdout, second.stdout)
        self.assertFalse(self.state_file.exists())

    def test_a_preview_and_a_recording_check_say_which_they_were(self):
        preview = self.run_cli("daily", "--peek", pages=one_per_range).stdout.splitlines()
        recording = self.run_cli("daily", pages=one_per_range).stdout.splitlines()

        self.assertEqual(preview[:-1], recording[:-1])
        self.assertEqual(preview[-1], "preview · nothing was recorded")
        self.assertEqual(recording[-1], "recorded in your history")

    def test_only_a_long_first_check_explains_how_to_start_smaller(self):
        def pages(page: Page) -> list[Entry]:
            return [repository(f"owner/{page.time_range}-{number}") for number in range(41)]

        first = self.run_cli("daily", "--source", "github", pages=pages)
        second = self.run_cli("weekly", "--source", "github", pages=pages)

        advice = "Undo with trending-new forget --last-run, then use --limit 20."
        self.assertIn(advice, first.stdout)
        self.assertNotIn(advice, second.stdout)

    def test_peek_works_while_another_run_holds_the_write_lock(self):
        writer = self.connect()
        writer.execute("BEGIN IMMEDIATE")
        self.addCleanup(writer.rollback)

        result = self.run_cli("daily", "--peek", pages=one_per_range)

        self.assertEqual(result.status, 0, result.stderr)
        self.assertIn("owner/daily", result.stdout)

    def test_json_holds_the_new_entries_and_records_them(self):
        entry = repository("owner/project", language=None, description="")

        first = self.run_cli("daily", "--json", pages=lambda page: [entry])
        second = self.run_cli("daily", "--json", pages=lambda page: [entry])

        [record] = json.loads(first.stdout)
        self.assertEqual(record["kind"], "repository")
        self.assertEqual(record["identifier"], "owner/project")
        self.assertIsNone(record["language"])
        self.assertIsNone(record["description"])
        self.assertIsNone(record["first_seen_at"])
        self.assertEqual(record["gained_stars"], 100)
        self.assertEqual(second.stdout, "[]\n")
        self.assertEqual(self.seen_identifiers(), {"owner/project"})

    def test_a_limit_shows_and_records_the_top_of_each_list_and_says_what_remains(self):
        def pages(page: Page) -> list[Entry]:
            return [repository(f"owner/{page.time_range}-{number}") for number in range(3)]

        first = self.run_cli("daily", "weekly", "--source", "github", "-n", "4", pages=pages)
        second = self.run_cli("daily", "weekly", "--source", "github", "--json", pages=pages)

        lines = first.stdout.splitlines()
        self.assertTrue(lines[0].startswith("Daily · 2 new repositories ━"), lines[0])
        self.assertIn("4 of 6 new repositories · daily 2 · weekly 2", lines)
        self.assertIn("2 more not shown · they stay new", lines)
        self.assertEqual((first.stderr, second.stderr), ("", ""))
        self.assertEqual(
            [record["identifier"] for record in json.loads(second.stdout)],
            ["owner/daily-2", "owner/weekly-2"],
        )

    def test_json_names_the_further_lists_of_an_entry(self):
        def pages(page: Page) -> list[Entry]:
            return [repository("a/b", trending_range=page.time_range, source=page.source)]

        fetched = self.run_cli("daily", "weekly", "--source", "github", "--json", pages=pages)
        history = self.run_cli("history", "--json")

        self.assertEqual(
            json.loads(fetched.stdout)[0]["also_listed"],
            [{"trending_range": "weekly", "source": "github"}],
        )
        self.assertIsNone(json.loads(history.stdout)[0]["also_listed"], "it is not recorded")

    def test_json_with_a_limit_says_on_stderr_that_entries_were_left_out(self):
        def pages(page: Page) -> list[Entry]:
            return [repository(f"owner/{number}") for number in range(3)]

        result = self.run_cli("daily", "--source", "github", "--json", "-n", "2", pages=pages)
        rest = self.run_cli("daily", "--source", "github", "--json", "-n", "2", pages=pages)

        self.assertEqual(result.status, 0)
        self.assertEqual(len(json.loads(result.stdout)), 2)
        self.assertEqual(result.stderr, "1 more new repository not shown because of --limit.\n")
        self.assertEqual((len(json.loads(rest.stdout)), rest.stderr), (1, ""))

    def test_all_developers_skip_the_daily_list_that_bestgithubrepos_lacks(self):
        requested: list[Page] = []

        def pages(page: Page) -> list[Entry]:
            requested.append(page)
            return [developer("alice")]

        result = self.run_cli("--developers", "--source", "bestgithubrepos", "--peek", pages=pages)

        self.assertEqual((result.status, result.stderr), (0, ""))
        self.assertCountEqual(
            requested,
            [
                Page("developer", period, source="bestgithubrepos-trending")
                for period in ("weekly", "monthly")
            ],
        )

    def test_the_source_of_an_entry_survives_json_history_and_the_listing(self):
        def pages(page: Page) -> list[Entry]:
            gained = None if page.source == "bestgithubrepos-picks" else 100
            name = f"owner/{page.source}"
            return [
                repository(
                    name, gained_stars=gained, trending_range=page.time_range, source=page.source
                )
            ]

        fetched = self.run_cli("weekly", "--json", pages=pages)
        history = self.run_cli("history", "--json")
        listing = self.run_cli("history")

        sources = ["github", "bestgithubrepos-trending", "bestgithubrepos-picks"]
        self.assertEqual([record["source"] for record in json.loads(fetched.stdout)], sources)
        self.assertEqual([record["source"] for record in json.loads(history.stdout)], sources)
        [pick] = [line for line in listing.stdout.splitlines() if "bestgithubrepos-picks" in line]
        self.assertTrue(pick.rstrip().endswith("pick / wk"), pick)


def without_best_github_repos(page: Page) -> list[Entry]:
    """Answer like `one_per_range` while Best GitHub Repos is down."""
    if page.site == "Best GitHub Repos":
        raise PageError("the server answered HTTP 503", "Try later.", site_is_down=True)
    return one_per_range(page)


class IncompleteCheckTests(CliTestCase):
    """Tests for checks in which some pages are missing."""

    def test_a_site_that_is_down_does_not_hide_the_others(self):
        incomplete = self.run_cli("daily", pages=without_best_github_repos)
        complete = self.run_cli("daily", pages=lambda page: [repository(f"owner/{page.source}")])

        self.assertEqual(incomplete.status, 0)
        self.assertIn("owner/daily", incomplete.stdout)
        self.assertEqual(
            incomplete.stderr.splitlines(),
            [
                "trending-new: Could not check Best GitHub Repos: the server answered HTTP 503. "
                "Try later.",
                "trending-new: Everything else was checked, and what is missing stays new. "
                "Use only --source github to check without Best GitHub Repos.",
            ],
        )
        self.assertIn("owner/bestgithubrepos-picks", complete.stdout, "it was not marked as seen")

    def test_the_advice_about_sources_works_when_it_is_followed(self):
        def without(site: str) -> Callable[[Page], list[Entry]]:
            def pages(page: Page) -> list[Entry]:
                if page.site == site:
                    raise PageError("the connection failed", site_is_down=True)
                return [developer("alice")] if page.kind == "developer" else one_per_range(page)

            return pages

        github, best = "GitHub", "Best GitHub Repos"
        for command, sources, down, advice in (
            (["daily"], [], best, "github"),
            (["daily"], [], github, "bestgithubrepos"),
            (["weekly", "-d"], [], github, "bestgithubrepos-trending"),
            # The source that works is named already, so adding it once more changes nothing.
            (["daily"], ["github", "bestgithubrepos-picks"], best, "github"),
            # Only GitHub has a daily list of developers, so nothing can replace it.
            (["daily", "weekly", "-d"], [], github, None),
        ):
            with self.subTest(command=command, sources=sources, down=down):
                options = [f"--source={source}" for source in sources]
                result = self.run_cli(*command, *options, "--peek", pages=without(down))
                named = re.search(
                    r" Use only --source (\S+) to check without (.+)\.\n", result.stderr
                )

                self.assertEqual(named and named.groups(), advice and (advice, down))
                self.assertNotIn("Add --source", result.stderr)
                if advice:
                    followed = self.run_cli(
                        *command, f"--source={advice}", "--peek", pages=without(down)
                    )
                    self.assertEqual((followed.status, followed.stderr), (0, ""))

    def test_json_stays_complete_in_itself_when_a_page_is_missing(self):
        def pages(page: Page) -> list[Entry]:
            if page.time_range == "weekly":
                raise PageError("the server answered HTTP 404", "Look for an update.")
            return one_per_range(page)

        result = self.run_cli("--source", "github", "--json", pages=pages)

        self.assertEqual(result.status, 0)
        self.assertEqual(
            [record["identifier"] for record in json.loads(result.stdout)],
            ["owner/daily", "owner/monthly"],
        )
        self.assertEqual(
            result.stderr.splitlines(),
            [
                "trending-new: Could not check GitHub Trending (weekly): the server answered "
                "HTTP 404. Look for an update.",
                "trending-new: Everything else was checked, and what is missing stays new.",
            ],
        )

    def test_nothing_new_is_said_about_the_pages_that_arrived(self):
        self.record(repository("owner/daily"))

        result = self.run_cli("daily", pages=without_best_github_repos)

        self.assertTrue(result.stdout.startswith("Nothing new · 1 repository checked"))
        self.assertIn("Could not check Best GitHub Repos", result.stderr)

    def test_a_check_without_any_page_fails(self):
        def pages(page: Page) -> list[Entry]:
            raise PageError("the connection failed", "Check your network.", site_is_down=True)

        for options in ([], ["--json"], ["--peek"]):
            with self.subTest(options=options):
                self.assertEqual(
                    self.run_cli(*options, pages=pages),
                    Result(
                        1,
                        "",
                        "trending-new: Could not check GitHub and Best GitHub Repos: "
                        "the connection failed. Check your network.\n",
                    ),
                )
        self.assertEqual(self.seen_identifiers(), set())


class AllOrNothingTests(CliTestCase):
    """Tests for successful delivery and failures before and after output."""

    def test_zero_column_output_shows_entries_before_recording_them(self):
        first = self.run_cli("daily", pages=one_per_range, environment={"COLUMNS": "0"})
        self.assertEqual(first.status, 0)
        self.assertIn("owner/daily", first.stdout)
        self.assertEqual(self.seen_identifiers(), {"owner/daily"})
        self.assertIn("Nothing new", self.run_cli("daily", pages=one_per_range).stdout)

    def test_long_login_and_details_are_visible_in_a_narrow_terminal(self):
        login = "a-very-long-example-login"
        result = self.run_cli(
            "daily",
            "--developers",
            environment={"COLUMNS": "20"},
            pages=lambda page: [developer(login, "A Name", "owner/example")],
        )
        self.assertIn(login, result.stdout.replace("\n", ""))
        self.assertIn("A Name", result.stdout)
        self.assertIn("owner/example", result.stdout)
        self.assertEqual(self.seen_identifiers(), {login})

    def test_commit_failure_warns_about_printed_entries_and_allows_retry(self):
        reader = self.connect()
        connect = sqlite3.connect
        for options in (["--json"], []):
            with self.subTest(options=options):
                reader.execute("BEGIN")
                reader.execute("SELECT * FROM seen").fetchall()
                try:
                    with patch.object(sqlite3, "connect", lambda path: connect(path, timeout=0)):
                        failed = self.run_cli("daily", *options, pages=one_per_range)
                finally:
                    reader.rollback()

                self.assertEqual(failed.status, 1)
                self.assertIn("owner/daily", failed.stdout)
                self.assertIn("may appear again", failed.stderr)
                self.assertEqual(self.seen_identifiers(), set())
                retry = self.run_cli("daily", *options, pages=one_per_range)
                self.assertEqual(retry.status, 0)
                self.assertEqual(retry.stdout, failed.stdout)
                self.run_cli("forget", "owner/daily")

    def test_full_output_device_reports_failure_and_rolls_back(self):
        class FullFile(StringIO):
            def write(self, text: str) -> int:
                raise OSError(28, "No space left on device")

        for options in (["--json"], []):
            result = self.run_cli("daily", *options, pages=one_per_range, stdout=FullFile())
            self.assertEqual(result.status, 1)
            self.assertIn("output", result.stderr)
            self.assertEqual(self.seen_identifiers(), set())

    def check_failed_flush(self, *options: str) -> None:
        """Check that buffered output reaches the destination before recording commits."""

        class BufferedOutput(StringIO):
            """Accept writes but fail when the buffer is sent to the destination."""

            def flush(self) -> None:
                if self.getvalue():
                    raise OSError(28, "No space left on device")

        failed = self.run_cli("daily", *options, pages=one_per_range, stdout=BufferedOutput())
        self.assertIn("owner/daily", failed.stdout)
        self.assertEqual(failed.status, 1)
        self.assertIn("No space left on device", failed.stderr)
        self.assertEqual(self.seen_identifiers(), set())
        retry = self.run_cli("daily", *options, pages=one_per_range)
        self.assertEqual((retry.status, retry.stdout), (0, failed.stdout))
        self.assertEqual(self.seen_identifiers(), {"owner/daily"})

    def test_failed_json_flush_leaves_entries_new(self):
        self.check_failed_flush("--json")

    def test_failed_listing_flush_leaves_entries_new(self):
        self.check_failed_flush()

    def test_a_mistaken_request_shows_and_records_nothing(self):
        def pages(page: Page) -> list[Entry]:
            if page.time_range == "weekly":
                raise TrendingError('GitHub does not know the language "pythn".')
            return one_per_range(page)

        for arguments in (["--json"], []):
            with self.subTest(arguments=arguments):
                self.assertEqual(
                    self.run_cli(*arguments, pages=pages),
                    Result(1, "", 'trending-new: GitHub does not know the language "pythn".\n'),
                )
                self.assertEqual(self.seen_identifiers(), set())

    def test_json_that_cannot_be_written_records_nothing(self):
        class ClosedPipe(StringIO):
            """A stream whose reader has gone away."""

            def write(self, text: str) -> int:
                raise BrokenPipeError

        result = self.run_cli("daily", "--json", pages=one_per_range, stdout=ClosedPipe())

        self.assertEqual((result.status, result.stderr), (1, ""))
        self.assertEqual(self.seen_identifiers(), set())

    def test_entries_that_cannot_be_recorded_are_not_shown(self):
        failure = sqlite3.OperationalError("attempt to write a readonly database")
        for arguments in (["daily"], ["daily", "--json"]):
            with (
                self.subTest(arguments=arguments),
                patch.object(store, "record_seen", side_effect=failure),
            ):
                result = self.run_cli(*arguments, pages=one_per_range)

                self.assertEqual((result.status, result.stdout), (1, ""))
                self.assertEqual(
                    result.stderr,
                    f"trending-new: Could not use the state database {self.state_file}: "
                    "attempt to write a readonly database\n",
                )

    def test_closed_standard_output_is_reported_and_records_nothing(self):
        errors = StringIO()
        with (
            patch.object(fetch, "fetch_pages") as fetch_pages,
            patch.object(sys, "stdout", None),
            redirect_stderr(errors),
            self.assertRaises(SystemExit) as raised,
        ):
            cli.main(["daily"])

        self.assertEqual(raised.exception.code, 1)
        self.assertEqual(
            errors.getvalue(),
            "trending-new: Standard output is closed, so results cannot be shown.\n",
        )
        fetch_pages.assert_not_called()
        self.assertFalse(self.state_file.exists(), "nothing may be touched before the check")

    def test_interrupt_while_printing_records_nothing_and_exits_quietly(self):
        with patch.object(motion, "print_result", side_effect=KeyboardInterrupt):
            result = self.run_cli("daily", pages=one_per_range)

        self.assertEqual(result, Result(130, "", ""))
        self.assertEqual(self.seen_identifiers(), set())

    def test_interrupt_while_fetching_exits_quietly(self):
        with patch.object(fetch, "fetch_pages", side_effect=KeyboardInterrupt):
            result = self.run_cli("daily")

        self.assertEqual(result, Result(130, "", ""))

    def test_interrupt_while_the_last_output_is_written_exits_quietly(self):
        class Interrupted(StringIO):
            def flush(self) -> None:
                raise KeyboardInterrupt

        try:
            result = self.run_cli("completion", "bash", stdout=Interrupted())
        except KeyboardInterrupt:
            self.fail("the interrupt was not handled")

        self.assertEqual((result.status, result.stderr), (130, ""))

    def test_an_error_that_python_makes_of_an_interrupt_is_not_reported(self):
        class Lock:
            """Fails like a lock of Python that is interrupted while a thread starts."""

            def __enter__(self) -> None:
                pass

            def __exit__(self, *_: object) -> None:
                raise RuntimeError("release unlocked lock")

        def interrupted(*_: object, **options: object) -> None:
            with Lock():
                raise KeyboardInterrupt

        for arguments in (["daily", "--peek"], ["daily"]):
            with (
                self.subTest(arguments=arguments),
                patch.object(fetch, "fetch_pages", side_effect=interrupted),
            ):
                self.assertEqual(self.run_cli(*arguments), Result(130, "", ""))

    def test_the_cursor_is_back_even_if_the_progress_line_is_interrupted_while_it_goes(self):
        for terminal, codes in (("xterm-256color", ["l", "h"]), ("dumb", [])):
            errors = TerminalStream()
            with (
                self.subTest(terminal=terminal),
                patch.dict(os.environ, {"TERM": terminal}),
                patch.object(fetch, "fetch_pages", side_effect=KeyboardInterrupt),
                patch.object(Console, "pop_render_hook", side_effect=KeyboardInterrupt),
                redirect_stderr(errors),
                self.assertRaises(SystemExit) as raised,
            ):
                cli.main(["daily"])

            self.assertEqual(raised.exception.code, 130)
            self.assertEqual(re.findall(r"\x1b\[\?25(.)", errors.getvalue()), codes)

    def test_an_error_of_the_tool_itself_is_not_hidden(self):
        with (
            patch.object(fetch, "fetch_pages", side_effect=RuntimeError("a bug")),
            self.assertRaisesRegex(RuntimeError, "a bug"),
        ):
            self.run_cli("daily", "--peek")

    def test_two_runs_at_the_same_time_show_an_entry_once(self):
        both_fetched = threading.Barrier(2)

        def pages(requested: Sequence[Page], **options: object) -> dict[Page, list[Entry]]:
            both_fetched.wait(timeout=5)
            return {page: [repository("owner/project")] for page in requested}

        output = StringIO()
        with (
            patch.dict(os.environ, {"COLUMNS": "100", "TTY_COMPATIBLE": "0"}),
            patch.object(fetch, "fetch_entries", side_effect=pages),
            redirect_stdout(output),
            ThreadPoolExecutor(max_workers=2) as executor,
        ):
            runs = [executor.submit(cli.run, ["daily", "--source", "github"]) for _ in range(2)]
            statuses = [run.result(timeout=10) for run in runs]

        self.assertEqual(statuses, [0, 0])
        self.assertEqual(output.getvalue().count("owner/project"), 1)
        self.assertEqual(output.getvalue().count("Nothing new"), 1)


class OpenTests(CliTestCase):
    """Tests for `--open`."""

    def test_without_a_terminal_nothing_is_fetched_or_recorded(self):
        for arguments in (["daily", "--open"], ["history", "--open"]):
            with self.subTest(arguments=arguments):
                result = self.run_cli(*arguments, stdin_is_terminal=False)

                self.assertEqual(result.status, 1)
                self.assertEqual(result.stdout, "")
                self.assertEqual(
                    result.stderr, "trending-new: --open needs an interactive terminal.\n"
                )
                self.assertEqual(self.seen_identifiers(), set())

    def test_closed_standard_input_counts_as_no_terminal(self):
        errors = StringIO()
        with (
            patch.object(sys, "stdin", None),
            redirect_stderr(errors),
            self.assertRaises(SystemExit) as raised,
        ):
            cli.main(["history", "--open"])

        self.assertEqual(raised.exception.code, 1)
        self.assertEqual(errors.getvalue(), "trending-new: --open needs an interactive terminal.\n")

    def test_new_entries_are_offered_after_they_were_shown_and_recorded(self):
        offered: list[tuple[list[str], bool, set[str]]] = []

        def select(entries, *, with_range):
            names = [entry.identifier for entry in entries]
            offered.append((names, with_range, self.seen_identifiers()))
            return entries[:1]

        with (
            patch.object(picker, "select_entries", side_effect=select),
            patch.object(picker.webbrowser, "open_new_tab", return_value=True) as browser,
        ):
            everything = self.run_cli("--open", pages=one_per_range)
            self.run_cli("forget", "owner/daily")
            one_range = self.run_cli("daily", "--open", pages=one_per_range)

            self.run_cli("forget", "owner/daily")
            two_ranges = self.run_cli("daily", "weekly", "--open", pages=one_per_range)

        all_names = ["owner/daily", "owner/weekly", "owner/monthly"]
        self.assertEqual(
            offered,
            [
                (all_names, True, set(all_names)),
                (["owner/daily"], False, set(all_names)),
                (["owner/daily"], True, set(all_names)),
            ],
        )
        self.assertEqual(browser.call_count, 3)
        self.assertEqual(two_ranges.status, 0)
        self.assertTrue(everything.stdout.endswith("Opening https://github.com/owner/daily\n"))
        self.assertEqual(one_range.status, 0)

    def test_picker_is_skipped_when_nothing_is_new(self):
        self.record(repository("owner/daily"))

        with patch.object(picker, "select_entries") as select:
            result = self.run_cli("daily", "--open", pages=one_per_range)

        select.assert_not_called()
        self.assertTrue(result.stdout.startswith("Nothing new"))


class MotionTests(CliTestCase):
    """Tests for when the progress line and the reveal are used."""

    def animated(
        self, *arguments: str, stderr_is_terminal: bool = True, setting: str | None = None
    ) -> bool:
        """Run a fetch and return whether its progress display was asked to animate.

        Args:
            *arguments: The command-line arguments.
            stderr_is_terminal: Whether stderr counts as an interactive terminal.
            setting: The value of `TRENDING_NEW_MOTION`, or None to leave it unset.
        """
        environment = {} if setting is None else {motion.MOTION_VARIABLE: setting}
        progress = MagicMock()
        with (
            patch.object(motion, "is_interactive", return_value=stderr_is_terminal),
            patch.object(motion, "FetchProgress", progress),
        ):
            self.run_cli(*arguments, pages=one_per_range, environment=environment)
        return progress.call_args.kwargs["animate"]

    def test_progress_line_is_drawn_on_an_interactive_terminal(self):
        self.assertTrue(self.animated("daily", "--peek"))

    def test_progress_line_is_left_out_when_it_could_get_in_the_way(self):
        self.assertFalse(self.animated("daily", "--peek", "--json"))
        self.assertFalse(self.animated("daily", "--peek", stderr_is_terminal=False))
        self.assertFalse(self.animated("daily", "--peek", setting="off"))

    def test_reveal_is_used_only_on_request(self):
        for setting, expected in (("reveal", True), ("", False), ("off", False)):
            environment = {motion.MOTION_VARIABLE: setting}
            with (
                self.subTest(setting=setting),
                patch.object(motion, "print_result") as print_result,
            ):
                self.run_cli("daily", "--peek", pages=one_per_range, environment=environment)

                self.assertEqual(print_result.call_args.kwargs["reveal"], expected)

    def test_retries_are_announced_on_stderr_when_nothing_is_animated(self):
        retry = Retry(Page("repository", "daily"), "the server answered HTTP 503", 1, 2, 3)

        def fetch_pages(pages, *, on_done, on_retry):
            on_retry(retry)
            return FetchedPages({page: one_per_range(page) for page in pages})

        with patch.object(fetch, "fetch_pages", side_effect=fetch_pages):
            result = self.run_cli("daily", "--json", "--peek")

        self.assertEqual(
            result.stderr,
            "Retrying GitHub Trending (daily) in 1s (attempt 2 of 3): "
            "the server answered HTTP 503.\n",
        )
        self.assertEqual(len(json.loads(result.stdout)), 1)


class HistoryCommandTests(CliTestCase):
    """Tests for the `history` command."""

    def test_json_applies_both_filters_and_limit_without_a_count_query(self):
        self.record(
            repository("o/unrelated", language="Rust", description="Library"),
            repository("o/example", language="Python", description="Example"),
            repository("o/first", language="Python", description="Library"),
            repository("o/second", language="Python", description="Library"),
        )
        statements = []
        database = store.connect_database()
        database.set_trace_callback(statements.append)
        with patch.object(store, "connect_database", return_value=database):
            result = self.run_cli(
                "history", "--json", "--language", "python", "--search", "LIBRARY", "--limit", "1"
            )
        self.assertEqual(result.status, 0, result.stderr)
        self.assertEqual([item["identifier"] for item in json.loads(result.stdout)], ["o/first"])
        self.assertEqual(sum("FROM seen" in sql for sql in statements), 1)

    def test_lists_recorded_entries_and_says_how_many_are_left_out(self):
        now = datetime.now(UTC)
        self.record(repository("older/entry"), recorded_at=now - timedelta(days=400))
        self.record(
            repository("zeta/z"), repository("alpha/a", trending_range="weekly"), recorded_at=now
        )

        limited = self.run_cli("history", "--limit", "2")
        everything = self.run_cli("history")

        lines = limited.stdout.splitlines()
        self.assertEqual(lines[0], "Previously shown repositories")
        self.assertTrue(lines[1].startswith("showing 2 of 3 · newest first"), lines[1])
        self.assertTrue(lines[3].startswith("Today ─"), lines[3])
        self.assertTrue(lines[4].startswith("zeta/z"), lines[4])
        self.assertIn("↑ 100 / day", lines[4])
        self.assertIn("alpha/a", limited.stdout)
        self.assertIn("↑ 100 / wk", limited.stdout)
        self.assertNotIn("older/entry", limited.stdout)
        self.assertTrue(everything.stdout.splitlines()[1].startswith("3 entries · "))
        self.assertIn("older/entry", everything.stdout)

    def test_filters_and_json(self):
        seen = datetime(2026, 3, 10, 12, 30, tzinfo=UTC)
        self.record(
            repository("owner/notebook", language="Jupyter Notebook", description="Data"),
            repository("owner/tool", language="Rust", description="A fast tool"),
            recorded_at=seen,
        )
        self.record(developer("alice", "Alice A.", "alice/widget"), recorded_at=seen)

        by_language = self.run_cli("history", "--json", "--language", "jupyter-notebook")
        by_text = self.run_cli("history", "--json", "--search", "FAST")
        developers = self.run_cli("history", "--json", "--developers")

        [notebook] = json.loads(by_language.stdout)
        self.assertEqual(notebook["identifier"], "owner/notebook")
        self.assertEqual(notebook["first_seen_at"], "2026-03-10T12:30:00+00:00")
        self.assertEqual(notebook["language_color"], "#3572a5")
        self.assertEqual(
            [record["identifier"] for record in json.loads(by_text.stdout)], ["owner/tool"]
        )
        [alice] = json.loads(developers.stdout)
        self.assertEqual(
            (alice["kind"], alice["description"], alice["popular_repo"]),
            ("developer", "Alice A.", "alice/widget"),
        )

    def test_empty_history_says_why(self):
        self.assertEqual(
            self.run_cli("history").stdout, "No repository entries have been recorded yet.\n"
        )
        self.assertEqual(
            self.run_cli("history", "--developers", "--search", "x").stdout,
            "No developer entries match the filters.\n",
        )
        self.assertEqual(self.run_cli("history", "--json").stdout, "[]\n")

    def test_selected_history_entries_are_opened(self):
        self.record(repository("owner/project"))

        def select_everything(entries, *, with_range):
            return entries

        with (
            patch.object(picker, "select_entries", side_effect=select_everything) as select,
            patch.object(picker.webbrowser, "open_new_tab", return_value=True) as browser,
        ):
            result = self.run_cli("history", "--open")

        self.assertTrue(select.call_args.kwargs["with_range"])
        browser.assert_called_once_with("https://github.com/owner/project")
        self.assertTrue(result.stdout.endswith("Opening https://github.com/owner/project\n"))


class ForgetCommandTests(CliTestCase):
    """Tests for the `forget` command."""

    def test_only_missing_names_give_one_error_and_no_success_message(self):
        result = self.run_cli("forget", "A/project", "a/Project", "other/tool")
        self.assertEqual((result.status, result.stdout), (1, ""))
        self.assertEqual(
            result.stderr, "trending-new: not found in repository history: A/project, other/tool\n"
        )

    def test_forgotten_entry_is_shown_again(self):
        entry = repository("owner/project")
        self.record(entry, repository("owner/other"))

        forgotten = self.run_cli("forget", "Owner/Project", "owner/missing")
        shown_again = self.run_cli("daily", pages=lambda page: [entry])

        self.assertEqual(forgotten.status, 1)
        self.assertEqual(forgotten.stdout, "Forgot 1 repository entry: Owner/Project\n")
        self.assertEqual(
            forgotten.stderr, "trending-new: not found in repository history: owner/missing\n"
        )
        self.assertIn("owner/project", shown_again.stdout)

    def test_an_address_as_the_tool_prints_it_can_be_forgotten(self):
        entry = repository("owner/project")
        self.record(entry)

        self.assertEqual(
            self.run_cli("forget", entry.url),
            Result(0, "Forgot 1 repository entry: owner/project\n", ""),
        )

    def test_the_last_check_can_be_undone_and_then_the_one_before(self):
        def pages(page: Page) -> list[Entry]:
            return [repository(f"owner/{page.time_range}-{number}") for number in range(5)]

        source = ("--source", "github")
        first = self.run_cli("daily", *source, pages=pages)
        self.run_cli("weekly", *source, pages=pages)

        undone = self.run_cli("forget", "--last-run")
        weekly = self.run_cli("weekly", *source, "--peek", pages=pages)
        self.run_cli("forget", "--last-run")
        daily = self.run_cli("daily", *source, pages=pages)

        self.assertEqual(
            undone,
            Result(
                0,
                "Forgot 5 repository entries recorded just now: owner/weekly-0, owner/weekly-1, "
                "owner/weekly-2, and 2 more\n",
                "",
            ),
        )
        self.assertIn("5 new repositories", weekly.stdout)
        self.assertEqual(daily.stdout, first.stdout)

    def test_there_may_be_no_check_to_undo(self):
        self.record(repository("owner/project"))

        self.assertEqual(
            self.run_cli("forget", "--last-run", "--developers"),
            Result(
                1,
                "",
                "trending-new: No developer entries are recorded, so there is no check to undo.\n",
            ),
        )

    def test_an_unreadable_date_does_not_keep_a_check_from_being_undone(self):
        self.record(repository("owner/project"))
        with self.connect() as database:
            database.execute("UPDATE seen SET first_seen_at = 'long ago'")

        self.assertEqual(
            self.run_cli("forget", "--last-run").stdout,
            "Forgot 1 repository entry: owner/project\n",
        )

    def test_forgetting_developers_leaves_repositories_alone(self):
        self.record(developer("alice"), developer("bob"), repository("alice/project"))

        result = self.run_cli("forget", "alice", "--developers", "bob")

        self.assertEqual(result, Result(0, "Forgot 2 developer entries: alice, bob\n", ""))
        self.assertEqual(self.seen_identifiers(), {"alice/project"})


class CompletionCommandTests(CliTestCase):
    """Tests for the `completion` command; `test_completion.py` tests the scripts."""

    def test_the_script_is_printed_without_touching_the_history(self):
        for shell in SHELLS:
            with self.subTest(shell=shell):
                self.assertEqual(
                    self.run_cli("completion", shell), Result(0, completion_script(shell), "")
                )
        self.assertFalse(self.state_file.exists())


class DispatchTests(unittest.TestCase):
    """Tests for the table that leads from a parsed command to the code that runs it."""

    def test_every_command_has_a_runner(self):
        fallback = cli._run.dispatch(object)
        for command in get_args(Command):
            with self.subTest(command=command.__name__):
                self.assertIsNot(cli._run.dispatch(command), fallback)
        with self.assertRaisesRegex(NotImplementedError, "no runner for Mock"):
            cli._run(Mock())


class UsageTests(CliTestCase):
    """Tests for help, the version, and rejected command lines."""

    def test_usage_errors_exit_with_status_2_and_say_what_is_wrong(self):
        fetch_commands = "all, daily, weekly, or monthly"
        with_developers = "cannot be used with --developers"
        cases = (
            ("--json --open", "--json cannot be combined with --open"),
            ("history --json --open", "--json cannot be combined with --open"),
            ("--spoken-language en --developers", f"--spoken-language {with_developers}"),
            ("--developers --language go", f"--language {with_developers}"),
            ("history --developers --language go", f"--language {with_developers}"),
            ("daily --search x", "--search can only be used with history"),
            ("history --peek", f"--peek can only be used with {fetch_commands}"),
            ("history -p", f"--peek can only be used with {fetch_commands}"),
            ("forget -n3 a/b", "--limit can only be used with all, daily, weekly, monthly, or"),
            (
                "history --spoken-language en",
                f"--spoken-language can only be used with {fetch_commands}",
            ),
            (
                "history --source github",
                f"--source can only be used with {fetch_commands}",
            ),
            (
                "daily --source bestgithubrepos --spoken-language en",
                "--spoken-language is only available with --source github",
            ),
            (
                "daily weekly --developers --source bestgithubrepos",
                "daily developers are only available with --source github",
            ),
            ("history -op", f"--peek can only be used with {fetch_commands}"),
            ("forget -dn 3 a/b", "--limit can only be used with all, daily, weekly, monthly, or"),
            (
                "daily --developers --source bestgithubrepos",
                "daily developers are only available with --source github",
            ),
            (
                "daily --developers --source bestgithubrepos-trending",
                "daily developers are only available with --source github",
            ),
            (
                "weekly --developers --source bestgithubrepos-picks",
                "--developers cannot be used with --source bestgithubrepos-picks",
            ),
            (
                "daily --source bestgithubrepos-picks --spoken-language en",
                "--spoken-language is only available with --source github",
            ),
            (
                "daily --source reddit",
                'argument --source: unknown source "reddit"; choose github, bestgithubrepos, ',
            ),
            (
                "forget --json a/b",
                "--json can only be used with all, daily, weekly, monthly, or history",
            ),
            ("forget", "name at least one IDENTIFIER, or use --last-run"),
            ("completion", "the following arguments are required: SHELL"),
            ("--language=", "argument -l/--language: must not be empty"),
            ("history --language=", "argument -l/--language: must not be empty"),
            ("daily --spoken-language=", "argument --spoken-language: must not be empty"),
            ("history --limit 9223372036854775808", "argument -n/--limit: must be at most"),
            ("history --limit 0", "argument -n/--limit: must be at least 1"),
            ("daily --limit 0", "argument -n/--limit: must be at least 1"),
            ("history --limit many", "argument -n/--limit: 'many' is not a whole number"),
            (
                "owner/repo",
                'unknown command "owner/repo"; choose all, daily, weekly, monthly, history, '
                "forget, completion, or help",
            ),
            ("dialy", 'unknown command "dialy"'),
            ("daily all", '"all" already includes the daily, weekly, and monthly lists'),
            ("daily weekly history", 'unexpected argument "history" (the command is "daily")'),
            ("history daily", 'unexpected argument "daily" (the command is "history")'),
            ("all owner/repo", 'unexpected argument "owner/repo" (the command is "all")'),
            ("daily --colour", "unrecognized option: --colour"),
        )
        for command_line, message in cases:
            arguments = command_line.split()
            with self.subTest(arguments=arguments):
                result = self.run_cli(*arguments)

                self.assertEqual(result.status, 2)
                self.assertEqual(result.stdout, "")
                self.assertIn("usage: trending-new", result.stderr)
                self.assertIn(f"error: {message}", result.stderr)
        self.assertEqual(self.seen_identifiers(), set())

    def test_version_is_the_package_version(self):
        for arguments in (["--version"], ["history", "--version"], ["forget", "--version"]):
            with self.subTest(arguments=arguments):
                self.assertEqual(
                    self.run_cli(*arguments), Result(0, f"trending-new {__version__}\n", "")
                )
        self.assertEqual(fetch.USER_AGENT, f"trending-new/{__version__}")

    def test_each_command_has_its_own_help(self):
        overview = self.run_cli("--help").stdout
        history = self.run_cli("history", "--help").stdout
        forget = self.run_cli("--help", "forget").stdout

        self.assertEqual(self.run_cli("weekly", "--help").stdout, overview)
        for expected in ("trending-new history [options]", "commands:", "--peek", "NO_COLOR"):
            self.assertIn(expected, overview)
        self.assertIn(f"{PROJECT_URL}/issues", overview)
        self.assertIn("--limit N", overview)
        self.assertNotIn("(default: 50)", overview)
        self.assertNotIn("--search TEXT", overview)
        self.assertIn("usage: trending-new history", history)
        self.assertIn("--search TEXT", history)
        self.assertIn("(default: 50)", history)
        self.assertNotIn("--peek", history)
        self.assertIn("usage: trending-new forget", forget)
        self.assertIn("IDENTIFIER", forget)
        self.assertNotIn("--json", forget)

    def test_help_links_to_the_guide_for_this_release_or_main_during_development(self):
        changelog = Path(__file__).resolve().parents[1] / "CHANGELOG.md"
        released = re.search(
            rf"^## {re.escape(__version__)} - \d{{4}}-\d{{2}}-\d{{2}}$",
            changelog.read_text(encoding="utf-8"),
            re.MULTILINE,
        )
        ref = f"v{__version__}" if released else "main"
        self.assertIn(f"{PROJECT_URL}/blob/{ref}/docs/guide.md", self.run_cli("--help").stdout)


class FailureTests(CliTestCase):
    """Tests that expected failures end with one line instead of a traceback."""

    def test_unreadable_peek_fails_before_fetching(self):
        with (
            patch.object(store.Path, "stat", side_effect=PermissionError("unreadable")),
            patch.object(fetch, "fetch_pages") as fetch_pages,
        ):
            result = self.run_cli("daily", "--peek")
        self.assertEqual((result.status, result.stdout), (1, ""))
        self.assertIn(f"Could not inspect the state database {self.state_file}", result.stderr)
        fetch_pages.assert_not_called()

    def test_invalid_stored_link_is_reported_without_printing_partial_history(self):
        self.record(repository("owner/good"), repository("owner/bad"))
        database = self.connect()
        with database:
            database.execute("UPDATE seen SET url = 'invalid' WHERE identifier = 'owner/bad'")
        result = self.run_cli("history", "--json")
        self.assertEqual((result.status, result.stdout), (1, ""))
        self.assertIn(f"Invalid entry in the state database {self.state_file}", result.stderr)
        self.assertEqual(len(result.stderr.splitlines()), 1)

    def test_state_file_that_is_not_a_database_is_named(self):
        self.state_file.parent.mkdir(parents=True)
        self.state_file.write_bytes(b"not a database " * 100)

        for arguments in (["daily"], ["history"], ["forget", "owner/repo"]):
            with self.subTest(arguments=arguments):
                result = self.run_cli(*arguments)

                self.assertEqual((result.status, result.stdout), (1, ""))
                self.assertEqual(
                    result.stderr,
                    f"trending-new: Could not use the state database {self.state_file}: "
                    "file is not a database\n",
                )

    def test_state_directory_that_cannot_be_created_is_named(self):
        (self.data_home / "trending-new").write_text("in the way", encoding="utf-8")

        result = self.run_cli("history")

        self.assertEqual(result.status, 1)
        self.assertIn(
            f"trending-new: Could not open the state database {self.state_file}: ", result.stderr
        )
        self.assertEqual(len(result.stderr.splitlines()), 1)

    def test_state_in_use_by_another_run_is_explained(self):
        writer = self.connect()
        writer.execute("BEGIN IMMEDIATE")
        self.addCleanup(writer.rollback)
        connect = sqlite3.connect

        with patch.object(sqlite3, "connect", lambda path: connect(path, timeout=0)):
            result = self.run_cli("daily", pages=one_per_range)

        self.assertEqual((result.status, result.stdout), (1, ""))
        self.assertEqual(
            result.stderr,
            f"trending-new: The state database {self.state_file} is in use by another "
            "trending-new run. Try again in a moment.\n",
        )

    def test_reader_that_goes_away_ends_the_run_quietly(self):
        self.record(*(repository(f"owner/project-{number}") for number in range(300)))
        commands = (
            ["history", "--limit", "300"],
            ["history", "--limit", "300", "--json"],
            ["history", "--search", "matches nothing"],
            ["forget", "owner/project-0"],
        )
        for arguments in commands:
            with self.subTest(arguments=arguments):
                read_end, write_end = os.pipe()
                os.close(read_end)
                try:
                    finished = subprocess.run(
                        [sys.executable, "-m", "trending_new", *arguments],
                        stdout=write_end,
                        stderr=subprocess.PIPE,
                        text=True,
                        timeout=30,
                        check=False,
                    )
                finally:
                    os.close(write_end)

                self.assertEqual(finished.returncode, 1)
                self.assertEqual(finished.stderr, "")

    def test_output_that_the_encoding_cannot_represent_is_explained(self):
        self.record(repository("owner/project", description="Schön, aber nicht ASCII"))
        environment = {**os.environ, "PYTHONIOENCODING": "ascii"}
        for arguments in (["history"], ["history", "--json"]):
            with self.subTest(arguments=arguments):
                finished = subprocess.run(
                    [sys.executable, "-m", "trending_new", *arguments],
                    env=environment,
                    capture_output=True,
                    text=True,
                    timeout=30,
                    check=False,
                )

                self.assertEqual((finished.returncode, finished.stdout), (1, ""))
                self.assertEqual(
                    finished.stderr,
                    "trending-new: The output could not be written because ascii cannot "
                    "represent it. Use a UTF-8 locale such as en_US.UTF-8.\n",
                )


if __name__ == "__main__":
    unittest.main()
