import re
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

import pytest

from beets_manager.actions.import_.replacement import kept_in_place
from beets_manager.core.albums.album import Replacement
from beets_manager.interfaces.cli.commands.import_ import ImportOptions
from beets_manager.workflows.codes import ExitCode
from tests.actions.import_.test_apply import World
from tests.beets_env import AlbumSpec
from tests.editor import sheet
from tests.fakes import FakeLibrary, album_record
from tests.interfaces.cli.albums import release

if TYPE_CHECKING:
    from pathlib import Path

    from tests.beets_env import BeetsEnv

REPLACING = release("rel-replacing", "Old Artist", "replacing", ["One", "Two"])
APPLY = ImportOptions()
DRY_RUN = ImportOptions(dry_run=True)
# The run's folder in paths.replaced is named by the time the command started.
RUN = re.compile(r"/\d{8}T\d{6}/")


@pytest.fixture
def world(beets_env: BeetsEnv, tmp_path: Path) -> World:
    return World(beets_env, tmp_path)


def _old_album(
    world: World, albumartist: str = "Old Artist", album: str = "replacing"
) -> Path:
    old = world.env.music / albumartist / album
    _ = world.env.add_album(AlbumSpec(albumartist, album, old, titles=("One",)))
    old.mkdir(parents=True)
    _ = (old / "01 One.flac").write_text("old\n")
    return old


def _noise(folder: Path) -> str:
    return sheet((folder, "noise", "-"))


@dataclass(frozen=True, slots=True)
class Outcome:
    # The category of the one library album: the new album's, or the old one's.
    category: str
    old_kept: bool
    retired: list[str]
    moved: list[str]
    plan_kept: bool
    skipped: list[str]
    previewed: list[str]


UNCHANGED = Outcome(
    category="",
    old_kept=True,
    retired=[],
    moved=[],
    plan_kept=True,
    skipped=[],
    previewed=[],
)
REPLACED = replace(
    UNCHANGED,
    category="noise",
    old_kept=False,
    retired=["RUN/Old Artist/replacing/01 One.flac"],
    moved=["replaced: {old} moved to {replaced}/RUN/Old Artist/replacing"],
    plan_kept=False,
)
# "y" replaces the album, then confirms the category noise that the file sets.
CONFIRMED = ["y", "y"]
CASES: list[tuple[ImportOptions, list[str], Outcome]] = [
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
                "  move {old} -> {replaced}/RUN/Old Artist/replacing",
            ],
        ),
    ),
]


@pytest.mark.parametrize(("options", "answers", "expected"), CASES)
def test_a_replacement_happens_only_when_confirmed(
    world: World,
    options: ImportOptions,
    answers: list[str],
    expected: Outcome,
) -> None:
    old = _old_album(world)
    folder = world.folder("replacing", REPLACING)
    code = world.run([folder], answers, [_noise(folder)], options)
    replaced = world.root / "replaced"
    (row,) = world.rows()
    reason = f"  {folder}: "
    outcome = Outcome(
        category=row[1],
        # The new album takes the old folder's path once the old folder moves.
        old_kept=(old / "01 One.flac").read_bytes() == b"old\n",
        retired=[
            _run_named(f"/{path}").removeprefix("/")
            for path in (world.files("replaced") if replaced.exists() else [])
        ],
        moved=[
            _run_named(line.removeprefix("beets-manager:").strip())
            for line in world.harness.notice_lines()
            if "replaced: " in line
        ],
        plan_kept=world.has_plan(folder),
        skipped=[
            line.removeprefix(reason)
            for line in world.harness.notice_lines()
            if line.startswith(reason)
        ],
        previewed=[
            _run_named(line)
            for line in world.harness.output_lines()
            if line.startswith(("  remove album", "  move"))
        ],
    )
    expected = replace(
        expected,
        moved=[m.format(old=old, replaced=replaced) for m in expected.moved],
        skipped=[s.format(old=old) for s in expected.skipped],
        previewed=[p.format(old=old, replaced=replaced) for p in expected.previewed],
    )
    assert (code, outcome) == (ExitCode.OK, expected)


def _run_named(text: str) -> str:
    return RUN.sub("/RUN/", text)


def test_the_new_album_loses_the_disambiguation(world: World) -> None:
    _ = _old_album(world)
    folder = world.folder("replacing", REPLACING)
    _ = world.run([folder], CONFIRMED, [_noise(folder)])
    (row,) = world.rows()
    assert row[-1] == "music/Old Artist/replacing"


@pytest.mark.parametrize(
    ("albumartist", "album"),
    [
        ("old artist", "Replacing"),
        ("Old Artist", "Replacing!"),
        ("Old\N{IDEOGRAPHIC SPACE}Artist", "replacing"),
    ],
    ids=["case", "punctuation", "compatibility-form"],
)
def test_an_album_of_the_same_name_with_another_release_is_replaced(
    world: World, albumartist: str, album: str
) -> None:
    _ = _old_album(world, albumartist, album)
    folder = world.folder("replacing", REPLACING)
    code = world.run([folder], CONFIRMED, [_noise(folder)])
    (row,) = world.rows()
    retired = [
        _run_named(f"/{path}").removeprefix("/") for path in world.files("replaced")
    ]
    assert (code, row[0], retired) == (
        ExitCode.OK,
        "replacing",
        [f"RUN/{albumartist}/{album}/01 One.flac"],
    )


def test_the_sheet_proposes_the_category_and_genres_of_the_replaced_album(
    world: World,
) -> None:
    old = world.env.music / "Old Artist/replacing"
    _ = world.env.add_album(
        AlbumSpec(
            "Old Artist",
            "replacing",
            old,
            genres=("Avant Rock", "Math Rock"),
            flexible={"category": "Rock"},
        )
    )
    folder = world.folder("replacing", REPLACING)
    _ = world.run([folder], ["y"], [None])
    (shown,) = world.harness.prompter.seen
    assert [line.strip() for line in shown.splitlines() if "replaces" in line] == [
        'category = "Rock" # from the album it replaces',
        '"Avant Rock", # from the album it replaces',
        '"Math Rock", # from the album it replaces',
    ]


@pytest.mark.parametrize(
    ("others", "exists", "expected"),
    [(False, True, False), (True, True, True), (False, False, True)],
    ids=["alone", "another-album-in-it", "no-folder"],
)
def test_a_replaced_folder_is_kept_in_place_when_another_album_lies_in_it(
    tmp_path: Path, *, others: bool, exists: bool, expected: bool
) -> None:
    folder = tmp_path / "music" / "Old"
    if exists:
        folder.mkdir(parents=True)
    albums = [album_record(1, "Old Artist", "Old", folder)]
    if others:
        albums.append(album_record(2, "Other Artist", "Other", folder))
    library = FakeLibrary.of(tmp_path / "music", albums)
    assert kept_in_place(library, Replacement(album_id=1, folder=folder)) is expected
