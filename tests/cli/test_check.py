import re
from functools import partial
from io import StringIO
from typing import TYPE_CHECKING

import pytest
from rich.console import Console

from beets_manager.cli.commands.check import check
from beets_manager.cli.context import AppContext, write_notice
from beets_manager.config.loader import load_settings
from beets_manager.runtime.dirs import AppDirs
from beets_manager.runtime.errors import ExitCode
from beets_manager.runtime.processes import ChildRegistry, Tool
from beets_manager.runtime.signals import ShutdownController
from tests.fakes import RecordedRunner, Recording, version_recordings

if TYPE_CHECKING:
    from pathlib import Path

    from beets_manager.config.model import Settings

type Recordings = list[tuple[tuple[str, ...], Recording]]

FLAC = b"FLAC audio bitstream data\n"
MP3 = b"Audio file with ID3 version 2.4.0\n"
PROBE_MP3 = b'{"streams": [{"codec_name": "mp3", "sample_rate": "44100"}]}'
DAMAGED = b"[aist#0:0/mp3 @ 0x5555] Error submitting packet to decoder: Invalid data\n"


def _file(
    path: Path,
    content: bytes = MP3,
    decode: Recording | None = None,
    flac: Recording | None = None,
) -> Recordings:
    name = str(path)
    recordings: Recordings = [
        (("*/file", name), Recording(stdout=content)),
        (("*/ffprobe", name), Recording(stdout=PROBE_MP3)),
        (("*/ffmpeg", name, "null"), decode or Recording()),
    ]
    if flac is not None:
        recordings.append((("*/flac", "-t", name), flac))
    return recordings


def _clamd(findings: str = "") -> Recordings:
    return [
        (("*/clamdscan", "--ping"), Recording()),
        (
            ("*/clamdscan", "--file-list=*"),
            Recording(returncode=1, stdout=findings.encode()),
        ),
    ]


def _write(folder: Path, **files: str) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for name, content in files.items():
        _ = (folder / name.replace("_", ".")).write_text(content)


class Run:
    def __init__(self, tmp_path: Path, *config: str) -> None:
        self.output: StringIO = StringIO()
        self.notices: StringIO = StringIO()
        state = tmp_path / "state"
        config_file = tmp_path / "config.toml"
        lines = [
            f'paths.legacy_check_cache = "{tmp_path / "check.tsv"}"',
            "resources.workers = 2",
            *config,
        ]
        _ = config_file.write_text("\n".join(lines))
        self._settings: Settings = load_settings(config_file)
        self._dirs: AppDirs = AppDirs(state, state, state, state, state)
        self._bin: Path = tmp_path / "bin"
        self._bin.mkdir()
        for tool in Tool:
            (self._bin / tool).touch(mode=0o755)

    def __call__(self, recordings: Recordings, paths: list[Path]) -> ExitCode:
        notices = Console(file=self.notices, soft_wrap=True)
        children = ChildRegistry()
        context = AppContext(
            settings=self._settings,
            dirs=self._dirs,
            runner=RecordedRunner([*version_recordings(), *recordings]),
            children=children,
            shutdown=ShutdownController(partial(write_notice, notices)),
            search_path=str(self._bin),
            output=Console(file=self.output, soft_wrap=True),
            notices=notices,
        )
        with context:
            return check(paths, ctx=context)

    def notice_lines(self) -> list[str]:
        return re.sub(
            r" in \d+\.\d s;", " in T s;", self.notices.getvalue()
        ).splitlines()


