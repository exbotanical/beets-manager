import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import pytest
from music_manager_runtime.errors import UsageError
from music_manager_runtime.fs import sha256_file
from music_manager_runtime.progress import ProgressState
from pydantic import TypeAdapter

from beets_manager.cli.codes import ExitCode
from beets_manager.cli.commands.importing import (
    ApplyOptions,
    MatchOptions,
    import_folders,
)
from beets_manager.errors import (
    EditorError,
    ImportVerificationError,
    PlanError,
    PlanMismatchError,
)
from beets_manager.importing.apply import ProgressImporter
from beets_manager.importing.plan import PlanStore
from beets_manager.library.backend import ImportRequest, ItemCopied, ItemWritten
from tests.beets_env import AlbumSpec
from tests.cli.albums import JPEG, PNG, AlbumFolder, release
from tests.cli.harness import Harness
from tests.editor import sheet
from tests.plugins.fakesource import FakeCatalog, FakeRelease

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence
    from pathlib import Path

    from beets_manager.library.backend import ImportEvent
    from tests.beets_env import BeetsEnv
    from tests.cli.albums import Recordings

APPLY = ApplyOptions(apply=True)
DRY_RUN = ApplyOptions(apply=True, dry_run=True)
DRUMMING = release("rel-drumming", "Steve Reich", "Drumming", ["Part I", "Part II"])
EIGHTEEN = release("rel-18", "Steve Reich", "Music for 18 Musicians", ["Pulses"])
# A catalog with integer_ids answers the integer release ID 440955.
DISCOGS_DRUMMING = release("440955", "Steve Reich", "Drumming", ["Part I", "Part II"])

# A category that no album has yet, and no genres; "y" confirms the category.
CONFIRMED = ["y"]


def _noise(*folders: Path) -> str:
    return sheet(*((folder, "noise", "-") for folder in folders))


type Row = tuple[str, str, tuple[str, ...], int, str, str]


@dataclass
class World:
    """A beets library, download folders, and the commands that work on them."""

    env: BeetsEnv
    root: Path
    releases: list[FakeRelease] = field(default_factory=list[FakeRelease])
    recordings: Recordings = field(default_factory=list)
    harness: Harness = field(init=False)

    def __post_init__(self) -> None:
        self.harness = Harness(
            self.root,
            f'beets.config_dir = "{self.env.root}"',
            f'paths.downloads = "{self.root / "downloads"}"',
        )

    def folder(
        self,
        name: str,
        album: FakeRelease,
        images: Mapping[str, bytes] | None = None,
        others: Sequence[str] = (),
    ) -> Path:
        folder = self.root / "downloads" / name
        writer = AlbumFolder(folder, album, others=others)
        if images is not None:
            writer = AlbumFolder(folder, album, images, others)
        self.recordings = [*writer.write(), *self.recordings]
        self.releases.append(album)
        self.env.write_releases(FakeCatalog(releases=self.releases))
        return folder

    def propose(
        self, folders: Sequence[Path], release_id: str | None = None
    ) -> ExitCode:
        return self.harness.run(
            lambda ctx: import_folders(
                list(folders), matching=MatchOptions(release_id=release_id), ctx=ctx
            ),
            self.recordings,
        )

    def apply(
        self,
        folders: Sequence[Path],
        answers: Sequence[str] = (),
        edits: Sequence[str | None] = (),
        options: ApplyOptions = APPLY,
    ) -> ExitCode:
        self.harness.clear_output()
        return self.harness.run(
            lambda ctx: import_folders(list(folders), options=options, ctx=ctx),
            self.recordings,
            answers,
            edits,
        )

    def rows(self) -> list[Row]:
        library = self.env.open()
        return [
            (
                album.album,
                album.category,
                album.genres,
                album.missing,
                album.missing_note,
                "" if album.path is None else str(album.path.relative_to(self.root)),
            )
            for album in library.albums()
        ]

    def files(self, top: str) -> list[str]:
        base = self.root / top
        return sorted(str(p.relative_to(base)) for p in base.rglob("*") if p.is_file())

    def has_plan(self, folder: Path) -> bool:
        return PlanStore(self.harness.dirs.plans).path(folder).exists()


@pytest.fixture
def world(beets_env: BeetsEnv, tmp_path: Path) -> World:
    return World(beets_env, tmp_path)


def _earlier_album(world: World) -> None:
    _ = world.env.add_album(
        AlbumSpec(
            "Steve Reich",
            "Different Trains",
            world.env.music / "Steve Reich/Different Trains",
            genres=("Minimalism", "Classical"),
            flexible={"category": "other"},
        )
    )


