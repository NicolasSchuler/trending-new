"""Tests for the terminal listing, the headings, the empty state, and the JSON output."""

import json
import os
import re
import sys
import unittest
from datetime import UTC, date, datetime, timedelta
from io import StringIO
from typing import Any
from unittest.mock import patch

from tests.support import TerminalStream, developer, render, repository
from trending_new import arguments
from trending_new.formatting import format_count, join_words
from trending_new.models import Entry, FailedPage, Page
from trending_new.render import (
    LONG_FIRST_CHECK,
    DeveloperColumns,
    DeveloperList,
    EntryList,
    RepositoryColumns,
    day_label,
    failure_lines,
    fetched_view,
    history_view,
    json_text,
    make_console,
    nothing_new_line,
    relative_time,
)

METRICS = "● Python   ★ 18.4k   ↑ 13.6k"
HYPERLINK_START = "\x1b]8;id="


def sgr_parameters(output: str) -> set[str]:
    """Return every parameter of the colour and emphasis escape sequences in `output`."""
    sequences = re.findall(r"\x1b\[([0-9;]*)m", output)
    return {parameter for sequence in sequences for parameter in sequence.split(";")}


class FormatTests(unittest.TestCase):
    """Tests for the small formatting helpers."""

    def test_counts_are_rounded_before_the_suffix_is_chosen(self):
        cases = (
            (0, "0"),
            (999, "999"),
            (1_000, "1k"),
            (18_434, "18.4k"),
            (999_949, "999.9k"),
            (999_950, "1m"),
            (1_500_000, "1.5m"),
            (999_950_000, "1b"),
            (2_300_000_000, "2.3b"),
        )
        for value, expected in cases:
            with self.subTest(value=value):
                self.assertEqual(format_count(value), expected)

    def test_words_are_joined_and_long_lists_are_counted(self):
        names = ["a", "b", "c", "d", "e"]
        for count, expected in ((0, ""), (1, "a"), (2, "a or b"), (3, "a, b, or c")):
            self.assertEqual(join_words(names[:count], "or"), expected)
        self.assertEqual(join_words(names[:4], "and", most=3), "a, b, c, and d")
        self.assertEqual(join_words(names, "and", most=3), "a, b, c, and 2 more")

    def test_relative_times(self):
        now = datetime(2026, 3, 10, 12, tzinfo=UTC)
        cases = (
            (timedelta(seconds=-5), "just now"),
            (timedelta(seconds=59), "just now"),
            (timedelta(minutes=1), "1 minute ago"),
            (timedelta(minutes=59), "59 minutes ago"),
            (timedelta(hours=1), "1 hour ago"),
            (timedelta(hours=23), "23 hours ago"),
            (timedelta(days=1), "yesterday"),
            (timedelta(days=2), "2 days ago"),
            (timedelta(days=40), "40 days ago"),
        )
        for age, expected in cases:
            with self.subTest(age=age):
                self.assertEqual(relative_time(now - age, now), expected)

    def test_day_labels(self):
        today = date(2026, 3, 10)
        cases = (
            (today, "Today"),
            (date(2026, 3, 9), "Yesterday"),
            (date(2026, 3, 3), "Tue 3 Mar"),
            (date(2025, 12, 24), "Wed 24 Dec 2025"),
            (None, "Unknown date"),
        )
        for day, expected in cases:
            with self.subTest(day=day):
                self.assertEqual(day_label(day, today), expected)


