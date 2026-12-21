"""The local SQLite state: which entries have been shown, and when."""

import os
import sqlite3
from collections.abc import Generator, Iterable, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import NamedTuple

from trending_new.errors import TrendingError
from trending_new.models import (
    RANGES,
    SOURCES,
    Entry,
    EntryKey,
    Kind,
    entry_key,
    language_key,
    typed_identifier,
    without_control_characters,
)

_IDENTITY_SCHEMA = 2
"""First schema with a single active spelling per case-insensitive name."""

_LEGACY_INDEX_SCHEMA = 3
"""First schema with an index over the retained spellings, which `forget` deletes by."""

SCHEMA_VERSION = 4
"""Value of `PRAGMA user_version` once the history has every required column and index."""

# Columns that databases created by earlier releases may lack.
_LATER_COLUMNS = (
    ("language", "TEXT"),
    ("stars", "INTEGER"),
    ("gained_stars", "INTEGER"),
    ("trending_range", "TEXT"),
    ("popular_repo", "TEXT"),
    ("language_color", "TEXT"),
    ("legacy_duplicate", "INTEGER NOT NULL DEFAULT 0"),
    ("source", "TEXT"),
)

_BUSY_ERROR_CODES = (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)


class HistoryResult(NamedTuple):
    """A page and the total matches in the same history snapshot."""

    entries: list[Entry]
    total: int


class ForgetResult(NamedTuple):
    """Names removed and names absent, keeping their first requested spelling."""

    removed: list[str]
    missing: list[str]


class LastRun(NamedTuple):
    """The names that one check recorded, in the order it showed them, and when it did."""

    identifiers: list[str]
    recorded_at: datetime | None


def state_path() -> Path:
    """Return the location of the SQLite state file.

    The file lives at `$XDG_DATA_HOME/trending-new/state.sqlite3`. When `XDG_DATA_HOME` is
    unset, empty, or not an absolute path, `~/.local/share` is used in its place. Nothing is
    created on disk.

    Returns:
        The path of the state database.
    """
    configured_home = os.environ.get("XDG_DATA_HOME")
    data_home = Path(configured_home) if configured_home else None
    if data_home is None or not data_home.is_absolute():
        data_home = Path.home() / ".local" / "share"
    return data_home / "trending-new" / "state.sqlite3"


def database_error_message(error: sqlite3.Error) -> str:
    """Describe a SQLite failure for the user, naming the state file."""
    path = state_path()
    code = getattr(error, "sqlite_errorcode", None)
    if code is not None and code & 0xFF in _BUSY_ERROR_CODES:
        return (
            f"The state database {path} is in use by another trending-new run. "
            "Try again in a moment."
        )
    return f"Could not use the state database {path}: {error}"


@contextmanager
def immediate_transaction(database: sqlite3.Connection) -> Generator[None, None, None]:
    """Run the enclosed block inside a write-locking SQLite transaction.

    `BEGIN IMMEDIATE` acquires the write lock at the start, so another connection cannot
    begin writing until this transaction ends. The transaction commits when the block
    finishes normally. Any exception, including `KeyboardInterrupt` and `SystemExit`, rolls
    it back and is re-raised.

    Args:
        database: An open connection with no transaction in progress.

    Yields:
        None; the `with` block runs inside the transaction.
    """
    database.execute("BEGIN IMMEDIATE")
    try:
        yield
        database.commit()
    except BaseException:
        database.rollback()
        raise


def _schema_version(database: sqlite3.Connection) -> int:
    """Reject future formats before attempting either reads or upgrades."""
    version = database.execute("PRAGMA user_version").fetchone()[0]
    if version > SCHEMA_VERSION:
        raise TrendingError(
            f"The state database {state_path()} was created by a newer version. "
            "Upgrade trending-new to use it."
        )
    return version


def connect_database() -> sqlite3.Connection:
    """Open the state database, creating or upgrading its `seen` table when needed.

    Missing parent directories and the database file are created. The write lock is taken
    only when `PRAGMA user_version` shows that the schema is older than `SCHEMA_VERSION`, so
    an up-to-date database can be read while another run is writing to it.

    Returns:
        An open connection that yields `sqlite3.Row` rows and that the caller must close.

    Raises:
        TrendingError: If the state directory or file cannot be created, opened, or upgraded.
    """
    path = state_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        database = sqlite3.connect(path)
    except (OSError, sqlite3.Error) as error:
        raise TrendingError(f"Could not open the state database {path}: {error}") from error
    try:
        database.row_factory = sqlite3.Row
        database.create_function("language_key", 1, language_key, deterministic=True)
        database.create_function("contains_text", 2, _contains_text, deterministic=True)
        if _schema_version(database) < SCHEMA_VERSION:
            _upgrade_schema(database)
    except sqlite3.Error as error:
        database.close()
        raise TrendingError(database_error_message(error)) from error
    except BaseException:
        database.close()
        raise
    return database


