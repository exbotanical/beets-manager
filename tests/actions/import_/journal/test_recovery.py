import errno
import os
import shutil
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from music_manager_runtime.errors import AbortedError, JournalError
from music_manager_runtime.testing import Recording, fake_tools
from music_manager_runtime.transaction import Outcome

from beets_manager.actions.import_.journal.recovery import settled_notice
from beets_manager.actions.import_.strip import flac_stripper
from beets_manager.common.errors import ImportVerificationError
from beets_manager.common.tools import Tool
from beets_manager.core.albums.album import Replacement
from beets_manager.core.library.backend import ImportRequest
from tests.actions.import_.journal.scenario import (
    FIELDS,
    TAGGED,
    FaultAt,
    Scenario,
    ScriptedImporter,
    SimulatedCrash,
)
from tests.audio import id3v1, write_flac
from tests.fakes import PipedRunner, version_recordings

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from contextlib import ExitStack
    from typing import BinaryIO

    from music_manager_runtime.processes import (
        CommandRunner,
        FileSlice,
        StreamedCommand,
    )

    from beets_manager.actions.import_.strip import FlacStripper
    from beets_manager.core.library.backend import ImportEvent
    from tests.actions.import_.journal.scenario import Snapshot
    from tests.beets_env import BeetsEnv

# begin, one image renamed, snapshot, 2 copied, 2 written, art, imported, commit;
# then 3 sources deleted, 2 images moving, the folder removed, and the journal's
# deletion. album_added is written inside a database transaction, without one.
CHECKPOINTS = 17
COMMIT = 9
BACKENDS = ["fake", "beets"]
ALBUM = "music/A/B"
DOWNLOADS = {
    "downloads/album/01.flac": b"one",
    "downloads/album/02.flac": b"two",
    "downloads/album/back.png": b"png back",
    "downloads/album/cover.jpg": b"jpeg",
    "downloads/album/inlay.png": b"jpeg inlay",
    "downloads/album/untitled": b"x",
}
BEFORE: Snapshot = ([], DOWNLOADS)
COMPLETED: Snapshot = (
    [
        (
            "A",
            "B",
            "rel-1",
            ALBUM,
            f"{ALBUM}/cover.jpg",
            f"{ALBUM}/01 One.flac",
            f"{ALBUM}/02 Two.flac",
        )
    ],
    {
        f"{ALBUM}/01 One.flac": b"one tagged",
        f"{ALBUM}/02 Two.flac": b"two tagged",
        f"{ALBUM}/back.png": b"png back",
        f"{ALBUM}/cover.jpg": b"jpeg",
        f"{ALBUM}/inlay.jpg": b"jpeg inlay",
    },
)
EMITTED = [
    f"imported {{root}}/{ALBUM}",
    "  art: cover.jpg",
    "  moved 2 images and deleted 2 files",
]


@pytest.fixture
def scenario(
    backend: str, tmp_path: Path, beets_env: BeetsEnv, resources: ExitStack
) -> Scenario:
    if backend == "fake":
        return Scenario.fake(tmp_path / "fake", resources)
    return Scenario.beets(tmp_path, beets_env, resources)


@pytest.mark.parametrize("backend", BACKENDS)
def test_an_uninterrupted_import_completes(
    scenario: Scenario,
) -> None:
    fault = FaultAt(None)
    album = scenario.transaction([], fault).run(scenario.plan(), FIELDS)
    assert (
        album.mb_albumid,
        fault.reached,
        scenario.state(),
        scenario.plan_and_journals(),
        scenario.emitted,
    ) == (
        "rel-1",
        CHECKPOINTS,
        COMPLETED,
        (False, []),
        [line.format(root=scenario.root) for line in EMITTED],
    )


@pytest.mark.parametrize("backend", BACKENDS)
@pytest.mark.parametrize("checkpoint", range(CHECKPOINTS))
def test_recovery_after_a_crash_at_each_checkpoint(
    checkpoint: int, scenario: Scenario
) -> None:
    plan = scenario.plan()
    assert scenario.state() == BEFORE
    with pytest.raises(SimulatedCrash):
        _ = scenario.transaction([], FaultAt(checkpoint)).run(plan, FIELDS)
    notices: list[str] = []
    recovered = [r.outcome for r in scenario.recovery(notices).recover_all()]
    rolled_back = checkpoint <= COMMIT
    outcome = Outcome.ROLLED_BACK if rolled_back else Outcome.COMPLETED
    # Before the begin record, no journal exists: nothing began.
    outcomes = [outcome] if checkpoint else []
    assert (recovered, notices, scenario.state(), scenario.plan_and_journals()) == (
        outcomes,
        [settled_notice(outcome, scenario.folder) for outcome in outcomes],
        BEFORE if rolled_back else COMPLETED,
        (rolled_back, []),
    )


