import signal
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from music_manager_runtime.scan import PathPatterns
from music_manager_runtime.signals import ShutdownController

from beets_manager.core.checks.checks import (
    CHECK_TYPES,
    Finding,
    Severity,
    TranscodeCheck,
)
from beets_manager.core.checks.details import LowpassCutoff
from beets_manager.core.discs.evidence import Unanswered
from beets_manager.core.discs.verification import Answers, DiscCheck, DiscVerifier
from beets_manager.core.plan.component import Component, Store
from beets_manager.core.plan.components.checks import (
    CheckComponent,
    FileFinding,
    Inspection,
)
from beets_manager.core.plan.components.discs import (
    DiscVerifiedTranscodes,
    TranscodeResult,
)
from beets_manager.core.plan.plan import NotRun, Plan
from beets_manager.core.plan.runner import ComponentRunner
from beets_manager.core.plan.store import ResultStore
from beets_manager.core.releases.release import ReleaseScanner
from tests.core.discs.fakes import (
    CONFIRMING_CTDB,
    CONFIRMING_EVIDENCE,
    RIP_TRACKS,
    FakeDecoder,
    FakeDiscDatabases,
)
from tests.core.plan.fakes import FakeChecker, release

if TYPE_CHECKING:
    from collections.abc import Sequence

    from beets_manager.core.checks.checks import Check
    from beets_manager.core.plan.plan import State
    from beets_manager.core.releases.release import Release

SCANNER = ReleaseScanner(PathPatterns(()), frozenset({"flac"}))
CUTOFF = LowpassCutoff(drop_db=39, edge_hz=16000)


AUDIO = ("01.flac", "02.flac")


@dataclass
class Run:
    """Plans releases with the transcode check verified by fake disc databases.

    ``checks`` are the checks that the plan runs.
    """

    cache: Path
    databases: FakeDiscDatabases = field(default_factory=FakeDiscDatabases)
    shutdown: ShutdownController = field(
        default_factory=lambda: ShutdownController(list[str]().append)
    )
    checks: Sequence[type[Check]] = CHECK_TYPES

    def plan(self, checker: FakeChecker, rip: Release) -> State:
        inspection = Inspection(
            lambda: checker, SCANNER, lambda _: None, lambda _: None, 0
        )
        pcm = {
            rip.path / name: track
            for name, track in zip(AUDIO, RIP_TRACKS, strict=True)
        }
        verifier = DiscVerifier(
            lambda: FakeDecoder(pcm), self.databases, frozenset({"flac"})
        )
        components: list[Component] = [
            DiscVerifiedTranscodes(component, verifier, self.shutdown, lambda _: None)
            if check is TranscodeCheck
            else component
            for check in self.checks
            if (component := CheckComponent(check, "s", inspection))
        ]
        stores = {Store.CHECKS: ResultStore(self.cache)}
        runner = ComponentRunner(components, stores, self.shutdown)
        (planned,) = runner.run([rip])
        assert isinstance(planned, Plan)
        return planned.states[TranscodeCheck.name]


def _cutoffs(rip: Release) -> FakeChecker:
    return FakeChecker(
        [Finding(rip.path / name, TranscodeCheck.name, CUTOFF) for name in AUDIO]
    )


def _findings(severity: Severity) -> tuple[FileFinding, ...]:
    return tuple(
        FileFinding(path=Path(name), detail=CUTOFF, severity=severity, key="")
        for name in AUDIO
    )


def test_a_verified_rip_passes_with_its_cutoffs_overridden(tmp_path: Path) -> None:
    rip = release(tmp_path / "rip", *AUDIO)
    run = Run(tmp_path / "cache", FakeDiscDatabases(ctdb_entries=CONFIRMING_CTDB))
    assert run.plan(_cutoffs(rip), rip) == TranscodeResult.model_validate(
        {
            "status": "pass",
            "findings": _findings(Severity.OVERRIDDEN),
            "discs": (
                DiscCheck(folder=Path(), verified=True, evidence=CONFIRMING_EVIDENCE),
            ),
        }
    )


def test_a_rerun_reads_the_verdict_from_the_cache(tmp_path: Path) -> None:
    rip = release(tmp_path / "rip", *AUDIO)
    run = Run(tmp_path / "cache", FakeDiscDatabases(ctdb_entries=CONFIRMING_CTDB))
    first = run.plan(_cutoffs(rip), rip)
    asked = list(run.databases.asked)
    assert (run.plan(_cutoffs(rip), rip), run.databases.asked) == (first, asked)


def test_a_verdict_without_an_answer_is_asked_again(tmp_path: Path) -> None:
    rip = release(tmp_path / "rip", *AUDIO)
    down = FakeDiscDatabases(down=frozenset({"ctdb", "accuraterip"}))
    run = Run(tmp_path / "cache", down)
    first = run.plan(_cutoffs(rip), rip)
    _ = run.plan(_cutoffs(rip), rip)
    evidence = Answers(
        ctdb=Unanswered(message="CTDB did not answer: timed out"),
        accuraterip=Unanswered(message="AccurateRip did not answer: timed out"),
    )
    assert (first, len(down.asked)) == (
        TranscodeResult.model_validate(
            {
                "status": "fail",
                "findings": _findings(Severity.FAILURE),
                "discs": (DiscCheck(folder=Path(), verified=False, evidence=evidence),),
            }
        ),
        4,
    )


def test_a_release_that_passes_asks_no_database(tmp_path: Path) -> None:
    rip = release(tmp_path / "rip", *AUDIO)
    run = Run(tmp_path / "cache")
    assert (run.plan(FakeChecker(), rip), run.databases.asked) == (
        TranscodeResult.model_validate({"status": "pass"}),
        [],
    )


def test_a_signal_during_the_check_stops_the_verifications(tmp_path: Path) -> None:
    rip = release(tmp_path / "rip", *AUDIO)
    run = Run(tmp_path / "cache", checks=(TranscodeCheck,))
    checker = _cutoffs(rip)
    checker.meanwhile = lambda: run.shutdown.receive(signal.SIGINT)
    assert (run.plan(checker, rip), run.databases.asked) == (NotRun(), [])
