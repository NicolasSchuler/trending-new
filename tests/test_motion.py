"""Tests for the progress line, the retry notes, and the eased reveal."""

import os
import unittest
from io import StringIO
from itertools import pairwise
from unittest.mock import patch

from rich.console import Console
from rich.text import Text

from tests.support import TerminalStream, repository
from trending_new import motion
from trending_new.models import Page, Retry
from trending_new.render import EntryList

DAILY, WEEKLY, MONTHLY = PAGES = tuple(
    Page("repository", time_range) for time_range in ("daily", "weekly", "monthly")
)
TRENDING = Page("repository", "daily", source="bestgithubrepos-trending")
PICKS = Page("repository", "daily", source="bestgithubrepos-picks")
HIDE_CURSOR = "\x1b[?25l"
SHOW_CURSOR = "\x1b[?25h"
ERASE_LINE = "\x1b[2K"


def terminal_console(stream: StringIO, width: int = 80) -> Console:
    """Create a console that treats `stream` as a terminal without colour."""
    return Console(file=stream, force_terminal=True, color_system=None, width=width)


class SettingTests(unittest.TestCase):
    """Tests for reading the motion preference."""

    def test_only_off_and_reveal_change_the_default(self):
        cases = (
            (None, "progress"),
            ("", "progress"),
            ("off", "off"),
            (" OFF ", "off"),
            ("reveal", "reveal"),
            ("Reveal", "reveal"),
            ("sparkles", "progress"),
        )
        for value, expected in cases:
            environment = {} if value is None else {motion.MOTION_VARIABLE: value}
            with self.subTest(value=value), patch.dict(os.environ, environment, clear=True):
                self.assertEqual(motion.motion_setting(), expected)


class InteractiveTests(unittest.TestCase):
    """Tests for telling a redrawing terminal from other output."""

    def interactive(self, stream: StringIO, **environment: str) -> bool:
        """Return whether a console on `stream` counts as interactive in `environment`."""
        variables = {"TERM": "xterm-256color", **environment}
        with patch.dict(os.environ, variables, clear=True):
            return motion.is_interactive(Console(file=stream))

    def test_terminal_is_interactive(self):
        self.assertTrue(self.interactive(TerminalStream()))

    def test_pipe_is_not_interactive_even_when_colour_is_forced(self):
        self.assertFalse(self.interactive(StringIO()))
        self.assertFalse(self.interactive(StringIO(), FORCE_COLOR="1"))

    def test_dumb_terminal_is_not_interactive(self):
        self.assertFalse(self.interactive(TerminalStream(), TERM="dumb"))

    def test_closed_stream_is_not_interactive(self):
        stream = TerminalStream()
        stream.close()

        with patch.object(TerminalStream, "isatty", side_effect=ValueError("closed file")):
            self.assertFalse(self.interactive(stream))