class EntryListTests(unittest.TestCase):
    """Tests for the repository listing."""

    def setUp(self):
        """Create `self.entry`, a weekly-trending Python repository used by most tests."""
        self.entry = repository(
            "owner/repository",
            description="A concise project description.",
            stars=18_434,
            gained_stars=13_556,
            trending_range="weekly",
        )

    def test_name_and_metrics_share_a_line_and_the_description_follows(self):
        lines = render(EntryList([self.entry]), width=80).splitlines()

        self.assertEqual(
            lines,
            [
                "owner/repository" + " " * (80 - 16 - len(METRICS)) + METRICS,
                "A concise project description.",
            ],
        )

    def test_narrow_output_stacks_name_metrics_and_description(self):
        lines = render(EntryList([self.entry]), width=30).splitlines()

        self.assertEqual(lines, ["owner/repository", METRICS, "A concise project description."])

    def test_very_narrow_output_wraps_between_values_not_inside_them(self):
        lines = render(EntryList([self.entry]), width=20).splitlines()

        self.assertTrue(all(len(line) <= 20 for line in lines), lines)
        self.assertEqual(lines[:3], ["owner/repository", "● Python   ★ 18.4k", "↑ 13.6k"])

    def test_a_range_stays_with_its_gain_at_every_width(self):
        other = repository(
            "a/b", language="Jupyter Notebook", stars=123_800, gained_stars=3, description=""
        )
        entries = EntryList([self.entry, other], with_range=True)

        for width in range(20, 60):
            with self.subTest(width=width):
                lines = render(entries, width=width).splitlines()
                self.assertLessEqual(max(len(line) for line in lines), width)
                self.assertEqual(sum("k / wk" in line for line in lines), 1, lines)
                self.assertEqual(sum("3 / day" in line for line in lines), 1, lines)

    def test_values_lose_their_padding_only_when_no_padded_line_fits(self):
        other = repository("a/b", language="Jupyter Notebook", stars=7, gained_stars=3)
        entries = EntryList([self.entry, other], with_range=True)
        padded = "● Python             ★ 18.4k   ↑ 13.6k / wk"

        fitting = render(entries, width=len(padded) + 1).splitlines()
        narrower = render(entries, width=len(padded)).splitlines()

        self.assertIn(padded, fitting)
        self.assertIn("● Python   ★ 18.4k   ↑ 13.6k / wk", narrower)
        self.assertIn("● Jupyter Notebook   ★ 7   ↑ 3 / day", narrower)

    def test_gains_name_their_range_only_when_asked(self):
        self.assertNotIn("/ wk", render(EntryList([self.entry])))
        self.assertIn("↑ 13.6k / wk", render(EntryList([self.entry], with_range=True)))

    def test_entries_are_separated_and_their_columns_line_up(self):
        short = repository("a/b", language="C", stars=7, gained_stars=3, description="")
        lines = render(EntryList([self.entry, short], with_range=True), width=90).splitlines()

        self.assertEqual(len(lines), 4, lines)
        first, description, blank, second = lines
        self.assertEqual(description, "A concise project description.")
        self.assertEqual(blank, "")
        for glyph in "●★↑":
            self.assertEqual(first.index(glyph), second.index(glyph), glyph)
        self.assertIn("★ 18.4k", first)
        self.assertIn("★     7", second)
        self.assertIn("↑     3 / day", second)

    def test_entry_without_some_values_keeps_the_others_in_their_columns(self):
        partial = repository("a/b", language=None, stars=None, gained_stars=3, description="")

        first, _, _, second = render(EntryList([self.entry, partial]), width=90).splitlines()

        self.assertEqual(first.index("↑"), second.index("↑"))
        self.assertEqual(second.split(), ["a/b", "↑", "3"])

    def test_columns_without_any_value_are_left_out(self):
        bare = repository("a/b", language=None, stars=None, gained_stars=None, description="")
        gain_only = repository("c/d", language=None, stars=None, gained_stars=5, description="")

        self.assertEqual(render(EntryList([bare])).splitlines(), ["a/b"])
        lines = render(EntryList([bare, gain_only]), width=40).splitlines()
        self.assertEqual(lines, ["a/b", "", "c/d" + " " * 34 + "↑ 5"])

    def test_lists_sized_together_line_up_and_share_the_layout(self):
        long_name = repository("organisation/" + "x" * 40, language="TypeScript", stars=123_800)
        columns = RepositoryColumns.measure([self.entry, long_name])

        first = render(EntryList([self.entry], columns=columns), width=90).splitlines()
        second = render(EntryList([long_name], columns=columns), width=90).splitlines()

        self.assertEqual(first[0].index("★"), second[0].index("★"))

    def test_a_long_name_moves_only_its_own_metrics_below(self):
        long_name = repository("organisation/" + "x" * 40, language="TypeScript", stars=123_800)

        lines = render(EntryList([self.entry, long_name]), width=70).splitlines()

        self.assertTrue(lines[0].startswith("owner/repository  "), lines[0])
        self.assertTrue(lines[0].endswith("↑ 13.6k"), lines[0])
        self.assertEqual(lines[3], long_name.identifier)
        self.assertEqual(lines[4].split(), ["●", "TypeScript", "★", "123.8k", "↑", "100"])

    def test_a_curated_pick_says_so_where_its_gain_would_be(self):
        pick = repository("a/b", gained_stars=None, source="bestgithubrepos-picks", description="")
        unknown = repository("c/d", gained_stars=None, description="")
        gained = repository("e/f", gained_stars=1_234, description="")

        alone = render(EntryList([pick]), width=60).splitlines()
        ranged = render(EntryList([pick, unknown, gained], with_range=True), width=60).splitlines()

        self.assertTrue(alone[0].endswith("★ 1k   pick"), alone[0])
        self.assertTrue(ranged[0].rstrip().endswith("  pick / day"), ranged[0])
        self.assertTrue(ranged[2].rstrip().endswith("★ 1k"), "no source, so no tag")
        self.assertTrue(ranged[4].rstrip().endswith("↑ 1.2k / day"), ranged[4])
        self.assertEqual(ranged[0].index("/ day"), ranged[4].index("/ day"))

    def test_a_note_follows_the_description_of_its_entry_only(self):
        other = repository("a/b", description="")
        notes = {self.entry.key: "also monthly"}

        lines = render(EntryList([self.entry, other], notes=notes)).splitlines()

        self.assertEqual(lines[1:3], ["A concise project description.", "also monthly"])
        self.assertEqual(len(lines), 5)

    def test_names_link_to_github_and_descriptions_do_not(self):
        output = render(EntryList([self.entry]), terminal=True)

        self.assertEqual(output.count(HYPERLINK_START), 1)
        self.assertIn(f";{self.entry.url}\x1b\\", output)

    def test_language_dot_uses_the_colour_from_github(self):
        output = render(EntryList([self.entry]), terminal=True)

        self.assertIn("\x1b[38;2;53;114;165m●", output)

    def test_unusable_language_colour_falls_back_to_a_dim_dot(self):
        for color in ("#12", "red", "#3572a5;evil", None):
            with self.subTest(color=color):
                entry = repository("a/b", language_color=color)
                output = render(EntryList([entry]), terminal=True)
                self.assertIn("●", output)
                self.assertNotIn("38", sgr_parameters(output))

    def test_text_that_looks_like_markup_is_shown_literally(self):
        description = "[bold]loud[/bold] [/x] [link=https://example.org/trap]click[/link]"
        entry = repository("a/b", description=description, language="[red]Lang[/red]")

        self.assertIn(description, render(EntryList([entry]), width=120))
        self.assertIn("[red]Lang[/red]", render(EntryList([entry]), width=120))
        self.assertEqual(render(EntryList([entry]), terminal=True).count(HYPERLINK_START), 1)


