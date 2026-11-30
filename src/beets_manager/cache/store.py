import json
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from itertools import batched
from typing import TYPE_CHECKING, Self

from filelock import FileLock
from pydantic import TypeAdapter

from beets_manager.runtime.fs import Digest

if TYPE_CHECKING:
    from collections.abc import Collection, Generator, Iterable, Mapping
    from pathlib import Path
    from types import TracebackType

BUSY_TIMEOUT_SECONDS = 30.0
SETUP_LOCK_SUFFIX = ".lock"
LOOKUP_BATCH = 500

MIGRATIONS: tuple[str, ...] = (
    """
    CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
    CREATE TABLE measurements (
        digest BLOB NOT NULL CHECK (length(digest) = 32),
        analyzer TEXT NOT NULL,
        version TEXT NOT NULL,
        payload TEXT NOT NULL,
        measured_at INTEGER NOT NULL,
        PRIMARY KEY (digest, analyzer)
    ) WITHOUT ROWID;
    """,
)

SELECT_DIGESTS = """
    SELECT digest, analyzer, version, payload FROM measurements
    WHERE digest IN (SELECT unhex(value) FROM json_each(?))
"""
UPSERT = """
    INSERT INTO measurements (digest, analyzer, version, payload, measured_at)
    VALUES (?, ?, ?, ?, unixepoch())
    ON CONFLICT (digest, analyzer) DO UPDATE SET
        version = excluded.version,
        payload = excluded.payload,
        measured_at = excluded.measured_at
"""
INSERT_NEW = """
    INSERT INTO measurements (digest, analyzer, version, payload, measured_at)
    VALUES (?, ?, ?, ?, unixepoch())
    ON CONFLICT (digest, analyzer) DO NOTHING
"""
COUNT_VERSIONS = """
    SELECT analyzer, version, count(*) FROM measurements GROUP BY analyzer, version
"""
UPSERT_META = """
    INSERT INTO meta (key, value) VALUES (?, ?)
    ON CONFLICT (key) DO UPDATE SET value = excluded.value
"""

_VERSION = TypeAdapter(tuple[int])
_ROWS = TypeAdapter(list[tuple[bytes, str, str, str]])
_COUNTS = TypeAdapter(list[tuple[str, str, int]])
_META = TypeAdapter(tuple[str] | None)


@dataclass(frozen=True, slots=True)
class CacheRow:
    digest: Digest
    analyzer: str
    version: str
    payload: str


@dataclass(frozen=True, slots=True)
class AnalyzerVersions:
    current: Mapping[str, str]
    # The analyzers whose current version cannot be read, because a tool is absent.
    unknown: frozenset[str] = frozenset()


@dataclass(frozen=True, slots=True)
class AnalyzerRows:
    analyzer: str
    current: int
    stale: int
    unknown: int


@dataclass(frozen=True, slots=True)
class CacheStats:
    analyzers: tuple[AnalyzerRows, ...]
    file_bytes: int


