"""Tests for the SQLite state: schema, recording, history, and forgetting."""

import os
import sqlite3
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from tests.support import StateTestCase, developer, repository
from trending_new import store
from trending_new.errors import TrendingError

FIRST_RELEASE_SCHEMA = """
    CREATE TABLE seen (
        kind TEXT NOT NULL,
        identifier TEXT NOT NULL,
        first_seen_at TEXT NOT NULL,
        last_seen_at TEXT NOT NULL,
        url TEXT NOT NULL,
        description TEXT NOT NULL,
        PRIMARY KEY (kind, identifier)
    )
"""
LATER_COLUMNS = {
    "language",
    "stars",
    "gained_stars",
    "trending_range",
    "popular_repo",
    "language_color",
}
NOON = datetime(2026, 3, 1, 12, tzinfo=UTC)


class StatePathTests(unittest.TestCase):
    """Tests for where the state file lives."""

    def test_only_an_absolute_xdg_data_home_is_used(self):
        with tempfile.TemporaryDirectory() as root:
            home = Path(root) / "home"
            absolute_data_home = Path(root) / "data"
            default_data_home = home / ".local" / "share"
            cases = (
                (None, default_data_home),
                ("", default_data_home),
                ("relative/data", default_data_home),
                (str(absolute_data_home), absolute_data_home),
            )
            for configured_home, expected_data_home in cases:
                environment = {} if configured_home is None else {"XDG_DATA_HOME": configured_home}
                with (
                    self.subTest(configured_home=configured_home),
                    patch.dict(os.environ, environment, clear=True),
                    patch.object(store.Path, "home", return_value=home),
                ):
                    self.assertEqual(
                        store.state_path(), expected_data_home / "trending-new" / "state.sqlite3"
                    )


class SchemaTests(StateTestCase):
    """Tests for creating, upgrading, and opening the state database."""

    def create_first_release_database(self) -> None:
        """Create a state database as the first release did, with one recorded repository."""
        self.state_file.parent.mkdir(parents=True)
        legacy = sqlite3.connect(self.state_file)
        legacy.execute(FIRST_RELEASE_SCHEMA)
        legacy.execute(
            "INSERT INTO seen VALUES ('repository', 'old/entry', '2025-08-15T10:00:00+00:00', "
            "'2025-08-15T10:00:00+00:00', 'https://github.com/old/entry', 'From before.')"
        )
        legacy.commit()
        legacy.close()

    def columns(self, database: sqlite3.Connection) -> set[str]:
        """Return the column names of the `seen` table."""
        return {row[1] for row in database.execute("PRAGMA table_info(seen)")}

    def test_new_database_has_every_column_and_the_schema_version(self):
        database = self.connect()

        self.assertLessEqual(LATER_COLUMNS, self.columns(database))
        self.assertEqual(
            database.execute("PRAGMA user_version").fetchone()[0], store.SCHEMA_VERSION
        )

    def test_database_of_the_first_release_is_upgraded_and_keeps_its_entries(self):
        self.create_first_release_database()

        database = self.connect()
        entries, total = store.load_history(database, "repository", limit=10)

        self.assertLessEqual(LATER_COLUMNS, self.columns(database))
        self.assertEqual(
            database.execute("PRAGMA user_version").fetchone()[0], store.SCHEMA_VERSION
        )
        self.assertEqual(total, 1)
        self.assertEqual(entries[0].identifier, "old/entry")
        self.assertIsNone(entries[0].language)
        self.assertEqual(entries[0].first_seen_at, datetime(2025, 8, 15, 10, tzinfo=UTC))

    def test_concurrent_upgrades_are_serialized(self):
        self.create_first_release_database()
        start = threading.Barrier(2)

        def upgrade() -> set[str]:
            """Connect once both threads are ready and return the `seen` column names."""
            start.wait(timeout=5)
            database = store.connect_database()
            try:
                return self.columns(database)
            finally:
                database.close()

        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [executor.submit(upgrade) for _ in range(2)]
            upgraded_columns = [future.result(timeout=10) for future in futures]

        for columns in upgraded_columns:
            self.assertLessEqual(LATER_COLUMNS, columns)

    def test_current_database_can_be_read_while_another_run_is_writing(self):
        self.record(repository("owner/project"))
        writer = self.connect()
        writer.execute("BEGIN IMMEDIATE")
        self.addCleanup(writer.rollback)

        with patch.object(
            store, "_upgrade_schema", side_effect=AssertionError("took the write lock")
        ):
            reader = self.connect()
        entries, _ = store.load_history(reader, "repository", limit=10)

        self.assertEqual([entry.identifier for entry in entries], ["owner/project"])

    def test_state_directory_that_cannot_be_created_is_reported(self):
        blocker = self.data_home / "trending-new"
        blocker.write_text("a file where the state directory should be", encoding="utf-8")

        with self.assertRaises(TrendingError) as raised:
            store.connect_database()

        self.assertIn(f"Could not open the state database {self.state_file}", str(raised.exception))

    def test_file_that_is_not_a_database_is_reported(self):
        self.state_file.parent.mkdir(parents=True)
        self.state_file.write_bytes(b"this is not a SQLite database, just some bytes\n" * 40)

        with self.assertRaises(TrendingError) as raised:
            store.connect_database()

        self.assertIn(f"Could not use the state database {self.state_file}", str(raised.exception))
        self.assertIn("not a database", str(raised.exception))

    def test_database_locked_by_another_run_gets_its_own_message(self):
        writer = self.connect()
        writer.execute("BEGIN IMMEDIATE")
        self.addCleanup(writer.rollback)
        impatient = sqlite3.connect(self.state_file, timeout=0)
        self.addCleanup(impatient.close)

        with self.assertRaises(sqlite3.OperationalError) as raised:
            impatient.execute("BEGIN IMMEDIATE")

        self.assertEqual(
            store.database_error_message(raised.exception),
            f"The state database {self.state_file} is in use by another trending-new run. "
            "Try again in a moment.",
        )


