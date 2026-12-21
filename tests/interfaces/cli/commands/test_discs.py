from typing import TYPE_CHECKING

import pytest

from beets_manager.interfaces.cli.commands.check import check
from beets_manager.interfaces.cli.commands.status import status
from beets_manager.workflows.codes import ExitCode
from tests.core.discs.fakes import (
    CONFIRMING_CTDB,
    CONFIRMING_DETAIL,
    VERIFYING,
    FakeDiscDatabases,
    cd_rip,
)
from tests.interfaces.cli.harness import Harness

if TYPE_CHECKING:
    from pathlib import Path

SKIPS = " (--skip-check skips it)"
ASKING = "asking AccurateRip and CTDB about the transcode failures of"


def _harness(tmp_path: Path, databases: FakeDiscDatabases) -> Harness:
    harness = Harness(tmp_path, VERIFYING)
    harness.disc_databases = databases
    return harness


@pytest.mark.parametrize(
    ("databases", "code", "lines"),
    [
        (
            FakeDiscDatabases(ctdb_entries=CONFIRMING_CTDB),
            ExitCode.OK,
            [
                "PASS {rip}",
                f"  discs         transcode failures verified: {CONFIRMING_DETAIL}",
            ],
        ),
        (
            FakeDiscDatabases(),
            ExitCode.FAILURE,
            [
                "FAIL {rip}",
                (
                    "  transcode     fail: 01.flac: 89 dB drop at 17 kHz, and 1 other"
                    f" file{SKIPS}"
                ),
                (
                    "  discs         transcode failures not verified: CTDB has no entry"
                    " of this TOC; AccurateRip has no entry"
                ),
            ],
        ),
    ],
    ids=["verified", "unverified"],
)
def test_check_prints_the_verdict_of_the_disc_databases(
    tmp_path: Path, databases: FakeDiscDatabases, code: ExitCode, lines: list[str]
) -> None:
    rip = tmp_path / "rip"
    harness = _harness(tmp_path, databases)
    exit_code = harness.run(lambda ctx: check([rip], ctx=ctx), cd_rip(rip))
    asking = f"beets-manager: {ASKING} {rip}"
    assert (exit_code, harness.output_lines(), asking in harness.notice_lines()) == (
        code,
        [line.format(rip=rip) for line in lines],
        True,
    )


def test_status_shows_a_verified_transcode_check(tmp_path: Path) -> None:
    rip = tmp_path / "rip"
    harness = _harness(tmp_path, FakeDiscDatabases(ctdb_entries=CONFIRMING_CTDB))
    _ = harness.run(lambda ctx: check([rip], ctx=ctx), cd_rip(rip))
    harness.clear_output()
    code = harness.run(lambda ctx: status([rip], ctx=ctx))
    (_, row) = harness.output_lines()
    assert (code, row.split()[5]) == (ExitCode.OK, "verified")


def test_disc_verification_off_leaves_the_transcode_failure(tmp_path: Path) -> None:
    rip = tmp_path / "rip"
    harness = Harness(tmp_path)
    exit_code = harness.run(lambda ctx: check([rip], ctx=ctx), cd_rip(rip))
    assert (exit_code, harness.output_lines()) == (
        ExitCode.FAILURE,
        [
            f"FAIL {rip}",
            (
                "  transcode     fail: 01.flac: 89 dB drop at 17 kHz, and 1 other"
                f" file{SKIPS}"
            ),
        ],
    )