@pytest.mark.parametrize("backend", BACKENDS)
@pytest.mark.parametrize("checkpoint", range(COMMIT + 1))
def test_a_second_signal_rolls_back_in_process(
    checkpoint: int, scenario: Scenario
) -> None:
    notices: list[str] = []
    abort = FaultAt(checkpoint, AbortedError)
    transaction = scenario.transaction(notices, FaultAt(None), abort)
    with pytest.raises(AbortedError):
        _ = transaction.run(scenario.plan(), FIELDS)
    rolling_back = [f"rolling back {scenario.folder}; wait"] if checkpoint else []
    assert (notices, scenario.state(), scenario.plan_and_journals()) == (
        rolling_back,
        BEFORE,
        (True, []),
    )


@pytest.mark.parametrize("backend", BACKENDS)
@pytest.mark.parametrize("checkpoint", range(1, COMMIT + 1))
@pytest.mark.parametrize("existing", [["keep.txt"], ["keep.txt", "cover.jpg"]])
def test_rollback_in_an_existing_album_folder_deletes_only_new_files(
    checkpoint: int,
    existing: list[str],
    scenario: Scenario,
) -> None:
    album = scenario.root / ALBUM
    album.mkdir(parents=True)
    for name in existing:
        _ = (album / name).write_bytes(b"there before")
    plan = scenario.plan()
    with pytest.raises(SimulatedCrash):
        _ = scenario.transaction([], FaultAt(checkpoint)).run(plan, FIELDS)
    _ = scenario.recovery([]).recover_all()
    rows, files = scenario.state()
    kept = {name: files.pop(f"{ALBUM}/{name}", None) is not None for name in existing}
    assert (rows, files, kept) == (
        [],
        DOWNLOADS,
        dict.fromkeys(existing, True),
    )


@pytest.mark.parametrize("checkpoint", [3, 7])
def test_a_crash_during_recovery_is_settled_by_the_next(
    checkpoint: int, tmp_path: Path, resources: ExitStack
) -> None:
    scenario = Scenario.fake(tmp_path, resources)
    with pytest.raises(SimulatedCrash):
        _ = scenario.transaction([], FaultAt(checkpoint)).run(scenario.plan(), FIELDS)
    with pytest.raises(SimulatedCrash):
        _ = scenario.recovery([], FaultAt(0)).recover_all()
    recovered = [r.outcome for r in scenario.recovery([]).recover_all()]
    assert (recovered, scenario.state(), scenario.plan_and_journals()) == (
        [Outcome.ROLLED_BACK],
        BEFORE,
        (True, []),
    )


def test_each_album_is_reported_as_it_settles(
    tmp_path: Path, resources: ExitStack
) -> None:
    scenario = Scenario.fake(tmp_path, resources)
    with pytest.raises(SimulatedCrash):
        _ = scenario.transaction([], FaultAt(3)).run(scenario.plan(), FIELDS)
    # The journal after plan-1's cannot be read, so recovery stops at it.
    _ = (scenario.journals.directory / "plan-2.jsonl").write_bytes(b"torn\n{}\n")
    notices: list[str] = []
    with pytest.raises(JournalError):
        _ = scenario.recovery(notices).recover_all()
    assert notices == [settled_notice(Outcome.ROLLED_BACK, scenario.folder)]


class SilentImporter:
    """Imports nothing, as beets does when it skips an album."""

    def import_album(
        self, request: ImportRequest, observe: Callable[[ImportEvent], None]
    ) -> None:
        del request, observe


@pytest.mark.parametrize("backend", BACKENDS)
@pytest.mark.parametrize("tags", [True, False])
def test_an_album_unlike_its_plan_is_rolled_back(
    *, tags: bool, scenario: Scenario
) -> None:
    importer = (
        SilentImporter()
        if tags
        else ScriptedImporter(
            scenario.writer, scenario.library.directory, write_tags=False
        )
    )
    transaction = scenario.transaction([], FaultAt(None), importer=importer)
    with pytest.raises(ImportVerificationError):
        _ = transaction.run(scenario.plan(), FIELDS)
    assert (scenario.state(), scenario.plan_and_journals()) == (BEFORE, (True, []))


def test_recovery_leaves_an_album_that_differs_from_the_journal(
    tmp_path: Path, resources: ExitStack
) -> None:
    scenario = Scenario.fake(tmp_path, resources)
    with pytest.raises(SimulatedCrash):
        _ = scenario.transaction([], FaultAt(4)).run(scenario.plan(), FIELDS)
    library = scenario.library
    library.set_fields(1, {"mb_albumid": "rel-other"})
    notices: list[str] = []
    _ = scenario.recovery(notices).recover_all()
    journal = scenario.journals.directory / "plan-1.jsonl"
    assert (notices, [album.id for album in library.albums()]) == (
        [
            f"left album 1 in the library; it differs from {journal}",
            settled_notice(Outcome.ROLLED_BACK, scenario.folder),
        ],
        [1],
    )


