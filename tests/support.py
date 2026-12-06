"""Helpers shared by the test modules: sample entries, saved pages, state, and rendering."""

import os
import sqlite3
import tempfile
import unittest
from datetime import datetime
from io import StringIO
from pathlib import Path
from typing import Any
from unittest.mock import patch

from bs4 import BeautifulSoup
from rich.console import Console, RenderableType

from trending_new import store
from trending_new.models import Entry

FIXTURES = Path(__file__).parent / "fixtures"


def saved_page(name: str) -> BeautifulSoup:
    """Parse the saved Trending page `tests/fixtures/<name>.html`."""
    return BeautifulSoup((FIXTURES / f"{name}.html").read_text(encoding="utf-8"), "html.parser")


def repository(identifier: str, **fields: Any) -> Entry:
    """Build a daily-trending Python repository with 1,000 stars, 100 of them gained.

    Args:
        identifier: The `owner/repo` name.
        **fields: `Entry` fields that replace the defaults.
    """
    values: dict[str, Any] = {
        "description": "A project.",
        "language": "Python",
        "stars": 1_000,
        "gained_stars": 100,
        "trending_range": "daily",
        "language_color": "#3572a5",
    }
    values.update(fields)
    return Entry("repository", identifier, f"https://github.com/{identifier}", **values)


def developer(login: str, name: str = "", popular_repo: str | None = None) -> Entry:
    """Build a developer with an optional display name and popular repository."""
    return Entry("developer", login, f"https://github.com/{login}", name, popular_repo=popular_repo)


class TerminalStream(StringIO):
    """An in-memory text stream that reports itself as a terminal."""

    def isatty(self) -> bool:
        """Claim to be a terminal."""
        return True


def render(renderable: RenderableType, *, width: int = 100, terminal: bool = False) -> str:
    """Render something with Rich and return what would be written.

    Args:
        renderable: What to print.
        width: The console width in columns.
        terminal: Whether to render as for a true-colour terminal, with escape sequences,
            instead of as plain text.
    """
    # Every setting is explicit, so the variables of the machine that runs the tests
    # (`COLUMNS`, `NO_COLOR`, `FORCE_COLOR`) do not change the result.
    console = Console(
        width=width,
        force_terminal=terminal,
        color_system="truecolor" if terminal else None,
        no_color=False,
        highlight=False,
    )
    with console.capture() as capture:
        console.print(renderable)
    return capture.get()


class StateTestCase(unittest.TestCase):
    """A test case whose state database lives in a temporary directory.

    `setUp` points `XDG_DATA_HOME` at a fresh directory, so each test starts with no recorded
    entries and the real state is never touched.
    """

    def setUp(self) -> None:
        """Create the temporary data home and remove it again after the test."""
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.data_home = Path(directory.name)
        patcher = patch.dict(os.environ, {"XDG_DATA_HOME": directory.name})
        patcher.start()
        self.addCleanup(patcher.stop)

    @property
    def state_file(self) -> Path:
        """The path of the temporary state database."""
        return self.data_home / "trending-new" / "state.sqlite3"

    def connect(self) -> sqlite3.Connection:
        """Open the state database and close it again when the test ends."""
        database = store.connect_database()
        self.addCleanup(database.close)
        return database

    def record(self, *entries: Entry, recorded_at: datetime | None = None) -> None:
        """Mark entries as seen, as an earlier run would have.

        Args:
            *entries: The entries to record.
            recorded_at: The time to stamp them with; the current time when None.
        """
        database = store.connect_database()
        try:
            with store.immediate_transaction(database):
                store.record_seen(database, entries, recorded_at=recorded_at)
        finally:
            database.close()

    def seen_identifiers(self) -> set[str]:
        """Return the recorded identifiers of every kind."""
        database = store.connect_database()
        try:
            return {row[0] for row in database.execute("SELECT identifier FROM seen")}
        finally:
            database.close()