def _exists(path: Path) -> bool:
    """Return whether the state file exists, or fail if that cannot be told."""
    try:
        path.stat()
    except FileNotFoundError:
        return False
    except OSError as error:
        raise TrendingError(f"Could not inspect the state database {path}: {error}") from error
    return True


@contextmanager
def peek_database() -> Generator[sqlite3.Connection | None, None, None]:
    """Read identity and time from any supported schema without creating or migrating it."""
    path = state_path()
    if not _exists(path):
        # Not in an `except` block: its exception would replace the context of any that the
        # caller raises, and `cli.main` could not tell anymore whether one stems from Ctrl-C.
        yield None
        return

    database = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    try:
        _schema_version(database)
        yield database
    finally:
        database.close()


def _upgrade_schema(database: sqlite3.Connection) -> None:
    """Create the `seen` table or add the columns it lacks, then stamp the schema version.

    Everything runs in one immediate transaction, so concurrent upgrades are serialized, and
    each step is skipped when an earlier upgrade has already done it.
    """
    with immediate_transaction(database):
        version = _schema_version(database)
        if version == SCHEMA_VERSION:
            return
        if version < _IDENTITY_SCHEMA:
            _create_identity_schema(database)
        else:
            _add_missing_columns(database)
        if version < _LEGACY_INDEX_SCHEMA:
            database.execute("""
                CREATE INDEX seen_legacy_identity ON seen(kind, identifier COLLATE NOCASE)
                WHERE legacy_duplicate = 1
            """)
        database.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")


def _add_missing_columns(database: sqlite3.Connection) -> None:
    """Add the columns that the release which created the table did not have yet."""
    existing_columns = {row[1] for row in database.execute("PRAGMA table_info(seen)")}
    for column, column_type in _LATER_COLUMNS:
        if column not in existing_columns:
            # Column names and types come from the constant above, never from input.
            database.execute(f"ALTER TABLE seen ADD COLUMN {column} {column_type}")


def _create_identity_schema(database: sqlite3.Connection) -> None:
    """Create or upgrade the history so one row per name is active."""
    database.execute("""
        CREATE TABLE IF NOT EXISTS seen (
            kind TEXT NOT NULL,
            identifier TEXT NOT NULL,
            first_seen_at TEXT NOT NULL,
            last_seen_at TEXT NOT NULL,
            url TEXT NOT NULL,
            description TEXT NOT NULL,
            language TEXT,
            stars INTEGER,
            gained_stars INTEGER,
            trending_range TEXT,
            popular_repo TEXT,
            language_color TEXT,
            legacy_duplicate INTEGER NOT NULL DEFAULT 0,
            source TEXT,
            PRIMARY KEY (kind, identifier)
        )
    """)
    _add_missing_columns(database)
    # Older versions could record more than one spelling. Preserve every snapshot,
    # but use only the earliest one for listing and recording.
    database.execute("""
        UPDATE seen SET legacy_duplicate = 1 WHERE rowid IN (
            SELECT rowid FROM (
                SELECT rowid, ROW_NUMBER() OVER (
                    PARTITION BY kind, identifier COLLATE NOCASE
                    ORDER BY first_seen_at, rowid
                ) AS occurrence FROM seen
            ) WHERE occurrence > 1
        )
    """)
    database.execute("""
        CREATE UNIQUE INDEX seen_identity ON seen(kind, identifier COLLATE NOCASE)
        WHERE legacy_duplicate = 0
    """)
    database.execute("""
        CREATE INDEX seen_chronology ON seen(kind, first_seen_at DESC)
        WHERE legacy_duplicate = 0
    """)


def seen_keys(
    database: sqlite3.Connection, kind: Kind, identifiers: Sequence[str]
) -> set[EntryKey]:
    """Look up only this run's candidates, in batches below SQLite's variable limit."""
    if not identifiers:
        return set()
    active = "AND legacy_duplicate = 0" if _schema_version(database) >= _IDENTITY_SCHEMA else ""
    batch_size = min(500, database.getlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER) - 1)
    known: set[EntryKey] = set()
    for start in range(0, len(identifiers), batch_size):
        batch = identifiers[start : start + batch_size]
        placeholders = ", ".join("?" * len(batch))
        query = (
            f"SELECT identifier FROM seen WHERE kind = ? {active} "  # noqa: S608 - fixed text and "?"
            f"AND identifier COLLATE NOCASE IN ({placeholders})"
        )
        known.update(entry_key(kind, row[0]) for row in database.execute(query, (kind, *batch)))
    return known


