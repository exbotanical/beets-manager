from typing import TYPE_CHECKING

import pytest

from beets_manager.cli.commands.importing import ApplyOptions
from beets_manager.runtime.errors import ExitCode
from tests.beets_env import AlbumSpec
from tests.cli.albums import release
from tests.importing.test_apply import NEW_CATEGORY, World

if TYPE_CHECKING:
    from pathlib import Path

    from tests.beets_env import BeetsEnv

REPLACING = release("rel-replacing", "Old Artist", "replacing", ["One", "Two"])
APPLY = ApplyOptions(apply=True)
REPLACE = ApplyOptions(apply=True, replace=True)


@pytest.fixture
def world(beets_env: BeetsEnv, tmp_path: Path) -> World:
    return World(beets_env, tmp_path)


def _old_album(world: World) -> Path:
    old = world.env.music / "Old Artist/replacing"
    _ = world.env.add_album(AlbumSpec("Old Artist", "replacing", old, titles=("One",)))
    old.mkdir(parents=True)
    _ = (old / "01 One.flac").write_text("old\n")
    return old


type Expected = tuple[list[str], bool, list[str], int]
UNCHANGED: Expected = (["replacing"], True, [], 0)
CASES: list[tuple[ApplyOptions, list[str], Expected]] = [
    # Without --replace, and with the replacement refused, nothing changes.
    (APPLY, [], UNCHANGED),
    (REPLACE, ["n"], UNCHANGED),
    (
        REPLACE,
        ["y", *NEW_CATEGORY],
        (
            ["replacing"],
            False,
            ["Old Artist/replacing/01 One.flac"],
            1,
        ),
    ),
]


@pytest.mark.parametrize(("options", "answers", "expected"), CASES)
def test_a_replacement_happens_only_when_confirmed(
    world: World,
    options: ApplyOptions,
    answers: list[str],
    expected: Expected,
) -> None:
    old = _old_album(world)
    folder = world.folder("replacing", REPLACING)
    assert world.propose([folder]) == ExitCode.OK
    code = world.apply([folder], answers, options)
    log = world.root / "replaced.log"
    replaced = world.root / "replaced"
    assert (
        code,
        [row[0] for row in world.rows()],
        old.exists(),
        world.files("replaced") if replaced.exists() else [],
        len(log.read_text().splitlines()) if log.exists() else 0,
    ) == (ExitCode.OK, *expected)


def test_the_new_album_loses_the_disambiguation(world: World) -> None:
    _ = _old_album(world)
    folder = world.folder("replacing", REPLACING)
    assert world.propose([folder]) == ExitCode.OK
    _ = world.apply([folder], ["y", *NEW_CATEGORY], REPLACE)
    (row,) = world.rows()
    assert (row[1], row[-1]) == (True, "music/music_archive/Old Artist/replacing")