def test_sorted_output_and_exit(tmp_path: Path) -> None:
    album = tmp_path / "downloads/album"
    _write(
        album,
        **{
            "01_flac": "ok",
            "02_flac": "corrupt",
            "05_mp3": "text",
            "06_mp3": "virus",
            "07_mp3": "damaged 1",
            "08_mp3": "damaged 51",
            "setup_exe": "ok",
            "README": "ok",
            "cover_JPG": "jpeg",
            "notes_txt": "notes",
        },
    )
    _write(tmp_path / "downloads/incomplete", x_flac="partial")
    recordings = [
        *_file(album / "01.flac", FLAC, flac=Recording()),
        *_file(
            album / "02.flac", FLAC, Recording(returncode=234), Recording(returncode=1)
        ),
        *_file(album / "05.mp3", b"ASCII text\n"),
        *_file(album / "06.mp3"),
        *_file(album / "07.mp3", decode=Recording(stderr=DAMAGED)),
        *_file(album / "08.mp3", decode=Recording(stderr=DAMAGED * 51)),
        *_file(album / "cover.JPG", b"JPEG image data, JFIF standard 1.01\n"),
        *_clamd(f"{album}/06.mp3: Eicar-Test-Signature FOUND\n"),
    ]
    run = Run(tmp_path, f'paths.ignore = ["{tmp_path / "downloads/incomplete"}"]')
    code = run(recordings, [tmp_path / "downloads"])
    assert (code, run.output.getvalue().splitlines()) == (
        ExitCode.FAILURE,
        [
            f"{album}/02.flac: decode: ffmpeg cannot decode the file",
            f"{album}/02.flac: flac: flac -t reports an error",
            f"{album}/05.mp3: content: ASCII text",
            f"{album}/06.mp3: malware: Eicar-Test-Signature",
            f"{album}/07.mp3: decode: 1 damaged frame (warning)",
            f"{album}/08.mp3: decode: 51 damaged frames",
            f"{album}/README: type: neither audio nor artwork",
            f"{album}/setup.exe: type: neither audio nor artwork",
        ],
    )


@pytest.mark.parametrize(
    ("damaged", "expected"),
    [(0, ExitCode.OK), (50, ExitCode.OK), (51, ExitCode.FAILURE)],
)
def test_exit_code(tmp_path: Path, damaged: int, expected: ExitCode) -> None:
    album = tmp_path / "album"
    _write(album, **{"01_mp3": "ok"})
    decode = Recording(stderr=DAMAGED * damaged)
    run = Run(tmp_path)
    assert (
        run([*_file(album / "01.mp3", decode=decode), *_clamd()], [album]) == expected
    )


def test_start_and_summary_lines(tmp_path: Path) -> None:
    album = tmp_path / "album"
    _write(album, **{"01_mp3": "ok\n", "02_mp3": "damaged 50\n"})
    recordings = [
        *_file(album / "01.mp3"),
        *_file(album / "02.mp3", decode=Recording(stderr=DAMAGED * 50)),
        *_clamd(),
    ]
    run = Run(tmp_path, "output.heartbeat_seconds = 60")
    _ = run(recordings, [album])
    summary = [
        "checked 2 files in T s",
        "0 failures, 1 warning",
        "cache 0 hits, 8 misses",
    ]
    assert run.notice_lines() == [
        "beets-manager: checking 2 files (14 bytes) with 2 workers",
        f"beets-manager: {'; '.join(summary)}",
    ]


def test_summary_counts_cache_hits_on_a_second_run(tmp_path: Path) -> None:
    album = tmp_path / "album"
    _write(album, **{"01_mp3": "ok\n"})
    recordings = [*_file(album / "01.mp3"), *_clamd()]
    run = Run(tmp_path, "output.heartbeat_seconds = 60")
    _ = run(recordings, [album])
    _ = run(recordings, [album])
    summary = [
        "checked 1 file in T s",
        "0 failures, 0 warnings",
        "cache 4 hits, 0 misses",
    ]
    assert run.notice_lines()[-1] == f"beets-manager: {'; '.join(summary)}"


def test_heartbeat_off_a_terminal(tmp_path: Path) -> None:
    album = tmp_path / "album"
    _write(album, **{"01_mp3": "ok\n", "02_mp3": "ok\n"})
    slow = Recording(seconds=0.3)
    recordings = [
        *_file(album / "01.mp3", decode=slow),
        *_file(album / "02.mp3", decode=slow),
        *_clamd(),
    ]
    run = Run(tmp_path, "output.heartbeat_seconds = 0.05")
    _ = run(recordings, [album])
    counters = r"beets-manager: checking [0-2] of 2 files, \d+ bytes of 6 bytes"
    heartbeat = re.compile(rf"{counters}; oldest in progress: .*/0[12]\.mp3 \(\d+ s\)")
    assert any(heartbeat.fullmatch(line) for line in run.notice_lines())
