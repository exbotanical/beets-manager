from typing import TYPE_CHECKING

import pytest
from music_manager_runtime.errors import MissingToolError
from music_manager_runtime.scan import PathPatterns

from beets_manager.cli.codes import ExitCode
from beets_manager.cli.commands.audit import AUDIT_CHECKS, audit
from beets_manager.cli.commands.check import check
from beets_manager.cli.commands.doctor import doctor
from beets_manager.cli.engines import run_checks
from beets_manager.errors import BeetsVersionError
from beets_manager.tools import Tool
from tests.cli.harness import Harness
from tests.fakes import Recording

if TYPE_CHECKING:
    from collections.abc import Callable, Collection
    from pathlib import Path

    from beets_manager.cli.context import AppContext
    from tests.beets_env import BeetsEnv
    from tests.cli.harness import Recordings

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
    except (BeetsVersionError, MissingToolError) as error:
        return type(error)


@pytest.mark.parametrize(
    ("checks", "installed", "expected"),
    [
        ({"content"}, {Tool.FILE}, ExitCode.OK),
        (
            {"content"},
            {Tool.FFMPEG, Tool.FFPROBE, Tool.FLAC, Tool.CLAMSCAN},
            MissingToolError,
        ),
        (AUDIT_CHECKS, {Tool.FFMPEG, Tool.FFPROBE, Tool.FLAC}, ExitCode.OK),
        ({"malware"}, {Tool.CLAMSCAN}, ExitCode.OK),
        ({"malware"}, {Tool.FILE, Tool.CLAMDSCAN}, MissingToolError),
        (None, {Tool.FILE}, MissingToolError),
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
        ("audit", BeetsVersionError),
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