def test_a_journal_without_a_begin_record_is_removed(
    tmp_path: Path, resources: ExitStack
) -> None:
    scenario = Scenario.fake(tmp_path, resources)
    scenario.journals.directory.mkdir(parents=True)
    _ = (scenario.journals.directory / "plan-1.jsonl").write_bytes(b'{"kind": "beg')
    assert (scenario.recovery([]).recover_all(), scenario.plan_and_journals()) == (
        [],
        (False, []),
    )


# Retiring the old album adds old_removed, old_moving, and old_moved; a move to
# another filesystem adds old_copied between the last two.
REPLACE_STEPS = {"same": 3, "other": 4}
REPLACEMENT_CRASHES = [
    (filesystem, checkpoint)
    for filesystem, steps in REPLACE_STEPS.items()
    for checkpoint in range(1, CHECKPOINTS + steps)
]
OLD_IN_PLACE = ["downloads/album/01.flac", "music/Old/B/01.flac"]
OLD_REPLACED = ["replaced/Old/B/01.flac"]


def _old_album(scenario: Scenario) -> Replacement:
    folder = scenario.library.directory / "Old/B"
    folder.mkdir(parents=True)
    track = folder / "01.flac"
    _ = track.write_bytes(b"old")
    request = ImportRequest(folder, "rel-old", {}, None)
    album_id, _ = scenario.writer.add_album(request, [("Old", track)])
    return Replacement(album_id=album_id, folder=folder)


def _replaced_state(scenario: Scenario) -> tuple[list[str], list[str]]:
    # The albums by release, and where each file named 01.flac is.
    return (
        [album.mb_albumid for album in scenario.library.albums()],
        sorted(
            str(p.relative_to(scenario.root)) for p in scenario.root.rglob("01.flac")
        ),
    )


def _replaced_elsewhere(monkeypatch: pytest.MonkeyPatch, scenario: Scenario) -> None:
    # rename(2) fails with EXDEV when its target is on another filesystem.
    replaced = scenario.root / "replaced"
    rename = Path.rename

    def across(path: Path, target: str | os.PathLike[str]) -> Path:
        if Path(target).is_relative_to(replaced):
            raise OSError(errno.EXDEV, os.strerror(errno.EXDEV))
        return rename(path, target)

    monkeypatch.setattr(Path, "rename", across)


class FilesystemFullError(OSError):
    """ENOSPC, which OSError raises as no subclass of its own."""


def _full_filesystem(monkeypatch: pytest.MonkeyPatch) -> None:
    # As on a full tmpfs: the copy writes part of the folder, then fails.
    def copytree(source: Path, target: Path, **_options: object) -> Path:
        target.mkdir(parents=True)
        _ = (target / "01.flac").write_bytes((source / "01.flac").read_bytes()[:1])
        raise FilesystemFullError(errno.ENOSPC, os.strerror(errno.ENOSPC))

    monkeypatch.setattr(shutil, "copytree", copytree)


