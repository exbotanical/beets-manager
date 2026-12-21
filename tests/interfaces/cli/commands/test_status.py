import os
from typing import TYPE_CHECKING

import pytest

from beets_manager.core.plan.store import ResultStore
from beets_manager.interfaces.cli.commands.check import check
from beets_manager.interfaces.cli.commands.import_ import ImportOptions, import_releases
from beets_manager.interfaces.cli.commands.status import status
from beets_manager.workflows.codes import ExitCode
from tests.editor import sheet
from tests.interfaces.cli.albums import AlbumFolder, release
from tests.interfaces.cli.harness import Harness
from tests.plugins.fakesource import FakeCatalog

if TYPE_CHECKING:
    from pathlib import Path

    from tests.beets_env import BeetsEnv

DRUMMING = release("rel-drumming", "Steve Reich", "Drumming", ["Part I", "Part II"])
HEADER = (
    "plan      malware  content  decode  flac  transcode  type  match  completeness"
    "  library  release"
)


@pytest.fixture
def planned(beets_env: BeetsEnv, tmp_path: Path) -> tuple[Harness, Path]:
    """A release planned by a dry run, and the harness that ran it."""
    folder = tmp_path / "downloads/drumming"
    recordings = AlbumFolder(folder, DRUMMING).write()
    beets_env.write_releases(FakeCatalog(releases=[DRUMMING]))
    harness = Harness(tmp_path, f'beets.config_dir = "{beets_env.root}"')
    options = ImportOptions(dry_run=True)
    code = harness.run(
        lambda ctx: import_releases([folder], options=options, ctx=ctx),
        recordings,
        ["y"],
        [sheet((folder, "noise", "-"))],
    )
    assert code == ExitCode.OK
    harness.clear_output()
    return harness, folder


def _status(harness: Harness, folder: Path) -> list[str]:
    harness.clear_output()
    # No recording: status runs no tool.
    code = harness.run(lambda ctx: status([folder.parent], ctx=ctx))
    assert code == ExitCode.OK
    return harness.output_lines()


def test_status_prints_each_component_of_each_plan(
    planned: tuple[Harness, Path],
) -> None:
    harness, folder = planned
    assert _status(harness, folder) == [
        HEADER,
        (
            "accepted  pass     pass     pass    pass  pass       pass  pass   pass"
            f"          pass     {folder}"
        ),
    ]


def test_a_release_that_changed_has_a_stale_plan(
    planned: tuple[Harness, Path],
) -> None:
    harness, folder = planned
    _ = (folder / "new.txt").write_text("new\n")
    assert _status(harness, folder)[1] == (
        "stale  -        -        -       -     -          -     blocked  blocked"
        f"       blocked  {folder}"
    )


def test_a_release_never_planned_runs_nothing(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    folder = tmp_path / "downloads/drumming"
    _ = AlbumFolder(folder, DRUMMING).write()
    harness = Harness(tmp_path, f'beets.config_dir = "{beets_env.root}"')
    assert _status(harness, folder)[1].startswith("pending  -        -")


def test_verbose_status_prints_every_component_of_a_release(
    planned: tuple[Harness, Path],
) -> None:
    harness, folder = planned
    harness.verbose = True
    lines = _status(harness, folder)
    assert lines[:4] == [
        f"PASS {folder}",
        "  malware       pass",
        "  content       pass",
        "  decode        pass",
    ]


def test_a_damaged_cache_file_is_named_and_the_others_shown(
    planned: tuple[Harness, Path],
) -> None:
    harness, folder = planned
    damaged = ResultStore(harness.dirs.check_results).path(folder)
    _ = damaged.write_text("{")
    lines = _status(harness, folder)
    reason = (
        f"its cache file {damaged} cannot be read; delete it to plan the release again"
    )
    assert (lines, harness.notice_lines()[-1]) == (
        [],
        f"beets-manager: skipped {folder}: {reason}",
    )


def test_a_release_whose_name_is_not_utf_8_is_checked_and_its_plan_printed(
    tmp_path: Path,
) -> None:
    folder = tmp_path / "downloads" / os.fsdecode(b"caf\xe9")
    recordings = AlbumFolder(folder, DRUMMING).write()
    harness = Harness(tmp_path)
    checked = harness.run(lambda ctx: check([folder], ctx=ctx), recordings)
    harness.clear_output()
    printed = harness.run(lambda ctx: status([folder.parent], ctx=ctx))
    lines = harness.output_lines()
    states = lines[1].split()
    assert (checked, printed, states[:7], states[-1]) == (
        ExitCode.OK,
        ExitCode.OK,
        ["pending", "pass", "pass", "pass", "pass", "pass", "pass"],
        str(folder),
    )