def record_seen(
    database: sqlite3.Connection,
    entries: Iterable[Entry],
    *,
    recorded_at: datetime | None = None,
) -> None:
    """Insert a `seen` row for each entry. The caller is responsible for committing.

    The entries must not be recorded yet; `seen_keys` tells which ones are. The legacy
    `last_seen_at` column is filled with the same timestamp as `first_seen_at`.

    Args:
        database: The state database.
        entries: The entries to record.
        recorded_at: The time to stamp the rows with; the current time when None.
    """
    if not database.in_transaction:
        raise RuntimeError("Recording entries requires an active transaction.")
    timestamp = (recorded_at or datetime.now(UTC)).isoformat()
    database.executemany(
        """
        INSERT INTO seen(
            kind, identifier, first_seen_at, last_seen_at, url, description,
            language, stars, gained_stars, trending_range, popular_repo, language_color,
            source
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                entry.kind,
                entry.identifier,
                timestamp,
                timestamp,
                entry.url,
                entry.description,
                entry.language,
                entry.stars,
                entry.gained_stars,
                entry.trending_range,
                entry.popular_repo,
                entry.language_color,
                entry.source,
            )
            for entry in entries
        ],
    )


def _contains_text(haystack: str | None, needle: str) -> bool:
    """Return whether `needle` occurs in `haystack`, ignoring case.

    `needle` must already be case-folded; a None `haystack` counts as empty.
    """
    return needle in (haystack or "").casefold()


def _parse_timestamp(value: str | None) -> datetime | None:
    """Parse a stored ISO 8601 timestamp, reading one without an offset as UTC."""
    if not value:
        return None
    try:
        timestamp = datetime.fromisoformat(value)
    except ValueError:
        return None
    return timestamp if timestamp.tzinfo else timestamp.replace(tzinfo=UTC)


def _entry_from_row(row: sqlite3.Row) -> Entry:
    """Build an entry from a `seen` row, selecting columns by name."""
    time_range = row["trending_range"]
    source = row["source"]
    return Entry(
        kind=row["kind"],
        identifier=row["identifier"],
        url=row["url"],
        # Earlier releases stored descriptions as GitHub served them.
        description=without_control_characters(row["description"]),
        language=row["language"],
        stars=row["stars"],
        gained_stars=row["gained_stars"],
        trending_range=time_range if time_range in RANGES else None,
        popular_repo=row["popular_repo"],
        language_color=row["language_color"],
        first_seen_at=_parse_timestamp(row["first_seen_at"]),
        source=source if source in SOURCES else None,
    )


@contextmanager
def read_snapshot(database: sqlite3.Connection) -> Generator[None, None, None]:
    """Share one snapshot between queries, preserving any enclosing transaction."""
    if database.in_transaction:
        yield
        return
    with database:
        database.execute("BEGIN")
        yield


def _history_filter(
    kind: Kind, languages: Sequence[str], search: str | None
) -> tuple[str, list[object]]:
    """Build the same parameterised conditions for counting and listing entries."""
    conditions = ["kind = ?", "legacy_duplicate = 0"]
    parameters: list[object] = [kind]
    if languages:
        keys = sorted({language_key(language) or "" for language in languages})
        placeholders = ", ".join("?" * len(keys))
        conditions.append(f"language_key(language) IN ({placeholders})")
        parameters.extend(keys)
    if search:
        conditions.append("(contains_text(identifier, ?) OR contains_text(description, ?))")
        parameters.extend([search.casefold()] * 2)
    return " AND ".join(conditions), parameters


def _history_rows(
    database: sqlite3.Connection, where: str, parameters: Sequence[object], limit: int
) -> list[sqlite3.Row]:
    """Apply the limit after filtering, preserving insertion order within each run."""
    query = (
        f"SELECT * FROM seen WHERE {where} "  # noqa: S608 - `_history_filter` binds all input
        "ORDER BY first_seen_at DESC, rowid LIMIT ?"
    )
    return database.execute(query, (*parameters, limit)).fetchall()


def _history_entries(rows: Sequence[sqlite3.Row]) -> list[Entry]:
    """Validate the entire page before handing any of it to the caller."""
    try:
        return [_entry_from_row(row) for row in rows]
    except ValueError as error:
        raise TrendingError(
            f"Invalid entry in the state database {state_path()}: {error}"
        ) from error


def load_history_entries(
    database: sqlite3.Connection,
    kind: Kind,
    *,
    limit: int,
    languages: Sequence[str] = (),
    search: str | None = None,
) -> list[Entry]:
    """Return the same page as `load_history` without counting matches beyond the limit."""
    where, parameters = _history_filter(kind, languages, search)
    return _history_entries(_history_rows(database, where, parameters, limit))


def load_history(
    database: sqlite3.Connection,
    kind: Kind,
    *,
    limit: int,
    languages: Sequence[str] = (),
    search: str | None = None,
) -> HistoryResult:
    """Return recorded entries of one kind, newest first, and how many match in total.

    Entries recorded in the same run keep the order in which they were shown. Filters apply
    before the limit.

    Args:
        database: The state database.
        kind: The entry kind to list.
        limit: The maximum number of entries to return.
        languages: Keep entries whose language is any of these, however it is spelled; see
            `models.language_key`. Empty disables this filter.
        search: Keep entries whose identifier or description contains this text, ignoring
            case. None or empty disables this filter.

    Returns:
        The matching entries with their stored values, at most `limit` of them, and the
        number of entries that match the filters regardless of the limit.
    """
    where, parameters = _history_filter(kind, languages, search)
    count_query = f"SELECT COUNT(*) FROM seen WHERE {where}"  # noqa: S608 - as in `_history_rows`
    # SELECT alone does not start a shared transaction in sqlite3's default mode.
    with read_snapshot(database):
        total = database.execute(count_query, parameters).fetchone()[0]
        if total == 0:
            return HistoryResult([], 0)
        rows = _history_rows(database, where, parameters, limit)
    return HistoryResult(_history_entries(rows), total)


def latest_first_seen(database: sqlite3.Connection, kind: Kind) -> datetime | None:
    """Return when the newest entry of `kind` was recorded, or None if there is none."""
    if _schema_version(database) >= _IDENTITY_SCHEMA:
        query = "SELECT MAX(first_seen_at) FROM seen WHERE kind = ? AND legacy_duplicate = 0"
    else:
        # A peek at an old history must agree with the first spellings an upgrade keeps.
        query = """
            SELECT MAX(first_time) FROM (
                SELECT MIN(first_seen_at) AS first_time FROM seen
                WHERE kind = ? GROUP BY identifier COLLATE NOCASE
            )
        """
    row = database.execute(query, (kind,)).fetchone()
    return _parse_timestamp(row[0])


def _delete_entry(database: sqlite3.Connection, kind: Kind, identifier: str) -> bool:
    """Delete every spelling of a name and return whether there was one."""
    # Each predicate matches a partial index. An unrestricted delete would have to
    # search every row of this kind for every requested name.
    delete = "DELETE FROM seen WHERE kind = ? AND identifier = ? COLLATE NOCASE"
    parameters = (kind, identifier)
    deleted = database.execute(delete + " AND legacy_duplicate = 0", parameters).rowcount
    deleted += database.execute(delete + " AND legacy_duplicate = 1", parameters).rowcount
    return deleted > 0


def forget_entries(
    database: sqlite3.Connection, kind: Kind, identifiers: Iterable[str]
) -> ForgetResult:
    """Delete entries from the seen history so they are shown again on the next run.

    Names may be given as addresses on github.com; `models.typed_identifier` reads them.
    Duplicate spellings are dropped, and matching against the history ignores case. All
    deletions share one transaction.

    Args:
        database: The state database.
        kind: The entry kind the identifiers belong to.
        identifiers: `owner/repo` names or developer logins to forget.

    Returns:
        The identifiers that were removed and the identifiers that were not found, each in
        the order given.
    """
    removed: list[str] = []
    missing: list[str] = []
    distinct: dict[EntryKey, str] = {}
    for value in identifiers:
        identifier = typed_identifier(kind, value)
        distinct.setdefault(entry_key(kind, identifier), identifier)
    with immediate_transaction(database):
        for identifier in distinct.values():
            deleted = _delete_entry(database, kind, identifier)
            (removed if deleted else missing).append(identifier)
    return ForgetResult(removed, missing)


def forget_last_run(database: sqlite3.Connection, kind: Kind) -> LastRun:
    """Delete what the most recent check that recorded entries of `kind` added.

    All entries of one check share a timestamp. Which check was the last follows from the
    order of the rows, as the clock may have been set back since an earlier one. Another call
    goes back one check further. Release 0.1.0 recorded each list and language separately, so
    undoing one of its checks takes as many calls.

    Returns:
        The names that were removed; none when the history holds no entry of this kind.
    """
    last_added = (
        "SELECT first_seen_at FROM seen WHERE kind = ? AND legacy_duplicate = 0 "
        "ORDER BY rowid DESC LIMIT 1"
    )
    recorded_then = (
        "SELECT identifier FROM seen WHERE kind = ? AND first_seen_at = ? "
        "AND legacy_duplicate = 0 ORDER BY rowid"
    )
    with immediate_transaction(database):
        last = database.execute(last_added, (kind,)).fetchone()
        if last is None:
            return LastRun([], None)
        timestamp = last["first_seen_at"]
        rows = database.execute(recorded_then, (kind, timestamp)).fetchall()
        identifiers = [row["identifier"] for row in rows]
        for identifier in identifiers:
            _delete_entry(database, kind, identifier)
    return LastRun(identifiers, _parse_timestamp(timestamp))
