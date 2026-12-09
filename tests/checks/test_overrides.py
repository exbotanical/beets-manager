from datetime import date
from pathlib import Path

import pytest

from beets_manager.checks.overrides import (
    Justified,
    is_recorded,
    override_line,
    suggestion,
    with_lines,
)

KEY = f"flac-md5 {'00' * 16}"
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
