"""Draw the README image: trending-new run twice, with invented repositories.

Run `uv run python docs/demo.py docs/demo.svg` after changing how the output looks or after
upgrading rich. The drawing comes from the same render functions the command uses; only the
entries are made up, so the picture does not age with real repositories. No account in the
entries exists on GitHub; check that `gh api users/<owner>` still fails for each before
drawing a new image.
"""

import sys
from datetime import UTC, datetime, timedelta
from io import StringIO
from pathlib import Path

from rich.console import Console, Group
from rich.padding import Padding
from rich.text import Text

from trending_new import render
from trending_new.models import RANGES, Entry, Page

WIDTH = 80
PADDING = 2
CHECKED = 47
"""How many repositories the three lists held on the demo day; the first run showed four new."""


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
    ),
    Entry(
        "repository",
        "hushmac/hush",
        "https://github.com/hushmac/hush",
        "Silence noisy notifications on macOS with simple rules.",
        "Swift",
        2_318,
        402,
        "daily",
        language_color="#f05138",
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
    ),
]


def write_svg(path: Path) -> None:
    """Write the first run, which lists the demo entries, and a second run that finds nothing.

    Args:
        path: Where to write the SVG file.
    """
    pages = [Page("repository", time_range) for time_range in RANGES]
    batches = [
        (page, found)
        for page in pages
        if (found := [entry for entry in DEMO if entry.trending_range == page.time_range])
    ]
    # The first repository is on the weekly list as well, so the picture shows that note.
    also_listed = {DEMO[0].key: (pages[1],)}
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
        render.fetched_view(batches, also_listed=also_listed),
        "",
        prompt,
        render.nothing_new_line(pages, CHECKED, now - timedelta(seconds=30), now=now),
    )
    console.print(Padding(scene, (1, PADDING)))
    path.write_text(console.export_svg(title="trending-new"), encoding="utf-8")


if __name__ == "__main__":
    write_svg(Path(sys.argv[1]))
