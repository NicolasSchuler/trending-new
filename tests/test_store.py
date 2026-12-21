"""Tests for the SQLite state: schema, recording, history, and forgetting."""

import contextlib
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
    "source",
}
NOON = datetime(2026, 3, 1, 12, tzinfo=UTC)


def add_retained_spelling(database: sqlite3.Connection, name: str) -> None:
    """Insert a second spelling as preserved by the case-insensitive history upgrade."""
    database.execute(
        """
        INSERT INTO seen(
            kind, identifier, first_seen_at, last_seen_at, url, description, legacy_duplicate
        ) VALUES ('repository', ?, '2026-04-01', '2026-04-01', ?, 'Retained spelling', 1)
        """,
        (name, f"https://github.com/{name}"),
    )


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

    def test_failed_index_creation_rolls_back_the_whole_upgrade(self):
        self.create_first_release_database()
        old = sqlite3.connect(self.state_file)
        self.addCleanup(old.close)
        # A conflicting table name makes the last index creation fail.
        old.execute("CREATE TABLE seen_legacy_identity (value TEXT)")
        before = self.columns(old)
        with self.assertRaisesRegex(TrendingError, "seen_legacy_identity"):
            self.connect()
        self.assertEqual(self.columns(old), before)
        self.assertEqual(old.execute("PRAGMA user_version").fetchone()[0], 0)
        self.assertEqual(old.execute("SELECT identifier FROM seen").fetchall(), [("old/entry",)])

    def test_upgrading_released_columns_keeps_case_variants_but_shows_earliest_once(self):
        self.create_first_release_database()
        with sqlite3.connect(self.state_file) as old:
            for column, field_type in (
                ("language", "TEXT"),
                ("stars", "INTEGER"),
                ("gained_stars", "INTEGER"),
                ("trending_range", "TEXT"),
                ("popular_repo", "TEXT"),
            ):
                old.execute(f"ALTER TABLE seen ADD COLUMN {column} {field_type}")
            old.execute("""
                INSERT INTO seen VALUES (
                    'repository', 'Old/Entry', '2025-01-01T10:00:00+00:00',
                    '2025-01-01T10:00:00+00:00', 'https://github.com/Old/Entry', 'First',
                    'Rust', 10, 4, 'weekly', NULL
                )
            """)
        old.close()
        database = self.connect()
        history = store.load_history(database, "repository", limit=10)
        self.assertEqual(history.total, 1)
        self.assertEqual(database.execute("SELECT COUNT(*) FROM seen").fetchone()[0], 2)
        [first] = history.entries
        self.assertEqual((first.identifier, first.language, first.stars), ("Old/Entry", "Rust", 10))
        self.assertEqual(store.latest_first_seen(database, "repository"), first.first_seen_at)
        with self.assertRaises(sqlite3.IntegrityError), store.immediate_transaction(database):
            store.record_seen(database, [repository("OLD/ENTRY")])
        result = store.forget_entries(database, "repository", ["OLD/Entry", "old/entry"])
        self.assertEqual(result.removed, ["OLD/Entry"])
        self.assertEqual(result.missing, [])
        self.assertEqual(database.execute("SELECT COUNT(*) FROM seen").fetchone()[0], 0)

    def test_preceding_schema_with_colours_is_upgraded(self):
        self.create_first_release_database()
        old = sqlite3.connect(self.state_file)
        self.addCleanup(old.close)
        old.execute("ALTER TABLE seen ADD COLUMN language_color TEXT")
        old.execute("UPDATE seen SET language_color = '#123456'")
        old.execute("PRAGMA user_version = 1")
        old.commit()
        history = store.load_history(self.connect(), "repository", limit=1)
        self.assertEqual(history.entries[0].language_color, "#123456")

    def test_peek_and_upgrade_agree_on_first_spellings_and_latest_new_entry(self):
        self.create_first_release_database()
        old = sqlite3.connect(self.state_file)
        with old:
            for name, date in (
                ("Old/Entry", "2025-08-15"),  # Same instant as the original old/entry.
                ("other/project", "2025-09-01"),
                ("OLD/ENTRY", "2025-10-01"),
            ):
                stamp = f"{date}T10:00:00+00:00"
                old.execute(
                    "INSERT INTO seen VALUES ('repository', ?, ?, ?, ?, ?)",
                    (name, stamp, stamp, f"https://github.com/{name}", "Another spelling"),
                )
        old.close()
        before = self.state_file.read_bytes()
        with store.peek_database() as reader:
            if reader is None:
                self.fail("the existing database was ignored")
            latest = store.latest_first_seen(reader, "repository")
        self.assertEqual(self.state_file.read_bytes(), before)

        database = self.connect()
        history = store.load_history(database, "repository", limit=10)
        self.assertEqual(history.total, 2)
        other, first = history.entries
        self.assertEqual((first.identifier, first.description), ("old/entry", "From before."))
        self.assertEqual(other.identifier, "other/project")
        self.assertEqual(latest, other.first_seen_at)
        self.assertEqual(store.latest_first_seen(database, "repository"), latest)
        self.assertEqual(database.execute("SELECT COUNT(*) FROM seen").fetchone()[0], 4)

    def test_an_upgrade_keeps_the_order_of_the_checks(self):
        self.create_first_release_database()
        with contextlib.closing(sqlite3.connect(self.state_file)) as old, old:
            for name, day in (("a/newer", 30), ("b/older", 1)):
                stamp = NOON + timedelta(days=day)
                old.execute(
                    "INSERT INTO seen VALUES ('repository', ?, ?, ?, ?, '')",
                    (name, *[stamp.isoformat()] * 2, f"https://github.com/{name}"),
                )

        database = self.connect()
        undone = [store.forget_last_run(database, "repository").identifiers for _ in range(3)]

        self.assertEqual(undone, [["b/older"], ["a/newer"], ["old/entry"]])

    def test_peek_neither_creates_nor_upgrades_and_uses_a_read_only_connection(self):
        with store.peek_database() as empty:
            self.assertIsNone(empty)
        self.assertFalse(self.state_file.parent.exists())
        self.create_first_release_database()
        before = self.state_file.read_bytes()
        with store.peek_database() as database:
            if database is None:
                self.fail("the existing database was ignored")
            self.assertEqual(
                store.seen_keys(database, "repository", ["OLD/entry"]),
                {("repository", "old/entry")},
            )
            self.assertIsNotNone(store.latest_first_seen(database, "repository"))
            with self.assertRaises(sqlite3.OperationalError):
                database.execute("UPDATE seen SET description = 'changed'")
        self.assertEqual(self.state_file.read_bytes(), before)

    def test_upgrading_an_indexed_history_preserves_the_active_spelling(self):
        self.record(repository("org/project"), recorded_at=NOON)
        previous = self.connect()
        with previous:
            previous.execute("DROP INDEX IF EXISTS seen_legacy_identity")
            previous.execute("PRAGMA user_version = 2")
            add_retained_spelling(previous, "Org/Project")
        before = self.state_file.read_bytes()
        with store.peek_database() as reader:
            if reader is None:
                self.fail("the existing database was ignored")
            self.assertEqual(store.latest_first_seen(reader, "repository"), NOON)
        self.assertEqual(self.state_file.read_bytes(), before)

        upgraded = self.connect()
        indexes = {row[1] for row in upgraded.execute("PRAGMA index_list(seen)")}
        self.assertLessEqual({"seen_identity", "seen_chronology", "seen_legacy_identity"}, indexes)
        self.assertEqual(
            upgraded.execute("PRAGMA user_version").fetchone()[0], store.SCHEMA_VERSION
        )
        self.assertEqual(self.seen_identifiers(), {"org/project", "Org/Project"})
        history = store.load_history(upgraded, "repository", limit=10)
        self.assertEqual([entry.identifier for entry in history.entries], ["org/project"])
        self.assertEqual(upgraded.execute("PRAGMA integrity_check").fetchone()[0], "ok")

    def test_history_of_the_previous_release_gains_the_source_and_keeps_its_entries(self):
        self.record(repository("org/project"), recorded_at=NOON)
        previous = self.connect()
        with previous:
            previous.execute("ALTER TABLE seen DROP COLUMN source")
            previous.execute("PRAGMA user_version = 3")
        with store.peek_database() as reader:
            if reader is None:
                self.fail("the existing database was ignored")
            self.assertEqual(
                store.seen_keys(reader, "repository", ["org/project"]),
                {("repository", "org/project")},
            )
        self.assertNotIn("source", self.columns(previous), "a peek does not upgrade")

        upgraded = self.connect()

        self.assertIn("source", self.columns(upgraded))
        self.assertEqual(
            upgraded.execute("PRAGMA user_version").fetchone()[0], store.SCHEMA_VERSION
        )
        [entry], _ = store.load_history(upgraded, "repository", limit=10)
        self.assertEqual(
            (entry.identifier, entry.source, entry.first_seen_at), ("org/project", None, NOON)
        )
        self.record(repository("org/pick", source="bestgithubrepos-picks"))
        self.assertEqual(upgraded.execute("PRAGMA integrity_check").fetchone()[0], "ok")

    def test_future_database_is_rejected_for_reading_and_recording(self):
        database = self.connect()
        database.execute(f"PRAGMA user_version = {store.SCHEMA_VERSION + 1}")
        with self.assertRaisesRegex(TrendingError, "newer version"):
            self.connect()
        with self.assertRaisesRegex(TrendingError, "newer version"), store.peek_database():
            self.fail("opened a future database")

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

    def test_candidate_lookups_are_batched_and_skip_unrequested_entries(self):
        self.record(repository("o/0"), repository("o/25"), repository("o/other"))
        database = self.connect()
        database.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 10)
        seen = store.seen_keys(database, "repository", [f"O/{i}" for i in range(26)])
        self.assertEqual(seen, {("repository", "o/0"), ("repository", "o/25")})

    def test_recording_requires_an_explicit_transaction(self):
        with self.assertRaisesRegex(RuntimeError, "transaction"):
            store.record_seen(self.connect(), [repository("owner/project")])

    def test_commit_failure_leaves_the_connection_ready_for_a_new_transaction(self):
        writer = self.connect()
        writer.execute("PRAGMA busy_timeout = 0")
        reader = self.connect()
        reader.execute("BEGIN")
        reader.execute("SELECT * FROM seen").fetchall()
        with self.assertRaises(sqlite3.OperationalError), store.immediate_transaction(writer):
            store.record_seen(writer, [repository("owner/project")])
        self.assertFalse(writer.in_transaction)
        reader.rollback()
        with store.immediate_transaction(writer):
            store.record_seen(writer, [repository("owner/project")])

    def test_recorded_entries_are_known_whatever_their_case(self):
        self.record(repository("Owner/Project"), developer("Alice"))
        database = self.connect()

        seen = store.seen_keys(database, "repository", ["owner/project", "owner/missing"])
        seen.update(store.seen_keys(database, "developer", ["ALICE"]))

        self.assertEqual(seen, {("repository", "owner/project"), ("developer", "alice")})
        self.assertIn(repository("OWNER/project").key, seen)
        self.assertNotIn(("developer", "owner/project"), seen)

    def test_transaction_that_fails_records_nothing(self):
        database = self.connect()

        with self.assertRaises(KeyboardInterrupt), store.immediate_transaction(database):
            store.record_seen(database, [repository("owner/project")])
            raise KeyboardInterrupt

        self.assertEqual(store.seen_keys(database, "repository", ["owner/project"]), set())
        self.assertFalse(database.in_transaction)