def test_each_folder_gets_the_answers(world: World) -> None:
    _earlier_album(world)
    one = world.folder("one", DRUMMING)
    two = world.folder("two", EIGHTEEN)
    assert world.propose([one, two]) == ExitCode.OK
    edited = sheet(
        (one, "other", ["Minimalism", "Classical"]),
        (two, "noise", ["Drone", "Minimalism"]),
    )
    # Without folders, --apply imports the plan of each folder in the downloads.
    code = world.apply([], CONFIRMED, [edited])
    artist = "music/Steve Reich"
    assert (
        code,
        world.rows(),
        world.has_plan(one),
        (world.root / "downloads").exists(),
    ) == (
        ExitCode.OK,
        [
            (
                "Different Trains",
                "other",
                ("Minimalism", "Classical"),
                0,
                "",
                "music/Steve Reich/Different Trains",
            ),
            (
                "Drumming",
                "other",
                ("Minimalism", "Classical"),
                0,
                "",
                f"{artist}/Drumming",
            ),
            (
                "Music for 18 Musicians",
                "noise",
                ("Drone", "Minimalism"),
                0,
                "",
                f"{artist}/Music for 18 Musicians",
            ),
        ],
        False,
        True,
    )


def test_an_unchanged_file_imports_the_proposals(world: World) -> None:
    _earlier_album(world)
    one = world.folder("one", DRUMMING)
    assert world.propose([one]) == ExitCode.OK
    code = world.apply([one], edits=[None])
    assert (
        code,
        [row[1:3] for row in world.rows()],
        list(world.harness.dirs.sheets.iterdir()),
    ) == (
        ExitCode.OK,
        # Classical names the category Western Art Music, so no proposal has it.
        [("other", ("Minimalism", "Classical")), ("other", ("Minimalism",))],
        [],
    )


# Without scripted edits, the sheet's prompt is answered with q.
@pytest.mark.parametrize(
    ("terminal", "error"),
    [(False, UsageError), (True, EditorError)],
    ids=["no-terminal", "editor-failed"],
)
def test_without_an_edited_file_nothing_is_imported(
    world: World, *, terminal: bool, error: type[Exception]
) -> None:
    one = world.folder("one", DRUMMING)
    assert world.propose([one]) == ExitCode.OK
    with pytest.raises(error):
        _ = world.harness.run(
            lambda ctx: import_folders([one], options=APPLY, ctx=ctx),
            world.recordings,
            terminal=terminal,
        )
    assert (world.rows(), world.has_plan(one)) == ([], True)


IMPORTED = "{root}/music/Steve Reich/Drumming"
LEFTOVERS = [
    "  image: cover (2).jpg",
    "  image: front.png",
    "  image: inlay.jpg",
    "  image: Scans/Back.jpg",
    "  deleted: info.nfo",
    "  deleted: playlist.m3u",
    "  deleted: setup.exe",
]


@pytest.mark.parametrize(
    ("verbose", "lines"),
    [
        (False, [f"imported {IMPORTED}", "  art: cover.jpg"]),
        (
            True,
            [
                "{one}/playlist.m3u: type: neither audio nor artwork",
                "{one}/setup.exe: type: neither audio nor artwork",
                f"imported {IMPORTED}",
                "  art: cover.jpg",
                *LEFTOVERS,
            ],
        ),
    ],
    ids=["default", "verbose"],
)
def test_images_move_by_content_and_the_rest_is_deleted(
    world: World, *, verbose: bool, lines: list[str]
) -> None:
    images = {
        "Scans/Back.JPEG": JPEG,
        "inlay.png": JPEG,
        "cover.jpeg": JPEG,
        "front.png": PNG,
        "cover.jpg": JPEG,
    }
    others = ("playlist.m3u", "info.nfo", "setup.exe")
    one = world.folder("one", DRUMMING, images, others)
    assert world.propose([one]) == ExitCode.OK
    world.harness.verbose = verbose
    code = world.apply([one], CONFIRMED, [_noise(one)])
    assert (
        code,
        world.files("music/Steve Reich/Drumming"),
        world.harness.output_lines(),
        one.exists(),
    ) == (
        ExitCode.OK,
        [
            "01 Part I.flac",
            "02 Part II.flac",
            "Scans/Back.jpg",
            "cover (2).jpg",
            "cover.jpg",
            "front.png",
            "inlay.jpg",
        ],
        [
            *(line.format(root=world.root, one=one) for line in lines),
            "  moved 4 images and deleted 3 files",
        ],
        False,
    )


def test_a_folder_without_a_plan_stops_every_import(world: World) -> None:
    good = world.folder("good", DRUMMING)
    unplanned = world.folder("unplanned", EIGHTEEN)
    assert world.propose([good]) == ExitCode.OK
    with pytest.raises(PlanError):
        _ = world.apply([good, unplanned])
    assert (world.rows(), world.has_plan(good)) == ([], True)


