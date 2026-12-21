from typing import TYPE_CHECKING

import pytest

from beets_manager.core.discs.layouts import cue_layout, disc_layout, log_toc
from beets_manager.core.discs.toc import DiscToc, FileToc, Toc
from tests.core.discs import amos

if TYPE_CHECKING:
    from pathlib import Path

XLD_TABLE = """TOC of the extracted CD
     Track |   Start  |  Length  | Start sector | End sector
    ---------------------------------------------------------
        1  | 00:00:00 | 01:21:62 |         0    |     6136
        2  | 01:21:62 | 01:05:08 |      6137    |    11019
"""
# An enhanced CD: its data track follows the audio after a gap.
ENHANCED_TABLE = """     Track |   Start  |  Length  | Start sector | End sector
        1  |  0:00.00 |  1:21.62 |         0    |     6136
        2  |  1:21.62 |  1:05.08 |      6137    |    11019
        3  |  2:26.70 |  1:46.73 |     22420    |    30442
"""
# EAC's separate files with the gaps appended to the previous track.
GAPS_APPENDED = """REM COMMENT "ExactAudioCopy v1.6"
FILE "01 First.wav" WAVE
  TRACK 01 AUDIO
    INDEX 01 00:00:00
  TRACK 02 AUDIO
    INDEX 00 01:00:00
FILE "02 Second.wav" WAVE
    INDEX 01 00:00:00
"""
# The gap of the second track at the start of its file.
GAPS_PREPENDED = """FILE "01 First.wav" WAVE
  TRACK 01 AUDIO
    INDEX 01 00:00:00
FILE "02 Second.wav" WAVE
  TRACK 02 AUDIO
    INDEX 00 00:00:00
    INDEX 01 00:02:10
"""
IMAGE = """FILE "C:\\rips\\Album.wav" WAVE
  TRACK 01 AUDIO
    INDEX 01 00:00:00
  TRACK 02 AUDIO
    INDEX 00 01:00:00
    INDEX 01 01:02:00
"""
DATA_TRACK = """FILE "Album.wav" WAVE
  TRACK 01 AUDIO
    INDEX 01 00:00:00
  TRACK 02 MODE1/2352
    INDEX 01 01:02:00
"""
HIDDEN_TRACK = """FILE "Album.wav" WAVE
  TRACK 01 AUDIO
    INDEX 00 00:00:00
    INDEX 01 00:30:00
"""
UNKNOWN_FILE = """FILE "Other.wav" WAVE
  TRACK 01 AUDIO
    INDEX 01 00:00:00
"""
TRACK_WITHOUT_INDEX = """FILE "Album.wav" WAVE
  TRACK 01 AUDIO
    INDEX 01 00:00:00
  TRACK 02 AUDIO
"""


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (amos.EAC_TOC_TABLE, amos.TOC),
        (f"Exact Audio Copy V1.6\n\n{amos.EAC_TOC_TABLE}\nRange status\n", amos.TOC),
        (XLD_TABLE, Toc((0, 6137), 11020)),
        (ENHANCED_TABLE, None),
        ("Track |  Start | Length | Start sector | End sector\n", None),
    ],
    ids=["eac", "eac-log", "xld", "enhanced-cd", "empty-table"],
)
def test_a_log_gives_the_toc_of_its_table(text: str, expected: Toc | None) -> None:
    assert log_toc(text) == expected


@pytest.mark.parametrize("encoding", ["utf-16", "utf-8-sig", "utf-8", "cp1252"])
def test_a_log_is_read_in_the_encodings_of_rippers(
    tmp_path: Path, encoding: str
) -> None:
    audio = [tmp_path / "01.flac"]
    log = tmp_path / "Album.log"
    _ = log.write_bytes(f"Rip é\n{amos.EAC_TOC_TABLE}".encode(encoding))
    assert disc_layout([log, *audio], audio) == DiscToc(
        "Album.log", (*audio,), amos.TOC
    )


@pytest.mark.parametrize(
    ("sheet", "names", "offsets"),
    [
        (GAPS_APPENDED, ["01 First.flac", "02 Second.flac"], ((0,), (0,))),
        (GAPS_PREPENDED, ["01 First.flac", "02 Second.flac"], ((0,), (160,))),
        (IMAGE, ["Album.flac"], ((0, 4650),)),
    ],
    ids=["gaps-appended", "gaps-prepended", "image"],
)
def test_a_cue_sheet_gives_the_sector_of_each_track_in_its_file(
    tmp_path: Path, sheet: str, names: list[str], offsets: tuple[tuple[int, ...], ...]
) -> None:
    audio = [tmp_path / name for name in names]
    cue = tmp_path / "Album.cue"
    _ = cue.write_text(sheet)
    assert cue_layout(cue, audio) == FileToc("Album.cue", (*audio,), offsets)


@pytest.mark.parametrize(
    ("sheet", "names"),
    [
        (DATA_TRACK, ["Album.flac"]),
        (HIDDEN_TRACK, ["Album.flac"]),
        (UNKNOWN_FILE, ["Album.flac"]),
        (TRACK_WITHOUT_INDEX, ["Album.flac"]),
        (IMAGE, ["Album.flac", "Bonus.flac"]),
        ("", ["Album.flac"]),
    ],
    ids=[
        "data-track",
        "hidden-track",
        "unknown-file",
        "no-index",
        "extra-file",
        "empty",
    ],
)
def test_a_cue_sheet_that_does_not_describe_the_files_gives_no_layout(
    tmp_path: Path, sheet: str, names: list[str]
) -> None:
    cue = tmp_path / "Album.cue"
    _ = cue.write_text(sheet)
    assert cue_layout(cue, [tmp_path / name for name in names]) is None


def test_a_log_comes_before_a_cue_sheet(tmp_path: Path) -> None:
    audio = [tmp_path / "Album.flac"]
    log, cue = _write(tmp_path, ("Album.log", amos.EAC_TOC_TABLE), ("Album.cue", IMAGE))
    assert disc_layout([cue, log, *audio], audio) == DiscToc(
        "Album.log", (*audio,), amos.TOC
    )


def test_logs_that_disagree_leave_the_cue_sheet(tmp_path: Path) -> None:
    audio = [tmp_path / "Album.flac"]
    files = _write(
        tmp_path,
        ("a.log", amos.EAC_TOC_TABLE),
        ("b.log", XLD_TABLE),
        ("Album.cue", IMAGE),
    )
    assert disc_layout([*files, *audio], audio) == FileToc(
        "Album.cue", (*audio,), ((0, 4650),)
    )


def test_without_a_log_or_a_cue_sheet_each_file_is_a_track(tmp_path: Path) -> None:
    audio = [tmp_path / "01.flac", tmp_path / "02.flac"]
    notes = _write(tmp_path, ("notes.log", "no table"), ("Album.cue", UNKNOWN_FILE))
    assert disc_layout([*notes, *audio], audio) == FileToc("", (*audio,), ((0,), (0,)))


def _write(folder: Path, *files: tuple[str, str]) -> list[Path]:
    paths: list[Path] = []
    for name, text in files:
        path = folder / name
        _ = path.write_text(text)
        paths.append(path)
    return paths