class ProgressTextTests(unittest.TestCase):
    """Tests for the wording of the progress line."""

    def test_each_site_counts_its_pages_until_all_have_arrived(self):
        pages = (*PAGES, TRENDING, PICKS)
        cases = (
            ((), "GitHub 0 of 3  Best GitHub Repos 0 of 2"),
            ((DAILY, PICKS), "GitHub 1 of 3  Best GitHub Repos 1 of 2"),
            ((*PAGES, PICKS), "✓ GitHub  Best GitHub Repos 1 of 2"),
            (pages, "✓ GitHub  ✓ Best GitHub Repos"),
        )
        for done, sites in cases:
            with self.subTest(done=len(done)):
                self.assertEqual(
                    motion.progress_text(pages, done, {}, now=0).plain, f"⠋ Checking  {sites}"
                )

    def test_a_single_page_of_a_site_is_not_counted(self):
        self.assertEqual(
            motion.progress_text((DAILY, PICKS), {DAILY}, {}, now=0).plain,
            "⠋ Checking  ✓ GitHub  Best GitHub Repos",
        )

    def test_a_site_that_waits_for_a_retry_counts_down(self):
        retry_at = {WEEKLY: 12.2, MONTHLY: 20.0, DAILY: 11.0}

        def line(now: float) -> str:
            """Return the text of the line at `now`, with the daily page already fetched."""
            return motion.progress_text((*PAGES, PICKS), {DAILY}, retry_at, now=now).plain[1:]

        self.assertEqual(line(10), " Checking  GitHub 1 of 3 (retrying in 3s)  Best GitHub Repos")
        self.assertIn("GitHub 1 of 3 (retrying in 1s)", line(12))
        self.assertIn("GitHub 1 of 3 (retrying in 8s)", line(12.2), "the next one waits longer")
        self.assertIn("GitHub 1 of 3  Best", line(20))

    def test_a_retrying_site_fits_a_line_of_80_columns(self):
        pages = [
            Page("repository", time_range, source=source)
            for time_range in ("daily", "weekly", "monthly")
            for source in ("github", "bestgithubrepos-trending", "bestgithubrepos-picks")
        ]

        line = motion.progress_text(pages, set(), {pages[1]: 15.0}, now=0)

        self.assertIn("Best GitHub Repos 0 of 6 (retrying in 15s)", line.plain)
        self.assertLessEqual(line.cell_len, 80)

    def test_spinner_advances_with_time(self):
        frames = {
            motion.progress_text(PAGES, set(), {}, now=tick / motion.FRAMES_PER_SECOND).plain[0]
            for tick in range(len(motion.SPINNER_FRAMES))
        }

        self.assertEqual(frames, set(motion.SPINNER_FRAMES))

    def test_retry_note_says_what_failed_and_what_happens_next(self):
        retry = Retry(Page("repository", "weekly", "rust"), "the server answered HTTP 503", 2, 2, 5)

        self.assertEqual(
            motion.retry_note(retry),
            "Retrying GitHub Trending (weekly rust) in 2s (attempt 2 of 5): "
            "the server answered HTTP 503.",
        )


class FetchProgressTests(unittest.TestCase):
    """Tests for the display that accompanies a fetch."""

    def setUp(self) -> None:
        """Give the simulated terminal cursor support even when the host lacks it."""
        self.enterContext(patch.dict(os.environ, {"TERM": "xterm-256color"}))

    def test_without_animation_only_retries_are_announced_each_on_one_line(self):
        stream = StringIO()
        console = Console(file=stream, width=40)

        with motion.FetchProgress(console, PAGES, animate=False) as progress:
            progress.page_done(DAILY)
            progress.retrying(Retry(WEEKLY, "the request timed out (ReadTimeout)", 1, 2, 3))

        self.assertEqual(
            stream.getvalue(),
            "Retrying GitHub Trending (weekly) in 1s (attempt 2 of 3): "
            "the request timed out (ReadTimeout).\n",
        )

    def test_animated_line_appears_at_once_and_is_erased_at_the_end(self):
        stream = TerminalStream()

        with motion.FetchProgress(terminal_console(stream), PAGES, animate=True):
            drawn = stream.getvalue()
        finished = stream.getvalue()

        self.assertIn(HIDE_CURSOR, drawn)
        self.assertIn("Checking  GitHub 0 of 3", drawn)
        self.assertIn(SHOW_CURSOR, finished)
        self.assertTrue(finished.endswith(ERASE_LINE), repr(finished[-40:]))

    def test_animated_line_is_cut_off_instead_of_wrapped_on_a_narrow_terminal(self):
        stream = TerminalStream()

        with motion.FetchProgress(
            terminal_console(stream, width=20), [*PAGES, TRENDING, PICKS], animate=True
        ):
            drawn = stream.getvalue()

        self.assertIn(" Checking  GitHub …", drawn)
        self.assertNotIn("Best", drawn)

    def test_animated_line_follows_arrivals_and_retries(self):
        console = terminal_console(TerminalStream())

        with motion.FetchProgress(console, PAGES, animate=True) as progress:
            progress.page_done(DAILY)
            progress.retrying(Retry(WEEKLY, "the server answered HTTP 503", 30, 2, 3))
            line = progress.line().plain

        self.assertIn("GitHub 1 of 3 (retrying in 30s)", line)

    def test_line_is_erased_when_the_fetch_fails(self):
        stream = TerminalStream()

        with (
            self.assertRaises(KeyboardInterrupt),
            motion.FetchProgress(terminal_console(stream), PAGES, animate=True),
        ):
            raise KeyboardInterrupt

        self.assertIn(SHOW_CURSOR, stream.getvalue())
        self.assertTrue(stream.getvalue().endswith(ERASE_LINE))

    def test_line_is_erased_when_it_is_interrupted_while_it_appears(self):
        stream = TerminalStream()
        line = Text("Checking")
        drawings = [line, KeyboardInterrupt, line, line]  # `Live` asks for the first beforehand

        with (
            patch.object(motion, "progress_text", side_effect=drawings),
            self.assertRaises(KeyboardInterrupt),
            motion.FetchProgress(terminal_console(stream), PAGES, animate=True),
        ):
            self.fail("the fetch must not start")

        self.assertIn(HIDE_CURSOR, stream.getvalue())
        self.assertIn(SHOW_CURSOR, stream.getvalue())
        self.assertTrue(stream.getvalue().endswith(ERASE_LINE))


