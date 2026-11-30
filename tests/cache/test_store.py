import sqlite3
from typing import TYPE_CHECKING

import pytest

from beets_manager.cache.store import AnalyzerRows, CacheRow, MeasurementCache
from beets_manager.runtime.fs import Digest

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

A = Digest(bytes(32))
B = Digest(bytes([1]) * 32)
VERSIONS = {"audio": "2:new", "malware": "malware"}
PERMANENT = {"malware"}


@pytest.fixture
def cache(tmp_path: Path) -> Iterator[MeasurementCache]:
    with MeasurementCache.open(tmp_path / "cache/checks.sqlite3") as store:
        store.put_many(
            [
                CacheRow(A, "audio", "2:new", "a-new"),
                CacheRow(B, "audio", "1:old", "b-old"),
                CacheRow(A, "malware", "malware", "a-clean"),
            ]
        )
        yield store


def test_get_returns_only_current_versions(cache: MeasurementCache) -> None:
    assert cache.get_many([A, B], VERSIONS) == {
        (A, "audio"): "a-new",
        (A, "malware"): "a-clean",
    }


def test_upsert_replaces_a_stale_row(cache: MeasurementCache) -> None:
    cache.put_many([CacheRow(B, "audio", "2:new", "b-new")])
    assert cache.get_many([B], VERSIONS) == {(B, "audio"): "b-new"}


def test_stats_split_current_and_stale(cache: MeasurementCache) -> None:
    assert cache.stats(VERSIONS).analyzers == (
        AnalyzerRows("audio", current=1, stale=1),
        AnalyzerRows("malware", current=1, stale=0),
    )


def test_prune_removes_stale_rows_except_permanent_ones(
    cache: MeasurementCache,
) -> None:
    cache.put_many([CacheRow(B, "malware", "malware:old", "b-old")])
    removed = cache.prune(VERSIONS, PERMANENT)
    remaining = cache.get_many([A, B], {"audio": "1:old", "malware": "malware:old"})
    assert (removed, remaining) == (1, {(B, "malware"): "b-old"})


def test_clear_keeps_permanent_rows(cache: MeasurementCache) -> None:
    removed = cache.clear(PERMANENT)
    assert (removed, cache.get_many([A, B], VERSIONS)) == (
        2,
        {(A, "malware"): "a-clean"},
    )


def test_insert_new_keeps_existing_rows(cache: MeasurementCache) -> None:
    with cache.transaction() as connection:
        inserted = MeasurementCache.insert_new(
            connection,
            [CacheRow(A, "audio", "2:new", "other"), CacheRow(B, "flac", "1:x", "b")],
        )
    found = cache.get_many([A, B], {"audio": "2:new", "flac": "1:x"})
    assert (inserted, found) == (1, {(A, "audio"): "a-new", (B, "flac"): "b"})


def test_reopening_keeps_rows_and_schema(tmp_path: Path) -> None:
    path = tmp_path / "checks.sqlite3"
    with MeasurementCache.open(path) as first:
        first.put_many([CacheRow(A, "audio", "2:new", "x")])
    with MeasurementCache.open(path) as second:
        assert second.get_many([A], VERSIONS) == {(A, "audio"): "x"}


def _insert_valid_then_invalid(cache: MeasurementCache) -> None:
    with cache.transaction() as connection:
        _ = MeasurementCache.insert_new(connection, [CacheRow(B, "flac", "1", "b")])
        _ = MeasurementCache.insert_new(
            connection, [CacheRow(Digest(b"short"), "flac", "1", "x")]
        )


def test_failed_transaction_rolls_back(cache: MeasurementCache) -> None:
    with pytest.raises(sqlite3.IntegrityError):
        _insert_valid_then_invalid(cache)
    assert cache.get_many([B], {"flac": "1"}) == {}


def test_lookup_spans_several_batches(tmp_path: Path) -> None:
    digests = [Digest(index.to_bytes(32)) for index in range(1200)]
    with MeasurementCache.open(tmp_path / "checks.sqlite3") as cache:
        cache.put_many([CacheRow(digest, "audio", "2:new", "p") for digest in digests])
        assert len(cache.get_many(digests, VERSIONS)) == 1200