class DeveloperListTests(unittest.TestCase):
    """Tests for the developer listing."""

    def lines(self, developers, **options) -> list[str]:
        """Render a listing of `developers` and return its lines without trailing spaces."""
        return [line.rstrip() for line in render(DeveloperList(developers), **options).splitlines()]

    def test_shows_login_display_name_and_popular_repository(self):
        developers = [developer("alice", "Alice A.", "alice/widget"), developer("bob-b", "Bob B.")]

        self.assertEqual(
            self.lines(developers), ["alice   Alice A.   alice/widget", "bob-b   Bob B."]
        )

    def test_popular_repository_moves_below_the_name_when_the_line_is_too_short(self):
        developers = [
            developer("alice", "Alice A.", "alice/a-widget-with-a-long-name"),
            developer("bob-b", "Bob B."),
            developer("carol", "", "carol/garden"),
        ]

        self.assertEqual(
            self.lines(developers, width=40),
            [
                "alice   Alice A.",
                "        alice/a-widget-with-a-long-name",
                "bob-b   Bob B.",
                "carol   carol/garden",
            ],
        )
        self.assertEqual(
            self.lines(developers, width=50)[0],
            "alice   Alice A.   alice/a-widget-with-a-long-name",
        )

    def test_name_that_repeats_the_login_is_hidden(self):
        self.assertEqual(self.lines([developer("Carol", "carol")]), ["Carol"])

    def test_wrapped_logins_are_separated_from_the_next_developer(self):
        people = [developer("longusername"), developer("bob", "Robert")]
        self.assertEqual(self.lines(people, width=10), ["longuserna", "me", "", "bob", "Robert"])

    def test_columns_without_any_value_are_left_out(self):
        developers = [developer("alice", "", "alice/widget"), developer("bob-b")]

        self.assertEqual(self.lines(developers), ["alice   alice/widget", "bob-b"])

    def test_markup_in_a_name_is_shown_literally(self):
        [line] = self.lines([developer("mallory", "[/x] [link=https://x.example]M")])

        self.assertEqual(line, "mallory   [/x] [link=https://x.example]M")

    def test_login_and_popular_repository_are_links(self):
        alice = developer("alice", "Alice", "alice/widget")
        output = render(DeveloperList([alice]), terminal=True)

        self.assertIn(";https://github.com/alice\x1b\\", output)
        self.assertIn(";https://github.com/alice/widget\x1b\\", output)

    def test_lists_sized_together_line_up(self):
        alice = developer("alice", "Alice A.", "alice/widget")
        longer = developer("a-much-longer-login", "A Much Longer Name", "longer/repository")

        [line] = render(
            DeveloperList([alice], columns=DeveloperColumns.measure([alice, longer]))
        ).splitlines()

        self.assertEqual(line.index("Alice A."), len("a-much-longer-login") + 3)
        self.assertEqual(
            line.index("alice/widget"), line.index("Alice A.") + len("A Much Longer Name") + 3
        )


def headings(output: str) -> list[str]:
    """Return the text of each rule in `output`, without the line it is drawn with."""
    return [line.rstrip("━─ ") for line in output.splitlines() if line.endswith(("━", "─"))]


Batches = list[tuple[Page, list[Entry]]]


def shown(batches: Batches, *, width: int = 100, terminal: bool = False, **options: Any) -> str:
    """Return what a check prints for these entries.

    Args:
        batches: The pages with their new entries.
        width: The console width in columns.
        terminal: Whether to keep colours and links, as `tests.support.render` describes.
        **options: Further arguments of `fetched_view`; by default the check records.
    """
    options.setdefault("recorded", True)
    return render(fetched_view(batches, **options), width=width, terminal=terminal)