# An edited file, and a file added since the proposal.
@pytest.mark.parametrize("name", ["cover.jpg", "new.txt"])
def test_a_changed_folder_imports_nothing(world: World, name: str) -> None:
    one = world.folder("one", DRUMMING)
    two = world.folder("two", EIGHTEEN)
    assert world.propose([one, two]) == ExitCode.OK
    _ = (two / name).write_bytes(b"changed")
    with pytest.raises(PlanMismatchError):
        _ = world.apply([one, two], CONFIRMED, [_noise(one, two)])
    assert world.rows() == []


def test_an_invalid_plan_imports_nothing(world: World) -> None:
    one = world.folder("one", DRUMMING)
    assert world.propose([one]) == ExitCode.OK
    plan = PlanStore(world.harness.dirs.plans).path(one)
    _ = plan.write_text(plan.read_text().replace('"tracks": 2', '"tracks": "two"'))
    with pytest.raises(PlanError):
        _ = world.apply([one])
    assert world.rows() == []


@pytest.mark.parametrize(
    ("answers", "expected"),
    [
        (["n"], []),
        (
            ["y", "y"],
            [
                (
                    "Drumming",
                    "",
                    (),
                    1,
                    "missing 1 of 3: #3 100% $5",
                    "music/Steve Reich/Drumming",
                )
            ],
        ),
    ],
)
def test_an_incomplete_album_is_imported_only_if_confirmed(
    world: World, answers: list[str], expected: list[Row]
) -> None:
    partial = release(
        "rel-drumming", "Steve Reich", "Drumming", ["Part I", "Part II", "100% $5"]
    )
    folder = world.root / "downloads/partial"
    world.recordings = AlbumFolder(folder, DRUMMING).write()
    world.releases.append(partial)
    world.env.write_releases(FakeCatalog(releases=world.releases))
    assert world.propose([folder], release_id="rel-drumming") == ExitCode.OK
    code = world.apply([folder], answers, [sheet((folder, "Field", []))])
    assert (code, world.rows(), world.has_plan(folder)) == (
        ExitCode.OK,
        [(row[0], "Field", *row[2:]) for row in expected],
        not expected,
    )


def test_an_album_beets_skips_keeps_its_plan_and_folder(world: World) -> None:
    one = world.folder("one", DRUMMING)
    assert world.propose([one]) == ExitCode.OK
    world.env.write_releases(FakeCatalog())
    with pytest.raises(ImportVerificationError):
        _ = world.apply([one], CONFIRMED, [_noise(one)])
    before = (world.rows(), world.has_plan(one), one.exists())
    world.env.write_releases(FakeCatalog(releases=world.releases))
    code = world.apply([one], CONFIRMED, [_noise(one)])
    assert (before, code, len(world.rows())) == (([], True, True), ExitCode.OK, 1)


def test_a_failed_album_ends_the_run_after_its_summary(world: World) -> None:
    eighteen = world.folder("eighteen", EIGHTEEN)
    drumming = world.folder("drumming", DRUMMING)
    trains = release("rel-trains", "Steve Reich", "Different Trains", ["America"])
    partial = world.root / "downloads/partial"
    world.recordings = [*AlbumFolder(partial, trains).write(), *world.recordings]
    world.releases.append(
        release("rel-trains", "Steve Reich", "Different Trains", ["America", "Europe"])
    )
    world.env.write_releases(FakeCatalog(releases=world.releases))
    assert world.propose([eighteen, drumming]) == ExitCode.OK
    assert world.propose([partial], release_id="rel-trains") == ExitCode.OK
    world.env.write_releases(
        FakeCatalog(releases=[r for r in world.releases if r is not DRUMMING])
    )
    with pytest.raises(ImportVerificationError):
        _ = world.apply(
            [eighteen, partial, drumming], ["n", "y"], [_noise(eighteen, drumming)]
        )
    notices = [
        re.sub(r" in \d+\.\d s$", " in T s", line)
        for line in world.harness.notice_lines()[-3:]
    ]
    assert (notices, [row[0] for row in world.rows()], world.has_plan(drumming)) == (
        [
            "beets-manager: imported 1 album; skipped 1; failed 1 in T s",
            f"  {partial}: it is incomplete",
            (
                f"  {drumming}: failed: beets did not import {drumming} as proposed:"
                " not imported"
            ),
        ],
        ["Music for 18 Musicians"],
        True,
    )


