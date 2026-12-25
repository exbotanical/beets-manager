import re
import shutil
import sqlite3
from contextlib import closing
from dataclasses import dataclass, field, replace
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from music_manager_runtime.errors import UsageError
from music_manager_runtime.fs import sha256_file
from music_manager_runtime.progress import ProgressState
from music_manager_runtime.signals import ShutdownController
from music_manager_runtime.testing import Recording
from pydantic import TypeAdapter

from beets_manager.actions.import_.admission import ChangedSincePlan
from beets_manager.actions.import_.apply import (
    AlbumStage,
    ApplyService,
    ProgressImporter,
)
from beets_manager.actions.import_.questions import Decision
from beets_manager.actions.import_.replacement import ReplacePhase
from beets_manager.actions.share.hardlinks import HardlinkTree
from beets_manager.actions.share.record import LinkRecord
from beets_manager.actions.share.rules import ArtistRule
from beets_manager.actions.share.store import RuleStore
from beets_manager.actions.share.symlinks import SymlinkTree
from beets_manager.common.errors import EditorError
from beets_manager.core.checks.overrides import DAY_LENGTH
from beets_manager.core.library.backend import ImportRequest, ItemCopied, ItemWritten
from beets_manager.core.plan.store import ResultStore
from beets_manager.interfaces.cli.commands.cache import prune
from beets_manager.interfaces.cli.commands.doctor import doctor
from beets_manager.interfaces.cli.commands.import_ import (
    ImportOptions,
    LookupOptions,
    import_releases,
)
from beets_manager.workflows.codes import ExitCode
from tests.actions.import_.journal.scenario import Scenario, SimulatedCrash
from tests.beets_env import AlbumSpec
from tests.core.discs.fakes import (
    CONFIRMING_CTDB,
    CONFIRMING_DETAIL,
    VERIFYING,
    FakeDiscDatabases,
    rip_recordings,
)
from tests.editor import sheet
from tests.interfaces.cli.albums import JPEG, PNG, AlbumFolder, release
from tests.interfaces.cli.harness import Harness
from tests.plugins.fakesource import FakeCatalog, FakeRelease
from tests.transcodes import CUTOFF_PCM, GENUINE_PCM

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence
    from contextlib import ExitStack

    from beets_manager.core.library.backend import ImportEvent
    from tests.beets_env import BeetsEnv
    from tests.interfaces.cli.albums import Recordings

IMPORT = ImportOptions()
DRY_RUN = ImportOptions(dry_run=True)
SKIP_CHECK = ImportOptions(skip_check=True)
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
    """A beets library, release folders, and the import that works on them."""

    env: BeetsEnv
    root: Path
    releases: list[FakeRelease] = field(default_factory=list[FakeRelease])
    recordings: Recordings = field(default_factory=list)
    harness: Harness = field(init=False)

    def __post_init__(self) -> None:
        self.harness = Harness(self.root, f'beets.config_dir = "{self.env.root}"')

    @property
    def downloads(self) -> Path:
        return self.root / "downloads"

    @property
    def mirror(self) -> Path:
        return self.root / "mirror"

    def folder(
        self,
        name: str,
        album: FakeRelease,
        images: Mapping[str, bytes] | None = None,
        others: Sequence[str] = (),
    ) -> Path:
        folder = self.downloads / name
        writer = AlbumFolder(folder, album, others=others)
        if images is not None:
            writer = AlbumFolder(folder, album, images, others)
        self.recordings = [*writer.write(), *self.recordings]
        self.releases.append(album)
        self.env.write_releases(FakeCatalog(releases=self.releases))
        return folder

    def run(
        self,
        folders: Sequence[Path],
        answers: Sequence[str] = (),
        edits: Sequence[str | None] = (),
        options: ImportOptions = IMPORT,
        *,
        release_id: str | None = None,
    ) -> ExitCode:
        self.harness.clear_output()
        lookup = LookupOptions(release_id=release_id)
        return self.harness.run(
            lambda ctx: import_releases(
                list(folders), options=options, lookup=lookup, ctx=ctx
            ),
            self.recordings,
            answers,
            edits,
        )

    def plan(
        self,
        folders: Sequence[Path],
        release_id: str | None = None,
        options: ImportOptions = IMPORT,
    ) -> None:
        """Plan ``folders`` and import nothing, as q at the sheet's prompt does."""
        with pytest.raises(EditorError):
            _ = self.run(folders, CONFIRMED, options=options, release_id=release_id)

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
        return ResultStore(self.harness.dirs.lookup_results).path(folder).exists()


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