class FetchedViewTests(unittest.TestCase):
    """Tests for the output of a fetch."""

    def test_empty_batches_produce_no_listing(self):
        self.assertEqual(shown([]), "")

    def test_a_list_starts_with_a_rule_that_names_it_and_counts_its_entries(self):
        cases = (
            (Page("repository", "daily"), [repository("a/b")], "Daily · 1 new repository"),
            (
                Page("repository", "weekly", source="bestgithubrepos-picks"),
                [repository("a/b"), repository("c/d")],
                "Weekly · 2 new repositories",
            ),
            (Page("developer", "monthly"), [developer("alice")], "Monthly · 1 new developer"),
            (
                Page("developer", "weekly", source="bestgithubrepos-trending"),
                [developer("alice"), developer("bob")],
                "Weekly · 2 new developers",
            ),
        )
        for page, entries, title in cases:
            with self.subTest(page=page):
                first = shown([(page, entries)]).splitlines()[0]
                self.assertEqual(first, f"{title} " + "━" * (100 - len(title) - 1))

    def test_a_page_starts_with_a_rule_that_names_its_source_and_filters(self):
        cases = (
            (Page("repository", "daily"), "GitHub Trending"),
            (
                Page("repository", "weekly", "python", "en"),
                "GitHub Trending · python · spoken language en",
            ),
            (
                Page("repository", "daily", "rust", source="bestgithubrepos-trending"),
                "Best GitHub Repos trending · rust",
            ),
            (
                Page("repository", "monthly", source="bestgithubrepos-picks"),
                "Best GitHub Repos picks",
            ),
            (
                Page("developer", "weekly", source="bestgithubrepos-trending"),
                "Best GitHub Repos trending",
            ),
        )
        for page, title in cases:
            with self.subTest(page=page):
                entry = developer("alice") if page.kind == "developer" else repository("a/b")
                lines = shown([(page, [entry])]).splitlines()
                self.assertEqual(lines[1], "")
                self.assertEqual(lines[2], f"{title} " + "─" * (100 - len(title) - 1))
                self.assertTrue(lines[3].startswith(entry.identifier), "no gap before the entries")

    def test_lists_stand_further_apart_than_the_pages_within_them(self):
        daily = Page("repository", "daily")
        picks = Page("repository", "daily", source="bestgithubrepos-picks")
        weekly = Page("repository", "weekly")
        batches = [
            (daily, [repository("a/b", description="")]),
            (picks, [repository("c/d", description="")]),
            (weekly, [repository("e/f", description="")]),
        ]

        lines = [line.rstrip("━─ ") for line in shown(batches).splitlines()]

        self.assertEqual(lines[0:3], ["Daily · 2 new repositories", "", "GitHub Trending · 1 new"])
        self.assertEqual(lines[4:6], ["", "Best GitHub Repos picks · 1 new"])
        self.assertEqual(lines[7:12], ["", "", "Weekly · 1 new repository", "", "GitHub Trending"])

    def test_the_list_name_stands_out_from_the_entry_names(self):
        output = shown([(Page("repository", "daily"), [repository("a/b")])], terminal=True)

        self.assertIn("\x1b[1;35mDaily", output, "bold magenta; entry names are bold cyan")
        self.assertIn("\x1b[1;35m━", output)

    def test_every_row_names_its_list_so_it_can_be_read_without_the_heading(self):
        batches = [
            (Page("repository", "daily"), [repository("a/b")]),
            (Page("repository", "weekly"), [repository("c/d", trending_range="weekly")]),
            (
                Page("repository", "monthly", source="bestgithubrepos-picks"),
                [
                    repository(
                        "e/f",
                        trending_range="monthly",
                        gained_stars=None,
                        source="bestgithubrepos-picks",
                    )
                ],
            ),
        ]

        rows = [line.rstrip() for line in shown(batches).splitlines() if "★" in line]

        self.assertTrue(rows[0].endswith("↑ 100 / day"), rows[0])
        self.assertTrue(rows[1].endswith("↑ 100 / wk"), rows[1])
        self.assertTrue(rows[2].endswith(" pick / mo"), rows[2])
        self.assertEqual(rows[0].index("●"), rows[2].index("●"), "sections share their columns")

    def test_a_single_list_still_names_itself_on_every_row(self):
        output = shown([(Page("repository", "daily"), [repository("a/b")])])

        self.assertIn("↑ 100 / day", output)

    def test_an_entry_on_further_lists_says_which(self):
        daily = Page("repository", "daily")
        entry, other = repository("a/b"), repository("c/d")
        also_listed = {
            entry.key: (
                Page("repository", "daily", source="bestgithubrepos-picks"),
                Page("repository", "monthly"),
                Page("repository", "weekly"),
                Page("repository", "weekly", source="bestgithubrepos-trending"),
            ),
            # The same list and source under another language filter adds nothing.
            other.key: (Page("repository", "daily", "python"),),
        }

        output = shown([(daily, [entry, other])], also_listed=also_listed)

        self.assertEqual(
            [line for line in output.splitlines() if line.startswith("also")],
            [
                "also weekly · monthly · Best GitHub Repos trending · Best GitHub Repos picks",
            ],
        )

    def test_the_longest_note_fits_an_80_column_terminal(self):
        entry = repository("a/b")
        everywhere = tuple(
            Page("repository", period, source=source)
            for period in ("daily", "weekly", "monthly")
            for source in ("github", "bestgithubrepos-trending", "bestgithubrepos-picks")
        )

        output = shown(
            [(everywhere[0], [entry])], width=80, also_listed={entry.key: everywhere[1:]}
        )

        self.assertIn(
            "also weekly · monthly · Best GitHub Repos trending · Best GitHub Repos picks",
            output.splitlines(),
        )

    def test_a_developer_on_further_lists_says_which_beside_the_details(self):
        weekly = Page("developer", "weekly")
        developers = [developer("alice", "Alice A.", "alice/widget"), developer("bob")]
        also_listed = {developers[0].key: (Page("developer", "monthly"),)}

        lines = shown([(weekly, developers)], also_listed=also_listed).splitlines()

        self.assertEqual(
            lines[3].rstrip(), "alice   Alice A.   alice/widget   weekly · also monthly"
        )
        self.assertEqual(lines[4].split(), ["bob", "weekly"], "every developer names its list")
        self.assertEqual(lines[3].index("weekly"), lines[4].index("weekly"))

    def test_summary_counts_by_list_and_source_and_explains_the_glyphs_once(self):
        pick = repository("e/f", gained_stars=None, source="bestgithubrepos-picks")
        batches = [
            (Page("repository", "daily"), [repository("a/b"), repository("c/d")]),
            (Page("repository", "daily", source="bestgithubrepos-picks"), [pick]),
            (Page("repository", "monthly"), [repository("g/h", trending_range="monthly")]),
        ]

        output = shown(batches)

        self.assertEqual(
            output.splitlines()[-6:],
            [
                "",
                "─" * 100,
                "4 new repositories · daily 3 · monthly 1",
                "GitHub Trending 3 · Best GitHub Repos picks 1",
                "★ total stars · ↑ gained in the list's period · pick: curated, no gain",
                "recorded in your history",
            ],
        )
        self.assertEqual(output.count("total stars"), 1)

    def test_summary_of_one_list_from_one_source_has_no_breakdown(self):
        repositories = shown([(Page("repository", "daily"), [repository("a/b")])])
        picks = shown(
            [
                (
                    Page("repository", "daily", source="bestgithubrepos-picks"),
                    [repository("a/b", gained_stars=None, source="bestgithubrepos-picks")],
                )
            ]
        )
        developers = shown([(Page("developer", "weekly"), [developer("alice")])])

        self.assertEqual(
            repositories.splitlines()[-3:-1],
            ["1 new repository", "★ total stars · ↑ gained in the list's period"],
        )
        self.assertEqual(
            picks.splitlines()[-3:-1],
            ["1 new repository", "★ total stars · pick: curated, no gain"],
        )
        self.assertEqual(developers.splitlines()[-3:-1], ["─" * 100, "1 new developer"])

    def test_the_last_line_says_whether_the_entries_were_recorded(self):
        for page, entry in (
            (Page("repository", "daily"), repository("a/b")),
            (Page("developer", "daily"), developer("alice")),
        ):
            with self.subTest(kind=page.kind):
                batches = [(page, [entry])]
                self.assertEqual(shown(batches).splitlines()[-1], "recorded in your history")
                self.assertEqual(
                    shown(batches, recorded=False, first_check=True).splitlines()[-1],
                    "preview · nothing was recorded",
                )

    def test_a_long_first_check_explains_how_to_start_smaller(self):
        def closing(kind: str, count: int, **options: bool) -> list[str]:
            """Return the lines after the one that says that the entries were recorded."""
            page = (
                Page("developer", "daily") if kind == "developer" else Page("repository", "daily")
            )
            entries = [
                developer(f"name-{number}") if kind == "developer" else repository(f"a/{number}")
                for number in range(count)
            ]
            lines = shown([(page, entries)], width=80, **options).splitlines()
            return lines[lines.index("recorded in your history") + 1 :]

        long = LONG_FIRST_CHECK + 1
        self.assertEqual(
            closing("repository", long, first_check=True),
            [
                "There was no history of repositories yet, so everything listed was new.",
                "Too many? Undo with trending-new forget --last-run, then use --limit 20.",
            ],
        )
        self.assertIn(
            "Undo with trending-new forget -d --last-run,",
            closing("developer", long, first_check=True)[1],
        )
        self.assertEqual(closing("repository", LONG_FIRST_CHECK, first_check=True), [])
        self.assertEqual(closing("repository", long), [], "later checks are long for other reasons")
        self.assertEqual(
            arguments.parse_arguments(["forget", "-d", "--last-run"]),
            arguments.ForgetLastRunCommand("developer"),
            "the advice names a command that exists",
        )

    def test_legend_is_shortened_instead_of_wrapped_on_a_narrow_terminal(self):
        pick = repository("c/d", gained_stars=None, source="bestgithubrepos-picks")
        batches = [(Page("repository", "daily"), [repository("a/b"), pick])]
        full = "★ total stars · ↑ gained in the list's period · pick: curated, no gain"

        self.assertEqual(shown(batches, width=len(full)).splitlines()[-2], full)
        self.assertEqual(
            shown(batches, width=len(full) - 1).splitlines()[-2],
            "★ total · ↑ gained · pick: curated",
        )

    def test_legend_names_only_the_glyphs_that_are_shown(self):
        bare = repository("a/b", language=None, stars=None, gained_stars=None)
        gain_only = repository("c/d", stars=None)

        nothing = shown([(Page("repository", "daily"), [bare])]).splitlines()
        gain = shown([(Page("repository", "daily"), [gain_only])]).splitlines()

        self.assertEqual(nothing[-2], "1 new repository")
        self.assertEqual(gain[-2], "↑ gained in the list's period")

    def test_rows_do_not_end_in_spaces_after_a_short_list_name(self):
        batches = [
            (Page("repository", "daily"), [repository("a/b")]),
            (Page("repository", "weekly"), [repository("c/d", trending_range="weekly")]),
        ]

        rows = [line for line in shown(batches).splitlines() if "★" in line]

        self.assertTrue(rows[1].endswith("↑ 100 / wk"), repr(rows[1]))
        self.assertEqual(rows[0].index("↑"), rows[1].index("↑"), "the columns still line up")

    def test_summary_says_how_many_entries_a_limit_left_out(self):
        output = shown([(Page("repository", "daily"), [repository("a/b")])], withheld=12)

        self.assertEqual(
            output.splitlines()[-4:-2],
            ["1 of 13 new repositories", "12 more not shown · they stay new"],
        )

    def test_headings_and_summary_fit_an_80_column_terminal(self):
        batches = [
            (Page("repository", period, source=source), [repository(f"{period}/{source}")])
            for period in ("daily", "weekly", "monthly")
            for source in ("github", "bestgithubrepos-trending", "bestgithubrepos-picks")
        ]

        lines = shown(batches, width=80).splitlines()

        self.assertEqual(max(len(line) for line in lines), 80)
        self.assertEqual(len(headings("\n".join(lines))), 3 + 9 + 1)
        self.assertEqual(
            lines[-3],
            "GitHub Trending 3 · Best GitHub Repos trending 3 · Best GitHub Repos picks 3",
        )

    def test_output_is_no_wider_than_the_limit(self):
        entry = repository("a/b", description="word " * 60)
        output = shown([(Page("repository", "daily"), [entry])], width=160)

        lines = output.splitlines()

        self.assertEqual(max(len(line) for line in lines), 100)
        self.assertEqual(len(lines[3]), 100, "the metrics end at the limit, not at the edge")
        self.assertTrue(lines[3].endswith("↑ 100 / day"))