class HistoryTests(StateTestCase):
    """Tests for listing what was recorded."""

    def test_reading_inside_a_write_transaction_leaves_rollback_to_the_caller(self):
        database = self.connect()
        with self.assertRaises(KeyboardInterrupt), store.immediate_transaction(database):
            store.record_seen(database, [repository("owner/project")])
            self.assertEqual(store.load_history(database, "repository", limit=1).total, 1)
            self.assertTrue(database.in_transaction)
            raise KeyboardInterrupt
        self.assertEqual(self.seen_identifiers(), set())

    def test_a_search_without_matches_scans_history_once(self):
        self.record(repository("o/project"))
        reader = self.connect()
        statements = []
        reader.set_trace_callback(statements.append)
        history = store.load_history(reader, "repository", search="absent", limit=10)
        reader.set_trace_callback(None)
        self.assertEqual(history, store.HistoryResult([], 0))
        self.assertEqual(sum("FROM seen" in sql for sql in statements), 1)
        self.assertFalse(reader.in_transaction)

    def test_count_and_entries_share_a_snapshot_while_another_connection_writes(self):
        reader = self.connect()
        reader.execute("PRAGMA journal_mode = WAL")
        self.record(repository("o/first"), repository("o/second"))
        writer = self.connect()
        removed = []

        def between_queries(sql):
            if sql.startswith("SELECT * FROM seen"):
                removed.extend(store.forget_entries(writer, "repository", ["o/second"]).removed)

        reader.set_trace_callback(between_queries)
        history = store.load_history(reader, "repository", limit=10)
        reader.set_trace_callback(None)
        self.assertEqual(removed, ["o/second"])
        self.assertEqual((history.total, len(history.entries)), (2, 2))
        self.assertEqual(store.load_history(reader, "repository", limit=10).total, 1)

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

    def test_the_source_is_stored_and_an_unknown_one_is_read_as_missing(self):
        self.record(repository("owner/pick", source="bestgithubrepos-picks"), recorded_at=NOON)
        self.record(developer("alice"), recorded_at=NOON)
        database = self.connect()
        with database:
            database.execute(
                "INSERT INTO seen(kind, identifier, first_seen_at, last_seen_at, url, "
                "description, source) VALUES ('repository', 'owner/other', '2026-01-01', "
                "'2026-01-01', 'https://github.com/owner/other', '', 'a-later-source')"
            )

        repositories, _ = store.load_history(database, "repository", limit=10)
        [alice], _ = store.load_history(database, "developer", limit=10)

        self.assertEqual(
            {entry.identifier: entry.source for entry in repositories},
            {"owner/pick": "bestgithubrepos-picks", "owner/other": None},
        )
        self.assertIsNone(alice.source)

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
        self.assertEqual(newest(languages=["cpp"]), ["b/cpp"], "as the fetch commands accept it")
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

    def test_deletion_uses_both_case_insensitive_indexes(self):
        self.record(repository("owner/project"))
        database = self.connect()
        statements = []
        database.set_trace_callback(statements.append)
        store.forget_entries(database, "repository", ["Owner/Project"])
        database.set_trace_callback(None)

        plans = [
            row[3]
            for sql in statements
            if sql.lstrip().startswith("DELETE")
            for row in database.execute("EXPLAIN QUERY PLAN " + sql)
        ]
        for index in ("seen_identity", "seen_legacy_identity"):
            self.assertTrue(any(index in plan and "identifier=?" in plan for plan in plans), plans)

    def test_failed_legacy_deletion_restores_all_spellings_and_earlier_removals(self):
        self.record(repository("o/first"), repository("o/next"))
        database = self.connect()
        with database:
            add_retained_spelling(database, "O/Next")
            database.execute("""
                CREATE TRIGGER block_old BEFORE DELETE ON seen WHEN OLD.legacy_duplicate = 1
                BEGIN SELECT RAISE(ABORT, 'retained row blocked'); END
            """)
        with self.assertRaisesRegex(sqlite3.IntegrityError, "retained row blocked"):
            store.forget_entries(database, "repository", ["o/first", "O/NEXT"])
        self.assertFalse(database.in_transaction)
        self.assertEqual(self.seen_identifiers(), {"o/first", "o/next", "O/Next"})

    def test_forgetting_ignores_case_and_reports_what_was_missing(self):
        self.record(repository("owner/project"), repository("owner/other"))
        database = self.connect()

        removed, missing = store.forget_entries(
            database, "repository", [" Owner/Project/ ", "owner/missing", "Owner/Project"]
        )

        self.assertEqual(removed, ["Owner/Project"])
        self.assertEqual(missing, ["owner/missing"])
        self.assertEqual(self.seen_identifiers(), {"owner/other"})

    def test_an_address_on_github_can_be_forgotten(self):
        self.record(repository("owner/project"), developer("alice"))
        database = self.connect()

        repositories = store.forget_entries(
            database,
            "repository",
            ["https://github.com/Owner/Project/issues", "github.com/owner/project"],
        )
        developers = store.forget_entries(database, "developer", ["https://github.com/alice"])

        self.assertEqual(repositories, (["Owner/Project"], []))
        self.assertEqual(developers, (["alice"], []))
        self.assertEqual(self.seen_identifiers(), set())

    def test_forgetting_touches_only_the_given_kind(self):
        self.record(developer("alice"), repository("alice/project"))
        database = self.connect()

        removed, missing = store.forget_entries(database, "developer", ["alice", "alice/project"])

        self.assertEqual((removed, missing), (["alice"], ["alice/project"]))
        self.assertEqual(self.seen_identifiers(), {"alice/project"})

    def test_checks_are_undone_one_at_a_time_from_the_newest(self):
        self.record(repository("a/first"), recorded_at=NOON)
        self.record(
            repository("z/second"), repository("b/third"), recorded_at=NOON + timedelta(hours=1)
        )
        self.record(developer("alice"), recorded_at=NOON + timedelta(hours=2))
        database = self.connect()

        newest = store.forget_last_run(database, "repository")
        before = store.forget_last_run(database, "repository")
        nothing = store.forget_last_run(database, "repository")

        self.assertEqual(newest, (["z/second", "b/third"], NOON + timedelta(hours=1)))
        self.assertEqual(before, (["a/first"], NOON))
        self.assertEqual(nothing, ([], None))
        self.assertEqual(self.seen_identifiers(), {"alice"}, "developers have their own checks")

    def test_the_last_check_is_undone_even_if_the_clock_was_set_back_before_it(self):
        self.record(repository("a/first"), recorded_at=NOON + timedelta(days=30))
        self.record(repository("b/second"), recorded_at=NOON)
        database = self.connect()

        last = store.forget_last_run(database, "repository")
        before = store.forget_last_run(database, "repository")

        self.assertEqual(last, (["b/second"], NOON))
        self.assertEqual(before, (["a/first"], NOON + timedelta(days=30)))

    def test_undoing_a_check_makes_every_spelling_new_again(self):
        self.record(repository("owner/project"), recorded_at=NOON)
        database = self.connect()
        with database:
            add_retained_spelling(database, "Owner/Project")

        undone = store.forget_last_run(database, "repository")

        self.assertEqual(undone.identifiers, ["owner/project"])
        self.assertEqual(self.seen_identifiers(), set())

    def test_a_check_is_undone_entirely_or_not_at_all(self):
        self.record(repository("a/one"), repository("b/two"), recorded_at=NOON)
        database = self.connect()
        with database:
            database.execute("""
                CREATE TRIGGER block BEFORE DELETE ON seen WHEN OLD.identifier = 'b/two'
                BEGIN SELECT RAISE(ABORT, 'blocked'); END
            """)

        with self.assertRaisesRegex(sqlite3.IntegrityError, "blocked"):
            store.forget_last_run(database, "repository")

        self.assertFalse(database.in_transaction)
        self.assertEqual(self.seen_identifiers(), {"a/one", "b/two"})


if __name__ == "__main__":
    unittest.main()
