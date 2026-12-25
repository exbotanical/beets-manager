import shutil
import sys
from typing import TYPE_CHECKING

import pytest
from music_manager_runtime.processes import ChildRegistry, SubprocessRunner, capture
from music_manager_runtime.scan import PathPatterns
from music_manager_runtime.signals import ShutdownController

from beets_manager.common.errors import ToolError
from beets_manager.core.checks.checks import CHECK_TYPES, Finding, Severity
from beets_manager.core.checks.details import (
    DamagedFrames,
    LowpassCutoff,
    Undecodable,
)
from beets_manager.core.plan.component import ChangedWhileChecked, Gone, Store
from beets_manager.core.plan.components.checks import (
    CheckComponent,
    CheckFailure,
    CheckResult,
    FileFinding,
    Inspection,
)
from beets_manager.core.plan.plan import NotRun, Plan, Skipped
from beets_manager.core.plan.runner import ComponentRunner
from beets_manager.core.plan.store import ResultStore
from beets_manager.core.releases.release import ReleaseScanner
from tests.core.plan.fakes import FakeChecker, release
from tests.transcodes import SHARE_CASES, SHARE_IDS, Verdict

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from beets_manager.core.releases.release import Release
    from tests.transcodes import ShareCase

SCANNER = ReleaseScanner(PathPatterns(()), frozenset({"flac"}))
PRINT_DIGEST = """
from beets_manager.core.config.loader import load_settings
from beets_manager.core.plan.components.checks import settings_digest
print(settings_digest(load_settings(None).check))
"""


def _plan(
    tmp_path: Path,
    checker: FakeChecker,
    releases: Sequence[Release],
    transcode_max_share: float = 0.1,
) -> list[Plan | Skipped]:
    inspection = Inspection(
        lambda: checker, SCANNER, lambda _: None, lambda _: None, transcode_max_share
    )
    components = [CheckComponent(check, "s", inspection) for check in CHECK_TYPES]
    stores = {Store.CHECKS: ResultStore(tmp_path / "cache")}
    shutdown = ShutdownController(list[str]().append)
    return list(ComponentRunner(components, stores, shutdown).run(releases))


def _name(planned: Plan | Skipped) -> str:
    return (planned.path if isinstance(planned, Skipped) else planned.release.path).name


def _state(planned: Plan | Skipped, name: str) -> object:
    if isinstance(planned, Skipped):
        return planned.reason
    state = planned.states[name]
    if isinstance(state, CheckResult):
        return (state.status.value, state.failure(), state.findings)
    return state


def test_the_settings_digest_is_the_same_in_each_process(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Each seed orders the members of a frozenset of strings differently.
    digests: set[bytes] = set()
    for seed in range(4):
        monkeypatch.setenv("PYTHONHASHSEED", str(seed))
        completed = capture(
            SubprocessRunner(ChildRegistry()), [sys.executable, "-c", PRINT_DIGEST]
        )
        digests.add(completed.stdout)
    assert len(digests) == 1


def test_each_check_is_a_component_with_its_own_findings(tmp_path: Path) -> None:
    one = release(tmp_path / "one", "01.flac", "02.flac", "03.flac")
    findings = [
        Finding(one.path / "01.flac", "decode", Undecodable()),
        Finding(one.path / "03.flac", "decode", DamagedFrames(count=51)),
        Finding(
            one.path / "02.flac", "decode", DamagedFrames(count=1), Severity.WARNING
        ),
    ]
    checker = FakeChecker(findings)
    (planned,) = _plan(tmp_path, checker, [one])
    kept = tuple(
        FileFinding(
            path=f.path.relative_to(one.path),
            detail=f.detail,
            severity=f.severity,
            key=f.key,
        )
        for f in findings
    )
    assert (
        checker.checked,
        _state(planned, "malware"),
        _state(planned, "decode"),
    ) == (
        [3],
        ("pass", None, ()),
        ("fail", CheckFailure(kept[0], 1), kept),
    )


def test_a_release_that_vanishes_during_the_checks_is_skipped_alone(
    tmp_path: Path,
) -> None:
    gone = release(tmp_path / "gone")
    kept = release(tmp_path / "kept")
    changed = release(tmp_path / "changed")

    def meanwhile() -> None:
        shutil.rmtree(gone.path)
        _ = (changed.path / "new.flac").write_text("new")

    planned = _plan(tmp_path, FakeChecker(meanwhile=meanwhile), [gone, kept, changed])
    assert {_name(p): _state(p, "malware") for p in planned} == {
        "gone": Gone(),
        "kept": ("pass", None, ()),
        "changed": ChangedWhileChecked(),
    }


@pytest.mark.parametrize("error", [OSError, ToolError])
def test_a_check_that_fails_on_a_vanished_release_runs_again_without_it(
    tmp_path: Path, error: type[Exception]
) -> None:
    gone = release(tmp_path / "gone")
    kept = release(tmp_path / "kept")
    checker = FakeChecker(
        meanwhile=lambda: shutil.rmtree(gone.path, ignore_errors=True), fail=error
    )
    planned = _plan(tmp_path, checker, [gone, kept])
    assert ({_name(p): _state(p, "malware") for p in planned}, checker.checked) == (
        {"gone": Gone(), "kept": ("pass", None, ())},
        [1],
    )


def test_a_check_that_fails_while_every_release_is_there_raises(
    tmp_path: Path,
) -> None:
    with pytest.raises(ToolError):
        _ = _plan(tmp_path, FakeChecker(fail=ToolError), [release(tmp_path / "one")])


def test_interrupted_checks_judge_nothing(tmp_path: Path) -> None:
    (planned,) = _plan(
        tmp_path, FakeChecker(interrupted=True), [release(tmp_path / "one")]
    )
    assert _state(planned, "malware") == NotRun()


TRANSCODE_STATES = {
    Verdict.PASSED: ("pass", set[Severity]()),
    Verdict.WARNED: ("pass", {Severity.WARNING}),
    Verdict.FAILED: ("fail", {Severity.FAILURE}),
}


@pytest.mark.parametrize("case", SHARE_CASES, ids=SHARE_IDS)
def test_a_release_passes_transcode_with_warnings_within_its_share_of_cutoffs(
    tmp_path: Path, case: ShareCase
) -> None:
    ratio, files, cutoffs, verdict = case
    names = [f"{number:03}.flac" for number in range(1, files + 1)]
    one = release(tmp_path / "one", *names, "cover.jpg")
    paths = [one.path / name for name in names]
    cutoff = LowpassCutoff(drop_db=89, edge_hz=17000)
    findings = [Finding(path, "transcode", cutoff) for path in paths]
    checker = FakeChecker(findings[:cutoffs], measured={"transcode": frozenset(paths)})
    (planned,) = _plan(tmp_path, checker, [one], ratio)
    state = planned.states["transcode"] if isinstance(planned, Plan) else None
    assert isinstance(state, CheckResult)
    severities = {finding.severity for finding in state.findings}
    assert (state.status.value, severities, len(state.findings)) == (
        *TRANSCODE_STATES[verdict],
        cutoffs,
    )
