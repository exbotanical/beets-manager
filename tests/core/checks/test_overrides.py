from datetime import date
from pathlib import Path

import pytest
from music_manager_runtime.fs import FileStamp
from music_manager_runtime.scan import ScannedFile

from beets_manager.actions.import_.overrides import suggested_justification
from beets_manager.core.checks.checks import Severity
from beets_manager.core.checks.details import (
    DamagedFrames,
    Detail,
    LowpassCutoff,
)
from beets_manager.core.checks.overrides import (
    Justified,
    is_recorded,
    override_line,
    suggestion,
    with_lines,
)
from beets_manager.core.plan.component import Result, Spec, Status, Store
from beets_manager.core.plan.components.checks import CheckResult, FileFinding
from beets_manager.core.plan.plan import Plan
from beets_manager.core.releases.release import Release

KEY = f"flac-md5 {'00' * 16}"
FAILURE = Severity.FAILURE
OTHER = f"flac-md5 {'01' * 16}"
PATH = Path("01 Title: Subtitle.flac")
RECORD = override_line(
    Justified(
        day=date(2026, 12, 9),
        check="transcode",
        path=Path("CD1/01.flac"),
        detail="37 dB drop at 18 kHz.",
        justification="exact CD rip; the cutoff is on the disc.",
        key=KEY,
    ),
    PATH,
    KEY,
)


def test_an_override_line_reads_as_a_sentence_and_ends_with_the_digest() -> None:
    assert (
        "2026-12-09 transcode 01 Title: Subtitle.flac: 37 dB drop at 18 kHz."
        " Justification: exact CD rip; the cutoff is on the disc."
        f" [flac-md5 {'00' * 16}]"
    ) == RECORD


@pytest.mark.parametrize(
    ("check", "path", "key", "expected"),
    [
        ("transcode", PATH, KEY, True),
        ("decode", PATH, KEY, False),
        ("transcode", Path("01 Title.flac"), KEY, False),
        ("transcode", PATH, OTHER, False),
    ],
    ids=["same", "other-check", "other-path", "changed-audio"],
)
def test_a_record_matches_by_check_path_and_key(
    check: str, path: Path, key: str, *, expected: bool
) -> None:
    record = with_lines("2026-12-01 decode other.flac: 1 damaged frame.", [RECORD])
    assert is_recorded(record, check, path, key) is expected


def test_with_lines_appends_each_line_once() -> None:
    assert with_lines("a\nb", ["b", "c", "c"]) == "a\nb\nc"


def test_a_suggestion_names_the_first_failure_and_counts_the_files() -> None:
    details = ["37 dB drop at 18 kHz", "35 dB drop at 17 kHz"]
    assert suggestion("transcode", details, 8) == (
        "transcode: 37 dB drop at 18 kHz on 2 of 8 files"
    )


def _plan(state: Result) -> Plan:
    spec = Spec("transcode", "1", Store.CHECKS, CheckResult, skippable=True)
    stamp = FileStamp(size=1, mtime_ns=0, inode=0, device=0)
    files = tuple(ScannedFile(Path(f"/r/{n:02}.flac"), stamp) for n in range(1, 5))
    return Plan(Release(Path("/r"), files), (spec,), {"transcode": state}, stale=False)


def _finding(detail: Detail, severity: Severity) -> FileFinding:
    return FileFinding(path=PATH, detail=detail, severity=severity, key=KEY)


@pytest.mark.parametrize(
    ("state", "expected"),
    [
        (
            CheckResult(
                status=Status.FAILED,
                findings=(
                    _finding(LowpassCutoff(drop_db=37, edge_hz=18000), FAILURE),
                    _finding(DamagedFrames(count=1), Severity.WARNING),
                    _finding(LowpassCutoff(drop_db=35, edge_hz=17000), FAILURE),
                ),
            ),
            "transcode: 37 dB drop at 18 kHz on 2 of 4 files",
        ),
        (
            CheckResult(
                status=Status.PASSED,
                findings=(_finding(DamagedFrames(count=1), Severity.WARNING),),
            ),
            None,
        ),
        (Result(status=Status.FAILED), None),
    ],
    ids=["failures", "no-failure", "not-a-check"],
)
def test_the_suggested_justification_summarizes_the_failures_of_a_check(
    state: Result, expected: str | None
) -> None:
    assert suggested_justification(_plan(state), "transcode") == expected