def local_noon(year: int, month: int, day: int) -> datetime:
    """Return noon of a day in the local time zone, as an aware time."""
    return datetime(year, month, day, 12).astimezone()


class HistoryViewTests(unittest.TestCase):
    """Tests for the history output."""

    TODAY = date(2026, 3, 10)

    def test_history_measures_each_kind_only_once_across_days(self):
        days = [local_noon(2026, 3, i) for i in range(10, 0, -1)]
        repositories = [repository(f"o/p{day.day}", first_seen_at=day) for day in days]
        developers = [
            Entry("developer", "alice", "https://github.com/alice", first_seen_at=day)
            for day in days
        ]
        for entries, columns in ((repositories, RepositoryColumns), (developers, DeveloperColumns)):
            with patch.object(columns, "measure", wraps=columns.measure) as measure:
                render(history_view(entries[0].kind, entries, len(entries), today=self.TODAY))
                measure.assert_called_once()

    def test_entries_are_grouped_under_the_local_day_they_were_shown(self):
        entries = [
            repository("today/first", first_seen_at=local_noon(2026, 3, 10)),
            repository("today/second", first_seen_at=local_noon(2026, 3, 10)),
            repository("yesterday/only", first_seen_at=local_noon(2026, 3, 9)),
            repository("last/week", first_seen_at=local_noon(2026, 3, 3)),
            repository("last/year", first_seen_at=local_noon(2025, 12, 24)),
            repository("no/date", first_seen_at=None),
        ]

        lines = render(history_view("repository", entries, 6, today=self.TODAY)).splitlines()
        outline = [
            line.split(" ─")[0] if line.endswith("──") else line.split()[0]
            for line in lines[3:]
            if line and line != "A project."
        ]

        self.assertEqual(
            outline,
            [
                "Today",
                "today/first",
                "today/second",
                "Yesterday",
                "yesterday/only",
                "Tue 3 Mar",
                "last/week",
                "Wed 24 Dec 2025",
                "last/year",
                "Unknown date",
                "no/date",
            ],
        )

    def test_heading_says_how_much_of_the_history_is_shown(self):
        entries = [repository("a/b", first_seen_at=local_noon(2026, 3, 10))]
        legend = " · newest first · ★ and ↑ as first shown · --open to revisit"
        cases = ((60, "showing 1 of 60"), (1, "1 entry"))
        for total, counted in cases:
            with self.subTest(total=total):
                lines = render(history_view("repository", entries, total, today=self.TODAY))
                self.assertEqual(
                    lines.splitlines()[:3], ["Previously shown repositories", counted + legend, ""]
                )

        two = render(history_view("repository", entries * 2, 2, today=self.TODAY)).splitlines()
        self.assertTrue(two[1].startswith("2 entries · "))

    def test_heading_is_shortened_instead_of_wrapped_on_a_narrow_terminal(self):
        repositories = [repository("a/b", first_seen_at=local_noon(2026, 3, 10))]
        developers = [developer("alice")]

        repository_lines = render(
            history_view("repository", repositories, 450, today=self.TODAY), width=60
        ).splitlines()
        developer_lines = render(
            history_view("developer", developers, 9, today=self.TODAY), width=40
        ).splitlines()

        self.assertEqual(repository_lines[1:3], ["showing 1 of 450 · ★ and ↑ as first shown", ""])
        self.assertEqual(developer_lines[1:3], ["showing 1 of 9 · newest first", ""])

    def test_gains_name_the_range_they_were_recorded_for(self):
        entries = [
            repository("a/b", trending_range="daily", first_seen_at=local_noon(2026, 3, 10)),
            repository("c/d", trending_range="monthly", first_seen_at=local_noon(2026, 3, 10)),
        ]

        output = render(history_view("repository", entries, 2, today=self.TODAY))

        self.assertIn("↑ 100 / day", output)
        self.assertIn("↑ 100 / mo", output)

    def test_developer_history_has_no_star_legend(self):
        entries = [developer("alice", "Alice A.")]

        lines = render(history_view("developer", entries, 1, today=self.TODAY)).splitlines()

        self.assertEqual(lines[0], "Previously shown developers")
        self.assertEqual(lines[1], "1 entry · newest first · --open to revisit")
        self.assertTrue(lines[3].startswith("Unknown date ─"))
        self.assertEqual(lines[4].split(), ["alice", "Alice", "A."])