class RecordingTests(StateTestCase):
    """Tests for recording entries and telling which ones are recorded."""

    def test_recorded_entries_are_known_whatever_their_case(self):
        self.record(repository("Owner/Project"), developer("Alice"))
        database = self.connect()

        seen = store.seen_keys(database)

        self.assertEqual(seen, {("repository", "owner/project"), ("developer", "alice")})
        self.assertIn(store.entry_key(repository("OWNER/project")), seen)
        self.assertNotIn(store.entry_key(developer("owner/project")), seen)

    def test_transaction_that_fails_records_nothing(self):
        database = self.connect()

        with self.assertRaises(KeyboardInterrupt), store.immediate_transaction(database):
            store.record_seen(database, [repository("owner/project")])
            raise KeyboardInterrupt

        self.assertEqual(store.seen_keys(database), set())
        self.assertFalse(database.in_transaction)


class HistoryTests(StateTestCase):
    """Tests for listing what was recorded."""

    def test_newest_run_comes_first_and_each_run_keeps_the_order_it_was_shown_in(self):
        self.record(repository("older/run"), recorded_at=NOON - timedelta(days=1))
        self.record(repository("zeta/z"), repository("alpha/a"), recorded_at=NOON)
        database = self.connect()

        entries, total = store.load_history(database, "repository", limit=10)
        limited, limited_total = store.load_history(database, "repository", limit=1)

        self.assertEqual(
            [entry.identifier for entry in entries], ["zeta/z", "alpha/a", "older/run"]
        )
        self.assertEqual(total, 3)
        self.assertEqual([entry.identifier for entry in limited], ["zeta/z"])
        self.assertEqual(limited_total, 3, "the total ignores the limit")

    def test_entries_come_back_with_everything_that_was_stored(self):
        stored = repository("owner/project", trending_range="weekly", language_color="#3572a5")
        self.record(stored, recorded_at=NOON)
        self.record(developer("alice", "Alice A.", "alice/widget"), recorded_at=NOON)
        database = self.connect()

        [loaded], _ = store.load_history(database, "repository", limit=10)
        [alice], _ = store.load_history(database, "developer", limit=10)

        self.assertEqual(loaded.first_seen_at, NOON)
        self.assertEqual(
            (loaded.kind, loaded.identifier, loaded.url, loaded.description, loaded.language),
            (stored.kind, stored.identifier, stored.url, stored.description, stored.language),
        )
        self.assertEqual(
            (loaded.stars, loaded.gained_stars, loaded.trending_range, loaded.language_color),
            (1_000, 100, "weekly", "#3572a5"),
        )
        self.assertEqual(
            (alice.identifier, alice.description, alice.popular_repo),
            ("alice", "Alice A.", "alice/widget"),
        )
        self.assertEqual(store.latest_first_seen(database, "repository"), NOON)

    def test_latest_first_seen_is_none_without_entries(self):
        self.assertIsNone(store.latest_first_seen(self.connect(), "developer"))

    def test_filters_apply_before_the_limit(self):
        samples = (
            ("a/notebook", "Jupyter Notebook", "Data exploration"),
            ("b/cpp", "C++", "Fast Library"),
            ("c/python", "Python", "Another library"),
            ("d/rust", "Rust", "Unrelated"),
        )
        for day, (identifier, language, description) in enumerate(samples):
            self.record(
                repository(identifier, language=language, description=description),
                recorded_at=NOON + timedelta(days=day),
            )
        database = self.connect()

        def newest(**filters) -> list[str]:
            """Return the identifier of the newest entry that passes the filters, if any."""
            entries, _ = store.load_history(database, "repository", limit=1, **filters)
            return [entry.identifier for entry in entries]

        self.assertEqual(newest(languages=["jupyter-notebook"]), ["a/notebook"])
        self.assertEqual(newest(languages=["c++"]), ["b/cpp"])
        self.assertEqual(newest(languages=["JUPYTER NOTEBOOK", "c++"]), ["b/cpp"])
        self.assertEqual(newest(search="LIBRARY"), ["c/python"])
        self.assertEqual(newest(search="b/CPP"), ["b/cpp"])
        self.assertEqual(newest(languages=["python"], search="fast"), [])
        _, matching = store.load_history(database, "repository", limit=1, search="library")
        self.assertEqual(matching, 2)

    def test_timestamps_written_without_an_offset_are_read_as_utc(self):
        self.record(repository("owner/project"))
        database = self.connect()
        database.execute("UPDATE seen SET first_seen_at = '2024-01-02T03:04:05'")
        database.commit()

        [entry], _ = store.load_history(database, "repository", limit=1)

        self.assertEqual(entry.first_seen_at, datetime(2024, 1, 2, 3, 4, 5, tzinfo=UTC))

    def test_timestamp_that_cannot_be_read_gives_no_date(self):
        self.record(repository("owner/project"))
        database = self.connect()
        database.execute("UPDATE seen SET first_seen_at = 'last tuesday'")
        database.commit()

        [entry], _ = store.load_history(database, "repository", limit=1)

        self.assertIsNone(entry.first_seen_at)

    def test_control_characters_stored_by_an_earlier_release_are_dropped(self):
        self.record(repository("owner/project", description="Clears\x1b[2J the screen"))

        [entry], _ = store.load_history(self.connect(), "repository", limit=1)

        self.assertEqual(entry.description, "Clears[2J the screen")


class ForgetTests(StateTestCase):
    """Tests for removing entries from the history."""

    def test_forgetting_ignores_case_and_reports_what_was_missing(self):
        self.record(repository("owner/project"), repository("owner/other"))
        database = self.connect()

        removed, missing = store.forget_entries(
            database, "repository", [" Owner/Project/ ", "owner/missing", "Owner/Project"]
        )

        self.assertEqual(removed, ["Owner/Project"])
        self.assertEqual(missing, ["owner/missing"])
        self.assertEqual(self.seen_identifiers(), {"owner/other"})

    def test_forgetting_touches_only_the_given_kind(self):
        self.record(developer("alice"), repository("alice/project"))
        database = self.connect()

        removed, missing = store.forget_entries(database, "developer", ["alice", "alice/project"])

        self.assertEqual((removed, missing), (["alice"], ["alice/project"]))
        self.assertEqual(self.seen_identifiers(), {"alice/project"})


if __name__ == "__main__":
    unittest.main()