class RevealTests(unittest.TestCase):
    """Tests for the eased reveal of a result."""

    def setUp(self):
        """Pin `TERM`, which decides whether a console counts as interactive."""
        patcher = patch.dict(os.environ, {"TERM": "xterm-256color"})
        patcher.start()
        self.addCleanup(patcher.stop)

    def print_result(self, stream: StringIO, lines: int, *, reveal: bool) -> list[float]:
        """Print a listing of `lines` lines to `stream` and return the requested waits."""
        waits: list[float] = []
        # Entries without a description take one line each, with a blank line between them.
        entries = [
            repository(f"owner/project-{number}", description="")
            for number in range((lines + 1) // 2)
        ]
        motion.print_result(
            Console(file=stream, width=80, color_system=None),
            EntryList(entries),
            reveal=reveal,
            sleep=waits.append,
        )
        return waits

    def test_offsets_start_at_once_and_the_gaps_widen(self):
        offsets = motion.reveal_offsets(12, 0.15)
        gaps = [later - earlier for earlier, later in pairwise(offsets)]

        self.assertEqual(offsets[0], 0)
        self.assertEqual(len(offsets), 12)
        self.assertLess(offsets[-1], 0.15)
        self.assertEqual(gaps, sorted(gaps))
        self.assertGreater(gaps[-1], 3 * gaps[0])
        self.assertEqual(motion.reveal_offsets(0, 0.15), [])

    def test_revealed_output_equals_the_output_printed_at_once(self):
        revealed, direct = TerminalStream(), TerminalStream()

        waits = self.print_result(revealed, 9, reveal=True)
        self.print_result(direct, 9, reveal=False)

        self.assertEqual(revealed.getvalue(), direct.getvalue())
        self.assertEqual(len(revealed.getvalue().splitlines()), 9)
        self.assertTrue(waits, "lines after the first are held back")
        self.assertEqual(waits, sorted(waits))
        self.assertLess(max(waits), motion.REVEAL_SECONDS)

    def test_nothing_is_held_back_unless_the_reveal_applies(self):
        cases = (
            ("not asked for", TerminalStream(), 9, False),
            ("not a terminal", StringIO(), 9, True),
            ("too long", TerminalStream(), motion.REVEAL_MAX_LINES + 1, True),
        )
        for reason, stream, lines, reveal in cases:
            with self.subTest(reason=reason):
                self.assertEqual(self.print_result(stream, lines, reveal=reveal), [])
                self.assertEqual(len(stream.getvalue().splitlines()), lines)


if __name__ == "__main__":
    unittest.main()