class NothingNewTests(unittest.TestCase):
    """Tests for the line shown when a fetch finds nothing unseen."""

    NOW = datetime(2026, 3, 10, 12, tzinfo=UTC)

    def line(self, pages, checked, last_new, *, width=120):
        """Return what is printed for the given result on a console `width` columns wide."""
        line = nothing_new_line(pages, checked, last_new, now=self.NOW)
        return render(line, width=width).removesuffix("\n")

    def test_says_what_was_checked_and_when_something_new_last_appeared(self):
        all_ranges = [Page("repository", r) for r in ("daily", "weekly", "monthly")]

        self.assertEqual(
            self.line(all_ranges, 46, self.NOW - timedelta(days=2)),
            "Nothing new · 46 repositories checked across 3 lists · last new entry 2 days ago",
        )

    def test_a_list_from_several_sources_counts_once(self):
        def pages(*ranges):
            return [
                Page("repository", time_range, source=source)
                for time_range in ranges
                for source in ("github", "bestgithubrepos-trending", "bestgithubrepos-picks")
            ]

        self.assertEqual(
            self.line(pages("daily", "weekly", "monthly"), 162, None),
            "Nothing new · 162 repositories checked across 3 lists",
        )
        self.assertEqual(
            self.line(pages("daily"), 40, None), "Nothing new · 40 repositories checked"
        )

    def test_names_the_filters_of_a_single_range(self):
        pages = [Page("repository", "daily", language, "en") for language in ("python", "rust")]

        self.assertEqual(
            self.line(pages, 1, self.NOW - timedelta(hours=3)),
            "Nothing new · 1 repository checked · python, rust · spoken language en"
            " · last new entry 3 hours ago",
        )

    def test_first_run_has_no_last_entry_to_mention(self):
        pages = [Page("developer", r) for r in ("daily", "weekly", "monthly")]

        self.assertEqual(
            self.line(pages, 25, None), "Nothing new · 25 developers checked across 3 lists"
        )

    def test_only_the_verdict_is_emphasised(self):
        pages = [Page("repository", "daily")]
        for checked in (5, 0):
            with self.subTest(checked=checked):
                output = render(nothing_new_line(pages, checked, None), terminal=True)
                self.assertRegex(output, r"^\x1b\[1mNothing (new|trending)\x1b\[0m\x1b\[2m · ")

    def test_details_are_left_out_until_the_line_fits(self):
        pages = [Page("repository", r, "python", "en") for r in ("daily", "weekly", "monthly")]
        last_new = self.NOW - timedelta(days=2)
        full = (
            "Nothing new · 46 repositories checked across 3 lists · python · spoken language en"
            " · last new entry 2 days ago"
        )
        without_scope = "Nothing new · 46 repositories checked · last new entry 2 days ago"

        self.assertEqual(self.line(pages, 46, last_new, width=len(full)), full)
        self.assertEqual(self.line(pages, 46, last_new, width=len(full) - 1), without_scope)
        self.assertEqual(
            self.line(pages, 46, last_new, width=len(without_scope) - 1),
            "Nothing new · last new entry 2 days ago",
        )
        self.assertEqual(
            self.line(pages, 46, None, width=40), "Nothing new · 46 repositories checked"
        )

    def test_usual_result_fits_a_terminal_of_80_columns(self):
        all_ranges = [Page("repository", r) for r in ("daily", "weekly", "monthly")]

        self.assertEqual(
            self.line(all_ranges, 46, self.NOW - timedelta(days=2), width=80),
            "Nothing new · 46 repositories checked across 3 lists · last new entry 2 days ago",
        )

    def test_empty_pages_are_not_called_nothing_new(self):
        pages = [Page("repository", "daily", "cobol")]

        self.assertEqual(
            self.line(pages, 0, self.NOW),
            "Nothing trending · GitHub lists no repositories for these filters right now",
        )
        self.assertEqual(
            self.line(pages, 0, self.NOW, width=60),
            "Nothing trending · no repositories for these filters",
        )
        bgr = [Page("repository", "daily", "cobol", source="bestgithubrepos-picks")]
        self.assertEqual(
            self.line(bgr, 0, self.NOW),
            "Nothing trending · Best GitHub Repos lists no repositories for these filters "
            "right now",
        )
        self.assertEqual(
            self.line([*pages, *bgr], 0, self.NOW),
            "Nothing trending · no repositories listed for these filters right now",
        )


