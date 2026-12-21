import time
from dataclasses import replace
from typing import TYPE_CHECKING

import pytest
from beets import __version__ as beets_version
from music_manager_runtime.dependencies import inspect_programs
from music_manager_runtime.lock import Flock
from music_manager_runtime.testing import RecordedRunner, Recording, fake_tools

from beets_manager.actions.doctor.probes import (
    BeetsCompatibilityProbe,
    ClamdProbe,
    DirectoriesProbe,
    DoctorServices,
    JournalsProbe,
    LockProbe,
    PassingRun,
    Probe,
    ShareDriftProbe,
    SignaturesProbe,
    Status,
    ToolVersionsProbe,
    doctor_programs,
    passing_runs,
)
from beets_manager.actions.share.rules import ArtistRule
from beets_manager.common.dirs import BeetsManagerDirs
from beets_manager.common.tools import Tool
from beets_manager.core.checks.analyzers import old_signatures_notice
from beets_manager.core.config.model import LinkKind
from tests.actions.share.scenario import Scenario
from tests.settings import isolated_settings

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from beets_manager.actions.share.service import ShareService

ALL_TOOLS = frozenset(Tool)
INTERRUPTED = "an interrupted import; beets-manager import settles it"
NOW = time.mktime(time.strptime("Sun Nov 29 12:00:00 2026", "%a %b %d %H:%M:%S %Y"))
TESTED = (
    PassingRun(
        system="test",
        date="2026-11-29",
        versions={"ffmpeg": "ffmpeg version 8.0", "clamscan": "ClamAV 1.5.4"},
    ),
)
VERSIONS = [
    (("*/ffmpeg", "-version"), Recording(stdout=b"ffmpeg version 8.0\nbuilt\n")),
    (("*/ffprobe", "-version"), Recording(stdout=b"ffprobe version 8.0\n")),
    (("*/flac", "--version"), Recording(stdout=b"flac 1.5.0\n")),
    (("*/file", "--version"), Recording(stdout=b"file-5.46\n")),
    (
        ("*/beet", "version"),
        Recording(stdout=f"beets version {beets_version}".encode()),
    ),
    (
        ("*/clam*scan", "--version"),
        Recording(stdout=b"ClamAV 1.5.4/28194/Tue Nov 24 22:26:59 2026\n"),
    ),
]


def _services(
    tmp_path: Path,
    recordings: list[tuple[tuple[str, ...], Recording]] | None = None,
    tools: frozenset[Tool] = ALL_TOOLS,
    share: Callable[[str], ShareService] | None = None,
    *config: str,
) -> DoctorServices:
    state = tmp_path / "state"
    scenario = Scenario(tmp_path)
    runner = RecordedRunner([*(recordings or []), *VERSIONS])
    search_path = fake_tools(tmp_path / "bin", tools)
    return DoctorServices(
        settings=isolated_settings(tmp_path, *config),
        dirs=BeetsManagerDirs(state, state, state, state, state),
        runner=runner,
        programs=inspect_programs(doctor_programs(), runner, search_path),
        tested=TESTED,
        share=share or (lambda _target: scenario.service()),
        clock=lambda: NOW,
    )


def _results(probe: Probe, services: DoctorServices) -> list[str]:
    return [result.render() for result in probe.run(services)]


def test_versions_are_compared_with_the_tested_ones(tmp_path: Path) -> None:
    services = _services(tmp_path, tools=frozenset(Tool) - {Tool.FLAC, Tool.CLAMDSCAN})
    beets = next(ToolVersionsProbe().run(services))
    assert (beets.status, _results(ToolVersionsProbe(), services)[1:]) == (
        Status.WARNING,
        [
            "ok       ffmpeg: ffmpeg version 8.0",
            "warning  ffprobe: ffprobe version 8.0, untested (tested: none)",
            "failure  flac: not installed",
            "warning  file: file-5.46, untested (tested: none)",
            "ok       clamscan: ClamAV 1.5.4",
            "warning  clamdscan: not installed",
        ],
    )


def test_version_probes_read_the_version_lines_of_the_dependency_report(
    tmp_path: Path,
) -> None:
    services = _services(tmp_path, tools=frozenset({Tool.FFMPEG, Tool.CLAMSCAN}))
    # The runner answers no command, so running a version option again raises.
    silent = replace(services, runner=RecordedRunner([]))
    assert (
        _results(ToolVersionsProbe(), silent)[1:],
        _results(SignaturesProbe(), silent),
    ) == (
        [
            "ok       ffmpeg: ffmpeg version 8.0",
            "failure  ffprobe: not installed",
            "failure  flac: not installed",
            "failure  file: not installed",
            "ok       clamscan: ClamAV 1.5.4",
            "warning  clamdscan: not installed",
        ],
        [f"warning  signatures: {old_signatures_notice(4)}"],
    )