def test_a_dry_run_prints_the_changes_and_makes_none(world: World) -> None:
    images = {"cover.jpg": JPEG, "inlay.png": JPEG}
    one = world.folder("one", DRUMMING, images, ("rip.log",))
    assert world.propose([one]) == ExitCode.OK
    before = world.files("downloads")
    code = world.apply([one], CONFIRMED, [_noise(one)], DRY_RUN)
    assert (
        code,
        world.harness.output_lines(),
        world.rows(),
        world.files("downloads"),
        world.has_plan(one),
        len(list(world.harness.dirs.sheets.glob("*.toml"))),
    ) == (
        ExitCode.OK,
        [
            str(one),
            "  -> Steve Reich/Drumming",
            "  rename inlay.png -> inlay.jpg",
            "  copy 01.flac -> Steve Reich/Drumming/01 Part I.flac",
            "  copy 02.flac -> Steve Reich/Drumming/02 Part II.flac",
            "  set category = noise",
            "  set missing = 0",
            "  set genres = (none)",
            "  deleted: rip.log",
            f"  remove {one}",
        ],
        [],
        before,
        True,
        1,
    )


def _cached_rows(world: World) -> set[tuple[bytes, str]]:
    with closing(sqlite3.connect(world.harness.dirs.cache_db)) as connection:
        rows = connection.execute("SELECT digest, analyzer FROM measurements")
        return set(
            TypeAdapter(list[tuple[bytes, str]]).validate_python(rows.fetchall())
        )


@pytest.mark.parametrize(
    ("options", "imported"), [(APPLY, 2), (DRY_RUN, 0)], ids=["apply", "dry-run"]
)
def test_apply_carries_the_audio_measurements_to_the_imported_files(
    world: World, options: ApplyOptions, imported: int
) -> None:
    one = world.folder("one", DRUMMING)
    assert world.propose([one]) == ExitCode.OK
    before = _cached_rows(world)
    code = world.apply([one], CONFIRMED, [_noise(one)], options)
    album = world.root / "music/Steve Reich/Drumming"
    digests = {sha256_file(path) for path in album.glob("*.flac")}
    assert (code, len(digests), _cached_rows(world) - before) == (
        ExitCode.OK,
        imported,
        {
            (digest, analyzer)
            for digest in digests
            for analyzer in ("audio", "flac", "stream")
        },
    )


def test_apply_without_saved_plans_is_a_usage_error(world: World) -> None:
    (world.root / "downloads").mkdir()
    with pytest.raises(UsageError):
        _ = world.apply([])


def _discogs_folder(world: World) -> Path:
    folder = world.root / "downloads/drumming"
    world.recordings = AlbumFolder(folder, DISCOGS_DRUMMING).write()
    world.env.write_releases(FakeCatalog(releases=[DISCOGS_DRUMMING], integer_ids=True))
    return folder


@pytest.mark.parametrize("release_id", [None, "440955"], ids=["search", "by-id"])
def test_a_discogs_match_is_planned_with_its_release_id_as_text(
    world: World, release_id: str | None
) -> None:
    folder = _discogs_folder(world)
    code = world.propose([folder], release_id)
    plan = PlanStore(world.harness.dirs.plans).load(folder)
    assert (code, plan.release_id) == (ExitCode.OK, "440955")


def test_apply_imports_the_planned_discogs_release(world: World) -> None:
    folder = _discogs_folder(world)
    assert world.propose([folder]) == ExitCode.OK
    code = world.apply([folder], CONFIRMED, [_noise(folder)])
    albums = [(album.album, album.mb_albumid) for album in world.env.open().albums()]
    assert (code, albums, world.has_plan(folder)) == (
        ExitCode.OK,
        [("Drumming", "440955")],
        False,
    )


@dataclass(frozen=True, slots=True)
class CopyingImporter:
    """Copies two files and writes their tags, reporting each event, as beets does."""

    library: Path

    def import_album(
        self, request: ImportRequest, observe: Callable[[ImportEvent], None]
    ) -> None:
        del request
        for item_id in (1, 2):
            destination = self.library / f"{item_id:02}.flac"
            _ = destination.write_bytes(b"x" * 10 * item_id)
            observe(ItemCopied(item_id=item_id, destination=destination))
            observe(ItemWritten(item_id=item_id))


def test_progress_counts_each_file_copied_and_tagged(tmp_path: Path) -> None:
    events: list[str] = []
    progress = ProgressState()
    progress.begin("album 1/1: copying and tagging", 2, 30)
    importer = ProgressImporter(CopyingImporter(tmp_path), progress)
    request = ImportRequest(tmp_path, "rel", {}, None)
    importer.import_album(request, lambda event: events.append(event.kind))
    snapshot = progress.snapshot()
    assert (events, snapshot.files_done, snapshot.bytes_done) == (
        ["item_copied", "item_written", "item_copied", "item_written"],
        2,
        30,
    )
