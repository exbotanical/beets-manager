from typing import TYPE_CHECKING

import pytest
from music_manager_runtime.errors import DependencyError
from music_manager_runtime.scan import PathPatterns
from music_manager_runtime.testing import Recording

from beets_manager.common.tools import Tool
from beets_manager.interfaces.cli.commands.audit import AUDIT_CHECKS, audit
from beets_manager.interfaces.cli.commands.check import check
from beets_manager.interfaces.cli.commands.doctor import doctor
from beets_manager.workflows.codes import ExitCode
from beets_manager.workflows.engines import run_checks
from tests.interfaces.cli.harness import Harness

if TYPE_CHECKING:
    from collections.abc import Callable, Collection
    from pathlib import Path

    from beets_manager.workflows.context import AppContext
    from tests.beets_env import BeetsEnv
    from tests.interfaces.cli.harness import Recordings

type Command = Callable[[AppContext, Path], ExitCode]

UNSUPPORTED_BEET = [
    (("*/beet", "version"), Recording(stdout=b"beets version 99.0\n")),
    (("*/clamdscan", "--version"), Recording(stdout=b"ClamAV 1.5.4/1/no date\n")),
    (("*/clamdscan", "--ping"), Recording()),
]
COMMANDS: dict[str, Command] = {
    "check": lambda ctx, folder: check([folder], ctx=ctx),
    "audit": lambda ctx, _: audit(None, ctx=ctx),
    "doctor": lambda ctx, _: doctor(ctx=ctx),
}


def _checks(checks: Collection[str] | None) -> Command:
    def run(context: AppContext, folder: Path) -> ExitCode:
        report = run_checks(context, [folder], PathPatterns(()), checks)
        return ExitCode.FAILURE if report.failures else ExitCode.OK

    return run


def _outcome(
    harness: Harness, command: Command, folder: Path, recordings: Recordings = ()
) -> ExitCode | type[Exception]:
    try:
        return harness.run(lambda ctx: command(ctx, folder), recordings)
    except DependencyError as error:
        return type(error)


@pytest.mark.parametrize(
    ("checks", "installed", "expected"),
    [
        ({"content"}, {Tool.FILE}, ExitCode.OK),
        (
            {"content"},
            {Tool.FFMPEG, Tool.FFPROBE, Tool.FLAC, Tool.CLAMSCAN},
            DependencyError,
        ),
        (AUDIT_CHECKS, {Tool.FFMPEG, Tool.FFPROBE, Tool.FLAC}, ExitCode.OK),
        ({"malware"}, {Tool.CLAMSCAN}, ExitCode.OK),
        ({"malware"}, {Tool.FILE, Tool.CLAMDSCAN}, DependencyError),
        (None, {Tool.FILE}, DependencyError),
    ],
)
def test_checks_require_only_the_programs_they_run(
    tmp_path: Path,
    checks: Collection[str] | None,
    installed: set[Tool],
    expected: ExitCode | type[Exception],
) -> None:
    folder = tmp_path / "album"
    folder.mkdir()
    harness = Harness(tmp_path, tools=installed)
    assert _outcome(harness, _checks(checks), folder) == expected


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        ("check", ExitCode.OK),
        ("audit", DependencyError),
        ("doctor", ExitCode.FAILURE),
    ],
)
def test_only_commands_that_open_the_library_refuse_an_unsupported_beet(
    beets_env: BeetsEnv,
    tmp_path: Path,
    command: str,
    expected: ExitCode | type[Exception],
) -> None:
    folder = tmp_path / "album"
    folder.mkdir()
    harness = Harness(tmp_path, f'beets.config_dir = "{beets_env.root}"')
    outcome = _outcome(harness, COMMANDS[command], folder, UNSUPPORTED_BEET)
    assert outcome == expected