@pytest.mark.parametrize(
    ("tools", "beet", "expected"),
    [
        (frozenset[Tool](), Recording(), Status.OK),
        (
            ALL_TOOLS,
            Recording(stdout=f"beets version {beets_version}".encode()),
            Status.OK,
        ),
        (
            ALL_TOOLS,
            Recording(stdout=f"beets version {beets_version}.post1".encode()),
            Status.WARNING,
        ),
        (ALL_TOOLS, Recording(stdout=b"beets version 99.0\n"), Status.FAILURE),
        (ALL_TOOLS, Recording(returncode=1), Status.FAILURE),
    ],
)
def test_beets_compatibility(
    tmp_path: Path, tools: frozenset[Tool], beet: Recording, expected: Status
) -> None:
    recordings = [(("*/beet", "version"), beet)]
    services = _services(tmp_path, recordings, tools)
    statuses = [result.status for result in BeetsCompatibilityProbe().run(services)]
    assert statuses == [expected]


@pytest.mark.parametrize(
    ("tools", "ping", "expected"),
    [
        (frozenset(Tool), 0, ["ok       clamd: clamd answers"]),
        (
            frozenset(Tool),
            2,
            ["warning  clamd: clamd does not answer; checks use clamscan"],
        ),
        (
            frozenset({Tool.CLAMSCAN}),
            0,
            ["warning  clamd: clamd does not answer; checks use clamscan"],
        ),
    ],
)
def test_clamd(
    tmp_path: Path, tools: frozenset[Tool], ping: int, expected: list[str]
) -> None:
    recordings = [(("*/clamdscan", "--ping"), Recording(returncode=ping))]
    assert _results(ClamdProbe(), _services(tmp_path, recordings, tools)) == expected


@pytest.mark.parametrize(
    ("date", "expected"),
    [
        ("Fri Nov 27 12:00:00 2026", ["ok       signatures: 2 days old"]),
        (
            "Tue Nov 17 12:00:00 2026",
            [f"warning  signatures: {old_signatures_notice(12)}"],
        ),
        ("", ["warning  signatures: no date in 'ClamAV 1.5.4/28194/'"]),
    ],
)
def test_signature_age(tmp_path: Path, date: str, expected: list[str]) -> None:
    line = f"ClamAV 1.5.4/28194/{date}\n".encode()
    recordings = [(("*/clamscan", "--version"), Recording(stdout=line))]
    assert _results(SignaturesProbe(), _services(tmp_path, recordings)) == expected


def test_signatures_without_clamscan_report_nothing(tmp_path: Path) -> None:
    services = _services(tmp_path, tools=frozenset())
    assert _results(SignaturesProbe(), services) == []


def test_missing_directories(tmp_path: Path) -> None:
    services = _services(tmp_path)
    first = _results(DirectoriesProbe(), services)
    (tmp_path / "share").mkdir()
    second = _results(DirectoriesProbe(), services)
    assert (first, second) == (
        [
            (
                "warning  directories: missing:"
                f" share.targets.soulseek.root {tmp_path / 'share'}"
            )
        ],
        ["ok       directories: every configured folder exists"],
    )


def test_a_held_lock_is_reported(tmp_path: Path) -> None:
    services = _services(tmp_path)
    free = _results(LockProbe(), services)
    with Flock(services.dirs.lock_file, shared=False):
        held = _results(LockProbe(), services)
    lock = services.dirs.lock_file
    assert (free, held) == (
        [f"ok       lock: {lock} is free"],
        [f"warning  lock: another beets-manager process holds {lock}"],
    )


def test_pending_journals_are_reported(tmp_path: Path) -> None:
    services = _services(tmp_path)
    before = _results(JournalsProbe(), services)
    journal = services.dirs.journals / "plan-1.jsonl"
    journal.parent.mkdir(parents=True)
    _ = journal.write_text("{}\n")
    assert (before, _results(JournalsProbe(), services)) == (
        ["ok       journals: no interrupted import"],
        [f"warning  journals: {journal}: {INTERRUPTED}"],
    )


def test_share_drift_is_reported_for_each_target(tmp_path: Path) -> None:
    scenarios = {
        "soulseek": Scenario(tmp_path / "soulseek"),
        "mirror": Scenario(tmp_path / "mirror", LinkKind.HARDLINK),
    }
    mirror = f'share.targets.mirror = {{ links = "hardlink", root = "{tmp_path}" }}'
    services = _services(
        tmp_path, None, ALL_TOOLS, lambda target: scenarios[target].service(), mirror
    )
    without_rules = _results(ShareDriftProbe(), services)
    scenarios["mirror"].service().store.add(ArtistRule(artist="Flagged"))
    drifted = _results(ShareDriftProbe(), services)
    _ = scenarios["soulseek"].service().store.path.write_text("rule = [")
    broken = [result.status for result in ShareDriftProbe().run(services)]
    assert (without_rules, drifted, broken) == (
        [
            "ok       share: soulseek: no share rules",
            "ok       share: mirror: no share rules",
        ],
        [
            "ok       share: soulseek: no share rules",
            (
                "warning  share: mirror: 1 link changes pending;"
                " run beets-manager share sync mirror"
            ),
        ],
        [Status.FAILURE, Status.WARNING],
    )


def test_the_packaged_tested_versions_load() -> None:
    assert all(run.versions for run in passing_runs())