@pytest.mark.parametrize("backend", BACKENDS)
@pytest.mark.parametrize(("filesystem", "checkpoint"), REPLACEMENT_CRASHES)
def test_recovery_of_a_replacement_at_each_checkpoint(
    filesystem: str,
    checkpoint: int,
    scenario: Scenario,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if filesystem == "other":
        _replaced_elsewhere(monkeypatch, scenario)
    old = _old_album(scenario)
    plan = replace(scenario.plan(), replacement=old)
    with pytest.raises(SimulatedCrash):
        _ = scenario.transaction([], FaultAt(checkpoint)).run(plan, FIELDS, old)
    _ = scenario.recovery([]).recover_all()
    rolled_back = checkpoint <= COMMIT
    assert _replaced_state(scenario) == (
        (["rel-old"], OLD_IN_PLACE) if rolled_back else (["rel-1"], OLD_REPLACED)
    )


def test_a_failed_copy_keeps_the_old_folder_until_recovery_moves_it(
    tmp_path: Path, resources: ExitStack, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenario = Scenario.fake(tmp_path, resources)
    _replaced_elsewhere(monkeypatch, scenario)
    old = _old_album(scenario)
    plan = replace(scenario.plan(), replacement=old)
    with monkeypatch.context() as full:
        _full_filesystem(full)
        with pytest.raises(FilesystemFullError):
            _ = scenario.transaction([], FaultAt(None)).run(plan, FIELDS, old)
        failed = (
            _replaced_state(scenario),
            (old.folder / "01.flac").read_bytes(),
            len(scenario.plan_and_journals()[1]),
        )
    _ = scenario.recovery([]).recover_all()
    assert (failed, _replaced_state(scenario)) == (
        ((["rel-1"], OLD_IN_PLACE), b"old", 1),
        (["rel-1"], OLD_REPLACED),
    )


# The strip of 01.flac adds strip_started and strip_replaced before the commit.
STRIP_CHECKPOINTS = CHECKPOINTS + 2
STRIP_COMMIT = COMMIT + 2


@dataclass
class CrashingRunner:
    """Answers each command as ``PipedRunner`` does; flac -t crashes the process."""

    runner: PipedRunner

    def stream[T](
        self,
        argv: Sequence[str],
        consume: Callable[[BinaryIO], T],
        *,
        stdin: FileSlice | None = None,
    ) -> StreamedCommand[T]:
        if "-t" in argv:
            raise SimulatedCrash
        return self.runner.stream(argv, consume, stdin=stdin)


def _tagged_flac(scenario: Scenario) -> tuple[bytes, bytes]:
    path = scenario.folder / "01.flac"
    write_flac(path, {"TITLE": "One"}, md5=bytes(range(16)))
    stream = path.read_bytes()
    _ = path.write_bytes(stream + id3v1())
    return stream, path.read_bytes()


def _stripper(scenario: Scenario, runner: CommandRunner) -> FlacStripper:
    return flac_stripper(runner, fake_tools(scenario.root / "bin", list(Tool)))


def _strip_states(stream: bytes, source: bytes) -> tuple[Snapshot, Snapshot]:
    before = {**DOWNLOADS, "downloads/album/01.flac": source}
    rows, files = COMPLETED
    completed = {**files, f"{ALBUM}/01 One.flac": stream + TAGGED}
    return ([], before), (rows, completed)


@pytest.mark.parametrize("backend", BACKENDS)
@pytest.mark.parametrize("checkpoint", [*range(STRIP_CHECKPOINTS), None])
def test_a_crash_at_each_checkpoint_of_a_strip_leaves_no_partial_file(
    checkpoint: int | None, scenario: Scenario
) -> None:
    stream, source = _tagged_flac(scenario)
    before, completed = _strip_states(stream, source)
    plan = scenario.plan()
    runner = PipedRunner([(("*/flac", "-t"), Recording()), *version_recordings()])
    fault = FaultAt(checkpoint)
    transaction = scenario.transaction([], fault, stripper=_stripper(scenario, runner))
    if checkpoint is None:
        _ = transaction.run(plan, FIELDS)
    else:
        with pytest.raises(SimulatedCrash):
            _ = transaction.run(plan, FIELDS)
    _ = scenario.recovery([]).recover_all()
    rolled_back = checkpoint is not None and checkpoint <= STRIP_COMMIT
    assert (fault.reached, scenario.state(), scenario.plan_and_journals()) == (
        STRIP_CHECKPOINTS if checkpoint is None else checkpoint + 1,
        before if rolled_back else completed,
        (rolled_back, []),
    )


@pytest.mark.parametrize("backend", BACKENDS)
def test_a_crash_while_the_copy_is_verified_leaves_no_copy(
    scenario: Scenario,
) -> None:
    stream, source = _tagged_flac(scenario)
    before, _ = _strip_states(stream, source)
    plan = scenario.plan()
    runner = CrashingRunner(PipedRunner(version_recordings()))
    transaction = scenario.transaction(
        [], FaultAt(None), stripper=_stripper(scenario, runner)
    )
    with pytest.raises(SimulatedCrash):
        _ = transaction.run(plan, FIELDS)
    _ = scenario.recovery([]).recover_all()
    assert (scenario.state(), scenario.plan_and_journals()) == (before, (True, []))


@pytest.mark.parametrize("backend", BACKENDS)
def test_a_copy_that_fails_its_test_keeps_the_file_and_is_reported(
    scenario: Scenario,
) -> None:
    _, source = _tagged_flac(scenario)
    plan = scenario.plan()
    failing = Recording(returncode=1)
    runner = PipedRunner([(("*/flac", "-t"), failing), *version_recordings()])
    notices: list[str] = []
    stripper = _stripper(scenario, runner)
    _ = scenario.transaction(notices, FaultAt(None), stripper=stripper).run(
        plan, FIELDS
    )
    _, files = scenario.state()
    path = scenario.root / ALBUM / "01 One.flac"
    assert (notices, files[f"{ALBUM}/01 One.flac"], len(files)) == (
        [f"kept ID3v1 in {path}: flac -t reports an error in the copy"],
        source + TAGGED,
        len(COMPLETED[1]),
    )
