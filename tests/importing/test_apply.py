import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import pytest
from music_manager_runtime.errors import UsageError
from music_manager_runtime.progress import ProgressState

from beets_manager.cli.codes import ExitCode
from beets_manager.cli.commands.importing import ApplyOptions, import_folders
from beets_manager.errors import ImportVerificationError, PlanError, PlanMismatchError
from beets_manager.importing.apply import ProgressImporter
from beets_manager.importing.plan import PlanStore
from beets_manager.library.backend import ImportRequest, ItemCopied, ItemWritten
from tests.beets_env import AlbumSpec
from tests.cli.albums import JPEG, PNG, AlbumFolder, release
from tests.cli.harness import Harness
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

# A category that no album has yet, confirmed, and no genres.
NEW_CATEGORY = ["noise", "y", "-"]

type Row = tuple[str, bool, str, tuple[str, ...], int, str, str]


@dataclass
class World:
    """A beets library, download folders, and the commands that work on them."""

    env: BeetsEnv
    root: Path
    releases: list[FakeRelease] = field(default_factory=list[FakeRelease])
    recordings: Recordings = field(default_factory=list)
    harness: Harness = field(init=False)

    def __post_init__(self) -> None:
        self.harness = Harness(self.root, f'beets.config_dir = "{self.env.root}"')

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
            lambda ctx: import_folders(list(folders), release_id=release_id, ctx=ctx),
            self.recordings,
        )

    def apply(
        self,
        folders: Sequence[Path],
        answers: Sequence[str] = (),
        options: ApplyOptions = APPLY,
    ) -> ExitCode:
        self.harness.clear_output()
        return self.harness.run(
            lambda ctx: import_folders(list(folders), options=options, ctx=ctx),
            self.recordings,
            answers,
        )

    def rows(self) -> list[Row]:
        library = self.env.open()
        return [
            (
                album.album,
                album.archive,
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
    answers = ["", "", "noise", "y", "Drone, Minimalism", "y"]
    # Without folders, --apply imports every saved plan.
    code = world.apply([], answers)
    archive = "music/music_archive/Steve Reich"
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
                False,
                "other",
                ("Minimalism", "Classical"),
                0,
                "",
                "music/Steve Reich/Different Trains",
            ),
            (
                "Drumming",
                True,
                "other",
                ("Minimalism", "Classical"),
                0,
                "",
                f"{archive}/Drumming",
            ),
            (
                "Music for 18 Musicians",
                True,
                "noise",
                ("Drone", "Minimalism"),
                0,
                "",
                f"{archive}/Music for 18 Musicians",
            ),
        ],
        False,
        True,
    )


def test_images_move_by_content_and_the_rest_is_deleted(world: World) -> None:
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
    code = world.apply([one], ["noise", "y", "-"])
    assert (
        code,
        world.files("music/music_archive/Steve Reich/Drumming"),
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
            f"{one}/playlist.m3u: type: neither audio nor artwork",
            f"{one}/setup.exe: type: neither audio nor artwork",
            f"imported {world.root}/music/music_archive/Steve Reich/Drumming",
            "  art: cover.jpg",
            "  image: cover (2).jpg",
            "  image: front.png",
            "  image: inlay.jpg",
            "  image: Scans/Back.jpg",
            "  deleted: info.nfo",
            "  deleted: playlist.m3u",
            "  deleted: setup.exe",
        ],
        False,
    )


def test_a_folder_without_a_plan_stops_every_import(world: World) -> None:
    good = world.folder("good", DRUMMING)
    unplanned = world.folder("unplanned", EIGHTEEN)
    assert world.propose([good]) == ExitCode.OK
    with pytest.raises(PlanError):
        _ = world.apply([good, unplanned], ["", ""])
    assert (world.rows(), world.has_plan(good)) == ([], True)


# An edited file, and a file added since the proposal.
@pytest.mark.parametrize("name", ["cover.jpg", "new.txt"])
def test_a_changed_folder_imports_nothing(world: World, name: str) -> None:
    one = world.folder("one", DRUMMING)
    two = world.folder("two", EIGHTEEN)
    assert world.propose([one, two]) == ExitCode.OK
    _ = (two / name).write_bytes(b"changed")
    with pytest.raises(PlanMismatchError):
        _ = world.apply([one, two], [*NEW_CATEGORY, *NEW_CATEGORY])
    assert world.rows() == []


def test_an_invalid_plan_imports_nothing(world: World) -> None:
    one = world.folder("one", DRUMMING)
    assert world.propose([one]) == ExitCode.OK
    plan = PlanStore(world.harness.dirs.plans).path(one)
    _ = plan.write_text(plan.read_text().replace('"tracks": 2', '"tracks": "two"'))
    with pytest.raises(PlanError):
        _ = world.apply([one], ["", ""])
    assert world.rows() == []


@pytest.mark.parametrize(
    ("answers", "expected"),
    [
        (["n"], []),
        (
            ["y", "", "-"],
            [
                (
                    "Drumming",
                    True,
                    "",
                    (),
                    1,
                    "missing 1 of 3: #3 100% $5",
                    "music/music_archive/Steve Reich/Drumming",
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
    # An empty category answer with no proposal is asked again; "y" confirms it.
    code = world.apply([folder], [*answers[:1], "", "Field", "y", *answers[2:]])
    assert (code, world.rows(), world.has_plan(folder)) == (
        ExitCode.OK,
        [(*row[:2], "Field", *row[3:]) for row in expected],
        not expected,
    )


def test_an_album_beets_skips_keeps_its_plan_and_folder(world: World) -> None:
    one = world.folder("one", DRUMMING)
    assert world.propose([one]) == ExitCode.OK
    world.env.write_releases(FakeCatalog())
    with pytest.raises(ImportVerificationError):
        _ = world.apply([one], NEW_CATEGORY)
    before = (world.rows(), world.has_plan(one), one.exists())
    world.env.write_releases(FakeCatalog(releases=world.releases))
    code = world.apply([one], NEW_CATEGORY)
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
            [eighteen, partial, drumming], [*NEW_CATEGORY, "n", *NEW_CATEGORY]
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
    code = world.apply([one], ["", "noise", "y", "-"], DRY_RUN)
    assert (
        code,
        world.harness.output_lines(),
        world.rows(),
        world.files("downloads"),
        world.has_plan(one),
    ) == (
        ExitCode.OK,
        [
            str(one),
            "  -> music_archive/Steve Reich/Drumming",
            "  rename inlay.png -> inlay.jpg",
            "  copy 01.flac -> music_archive/Steve Reich/Drumming/01 Part I.flac",
            "  copy 02.flac -> music_archive/Steve Reich/Drumming/02 Part II.flac",
            "  set archive = 1",
            "  set category = noise",
            "  set missing = 0",
            "  set genres = (none)",
            "  image: cover.jpg",
            "  image: inlay.jpg",
            "  deleted: rip.log",
            f"  remove {one}",
        ],
        [],
        before,
        True,
    )


def test_apply_without_saved_plans_is_a_usage_error(world: World) -> None:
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
    code = world.apply([folder], NEW_CATEGORY)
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
