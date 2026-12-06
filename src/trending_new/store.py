"""The local SQLite state: which entries have been shown, and when."""

import os
import sqlite3
from collections.abc import Generator, Iterable, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from trending_new.errors import TrendingError
from trending_new.models import RANGES, Entry, Kind, without_control_characters

SCHEMA_VERSION = 1
"""Value of `PRAGMA user_version` once the `seen` table has every column this code uses."""

# Columns that databases created by earlier releases may lack.
_LATER_COLUMNS = (
    ("language", "TEXT"),
    ("stars", "INTEGER"),
    ("gained_stars", "INTEGER"),
    ("trending_range", "TEXT"),
    ("popular_repo", "TEXT"),
    ("language_color", "TEXT"),
)

_BUSY_ERROR_CODES = (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)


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
    except BaseException:
        database.rollback()
        raise
    else:
        database.commit()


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
        database.create_function("normalize_language", 1, normalize_language, deterministic=True)
        database.create_function("contains_text", 2, contains_text, deterministic=True)
        if database.execute("PRAGMA user_version").fetchone()[0] < SCHEMA_VERSION:
            _upgrade_schema(database)
    except sqlite3.Error as error:
        database.close()
        raise TrendingError(database_error_message(error)) from error
    except BaseException:
        database.close()
        raise
    return database


def _upgrade_schema(database: sqlite3.Connection) -> None:
    """Create the `seen` table or add the columns it lacks, then stamp the schema version.

    Everything runs in one immediate transaction, so concurrent upgrades are serialized, and
    each step is skipped when an earlier upgrade has already done it.
    """
    with immediate_transaction(database):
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
                PRIMARY KEY (kind, identifier)
            )
        """)
        existing_columns = {row[1] for row in database.execute("PRAGMA table_info(seen)")}
        for column, column_type in _LATER_COLUMNS:
            if column not in existing_columns:
                # Column names and types come from the constant above, never from input.
                database.execute(f"ALTER TABLE seen ADD COLUMN {column} {column_type}")
        database.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")


def entry_key(entry: Entry) -> tuple[str, str]:
    """Return what makes an entry the same as a recorded one: its kind and case-folded name."""
    return entry.kind, entry.identifier.casefold()


def seen_keys(database: sqlite3.Connection) -> set[tuple[str, str]]:
    """Return the `entry_key` of every recorded entry."""
    return {
        (kind, identifier.casefold())
        for kind, identifier in database.execute("SELECT kind, identifier FROM seen")
    }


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
    timestamp = (recorded_at or datetime.now(UTC)).isoformat()
    database.executemany(
        """
        INSERT INTO seen(
            kind, identifier, first_seen_at, last_seen_at, url, description,
            language, stars, gained_stars, trending_range, popular_repo, language_color
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
            )
            for entry in entries
        ],
    )


def normalize_language(value: str | None) -> str | None:
    """Return `value` case-folded with spaces replaced by hyphens, or None if it is empty."""
    return value.casefold().replace(" ", "-") if value else None


def contains_text(haystack: str | None, needle: str) -> bool:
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
    )


def load_history(
    database: sqlite3.Connection,
    kind: Kind,
    *,
    limit: int,
    languages: Sequence[str] = (),
    search: str | None = None,
) -> tuple[list[Entry], int]:
    """Return recorded entries of one kind, newest first, and how many match in total.

    Entries recorded in the same run keep the order in which they were shown. Filters apply
    before the limit.

    Args:
        database: The state database.
        kind: The entry kind to list.
        limit: The maximum number of entries to return.
        languages: Keep entries whose language matches any of these, ignoring case and
            treating spaces as hyphens. Empty disables this filter.
        search: Keep entries whose identifier or description contains this text, ignoring
            case. None or empty disables this filter.

    Returns:
        The matching entries with their stored values, at most `limit` of them, and the
        number of entries that match the filters regardless of the limit.
    """
    conditions = ["kind = ?"]
    parameters: list[object] = [kind]
    if languages:
        normalized = sorted({normalize_language(language) or "" for language in languages})
        placeholders = ", ".join("?" * len(normalized))
        conditions.append(f"normalize_language(language) IN ({placeholders})")
        parameters.extend(normalized)
    if search:
        conditions.append("(contains_text(identifier, ?) OR contains_text(description, ?))")
        parameters.extend([search.casefold()] * 2)
    # Only the fixed condition snippets above are interpolated; every value is bound as a
    # parameter.
    where = " AND ".join(conditions)
    count_query = f"SELECT COUNT(*) FROM seen WHERE {where}"  # noqa: S608
    page_query = (
        f"SELECT * FROM seen WHERE {where} "  # noqa: S608
        "ORDER BY first_seen_at DESC, rowid LIMIT ?"
    )
    total = database.execute(count_query, parameters).fetchone()[0]
    rows = database.execute(page_query, (*parameters, limit)).fetchall()
    return [_entry_from_row(row) for row in rows], total


def latest_first_seen(database: sqlite3.Connection, kind: Kind) -> datetime | None:
    """Return when the newest entry of `kind` was recorded, or None if there is none."""
    row = database.execute("SELECT MAX(first_seen_at) FROM seen WHERE kind = ?", (kind,)).fetchone()
    return _parse_timestamp(row[0])


def forget_entries(
    database: sqlite3.Connection, kind: Kind, identifiers: Iterable[str]
) -> tuple[list[str], list[str]]:
    """Delete entries from the seen history so they are shown again on the next run.

    Identifiers are stripped of surrounding whitespace and slashes and exact duplicates are
    dropped; matching against the history ignores case. All deletions share one transaction.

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
    with immediate_transaction(database):
        for identifier in dict.fromkeys(value.strip().strip("/") for value in identifiers):
            deleted = database.execute(
                "DELETE FROM seen WHERE kind = ? AND identifier = ? COLLATE NOCASE",
                (kind, identifier),
            ).rowcount
            (removed if deleted else missing).append(identifier)
    return removed, missing
