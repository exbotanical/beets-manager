import sqlite3
from typing import TYPE_CHECKING

import pytest
from music_manager_runtime.fs import Digest

from beets_manager.cache.store import (
    AnalyzerRows,
    AnalyzerVersions,
    CacheRow,
    MeasurementCache,
)

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

A = Digest(bytes(32))
B = Digest(bytes([1]) * 32)
C = Digest(bytes([2]) * 32)
D = Digest(bytes([3]) * 32)
E = Digest(bytes([4]) * 32)
VERSIONS = {"audio": "2:new", "malware": "malware"}
PERMANENT = {"malware"}
CURRENT = AnalyzerVersions(VERSIONS)
AUDIO_UNKNOWN = AnalyzerVersions({"malware": "malware"}, frozenset({"audio"}))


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


@pytest.mark.parametrize(
    ("versions", "audio"),
    [
        (CURRENT, AnalyzerRows("audio", current=1, stale=1, unknown=0)),
        (AUDIO_UNKNOWN, AnalyzerRows("audio", current=0, stale=0, unknown=2)),
    ],
)
def test_stats_split_current_stale_and_unknown(
    cache: MeasurementCache, versions: AnalyzerVersions, audio: AnalyzerRows
) -> None:
    assert cache.stats(versions).analyzers == (
        audio,
        AnalyzerRows("malware", current=1, stale=0, unknown=0),
    )


@pytest.mark.parametrize(
    ("versions", "removed", "remaining"),
    [
        (CURRENT, 1, {(B, "malware"): "b-old"}),
        (AUDIO_UNKNOWN, 0, {(B, "audio"): "b-old", (B, "malware"): "b-old"}),
    ],
)
def test_prune_keeps_permanent_and_unknown_analyzers(
    cache: MeasurementCache,
    versions: AnalyzerVersions,
    removed: int,
    remaining: dict[tuple[Digest, str], str],
) -> None:
    cache.put_many([CacheRow(B, "malware", "malware:old", "b-old")])
    pruned = cache.prune(versions, PERMANENT)
    left = cache.get_many([A, B], {"audio": "1:old", "malware": "malware:old"})
    assert (pruned, left) == (removed, remaining)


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


def test_copy_rows_copies_the_named_analyzers_as_stored(
    cache: MeasurementCache,
) -> None:
    cache.put_many([CacheRow(D, "audio", "2:new", "d-own")])
    copied = cache.copy_rows([(A, C), (A, D), (B, E)], {"audio"})
    assert (
        copied,
        cache.get_many([C, D], VERSIONS),
        cache.get_many([E], {"audio": "1:old"}),
    ) == (
        2,
        {(C, "audio"): "a-new", (D, "audio"): "d-own"},
        {(E, "audio"): "b-old"},
    )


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