class FailureTests(unittest.TestCase):
    """Tests for naming the pages that are missing from a check."""

    PAGES = tuple(
        Page("repository", period, source=source)
        for period in ("daily", "weekly", "monthly")
        for source in ("github", "bestgithubrepos-trending", "bestgithubrepos-picks")
    )

    def lines(self, *missing: Page, reason: str = "it broke", advice: str = "Fix it.") -> list[str]:
        """Return what is said when some of the default pages are missing for one reason."""
        return failure_lines(self.PAGES, [FailedPage(page, reason, advice) for page in missing])

    def test_a_page_is_named_with_the_reason_and_the_advice(self):
        self.assertEqual(
            self.lines(self.PAGES[0]),
            ["Could not check GitHub Trending (daily): it broke. Fix it."],
        )
        self.assertEqual(
            self.lines(self.PAGES[0], advice=""),
            ["Could not check GitHub Trending (daily): it broke."],
        )

    def test_a_site_stands_for_its_pages_when_all_of_them_are_missing(self):
        best = [page for page in self.PAGES if page.site == "Best GitHub Repos"]

        self.assertEqual(
            self.lines(*best), ["Could not check Best GitHub Repos: it broke. Fix it."]
        )
        self.assertEqual(
            self.lines(*self.PAGES),
            ["Could not check GitHub and Best GitHub Repos: it broke. Fix it."],
        )
        self.assertEqual(
            failure_lines(self.PAGES[:1], [FailedPage(self.PAGES[0], "it broke")]),
            ["Could not check GitHub Trending (daily): it broke."],
            "a single page is more exact than its site",
        )

    def test_many_missing_pages_are_counted(self):
        best = [page for page in self.PAGES if page.site == "Best GitHub Repos"]

        self.assertEqual(
            self.lines(*best[:-1]),
            [
                "Could not check Best GitHub Repos trending (daily), Best GitHub Repos picks"
                " (daily), Best GitHub Repos trending (weekly), and 2 more: it broke. Fix it."
            ],
        )

    def test_each_cause_has_a_line(self):
        daily, weekly = Page("repository", "daily"), Page("repository", "weekly")

        self.assertEqual(
            failure_lines(
                [daily, weekly],
                [FailedPage(daily, "it is gone", "Look."), FailedPage(weekly, "it is slow")],
            ),
            [
                "Could not check GitHub Trending (daily): it is gone. Look.",
                "Could not check GitHub Trending (weekly): it is slow.",
            ],
        )


