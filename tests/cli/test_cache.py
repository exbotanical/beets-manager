from typing import TYPE_CHECKING

import pytest

from beets_manager.cache.store import CacheRow, MeasurementCache
from beets_manager.cli.commands.cache import clear, prune, stats
from beets_manager.runtime.errors import ExitCode
from beets_manager.runtime.fs import Digest
from tests.cli.harness import Harness

if TYPE_CHECKING:
    from pathlib import Path


ROWS = [
    CacheRow(Digest(bytes(32)), "audio", "0:old", "{}"),
    CacheRow(Digest(bytes([1]) * 32), "content", "0:old", "{}"),
    CacheRow(Digest(bytes(32)), "malware", "malware", '{"signature": null}'),
]
STATS = [
    "audio: 0 current, 1 stale",
    "content: 0 current, 1 stale",
    "malware: 1 current, 0 stale",
]


def _harness(tmp_path: Path) -> Harness:
    harness = Harness(tmp_path)
    with MeasurementCache.open(harness.dirs.cache_db) as cache:
        cache.put_many(ROWS)
    return harness


PRUNED = ["delete 2 stale rows and compact the cache"]
CLEARED = ["delete 2 rows and keep the malware results"]
COMMANDS = {"prune": prune, "clear": clear}


@pytest.mark.parametrize(
    ("name", "dry_run", "emitted", "after"),
    [
        ("prune", True, PRUNED, STATS),
        ("prune", False, PRUNED, STATS[2:]),
        ("clear", True, CLEARED, STATS),
        ("clear", False, CLEARED, STATS[2:]),
    ],
)
def test_prune_and_clear_keep_malware_results(
    tmp_path: Path, name: str, *, dry_run: bool, emitted: list[str], after: list[str]
) -> None:
    harness = _harness(tmp_path)
    code = harness.run(lambda ctx: COMMANDS[name](dry_run=dry_run, ctx=ctx))
    lines = harness.output_lines()
    harness.clear_output()
    _ = harness.run(lambda ctx: stats(ctx=ctx))
    assert (code, lines, harness.output_lines()) == (ExitCode.OK, emitted, after)


def test_stats_counts_rows_by_version(tmp_path: Path) -> None:
    harness = _harness(tmp_path)
    code = harness.run(lambda ctx: stats(ctx=ctx))
    summary = harness.notice_lines()[-1]
    assert (
        code,
        harness.output_lines(),
        summary.startswith("beets-manager: 3 rows in "),
    ) == (
        ExitCode.OK,
        STATS,
        True,
    )
