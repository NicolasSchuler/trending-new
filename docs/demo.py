"""Draw the README image: trending-new run twice, with invented repositories.

Run `uv run python docs/demo.py docs/demo.svg` after changing how the output looks or after
upgrading rich. The drawing comes from the same render functions the command uses; only the
entries are made up, so the picture does not age with real repositories. No account in the
entries exists on GitHub; check that `gh api users/<owner>` still fails for each before
drawing a new image. A test fails while the image differs from what this script draws.
"""

import sys
from datetime import UTC, datetime, timedelta
from io import StringIO
from pathlib import Path

from rich.console import Console, Group
from rich.padding import Padding
from rich.text import Text

from trending_new import render
from trending_new.application import plan_fetch
from trending_new.models import Entry, Page

WIDTH = 80
PADDING = 2
CHECKED = 158
"""How many repositories the lists held on the demo day; the first run showed four new."""


DEMO = [
    Entry(
        "repository",
        "orbitlattice/lattice",
        "https://github.com/orbitlattice/lattice",
        "A tiny, fast vector database you can embed in any app.",
        "Rust",
        18_432,
        1_264,
        "daily",
        language_color="#dea584",
        source="github",
    ),
    Entry(
        "repository",
        "nimbus-oss/inkwell",
        "https://github.com/nimbus-oss/inkwell",
        "Write docs in Markdown, get a searchable site in one command.",
        "TypeScript",
        7_905,
        811,
        "daily",
        language_color="#3178c6",
        source="github",
    ),
    Entry(
        "repository",
        "hushmac/hush",
        "https://github.com/hushmac/hush",
        "Silence noisy notifications on macOS with simple rules.",
        "Swift",
        2_318,
        None,
        "daily",
        language_color="#f05138",
        source="bestgithubrepos-picks",
    ),
    Entry(
        "repository",
        "tidepoolpy/tidepool",
        "https://github.com/tidepoolpy/tidepool",
        "Streaming dataframes for Python, backed by Arrow.",
        "Python",
        31_270,
        4_118,
        "weekly",
        language_color="#3572a5",
        source="github",
    ),
]


def picture() -> str:
    """Return the SVG image of a first run with new entries and a second that finds nothing."""
    # What `trending-new` checks without options: every list of every source.
    pages = plan_fetch("repository", record=True).pages
    batches = [
        (page, found)
        for page in pages
        if (
            found := [
                entry
                for entry in DEMO
                if (entry.trending_range, entry.source) == (page.time_range, page.source)
            ]
        )
    ]
    # The first repository is on two more lists, so the picture shows that note.
    also_listed = {
        DEMO[0].key: (
            Page("repository", "daily", source="bestgithubrepos-trending"),
            Page("repository", "weekly"),
        )
    }
    # Empty environment so TERM=dumb or COLUMNS on the caller's machine cannot override width.
    console = Console(
        record=True,
        width=WIDTH + 2 * PADDING,
        file=StringIO(),
        force_terminal=True,
        color_system="truecolor",
        no_color=False,
        highlight=False,
        _environ={},
    )
    prompt = Text.assemble(("$ ", "bold green"), ("trending-new", "bold"))
    now = datetime(2026, 1, 1, tzinfo=UTC)
    scene = Group(
        prompt,
        render.fetched_view(batches, also_listed=also_listed, recorded=True),
        "",
        prompt,
        render.nothing_new_line(pages, CHECKED, now - timedelta(seconds=30), now=now),
    )
    console.print(Padding(scene, (1, PADDING)))
    return console.export_svg(title="trending-new")


if __name__ == "__main__":
    Path(sys.argv[1]).write_text(picture(), encoding="utf-8")