class JsonTests(unittest.TestCase):
    """Tests for the JSON output."""

    def test_records_hold_every_field_with_dates_as_text(self):
        seen = datetime(2026, 3, 10, 12, 30, tzinfo=UTC)
        entries = [
            repository("owner/project", description="Schnell — 快", first_seen_at=seen),
            developer("alice", "", "alice/widget"),
        ]

        text = json_text(entries)
        first, second = json.loads(text)

        self.assertEqual(
            first,
            {
                "kind": "repository",
                "identifier": "owner/project",
                "url": "https://github.com/owner/project",
                "description": "Schnell — 快",
                "language": "Python",
                "stars": 1_000,
                "gained_stars": 100,
                "trending_range": "daily",
                "popular_repo": None,
                "language_color": "#3572a5",
                "first_seen_at": "2026-03-10T12:30:00+00:00",
                "source": None,
                "also_listed": None,
            },
        )
        self.assertEqual(list(first), list(second))
        self.assertIsNone(second["description"], "an empty description becomes null")
        self.assertIsNone(second["first_seen_at"])
        self.assertEqual(second["popular_repo"], "alice/widget")
        self.assertIn("Schnell — 快", text, "non-ASCII text is written as-is")

    def test_a_check_names_the_exact_further_lists_of_an_entry(self):
        shared = repository("a/b", source="github")
        alone = repository("c/d", source="github")
        also_listed = {
            shared.key: (
                Page("repository", "daily", "rust"),
                Page("repository", "daily", "rust", source="bestgithubrepos-picks"),
                Page("repository", "weekly", "python"),
                Page("repository", "weekly", "rust"),
            )
        }

        first, second = json.loads(json_text([shared, alone], also_listed=also_listed))

        self.assertEqual(
            first["also_listed"],
            [
                {"trending_range": "daily", "source": "bestgithubrepos-picks"},
                {"trending_range": "weekly", "source": "github"},
            ],
            "another language filter is not another list",
        )
        self.assertEqual(second["also_listed"], [], "a check knows that there is no other list")

    def test_no_entries_give_an_empty_array(self):
        self.assertEqual(json_text([]), "[]")


class ConsoleTests(unittest.TestCase):
    """Tests for how the console adapts to the stream and to `NO_COLOR`."""

    def printed(self, stream: StringIO, **environment: str) -> str:
        """Print a repository to `stream` as stdout and return what was written.

        Args:
            stream: The stream that stands in for stdout.
            **environment: Variables added to an otherwise minimal true-colour environment.
        """
        variables = {"TERM": "xterm-256color", "COLORTERM": "truecolor", **environment}
        with patch.dict(os.environ, variables, clear=True), patch.object(sys, "stdout", stream):
            make_console().print(EntryList([repository("owner/project")]))
        return stream.getvalue()

    def test_terminal_output_has_colour_emphasis_and_links(self):
        output = self.printed(TerminalStream())

        self.assertTrue({"1", "36", "38", "32"} <= sgr_parameters(output), output)
        self.assertIn(HYPERLINK_START, output)

    def test_no_color_removes_colour_but_keeps_emphasis_and_links(self):
        output = self.printed(TerminalStream(), NO_COLOR="1")

        parameters = sgr_parameters(output)
        self.assertTrue(parameters.isdisjoint({"36", "38", "32"}), output)
        self.assertTrue({"1", "2"} <= parameters, "bold and dim remain")
        self.assertIn(HYPERLINK_START, output)

    def test_empty_no_color_counts_as_unset(self):
        self.assertIn("36", sgr_parameters(self.printed(TerminalStream(), NO_COLOR="")))

    def test_output_that_is_not_a_terminal_is_plain_text(self):
        output = self.printed(StringIO())

        self.assertNotIn("\x1b", output)
        self.assertIn("owner/project", output)

    def test_error_console_writes_to_stderr(self):
        errors = StringIO()
        with (
            patch.dict(os.environ, {"COLUMNS": "80"}, clear=True),
            patch.object(sys, "stderr", errors),
        ):
            make_console(stderr=True).print("a note")

        self.assertEqual(errors.getvalue(), "a note\n")


if __name__ == "__main__":
    unittest.main()
