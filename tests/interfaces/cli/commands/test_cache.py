from typing import TYPE_CHECKING

import pytest
from music_manager_runtime.fs import Digest

from beets_manager.common.tools import Tool
from beets_manager.core.cache.store import CacheRow, MeasurementCache
from beets_manager.interfaces.cli.commands.cache import clear, prune, stats
from beets_manager.workflows.codes import ExitCode
from tests.interfaces.cli.harness import ALL_TOOLS, Harness

if TYPE_CHECKING:
    from collections.abc import Collection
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


CONTENT_UNKNOWN = "content: 1 row, version unknown"
MALWARE = "malware: 1 current, 0 stale"
FFMPEG_ONLY = ["audio: 0 current, 1 stale", CONTENT_UNKNOWN, MALWARE]
NO_TOOLS = ["audio: 1 row, version unknown", CONTENT_UNKNOWN, MALWARE]
PRUNE = "delete {} stale rows and compact the cache"
KEEP = "keep the rows of {}, whose versions are unknown"


def _harness(tmp_path: Path, tools: Collection[Tool] = ALL_TOOLS) -> Harness:
    harness = Harness(tmp_path, tools=tools)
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


@pytest.mark.parametrize(
    ("tools", "expected"),
    [(ALL_TOOLS, STATS), ({Tool.FFMPEG}, FFMPEG_ONLY), ((), NO_TOOLS)],
)
def test_stats_reports_analyzers_without_their_tool_as_unknown(
    tmp_path: Path, tools: Collection[Tool], expected: list[str]
) -> None:
    harness = _harness(tmp_path, tools)
    code = harness.run(lambda ctx: stats(ctx=ctx))
    assert (code, harness.output_lines()) == (ExitCode.OK, expected)


@pytest.mark.parametrize(
    ("name", "tools", "emitted", "after"),
    [
        (
            "prune",
            {Tool.FFMPEG},
            [f"{PRUNE.format(1)}; {KEEP.format('content, flac, stream')}"],
            [CONTENT_UNKNOWN, MALWARE],
        ),
        (
            "prune",
            (),
            [f"{PRUNE.format(0)}; {KEEP.format('audio, content, flac, stream')}"],
            NO_TOOLS,
        ),
        ("clear", (), CLEARED, [MALWARE]),
    ],
)
def test_prune_and_clear_run_without_the_analyzer_tools(
    tmp_path: Path,
    name: str,
    tools: Collection[Tool],
    emitted: list[str],
    after: list[str],
) -> None:
    harness = _harness(tmp_path, tools)
    code = harness.run(lambda ctx: COMMANDS[name](dry_run=False, ctx=ctx))
    lines = harness.output_lines()
    harness.clear_output()
    _ = harness.run(lambda ctx: stats(ctx=ctx))
    assert (code, lines, harness.output_lines()) == (ExitCode.OK, emitted, after)