class MeasurementCache:
    """Measurements keyed by (content SHA-256, analyzer), current at one version."""

    def __init__(self, connection: sqlite3.Connection, path: Path) -> None:
        self._connection: sqlite3.Connection = connection
        self._path: Path = path

    @classmethod
    def open(cls, path: Path) -> Self:
        path.parent.mkdir(parents=True, exist_ok=True)
        # The timeout is SQLite's busy timeout, in effect from the first statement.
        connection = sqlite3.connect(
            path, timeout=BUSY_TIMEOUT_SECONDS, autocommit=True
        )
        cache = cls(connection, path)
        # SQLite reports "database is locked" without waiting when a connection
        # changes the journal mode while another holds any lock, so processes
        # create the schema and change the mode one at a time.
        with FileLock(path.with_name(f"{path.name}{SETUP_LOCK_SUFFIX}")).acquire(
            timeout=BUSY_TIMEOUT_SECONDS
        ):
            cache._migrate()
            _ = connection.execute("PRAGMA journal_mode = WAL")
        _ = connection.execute("PRAGMA synchronous = NORMAL")
        return cache

    def close(self) -> None:
        self._connection.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        _exc_type: type[BaseException] | None,
        _exc: BaseException | None,
        _traceback: TracebackType | None,
    ) -> None:
        self.close()

    @contextmanager
    def transaction(self) -> Generator[sqlite3.Connection]:
        _ = self._connection.execute("BEGIN IMMEDIATE")
        try:
            yield self._connection
        except BaseException:
            _ = self._connection.execute("ROLLBACK")
            raise
        _ = self._connection.execute("COMMIT")

    def get_many(
        self, digests: Iterable[Digest], versions: Mapping[str, str]
    ) -> dict[tuple[Digest, str], str]:
        found: dict[tuple[Digest, str], str] = {}
        for batch in batched(set(digests), LOOKUP_BATCH, strict=False):
            rows = _ROWS.validate_python(
                self._connection.execute(
                    SELECT_DIGESTS, (json.dumps([digest.hex() for digest in batch]),)
                ).fetchall()
            )
            found.update(
                ((Digest(digest), analyzer), payload)
                for digest, analyzer, version, payload in rows
                if versions.get(analyzer) == version
            )
        return found

    def put_many(self, rows: Collection[CacheRow]) -> None:
        if not rows:
            return
        with self.transaction() as connection:
            _ = connection.executemany(UPSERT, [_values(row) for row in rows])

    @staticmethod
    def insert_new(connection: sqlite3.Connection, rows: Iterable[CacheRow]) -> int:
        # Inserts the rows whose (digest, analyzer) has no row yet; returns their count.
        return sum(
            connection.execute(INSERT_NEW, _values(row)).rowcount for row in rows
        )

    def stats(self, versions: AnalyzerVersions) -> CacheStats:
        counts = _COUNTS.validate_python(
            self._connection.execute(COUNT_VERSIONS).fetchall()
        )
        totals: dict[str, AnalyzerRows] = {}
        for analyzer, version, count in counts:
            previous = totals.get(analyzer, AnalyzerRows(analyzer, 0, 0, 0))
            unknown = analyzer in versions.unknown
            current = not unknown and versions.current.get(analyzer) == version
            totals[analyzer] = AnalyzerRows(
                analyzer,
                previous.current + count * current,
                previous.stale + count * (not current and not unknown),
                previous.unknown + count * unknown,
            )
        return CacheStats(
            tuple(totals[name] for name in sorted(totals)), self._path.stat().st_size
        )

    def prune(self, versions: AnalyzerVersions, permanent: Collection[str]) -> int:
        removed = 0
        with self.transaction() as connection:
            for analyzer in self._analyzers(connection):
                if analyzer in permanent or analyzer in versions.unknown:
                    continue
                removed += connection.execute(
                    "DELETE FROM measurements WHERE analyzer = ? AND version IS NOT ?",
                    (analyzer, versions.current.get(analyzer)),
                ).rowcount
        _ = self._connection.execute("VACUUM")
        return removed

    def clear(self, permanent: Collection[str]) -> int:
        with self.transaction() as connection:
            return sum(
                connection.execute(
                    "DELETE FROM measurements WHERE analyzer = ?", (analyzer,)
                ).rowcount
                for analyzer in self._analyzers(connection)
                if analyzer not in permanent
            )

    def meta(self, connection: sqlite3.Connection, key: str) -> str | None:
        row = _META.validate_python(
            connection.execute(
                "SELECT value FROM meta WHERE key = ?", (key,)
            ).fetchone()
        )
        return row[0] if row else None

    @staticmethod
    def set_meta(connection: sqlite3.Connection, key: str, value: str) -> None:
        _ = connection.execute(UPSERT_META, (key, value))

    def _migrate(self) -> None:
        with self.transaction() as connection:
            (version,) = _VERSION.validate_python(
                connection.execute("PRAGMA user_version").fetchone()
            )
            for number, script in enumerate(MIGRATIONS[version:], start=version + 1):
                for statement in filter(str.strip, script.split(";")):
                    _ = connection.execute(statement)
                _ = connection.execute(f"PRAGMA user_version = {number}")

    @staticmethod
    def _analyzers(connection: sqlite3.Connection) -> list[str]:
        rows = TypeAdapter(list[tuple[str]]).validate_python(
            connection.execute("SELECT DISTINCT analyzer FROM measurements").fetchall()
        )
        return [analyzer for (analyzer,) in rows]


def _values(row: CacheRow) -> tuple[bytes, str, str, str]:
    return (row.digest, row.analyzer, row.version, row.payload)
