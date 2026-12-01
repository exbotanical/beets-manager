from typing import TYPE_CHECKING

import pytest
from music_manager_runtime.errors import AbortedError, JournalError
from music_manager_runtime.transaction import Outcome

from beets_manager.errors import ImportVerificationError
from beets_manager.importing.plan import Replacement
from beets_manager.library.backend import ImportRequest
from tests.journal.scenario import (
    FIELDS,
    FaultAt,
    Scenario,
    ScriptedImporter,
    SimulatedCrash,
)

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from beets_manager.library.backend import ImportEvent
    from tests.beets_env import BeetsEnv
    from tests.journal.scenario import Snapshot

# begin, one image renamed, snapshot, 2 copied, 2 written, art, imported, commit;
# then 3 sources deleted, 2 images moving, the folder removed, and the journal's
# deletion. album_added is written inside a database transaction, without one.
CHECKPOINTS = 17
COMMIT = 9
BACKENDS = ["fake", "beets"]
ALBUM = "music/music_archive/A/B"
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
            "True",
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
    "  image: back.png",
    "  image: inlay.jpg",
    "  deleted: untitled",
    "  deleted: untitled.txt",
]


def _scenario(backend: str, tmp_path: Path, beets_env: BeetsEnv) -> Scenario:
    if backend == "fake":
        return Scenario.fake(tmp_path / "fake")
    return Scenario.beets(tmp_path, beets_env)


@pytest.mark.parametrize("backend", BACKENDS)
def test_an_uninterrupted_import_completes(
    backend: str, tmp_path: Path, beets_env: BeetsEnv
) -> None:
    scenario = _scenario(backend, tmp_path, beets_env)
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
    backend: str, checkpoint: int, tmp_path: Path, beets_env: BeetsEnv
) -> None:
    scenario = _scenario(backend, tmp_path, beets_env)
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
        [f"{outcome} {scenario.folder}" for outcome in outcomes],
        BEFORE if rolled_back else COMPLETED,
        (rolled_back, []),
    )


@pytest.mark.parametrize("backend", BACKENDS)
@pytest.mark.parametrize("checkpoint", range(COMMIT + 1))
def test_a_second_signal_rolls_back_in_process(
    backend: str, checkpoint: int, tmp_path: Path, beets_env: BeetsEnv
) -> None:
    scenario = _scenario(backend, tmp_path, beets_env)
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
    backend: str,
    checkpoint: int,
    existing: list[str],
    tmp_path: Path,
    beets_env: BeetsEnv,
) -> None:
    scenario = _scenario(backend, tmp_path, beets_env)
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
    checkpoint: int, tmp_path: Path
) -> None:
    scenario = Scenario.fake(tmp_path)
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


def test_each_album_is_reported_as_it_settles(tmp_path: Path) -> None:
    scenario = Scenario.fake(tmp_path)
    with pytest.raises(SimulatedCrash):
        _ = scenario.transaction([], FaultAt(3)).run(scenario.plan(), FIELDS)
    # The journal after plan-1's cannot be read, so recovery stops at it.
    _ = (scenario.journals.directory / "plan-2.jsonl").write_bytes(b"torn\n{}\n")
    notices: list[str] = []
    with pytest.raises(JournalError):
        _ = scenario.recovery(notices).recover_all()
    assert notices == [f"{Outcome.ROLLED_BACK} {scenario.folder}"]


class SilentImporter:
    """Imports nothing, as beets does when it skips an album."""

    def import_album(
        self, request: ImportRequest, observe: Callable[[ImportEvent], None]
    ) -> None:
        del request, observe


@pytest.mark.parametrize("backend", BACKENDS)
@pytest.mark.parametrize("tags", [True, False])
def test_an_album_unlike_its_plan_is_rolled_back(
    backend: str, *, tags: bool, tmp_path: Path, beets_env: BeetsEnv
) -> None:
    scenario = _scenario(backend, tmp_path, beets_env)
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
    tmp_path: Path,
) -> None:
    scenario = Scenario.fake(tmp_path)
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
            f"rolled back {scenario.folder}",
        ],
        [1],
    )


def test_a_journal_without_a_begin_record_is_removed(tmp_path: Path) -> None:
    scenario = Scenario.fake(tmp_path)
    scenario.journals.directory.mkdir(parents=True)
    _ = (scenario.journals.directory / "plan-1.jsonl").write_bytes(b'{"kind": "beg')
    assert (scenario.recovery([]).recover_all(), scenario.plan_and_journals()) == (
        [],
        (False, []),
    )


# Retiring the old album adds old_removed, old_moving, old_moved, and logged.
REPLACE_STEPS = 4


def _old_album(scenario: Scenario) -> Replacement:
    folder = scenario.library.directory / "Old/B"
    folder.mkdir(parents=True)
    track = folder / "01.flac"
    _ = track.write_bytes(b"old")
    request = ImportRequest(folder, "rel-old", {}, None)
    album_id, _ = scenario.writer.add_album(request, [("Old", track)])
    return Replacement(album_id=album_id, folder=folder)


def _replaced_state(scenario: Scenario) -> tuple[list[str], list[str], int]:
    # The albums by release, where each file named 01.flac is, and the log lines.
    log = scenario.root / "replaced.log"
    return (
        [album.mb_albumid for album in scenario.library.albums()],
        sorted(
            str(p.relative_to(scenario.root)) for p in scenario.root.rglob("01.flac")
        ),
        len(log.read_text().splitlines()) if log.exists() else 0,
    )


@pytest.mark.parametrize("backend", BACKENDS)
@pytest.mark.parametrize("checkpoint", range(1, CHECKPOINTS + REPLACE_STEPS))
def test_recovery_of_a_replacement_at_each_checkpoint(
    backend: str, checkpoint: int, tmp_path: Path, beets_env: BeetsEnv
) -> None:
    scenario = _scenario(backend, tmp_path, beets_env)
    old = _old_album(scenario)
    plan = scenario.plan().model_copy(update={"replacement": old})
    scenario.plans.save(plan)
    with pytest.raises(SimulatedCrash):
        _ = scenario.transaction([], FaultAt(checkpoint)).run(plan, FIELDS, old)
    _ = scenario.recovery([]).recover_all()
    rolled_back = checkpoint <= COMMIT
    assert _replaced_state(scenario) == (
        (["rel-old"], ["downloads/album/01.flac", "music/Old/B/01.flac"], 0)
        if rolled_back
        else (["rel-1"], ["replaced/Old/B/01.flac"], 1)
    )