def test_each_release_of_a_folder_gets_the_answers(world: World) -> None:
    _earlier_album(world)
    one = world.folder("one", DRUMMING)
    two = world.folder("two", EIGHTEEN)
    edited = sheet(
        (one, "other", ["Minimalism", "Classical"]),
        (two, "noise", ["Drone", "Minimalism"]),
    )
    code = world.run([world.downloads], CONFIRMED, [edited])
    artist = "music/Steve Reich"
    assert (code, world.rows(), world.has_plan(one), world.downloads.exists()) == (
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


def test_without_a_path_the_releases_of_the_current_directory_are_imported(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    one = world.folder("one", DRUMMING)
    monkeypatch.chdir(world.downloads)
    assert (world.run([], CONFIRMED, [_noise(one)]), _albums(world)) == (
        ExitCode.OK,
        ["Drumming"],
    )


def test_an_unchanged_file_imports_the_proposals(world: World) -> None:
    _earlier_album(world)
    one = world.folder("one", DRUMMING)
    code = world.run([one], edits=[None])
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


DENYING = 'vocabulary.denied_genres = ["Electronica", "minimalism"]'
STYLED = DRUMMING.model_copy(update={"genres": ["Électronica", "Percussion"]})


def _denying(world: World, *, verbose: bool) -> None:
    config = f'beets.config_dir = "{world.env.root}"'
    world.harness = Harness(world.root, config, DENYING, verbose=verbose)


@pytest.mark.parametrize("verbose", [False, True], ids=["default", "verbose"])
def test_an_unchanged_file_imports_the_proposals_that_are_not_denied(
    world: World, *, verbose: bool
) -> None:
    _denying(world, verbose=verbose)
    _earlier_album(world)
    one = world.folder("one", STYLED)
    code = world.run([one], CONFIRMED, [None])
    sheet_text = world.harness.prompter.seen[0]
    denied = f"  {one}: not proposing 2 denied genres: Électronica, Minimalism"
    assert (
        code,
        [row[1:3] for row in world.rows()],
        '#   "Classical"\n' in sheet_text,
        "Minimalism" in sheet_text,
        denied in world.harness.notice_lines(),
    ) == (
        ExitCode.OK,
        [("other", ("Minimalism", "Classical")), ("other", ("Percussion",))],
        True,
        False,
        verbose,
    )


# A denied genre that a library album has needs no confirmation; a new one does.
@pytest.mark.parametrize(
    ("genre", "answers"),
    [("Minimalism", []), ("Électronica", CONFIRMED)],
    ids=["in-library", "new"],
)
def test_a_denied_genre_typed_into_the_file_is_imported(
    world: World, genre: str, answers: list[str]
) -> None:
    _denying(world, verbose=False)
    _earlier_album(world)
    one = world.folder("one", STYLED)
    code = world.run([one], answers, [sheet((one, "other", [genre]))])
    assert (code, [row[1:3] for row in world.rows()]) == (
        ExitCode.OK,
        [("other", ("Minimalism", "Classical")), ("other", (genre,))],
    )


# Without scripted edits, the sheet's prompt is answered with q.
@pytest.mark.parametrize(
    ("terminal", "error", "planned"),
    [(False, UsageError, False), (True, EditorError, True)],
    ids=["no-terminal", "editor-failed"],
)
def test_without_an_edited_file_nothing_is_imported(
    world: World, *, terminal: bool, error: type[Exception], planned: bool
) -> None:
    one = world.folder("one", DRUMMING)
    with pytest.raises(error):
        _ = world.harness.run(
            lambda ctx: import_releases([one], ctx=ctx),
            world.recordings,
            terminal=terminal,
        )
    assert (world.rows(), world.has_plan(one)) == ([], planned)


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
        (True, [f"imported {IMPORTED}", "  art: cover.jpg", *LEFTOVERS]),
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
    world.harness.verbose = verbose
    code = world.run([one], CONFIRMED, [_noise(one)])
    output = world.harness.output_lines()
    imported = next(i for i, line in enumerate(output) if line.startswith("imported"))
    assert (
        code,
        world.files("music/Steve Reich/Drumming"),
        output[imported:],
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
            *(line.format(root=world.root) for line in lines),
            "  moved 4 images and deleted 3 files",
        ],
        False,
    )


def _summary(world: World, lines: int) -> list[str]:
    """Return the last ``lines`` notices, with the duration as T."""
    return [
        re.sub(r" in \d+\.\d s$", " in T s", line)
        for line in world.harness.notice_lines()[-lines:]
    ]


def _albums(world: World) -> list[str]:
    return [row[0] for row in world.rows()]


def test_a_path_that_is_no_folder_is_a_usage_error(world: World) -> None:
    with pytest.raises(UsageError):
        _ = world.run([world.downloads / "missing"])


def test_a_folder_without_releases_imports_nothing(world: World) -> None:
    world.downloads.mkdir()
    code = world.run([world.downloads])
    assert (
        code,
        "beets-manager: no release selected" in world.harness.notice_lines(),
    ) == (
        ExitCode.OK,
        True,
    )


def test_a_release_removed_after_its_questions_is_skipped(world: World) -> None:
    one = world.folder("one", DRUMMING)
    two = world.folder("two", EIGHTEEN)
    world.harness.meanwhile = lambda: shutil.rmtree(two)
    code = world.run([one, two], CONFIRMED, [_noise(one, two)])
    assert (code, _albums(world), _summary(world, 2)) == (
        ExitCode.FAILURE,
        ["Drumming"],
        [
            "beets-manager: imported 1 album; skipped 1 in T s",
            f"  {two}: it no longer exists",
        ],
    )


def _change(path: Path) -> None:
    _ = path.write_bytes(b"changed")


# An edited file, and a file added since the plan.
@pytest.mark.parametrize("name", ["cover.jpg", "new.txt"])
def test_a_release_changed_after_its_plan_is_skipped(world: World, name: str) -> None:
    one = world.folder("one", DRUMMING)
    two = world.folder("two", EIGHTEEN)
    world.harness.meanwhile = lambda: _change(two / name)
    code = world.run([one, two], CONFIRMED, [_noise(one, two)])
    assert (code, _albums(world), world.has_plan(two), _summary(world, 2)) == (
        ExitCode.FAILURE,
        ["Drumming"],
        True,
        [
            "beets-manager: imported 1 album; skipped 1 in T s",
            f"  {two}: its files changed since its plan",
        ],
    )


# More damaged frames than check.max_damaged_frames allows.
DAMAGED = b"[aist#0:0/mp3 @ 0x5555] Error submitting packet to decoder: Invalid data\n"
FAILING_DECODE = DAMAGED * 51


@pytest.mark.parametrize(
    ("options", "albums", "summary"),
    [
        (
            IMPORT,
            ["Drumming"],
            [
                "beets-manager: imported 1 album; skipped 1 in T s",
                "  {two}: decode failed",
            ],
        ),
        (
            SKIP_CHECK,
            ["Drumming", "Music for 18 Musicians"],
            ["beets-manager: imported 2 albums; skipped 0 in T s"],
        ),
    ],
    ids=["skipped", "skip-check"],
)
def test_a_release_that_fails_a_check_is_imported_only_with_skip_check(
    world: World, options: ImportOptions, albums: list[str], summary: list[str]
) -> None:
    one = world.folder("one", DRUMMING)
    two = world.folder("two", EIGHTEEN)
    _damage(world, two)
    edited = _noise(one, two) if options.skip_check else _noise(one)
    # Enter accepts the suggested justification of the decode override.
    answers = ["", *CONFIRMED] if options.skip_check else CONFIRMED
    code = world.run([one, two], answers, [edited], options)
    decode = [line for line in world.harness.output_lines() if "  decode " in line]
    verdict = "overridden" if options.skip_check else "fail"
    expected_code = ExitCode.OK if options.skip_check else ExitCode.FAILURE
    assert (code, _albums(world), _summary(world, len(summary)), decode) == (
        expected_code,
        albums,
        [line.format(two=two) for line in summary],
        [
            f"  decode        {verdict}: 01.flac: 51 damaged frames"
            + ("" if options.skip_check else " (--skip-check skips it)")
        ],
    )


def _damage(world: World, folder: Path, pcm_sha256: str = "") -> None:
    """Damage 51 frames of the folder's first file, whose PCM hashes as given."""
    damaged = folder / "01.flac"
    hashed = f"SHA256={pcm_sha256}\n".encode() if pcm_sha256 else b""
    world.recordings = [
        (
            ("*/ffmpeg", str(damaged), "hash"),
            Recording(stdout=hashed, stderr=FAILING_DECODE),
        ),
        *world.recordings,
    ]


def test_skip_check_never_accepts_malware(world: World) -> None:
    one = world.folder("one", DRUMMING)
    infected = one / "01.flac"
    found = Recording(stdout=f"{infected}: Eicar-Signature FOUND\n".encode())
    world.recordings = [(("*/clamdscan", "--file-list=*"), found), *world.recordings]
    code = world.run([one], options=SKIP_CHECK)
    assert (code, world.harness.output_lines(), world.harness.prompter.prompts) == (
        ExitCode.FAILURE,
        [
            f"FAIL {one}",
            "  malware       fail: 01.flac: Eicar-Signature (cannot be overridden)",
            "  match         blocked by malware",
            "  completeness  blocked by match",
            "  library       blocked by match",
        ],
        [],
    )


def test_a_release_in_the_library_is_not_imported_and_nothing_is_asked(
    world: World,
) -> None:
    folder = world.env.music / "shelved"
    world.recordings = AlbumFolder(folder, DRUMMING).write()
    world.env.write_releases(FakeCatalog(releases=[DRUMMING]))
    code = world.run([folder])
    assert (
        code,
        world.harness.output_lines()[1],
        world.harness.prompter.prompts,
        world.harness.dirs.sheets.exists(),
        _summary(world, 2),
    ) == (
        ExitCode.FAILURE,
        "  library       fail: it is in the library",
        [],
        False,
        [
            "beets-manager: imported 0 albums; skipped 1 in T s",
            f"  {folder}: library failed",
        ],
    )


def test_of_two_releases_of_the_same_name_only_the_first_is_imported(
    world: World,
) -> None:
    one = world.folder("one", DRUMMING)
    other = release("rel-drumming-2", "steve reich", "Drumming.", ["Part 1", "Part 2"])
    two = world.folder("two", other)
    code = world.run([world.downloads], CONFIRMED, [_noise(one)])
    assert (code, _albums(world), _summary(world, 2)) == (
        ExitCode.FAILURE,
        ["Drumming"],
        [
            "beets-manager: imported 1 album; skipped 1 in T s",
            f"  {two}: beets would skip it as a duplicate of {one}",
        ],
    )


def test_a_damaged_cache_file_skips_only_its_release(world: World) -> None:
    one = world.folder("one", DRUMMING)
    two = world.folder("two", EIGHTEEN)
    world.plan([one, two])
    damaged = ResultStore(world.harness.dirs.lookup_results).path(two)
    _ = damaged.write_text("{")
    code = world.run([one, two], CONFIRMED, [_noise(one)])
    reason = (
        f"its cache file {damaged} cannot be read; delete it to plan the release again"
    )
    assert (code, _albums(world), _summary(world, 2)) == (
        ExitCode.FAILURE,
        ["Drumming"],
        ["beets-manager: imported 1 album; skipped 1 in T s", f"  {two}: {reason}"],
    )


PARTIAL = release(
    "rel-drumming", "Steve Reich", "Drumming", ["Part I", "Part II", "100% $5"]
)


@pytest.mark.parametrize(
    ("options", "answers", "code", "expected"),
    [
        (IMPORT, [], ExitCode.FAILURE, []),
        (SKIP_CHECK, ["n"], ExitCode.OK, []),
        (
            SKIP_CHECK,
            ["y", "y"],
            ExitCode.OK,
            [
                (
                    "Drumming",
                    "Field",
                    (),
                    1,
                    "missing 1 of 3: #3 100% $5",
                    "music/Steve Reich/Drumming",
                )
            ],
        ),
    ],
    ids=["incomplete", "declined", "confirmed"],
)
def test_an_incomplete_album_needs_skip_check_and_a_yes(
    world: World,
    options: ImportOptions,
    answers: list[str],
    code: ExitCode,
    expected: list[Row],
) -> None:
    folder = world.downloads / "partial"
    world.recordings = AlbumFolder(folder, DRUMMING).write()
    world.env.write_releases(FakeCatalog(releases=[PARTIAL]))
    edits = [sheet((folder, "Field", []))]
    ran = world.run([folder], answers, edits, options, release_id="rel-drumming")
    assert (ran, world.rows(), world.has_plan(folder)) == (code, expected, not expected)


def test_an_album_beets_skips_keeps_its_plan_and_folder(world: World) -> None:
    one = world.folder("one", DRUMMING)
    world.plan([one])
    world.env.write_releases(FakeCatalog())
    failed = world.run([one], CONFIRMED, [_noise(one)])
    before = (failed, world.rows(), world.has_plan(one), one.exists())
    world.env.write_releases(FakeCatalog(releases=world.releases))
    code = world.run([one], CONFIRMED, [_noise(one)])
    assert (before, code, len(world.rows())) == (
        (ExitCode.FAILURE, [], True, True),
        ExitCode.OK,
        1,
    )


def test_a_failed_album_is_rolled_back_and_the_next_album_follows(
    world: World,
) -> None:
    drumming = world.folder("drumming", DRUMMING)
    eighteen = world.folder("eighteen", EIGHTEEN)
    trains = release("rel-trains", "Steve Reich", "Different Trains", ["America"])
    partial = world.downloads / "partial"
    world.recordings = [*AlbumFolder(partial, trains).write(), *world.recordings]
    world.releases.append(
        release("rel-trains", "Steve Reich", "Different Trains", ["America", "Europe"])
    )
    world.env.write_releases(FakeCatalog(releases=world.releases))
    world.plan([drumming, eighteen])
    world.plan([partial], "rel-trains", SKIP_CHECK)
    world.env.write_releases(
        FakeCatalog(releases=[r for r in world.releases if r is not DRUMMING])
    )
    code = world.run(
        [drumming, partial, eighteen],
        ["n", "y"],
        [_noise(drumming, eighteen)],
        SKIP_CHECK,
    )
    assert (
        code,
        _summary(world, 3),
        _albums(world),
        world.has_plan(drumming),
        drumming.exists(),
    ) == (
        ExitCode.FAILURE,
        [
            "beets-manager: imported 1 album; skipped 1; failed 1 in T s",
            f"  {partial}: it is incomplete",
            (
                f"  {drumming}: failed: beets skipped it: no candidate has the"
                " release ID rel-drumming; beets offered none"
            ),
        ],
        ["Music for 18 Musicians"],
        True,
        True,
    )


def test_a_dry_run_prints_the_changes_and_makes_none(world: World) -> None:
    images = {"cover.jpg": JPEG, "inlay.png": JPEG}
    one = world.folder("one", DRUMMING, images, ("rip.log",))
    before = world.files("downloads")
    code = world.run([one], CONFIRMED, [_noise(one)], DRY_RUN)
    output = world.harness.output_lines()
    assert (
        code,
        output[output.index(str(one)) :],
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
            "  set sided = False",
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
    ("options", "imported"), [(IMPORT, 2), (DRY_RUN, 0)], ids=["import", "dry-run"]
)
def test_an_import_carries_the_audio_measurements_to_the_imported_files(
    world: World, options: ImportOptions, imported: int
) -> None:
    one = world.folder("one", DRUMMING)
    world.plan([one])
    before = _cached_rows(world)
    code = world.run([one], CONFIRMED, [_noise(one)], options)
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


@pytest.mark.parametrize("release_id", [None, "440955"], ids=["search", "by-id"])
def test_a_discogs_release_is_imported_with_its_release_id_as_text(
    world: World, release_id: str | None
) -> None:
    folder = world.downloads / "drumming"
    world.recordings = AlbumFolder(folder, DISCOGS_DRUMMING).write()
    world.env.write_releases(FakeCatalog(releases=[DISCOGS_DRUMMING], integer_ids=True))
    code = world.run([folder], CONFIRMED, [_noise(folder)], release_id=release_id)
    albums = [(album.album, album.mb_albumid) for album in world.env.open().albums()]
    assert (code, albums, world.has_plan(folder)) == (
        ExitCode.OK,
        [("Drumming", "440955")],
        False,
    )


REICH = ArtistRule(artist="Steve Reich")
TARGETS = ("soulseek", "mirror")
SHARED = ["Steve Reich/Drumming"]
# The content check of share sync describes each file at its library path.
LIBRARY_FILES: Recordings = [
    (("*/file", "*/music/*.flac"), Recording(stdout=b"FLAC audio bitstream data\n")),
]


def _sharing(world: World, *, share_on_import: bool = True) -> None:
    """Configure the targets soulseek and mirror, each sharing Steve Reich."""
    world.harness = Harness(
        world.root,
        f'beets.config_dir = "{world.env.root}"',
        f'share.targets.mirror = {{ links = "hardlink", root = "{world.mirror}" }}',
        share_on_import=share_on_import,
    )
    for target in TARGETS:
        RuleStore(world.harness.dirs.share_rules(target)).add(REICH)
    world.recordings = [*LIBRARY_FILES, *world.recordings]


def _shared(world: World) -> tuple[list[str], list[str]]:
    """Return the albums that soulseek links, and the files that mirror links."""
    links = SymlinkTree(world.root / "share").links()
    mirrored = world.mirror.rglob("*") if world.mirror.exists() else iter(())
    return (
        sorted(str(name) for name in links),
        sorted(str(p.relative_to(world.mirror)) for p in mirrored if p.is_file()),
    )


MIRRORED = [
    "Steve Reich/Drumming/01 Part I.flac",
    "Steve Reich/Drumming/02 Part II.flac",
    "Steve Reich/Drumming/cover.jpg",
]


def test_an_import_shares_its_album_in_each_target_in_configuration_order(
    world: World,
) -> None:
    one = world.folder("one", DRUMMING)
    _sharing(world)
    code = world.run([one], CONFIRMED, [_noise(one)])
    notices = [
        line
        for line in _summary(world, len(world.harness.notice_lines()))
        if not line.startswith("beets-manager: checking ")
    ]
    imported = notices.index("beets-manager: imported 1 album; skipped 0 in T s")
    checked = "beets-manager: checked 3 files in T s; 0 failures, 0 warnings;"
    # The import measured every file, and wrote new tags into the two FLAC files,
    # whose content and malware results it cannot carry over.
    assert (code, _shared(world), notices[imported + 1 :]) == (
        ExitCode.OK,
        (SHARED, MIRRORED),
        [
            "beets-manager: share soulseek: the imported albums",
            "beets-manager: 1 rule select 1 imported album; 1 not yet shared",
            f"{checked} cache 8 hits, 4 misses",
            "beets-manager: 1 album shared; 1 link changed; checked 1 album",
            "beets-manager: share mirror: the imported albums",
            "beets-manager: 1 rule select 1 imported album; 1 not yet shared",
            f"{checked} cache 12 hits, 0 misses",
            "beets-manager: 1 album shared; 3 links changed; checked 1 album",
        ],
    )


@pytest.mark.parametrize(
    ("share_on_import", "options", "matched", "expected"),
    [
        (False, IMPORT, True, (ExitCode.OK, ["Drumming"])),
        (True, DRY_RUN, True, (ExitCode.OK, list[str]())),
        (True, IMPORT, False, (ExitCode.FAILURE, list[str]())),
    ],
    ids=["setting-false", "dry-run", "nothing-imported"],
)
def test_no_target_syncs_without_an_imported_album_and_the_setting(
    world: World,
    *,
    share_on_import: bool,
    options: ImportOptions,
    matched: bool,
    expected: tuple[ExitCode, list[str]],
) -> None:
    one = world.folder("one", DRUMMING)
    _sharing(world, share_on_import=share_on_import)
    if not matched:
        world.env.write_releases(FakeCatalog())
    code = world.run([one], CONFIRMED, [_noise(one)], options)
    started = [line for line in world.harness.notice_lines() if "share " in line]
    assert (code, _albums(world), _shared(world), started) == (
        *expected,
        ([], []),
        [],
    )


def _no_rules(world: World) -> None:
    world.harness.dirs.share_rules("soulseek").unlink()


def _blocking_file(world: World) -> None:
    blocking = world.root / "share/Steve Reich/Drumming"
    blocking.parent.mkdir(parents=True)
    _ = blocking.write_text("not a link\n")


def _failing_content(world: World) -> None:
    failing = (("*/file", "*/music/*/01 Part I.flac"), Recording(stdout=b"data\n"))
    world.recordings = [failing, *world.recordings]


@pytest.mark.parametrize(
    ("break_share", "mirrored"),
    [
        (_no_rules, MIRRORED),
        (_blocking_file, MIRRORED),
        (_failing_content, list[str]()),
    ],
    ids=["missing-rules", "blocking-file", "failed-check"],
)
def test_a_failed_target_keeps_the_import_and_the_next_target_syncs(
    world: World, break_share: Callable[[World], None], mirrored: list[str]
) -> None:
    one = world.folder("one", DRUMMING)
    _sharing(world)
    break_share(world)
    code = world.run([one], CONFIRMED, [_noise(one)])
    notices = _summary(world, len(world.harness.notice_lines()))
    assert (
        code,
        _albums(world),
        "beets-manager: imported 1 album; skipped 0 in T s" in notices,
        "beets-manager: share mirror: the imported albums" in notices,
        _shared(world)[1],
    ) == (ExitCode.FAILURE, ["Drumming"], True, True, mirrored)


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
    _ = importer.import_album(request, lambda event: events.append(event.kind))
    snapshot = progress.snapshot()
    assert (events, snapshot.files_done, snapshot.bytes_done) == (
        ["item_copied", "item_written", "item_copied", "item_written"],
        2,
        30,
    )


EIGHTEEN_FOLDER = "Steve Reich/Music for 18 Musicians"
CHECKED_TWO = "beets-manager: checked 2 files in T s; 0 failures, 0 warnings;"


def _later_import(world: World) -> tuple[ExitCode, list[str], list[str]]:
    """Import Music for 18 Musicians; return the code, notices, and output."""
    two = world.folder("two", EIGHTEEN)
    before = len(world.harness.notice_lines())
    code = world.run([two], [], [_noise(two)])
    notices = world.harness.notice_lines()[before:]
    return code, notices, world.harness.output_lines()


def test_a_later_import_shares_and_reports_only_its_own_album(world: World) -> None:
    one = world.folder("one", DRUMMING)
    _sharing(world)
    _failing_content(world)
    first = world.run([one], CONFIRMED, [_noise(one)])
    code, notices, output = _later_import(world)
    imported = next(i for i, line in enumerate(notices) if " imported " in line)
    shared = [line for line in notices[imported + 1 :] if " checking " not in line]
    backlog = str(world.env.music / "Steve Reich/Drumming")
    named = [line for line in [*notices, *output] if backlog in line]
    assert (first, code, _shared(world), shared, named) == (
        ExitCode.FAILURE,
        ExitCode.OK,
        (
            [EIGHTEEN_FOLDER],
            [f"{EIGHTEEN_FOLDER}/01 Pulses.flac", f"{EIGHTEEN_FOLDER}/cover.jpg"],
        ),
        [
            "beets-manager: share soulseek: the imported albums",
            "beets-manager: 1 rule select 1 imported album; 1 not yet shared",
            f"{CHECKED_TWO} cache 5 hits, 2 misses",
            "beets-manager: 1 album shared; 1 link changed; checked 1 album",
            (
                "beets-manager: 1 other album of the rules not yet shared;"
                " beets-manager share sync soulseek shares it"
            ),
            "beets-manager: share mirror: the imported albums",
            "beets-manager: 1 rule select 1 imported album; 1 not yet shared",
            f"{CHECKED_TWO} cache 7 hits, 0 misses",
            "beets-manager: 1 album shared; 2 links changed; checked 1 album",
            (
                "beets-manager: 1 other album of the rules not yet shared;"
                " beets-manager share sync mirror shares it"
            ),
        ],
        [],
    )


def _empty_rule(world: World) -> None:
    RuleStore(world.harness.dirs.share_rules("soulseek")).add(
        ArtistRule(artist="Nobody")
    )


@pytest.mark.parametrize(
    "earlier", [_failing_content, _blocking_file, _empty_rule], ids=str
)
def test_a_later_import_names_no_path_outside_its_own_albums(
    world: World, earlier: Callable[[World], None]
) -> None:
    one = world.folder("one", DRUMMING)
    _sharing(world)
    earlier(world)
    _ = world.run([one], CONFIRMED, [_noise(one)])
    code, notices, output = _later_import(world)
    trees = [world.root / top for top in ("downloads", "music", "share", "mirror")]
    own = [world.downloads / "two", world.env.music / EIGHTEEN_FOLDER]
    root = str(world.root)
    named = [
        Path(root + part.split(":")[0])
        for line in [*notices, *output]
        for part in line.split(root)[1:]
    ]
    links = [Path(line[2:]) for line in output if line.startswith(("+ ", "- "))]
    assert (
        code,
        [p for p in named if _under(p, trees) and not _under(p, own)],
        [link for link in links if not link.is_relative_to(EIGHTEEN_FOLDER)],
        [line for line in notices if "Nobody" in line],
    ) == (ExitCode.OK, [], [], [])


def _under(path: Path, roots: Sequence[Path]) -> bool:
    return any(path.is_relative_to(root) for root in roots)


CLAMD: Recordings = [
    (("*/clamdscan", "--version"), Recording(stdout=b"ClamAV 1.5.4/1/no date\n")),
    (("*/clamdscan", "--ping"), Recording()),
]


def _shared_earlier(world: World, folder: str, titles: Sequence[str]) -> None:
    """Add a library album of Drumming in ``folder``, linked in both targets."""
    album = world.env.music / folder
    _ = world.env.add_album(AlbumSpec("Steve Reich", "Drumming", album, titles))
    album.mkdir(parents=True)
    for number, title in enumerate(titles, start=1):
        _ = (album / f"{number:02} {title}.flac").write_bytes(b"16-bit")
    wanted = {Path(folder): album}
    record = LinkRecord(world.harness.dirs.share_links("mirror"))
    trees = (
        SymlinkTree(world.root / "share"),
        HardlinkTree(world.mirror, world.env.music, record),
    )
    for tree in trees:
        for action in tree.reconcile(wanted):
            action.perform()


@pytest.mark.parametrize(
    ("folder", "titles"),
    [
        ("Steve Reich/Drumming", ("Part I", "Part 2")),
        ("Steve Reich/Drumming (1974)", ("Part I", "Part II")),
    ],
    ids=["renamed-file", "moved-folder"],
)
def test_an_import_that_replaces_an_album_removes_its_links(
    world: World, folder: str, titles: Sequence[str]
) -> None:
    _sharing(world)
    _shared_earlier(world, folder, titles)
    one = world.folder("one", DRUMMING)
    code = world.run([one], ["y", *CONFIRMED], [_noise(one)])
    recorded = LinkRecord(world.harness.dirs.share_links("mirror")).links()
    doctored = world.harness.run(lambda ctx: doctor(ctx=ctx), CLAMD)
    drift = [line for line in world.harness.output_lines() if " share: " in line]
    assert (
        code,
        _albums(world),
        _shared(world),
        sorted(map(str, recorded)),
        doctored,
        drift,
    ) == (
        ExitCode.OK,
        ["Drumming"],
        (SHARED, MIRRORED),
        MIRRORED,
        ExitCode.OK,
        [
            "ok       share: soulseek: the share matches the rules",
            "ok       share: mirror: the share matches the rules",
        ],
    )


def _overrides(world: World) -> list[str]:
    return [album.check_overrides for album in world.env.open().albums()]


PCM_SHA256 = "ab" * 32


def test_an_import_records_each_override_and_shares_the_album(world: World) -> None:
    two = world.folder("two", EIGHTEEN)
    _damage(world, two, PCM_SHA256)
    _sharing(world)
    reason = "exact CD rip; the damage is on the disc"
    code = world.run([two], [reason, *CONFIRMED], [_noise(two)], SKIP_CHECK)
    imported = world.env.music / EIGHTEEN_FOLDER / "01 Pulses.flac"
    (record,) = _overrides(world)
    overridden = [
        line for line in world.harness.output_lines() if "(overridden)" in line
    ]
    assert (
        code,
        world.harness.prompter.prompts[0],
        date.fromisoformat(record[:DAY_LENGTH]) == world.harness.started.date(),
        record[DAY_LENGTH:],
        overridden,
        _shared(world)[0],
    ) == (
        ExitCode.OK,
        "  justification [decode: 51 damaged frames on 1 of 2 files]: ",
        True,
        (
            " decode 01 Pulses.flac: 51 damaged frames. Justification:"
            f" {reason} [pcm-sha256 {PCM_SHA256}]"
        ),
        [f"{imported}: decode: 51 damaged frames (overridden)"] * 2,
        [EIGHTEEN_FOLDER],
    )


def test_a_given_reason_justifies_every_override_without_asking(
    world: World,
) -> None:
    two = world.folder("two", EIGHTEEN)
    _damage(world, two)
    options = ImportOptions(skip_check=True, reason="  the  tape is damaged ")
    code = world.run([two], CONFIRMED, [_noise(two)], options)
    (record,) = _overrides(world)
    imported = world.env.music / EIGHTEEN_FOLDER / "01 Pulses.flac"
    asked = [p for p in world.harness.prompter.prompts if "justification" in p]
    assert (code, asked, record.split("Justification: ")[1]) == (
        ExitCode.OK,
        [],
        f"the tape is damaged [sha256 {sha256_file(imported).hex()}]",
    )


PROBE_FLAC = b'{"streams": [{"codec_name": "flac", "sample_rate": "44100"}]}'
TEN = release(
    "rel-ten", "Steve Reich", "Ten Pieces", [f"Piece {n}" for n in range(1, 11)]
)


def test_an_album_within_its_share_of_cutoffs_imports_and_shares_with_a_warning(
    world: World,
) -> None:
    folder = world.folder("ten", TEN)
    _sharing(world)
    world.recordings = [
        *(
            recording
            for number in range(1, 11)
            for recording in (
                (
                    ("*/ffprobe", str(folder / f"{number:02}.flac")),
                    Recording(stdout=PROBE_FLAC),
                ),
                (
                    ("*/ffmpeg", str(folder / f"{number:02}.flac"), "f32le"),
                    Recording(stdout=CUTOFF_PCM if number == 1 else GENUINE_PCM),
                ),
            )
        ),
        *world.recordings,
    ]
    code = world.run([folder], CONFIRMED, [_noise(folder)])
    asked = [p for p in world.harness.prompter.prompts if "justification" in p]
    warned = [line for line in world.harness.output_lines() if "transcode" in line]
    imported = world.env.music / "Steve Reich/Ten Pieces/01 Piece 1.flac"
    # The import's plan, then the share step of each of the two targets.
    assert (code, asked, _overrides(world), _shared(world)[0], warned) == (
        ExitCode.OK,
        [],
        [""],
        ["Steve Reich/Ten Pieces"],
        [
            "  warnings      1 file (transcode: 89 dB drop at 17 kHz)",
            *[f"{imported}: transcode: 89 dB drop at 17 kHz (warning)"] * 2,
        ],
    )


def test_an_import_records_the_transcode_failures_that_the_discs_verified(
    world: World,
) -> None:
    config = f'beets.config_dir = "{world.env.root}"'
    world.harness = Harness(world.root, config, VERIFYING)
    world.harness.disc_databases = FakeDiscDatabases(ctdb_entries=CONFIRMING_CTDB)
    folder = world.folder("drumming", DRUMMING)
    world.recordings = [*rip_recordings(folder), *world.recordings]
    code = world.run([folder], CONFIRMED, [_noise(folder)])
    asked = [p for p in world.harness.prompter.prompts if "justification" in p]
    (record,) = _overrides(world)
    evidence = CONFIRMING_DETAIL
    assert (
        code,
        asked,
        [line[DAY_LENGTH:].rsplit(" [", 1)[0] for line in record.splitlines()],
    ) == (
        ExitCode.OK,
        [],
        [
            f" transcode {name}: 89 dB drop at 17 kHz. Justification: {evidence}"
            for name in ("01 Part I.flac", "02 Part II.flac")
        ],
    )


def _crash(_phase: ReplacePhase, _unit: object) -> None:
    raise SimulatedCrash


def test_settling_an_interrupted_replacement_removes_the_replaced_links(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    _sharing(world)
    _shared_earlier(world, "Steve Reich/Drumming (1974)", ("Part I", "Part II"))
    one = world.folder("one", DRUMMING)
    with monkeypatch.context() as crashing:
        crashing.setattr(ReplacePhase, "run", _crash)
        with pytest.raises(SimulatedCrash):
            _ = world.run([one], ["y", *CONFIRMED], [_noise(one)])
    code = world.harness.run(lambda ctx: prune(ctx=ctx), world.recordings)
    recorded = LinkRecord(world.harness.dirs.share_links("mirror")).links()
    assert (code, _albums(world), _shared(world), sorted(map(str, recorded))) == (
        ExitCode.OK,
        ["Drumming"],
        (SHARED, MIRRORED),
        MIRRORED,
    )


def test_the_report_names_the_release_folder_of_each_completed_import(
    tmp_path: Path, resources: ExitStack
) -> None:
    scenario = Scenario.fake(tmp_path, resources)
    album = scenario.plan()
    gone = replace(album, import_id="plan-2", folder=tmp_path / "downloads/gone")
    service = ApplyService(
        scenario.transaction([], lambda: None),
        ProgressState(),
        ShutdownController(lambda _: None),
        lambda _: None,
    )
    report = service.apply([Decision(album, "noise", ()), Decision(gone, "noise", ())])
    assert (report.sources, [failed.folder for failed in report.failed]) == (
        (album.folder,),
        [gone.folder],
    )


def test_the_album_listener_hears_each_album_s_start_and_outcome(
    tmp_path: Path, resources: ExitStack
) -> None:
    scenario = Scenario.fake(tmp_path, resources)
    album = scenario.plan()
    gone = replace(album, import_id="plan-2", folder=tmp_path / "downloads/gone")
    vanished = replace(album, import_id="plan-3", folder=tmp_path / "downloads/old")
    heard: list[tuple[Path, AlbumStage]] = []
    service = ApplyService(
        scenario.transaction([], lambda: None),
        ProgressState(),
        ShutdownController(lambda _: None),
        lambda a: ChangedSincePlan() if a.folder == vanished.folder else None,
        lambda folder, stage: heard.append((folder, stage)),
    )
    _ = service.apply([Decision(a, "noise", ()) for a in (vanished, album, gone)])
    assert heard == [
        (vanished.folder, AlbumStage.VANISHED),
        (album.folder, AlbumStage.IMPORTING),
        (album.folder, AlbumStage.IMPORTED),
        (gone.folder, AlbumStage.IMPORTING),
        (gone.folder, AlbumStage.FAILED),
    ]
