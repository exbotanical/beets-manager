import json
from dataclasses import dataclass
from itertools import batched
from typing import TYPE_CHECKING, Self

from music_manager_runtime.fs import Digest
from music_manager_runtime.sqlite import Database
from pydantic import TypeAdapter

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Collection, Iterable, Mapping
    from contextlib import AbstractContextManager
    from pathlib import Path
    from types import TracebackType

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
COPY_ROWS = """
    INSERT INTO measurements (digest, analyzer, version, payload, measured_at)
    SELECT ?, analyzer, version, payload, measured_at FROM measurements
    WHERE digest = ? AND analyzer IN (SELECT value FROM json_each(?))
    ON CONFLICT (digest, analyzer) DO NOTHING
"""
COUNT_VERSIONS = """
    SELECT analyzer, version, count(*) FROM measurements GROUP BY analyzer, version
"""
UPSERT_META = """
    INSERT INTO meta (key, value) VALUES (?, ?)
    ON CONFLICT (key) DO UPDATE SET value = excluded.value
"""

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

    def __init__(self, database: Database) -> None:
        self._database: Database = database

    @classmethod
    def open(cls, path: Path) -> Self:
        return cls(Database.open(path, MIGRATIONS))

    def close(self) -> None:
        self._database.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        _exc_type: type[BaseException] | None,
        _exc: BaseException | None,
        _traceback: TracebackType | None,
    ) -> None:
        self.close()

    def transaction(self) -> AbstractContextManager[sqlite3.Connection]:
        return self._database.transaction()

    def get_many(
        self, digests: Iterable[Digest], versions: Mapping[str, str]
    ) -> dict[tuple[Digest, str], str]:
        found: dict[tuple[Digest, str], str] = {}
        for batch in batched(set(digests), LOOKUP_BATCH, strict=False):
            rows = _ROWS.validate_python(
                self._database.connection.execute(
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

    def copy_rows(
        self, copies: Iterable[tuple[Digest, Digest]], analyzers: Collection[str]
    ) -> int:
        """Copy the rows of ``analyzers`` from each old digest to its new digest.

        A row that the new digest has already stays; returns the count of rows copied.
        """
        names = json.dumps(sorted(analyzers))
        with self.transaction() as connection:
            return sum(
                connection.execute(COPY_ROWS, (new, old, names)).rowcount
                for old, new in copies
            )

    def stats(self, versions: AnalyzerVersions) -> CacheStats:
        counts = _COUNTS.validate_python(
            self._database.connection.execute(COUNT_VERSIONS).fetchall()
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
            tuple(totals[name] for name in sorted(totals)),
            self._database.path.stat().st_size,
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
        _ = self._database.connection.execute("VACUUM")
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

    @staticmethod
    def _analyzers(connection: sqlite3.Connection) -> list[str]:
        rows = TypeAdapter(list[tuple[str]]).validate_python(
            connection.execute("SELECT DISTINCT analyzer FROM measurements").fetchall()
        )
        return [analyzer for (analyzer,) in rows]


def _values(row: CacheRow) -> tuple[bytes, str, str, str]:
    return (row.digest, row.analyzer, row.version, row.payload)
