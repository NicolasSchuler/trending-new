"""Compare complete outputs with the saved ones in `tests/snapshots`.

The other tests check one property each. These catch everything else that a reader would
notice, such as a missing blank line. After an intended change, run them once with
`TRENDING_NEW_UPDATE_SNAPSHOTS=1` to save the new outputs, and read the difference.
"""

import os
import unittest
from dataclasses import replace
from datetime import date, datetime
from pathlib import Path

from rich.console import RenderableType

from tests.support import developer, render, repository
from trending_new.models import Page, Source, TimeRange
from trending_new.render import fetched_view, history_view

_SNAPSHOTS = Path(__file__).parent / "snapshots"


def _page(time_range: TimeRange, source: Source = "github", language: str | None = None) -> Page:
    """Return a page of repositories."""
    return Page("repository", time_range, language, source=source)


_ENGINE = repository(
    "acme/rocket-engine",
    description="A small engine for large rockets, with a simulator that explains every step.",
    stars=18_434,
    gained_stars=1_356,
)
_NOTEBOOK = repository(
    "example-organisation/notebooks-with-a-long-name",
    description="",
    language="Jupyter Notebook",
    stars=987,
    gained_stars=12,
)
_PICK = repository(
    "acme/anvil",
    description="Forge things.",
    language=None,
    stars=123_800,
    gained_stars=None,
    source="bestgithubrepos-picks",
)
_WEEKLY = repository("beta/tools", trending_range="weekly", description="Tools.")
_BATCHES = [
    (_page("daily"), [_ENGINE, _NOTEBOOK]),
    (_page("daily", "bestgithubrepos-picks"), [_PICK]),
    (_page("weekly"), [_WEEKLY]),
]
_ALSO_LISTED = {
    _ENGINE.key: (_page("daily", "bestgithubrepos-trending"), _page("monthly")),
    _WEEKLY.key: (_page("monthly"),),
}
_DEVELOPERS = [
    developer("alice", "Alice Example", "alice/widget"),
    developer("bob-with-a-long-login", "Bob"),
]


class SnapshotTests(unittest.TestCase):
    """Each saved file is what a terminal of the given width shows, without colours."""

    def check(self, name: str, view: RenderableType, *, width: int) -> None:
        """Compare a rendered view with `tests/snapshots/<name>.txt`, or save it on request."""
        lines = [line.rstrip() for line in render(view, width=width).splitlines()]
        output = "\n".join(lines) + "\n"
        path = _SNAPSHOTS / f"{name}.txt"
        if os.environ.get("TRENDING_NEW_UPDATE_SNAPSHOTS") == "1":
            path.parent.mkdir(exist_ok=True)
            path.write_text(output, encoding="utf-8")
        self.assertEqual(output, path.read_text(encoding="utf-8"))

    def test_a_check(self):
        view = fetched_view(_BATCHES, also_listed=_ALSO_LISTED, withheld=3, recorded=True)
        self.check("check", view, width=80)

    def test_a_check_in_a_narrow_terminal(self):
        view = fetched_view(_BATCHES, also_listed=_ALSO_LISTED, withheld=3, recorded=True)
        self.check("check-narrow", view, width=36)

    def test_a_preview_of_one_list_with_filters(self):
        page = Page("repository", "monthly", "python", "en")
        entry = repository("acme/rocket-engine", trending_range="monthly")
        self.check("preview", fetched_view([(page, [entry])], recorded=False), width=80)

    def test_a_check_of_developers(self):
        weekly, monthly = Page("developer", "weekly"), Page("developer", "monthly")
        view = fetched_view(
            [(weekly, _DEVELOPERS), (monthly, [developer("carol", "Carol C.")])],
            also_listed={_DEVELOPERS[0].key: (monthly,)},
            recorded=True,
        )
        self.check("developers", view, width=80)

    def test_the_history(self):
        entries = [
            replace(entry, first_seen_at=datetime(2026, 3, day, 12).astimezone())
            for entry, day in ((_ENGINE, 10), (_WEEKLY, 10), (_NOTEBOOK, 9), (_PICK, 1))
        ]
        view = history_view("repository", entries, 57, today=date(2026, 3, 10))
        self.check("history", view, width=80)


if __name__ == "__main__":
    unittest.main()
