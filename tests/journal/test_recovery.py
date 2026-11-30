from typing import TYPE_CHECKING

import pytest

from beets_manager.importing.transaction import Outcome
from beets_manager.runtime.errors import AbortedError, ImportVerificationError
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

    from beets_manager.library.backend import ImportEvent, ImportRequest
    from tests.beets_env import BeetsEnv
    from tests.journal.scenario import Snapshot

# begin, snapshot, 2 copied, 2 written, art, imported, commit, then the journal's
# deletion; album_added is written inside a database transaction, without one.
CHECKPOINTS = 10
COMMIT = 8
BACKENDS = ["fake", "beets"]
ALBUM = "music/music_archive/A/B"
DOWNLOADS = {
    "downloads/album/01.flac": b"one",
    "downloads/album/02.flac": b"two",
    "downloads/album/cover.jpg": b"jpeg",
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
        f"{ALBUM}/cover.jpg": b"jpeg",
        **DOWNLOADS,
        "downloads/album/untitled.flac": b"x",
    },
)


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
    ) == ("rel-1", CHECKPOINTS, COMPLETED, (False, []))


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
