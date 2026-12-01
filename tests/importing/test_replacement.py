from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

import pytest

from beets_manager.cli.codes import ExitCode
from beets_manager.cli.commands.importing import ApplyOptions
from tests.beets_env import AlbumSpec
from tests.cli.albums import release
from tests.editor import sheet
from tests.importing.test_apply import World

if TYPE_CHECKING:
    from pathlib import Path

    from tests.beets_env import BeetsEnv

REPLACING = release("rel-replacing", "Old Artist", "replacing", ["One", "Two"])
APPLY = ApplyOptions(apply=True)
DRY_RUN = ApplyOptions(apply=True, dry_run=True)


@pytest.fixture
def world(beets_env: BeetsEnv, tmp_path: Path) -> World:
    return World(beets_env, tmp_path)


def _old_album(world: World) -> Path:
    old = world.env.music / "Old Artist/replacing"
    _ = world.env.add_album(AlbumSpec("Old Artist", "replacing", old, titles=("One",)))
    old.mkdir(parents=True)
    _ = (old / "01 One.flac").write_text("old\n")
    return old


def _noise(folder: Path) -> str:
    return sheet((folder, "noise", "-"))


@dataclass(frozen=True, slots=True)
class Outcome:
    archived: bool
    old_kept: bool
    retired: list[str]
    logged: int
    plan_kept: bool
    skipped: list[str]
    previewed: list[str]


UNCHANGED = Outcome(
    archived=False,
    old_kept=True,
    retired=[],
    logged=0,
    plan_kept=True,
    skipped=[],
    previewed=[],
)
REPLACED = replace(
    UNCHANGED,
    archived=True,
    old_kept=False,
    retired=["Old Artist/replacing/01 One.flac"],
    logged=1,
    plan_kept=False,
)
# "y" replaces the album, then confirms the category noise that the file sets.
CONFIRMED = ["y", "y"]
CASES: list[tuple[ApplyOptions, list[str], Outcome]] = [
    (APPLY, CONFIRMED, REPLACED),
    # An empty answer is no, as is any answer other than y or yes.
    *(
        (APPLY, [answer], replace(UNCHANGED, skipped=["not replacing {old}"]))
        for answer in ("n", "", "replace")
    ),
    (
        DRY_RUN,
        CONFIRMED,
        replace(
            UNCHANGED,
            previewed=[
                "  remove album 1 from the library, keeping its files",
                "  move {old} -> {replaced}/Old Artist/replacing",
            ],
        ),
    ),
]


@pytest.mark.parametrize(("options", "answers", "expected"), CASES)
def test_a_replacement_happens_only_when_confirmed(
    world: World,
    options: ApplyOptions,
    answers: list[str],
    expected: Outcome,
) -> None:
    old = _old_album(world)
    folder = world.folder("replacing", REPLACING)
    assert world.propose([folder]) == ExitCode.OK
    code = world.apply([folder], answers, [_noise(folder)], options)
    log = world.root / "replaced.log"
    replaced = world.root / "replaced"
    (row,) = world.rows()
    reason = f"  {folder}: "
    outcome = Outcome(
        archived=row[1],
        old_kept=old.exists(),
        retired=world.files("replaced") if replaced.exists() else [],
        logged=len(log.read_text().splitlines()) if log.exists() else 0,
        plan_kept=world.has_plan(folder),
        skipped=[
            line.removeprefix(reason)
            for line in world.harness.notice_lines()
            if line.startswith(reason)
        ],
        previewed=[
            line
            for line in world.harness.output_lines()
            if line.startswith(("  remove album", "  move"))
        ],
    )
    expected = replace(
        expected,
        skipped=[s.format(old=old) for s in expected.skipped],
        previewed=[p.format(old=old, replaced=replaced) for p in expected.previewed],
    )
    assert (code, outcome) == (ExitCode.OK, expected)


def test_the_new_album_loses_the_disambiguation(world: World) -> None:
    _ = _old_album(world)
    folder = world.folder("replacing", REPLACING)
    assert world.propose([folder]) == ExitCode.OK
    _ = world.apply([folder], CONFIRMED, [_noise(folder)])
    (row,) = world.rows()
    assert (row[1], row[-1]) == (True, "music/music_archive/Old Artist/replacing")
