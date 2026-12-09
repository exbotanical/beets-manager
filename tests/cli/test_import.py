import logging
import os
import re
from typing import TYPE_CHECKING

import pytest
from beets import config
from music_manager_runtime.errors import UsageError
from music_manager_runtime.testing import Recording

from beets_manager.cli.codes import ExitCode
from beets_manager.cli.commands.importing import (
    DEFAULT_LOOKUP,
    ImportOptions,
    LookupOptions,
    import_releases,
)
from tests.audio import write_flac
from tests.cli.harness import Harness
from tests.editor import sheet
from tests.fakes import piped
from tests.plugins.fakesource import FakeCatalog, FakeRelease, FakeTrack

if TYPE_CHECKING:
    from pathlib import Path

    from tests.beets_env import BeetsEnv

PROBE = b'{"streams": [{"codec_name": "mp3", "sample_rate": "44100"}]}'
DAMAGED = b"[aist#0:0/mp3 @ 0x5555] Error submitting packet to decoder: Invalid data\n"
RELEASE = FakeRelease(
    album_id="rel-drumming",
    artist="Steve Reich",
    album="Drumming",
    year=1974,
    genres=["Minimalism", "Percussion"],
    tracks=[
        FakeTrack(title="Part I", medium_index=1),
        FakeTrack(title="Part II", medium_index=2),
    ],
)

# The files of no media that Soulseek downloads carry.
IMPORT = ImportOptions()
DRY_RUN = ImportOptions(dry_run=True)

EXTRAS = (
    ".DS_Store",
    "Thumbs.db",
    "album.m3u",
    "album.m3u8",
    "album.sfv",
    "album.url",
    "Scans/Thumbs.db",
)


def _album(folder: Path) -> list[tuple[tuple[str, ...], Recording]]:
    recordings: list[tuple[tuple[str, ...], Recording]] = [
        (("*/clamdscan", "--ping"), Recording()),
        (("*/clamdscan", "--file-list=*"), Recording()),
        (("*/file", "*.jpg"), Recording(stdout=b"JPEG image data\n")),
    ]
    for number, title in enumerate(("Part I", "Part II"), start=1):
        path = folder / f"0{number}.flac"
        tags = {
            "TITLE": title,
            "TRACKNUMBER": str(number),
            "ARTIST": "Steve Reich",
            "ALBUM": "Drumming",
            "DATE": "1974",
            "GENRE": "Classical",
        }
        write_flac(path, tags)
        recordings += [
            (("*/file", str(path)), Recording(stdout=b"FLAC audio bitstream data\n")),
            (("*/ffprobe", str(path)), Recording(stdout=PROBE)),
            (("*/ffmpeg", str(path), "hash"), Recording()),
            (("*/flac", "-t", piped(path)), Recording()),
        ]
    _ = (folder / "cover.jpg").write_text("jpeg\n")
    return recordings


def _run(
    harness: Harness,
    paths: list[Path],
    recordings: list[tuple[tuple[str, ...], Recording]],
    lookup: LookupOptions = DEFAULT_LOOKUP,
    options: ImportOptions = DRY_RUN,
) -> ExitCode:
    """Import ``paths``, each a release of the category noise; a dry run by default."""
    return harness.run(
        lambda ctx: import_releases(paths, options=options, lookup=lookup, ctx=ctx),
        recordings,
        ["y"],
        [sheet(*((path, "noise", "-") for path in paths))],
    )


def _notices(harness: Harness) -> list[str]:
    return [
        re.sub(r"\d+ bytes", "B bytes", line)
        for line in harness.notice_lines()
        if not line.startswith(("the sheet stays at", "no library album has"))
    ]


def test_import_prints_each_release_s_plan(beets_env: BeetsEnv, tmp_path: Path) -> None:
    beets_env.write_releases(FakeCatalog(releases=[RELEASE]))
    folder = tmp_path / "downloads/drumming"
    recordings = _album(folder)
    harness = Harness(tmp_path, f'beets.config_dir = "{beets_env.root}"')
    code = _run(harness, [folder], recordings)
    assert (code, harness.output_lines()[:3], _notices(harness)) == (
        ExitCode.OK,
        [
            f"PASS {folder}",
            (
                "  release       100.0%  Steve Reich - Drumming (1974), 2 tracks,"
                " FakeSource rel-drumming"
            ),
            "  folder        Steve Reich/Drumming",
        ],
        [
            "beets-manager: checking 3 files (B bytes) with 2 workers",
            (
                "beets-manager: checked 3 files in T s; 0 failures, 0 warnings;"
                " cache 0 hits, 12 misses"
            ),
            "beets-manager: would import 1 album; skipped 0 in 0.0 s",
        ],
    )


def _extras(folder: Path) -> list[str]:
    """Write the ``EXTRAS`` into ``folder``; return their findings, sorted."""
    for name in EXTRAS:
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        _ = (folder / name).write_text("extra\n")
    # The engine sorts its findings by their whole line, path first.
    return sorted(
        (f"                 {name}: neither audio nor artwork" for name in EXTRAS),
        key=os.fsencode,
    )


@pytest.mark.parametrize("verbose", [False, True], ids=["default", "verbose"])
def test_the_files_of_no_media_are_one_line_of_a_release(
    beets_env: BeetsEnv,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    *,
    verbose: bool,
) -> None:
    beets_env.write_releases(FakeCatalog(releases=[RELEASE]))
    folder = tmp_path / "downloads/drumming"
    recordings = [
        *_album(folder),
        (("*/file", "--mime-type"), Recording(stdout=b"text/plain\n")),
    ]
    not_media = _extras(folder)
    harness = Harness(
        tmp_path, f'beets.config_dir = "{beets_env.root}"', verbose=verbose
    )
    with caplog.at_level(logging.INFO):
        code = _run(harness, [folder], recordings)
    lines = harness.output_lines()
    extras = (
        "  extras        7 files neither audio nor artwork"
        " (.db, .ds_store, .m3u, .m3u8, .sfv, .url), deleted after import"
        " unless import.image_types keeps them"
    )
    type_line = lines.index("  type          pass") if verbose else None
    assert (
        code,
        extras in lines,
        lines[type_line + 1 : type_line + 8] if type_line is not None else [],
        all(line in caplog.messages for line in not_media),
    ) == (ExitCode.OK, True, not_media if verbose else [], True)


@pytest.mark.parametrize(
    ("damaged_frames", "warnings"),
    [
        ({"01.flac": 1}, "  warnings      1 file (decode: 1 damaged frame)"),
        (
            {"01.flac": 1, "02.flac": 3},
            "  warnings      2 files (decode: 1 damaged frame, 3 damaged frames)",
        ),
    ],
    ids=["one-file", "two-files"],
)
def test_a_warning_shows_as_a_count_in_its_release(
    beets_env: BeetsEnv,
    tmp_path: Path,
    damaged_frames: dict[str, int],
    warnings: str,
) -> None:
    beets_env.write_releases(FakeCatalog(releases=[RELEASE]))
    folder = tmp_path / "downloads/drumming"
    recordings = [
        (("*/ffmpeg", str(folder / name), "hash"), Recording(stderr=DAMAGED * count))
        for name, count in damaged_frames.items()
    ]
    recordings += _album(folder)
    harness = Harness(tmp_path, f'beets.config_dir = "{beets_env.root}"')
    code = _run(harness, [folder], recordings)
    lines = harness.output_lines()
    assert (code, lines[0], warnings in lines) == (ExitCode.OK, f"PASS {folder}", True)


def test_import_sets_the_options_of_each_source(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    beets_env.write_releases(FakeCatalog(releases=[RELEASE]))
    folder = tmp_path / "downloads/drumming"
    recordings = _album(folder)
    harness = Harness(
        tmp_path,
        f'beets.config_dir = "{beets_env.root}"',
        "lookup.musicbrainz_search_limit = 4",
        "lookup.discogs_search_limit = 6",
    )
    code = _run(harness, [folder], recordings)
    assert (
        code,
        config["musicbrainz"]["search_limit"].get(int),
        config["discogs"]["search_limit"].get(int),
        config["musicbrainz"]["genres"].get(bool),
    ) == (ExitCode.OK, 4, 6, True)


@pytest.mark.parametrize(
    ("setting", "flag", "disabled"),
    [
        ("[]", (), ["chroma"]),
        ("[]", ("musicbrainz", "discogs"), ["chroma", "musicbrainz", "discogs"]),
        ('["discogs"]', (), ["chroma", "discogs"]),
    ],
    ids=["default", "flag", "setting"],
)
def test_a_disabled_source_disables_its_plugin(
    beets_env: BeetsEnv,
    tmp_path: Path,
    setting: str,
    flag: tuple[str, ...],
    disabled: list[str],
) -> None:
    beets_env.write_releases(FakeCatalog(releases=[RELEASE]))
    folder = tmp_path / "downloads/drumming"
    recordings = _album(folder)
    harness = Harness(
        tmp_path,
        f'beets.config_dir = "{beets_env.root}"',
        'beets.disabled_plugins = ["chroma"]',
        f"lookup.disabled_sources = {setting}",
    )
    code = _run(harness, [folder], recordings, LookupOptions(no_source=flag))
    assert (code, config["disabled_plugins"].as_str_seq()) == (ExitCode.OK, disabled)


@pytest.mark.parametrize(
    "lookup",
    [
        LookupOptions(no_source=("spotify",)),
        LookupOptions(release_id="rel-drumming"),
        LookupOptions(identify=True, release_id="rel-drumming"),
    ],
    ids=["unknown-source", "id-of-two-releases", "identify-with-id"],
)
def test_import_usage_errors(
    beets_env: BeetsEnv, tmp_path: Path, lookup: LookupOptions
) -> None:
    downloads = tmp_path / "downloads"
    recordings = [*_album(downloads / "one"), *_album(downloads / "two")]
    harness = Harness(tmp_path, f'beets.config_dir = "{beets_env.root}"')
    with pytest.raises(UsageError):
        _ = _run(harness, [downloads], recordings, lookup, IMPORT)


def test_a_release_that_no_release_fits_is_listed_with_its_reason_and_exits_1(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    beets_env.write_releases(FakeCatalog())
    folder = tmp_path / "downloads/drumming"
    recordings = _album(folder)
    harness = Harness(tmp_path, f'beets.config_dir = "{beets_env.root}"')
    code = _run(harness, [folder], recordings, options=IMPORT)
    assert (code, harness.output_lines(), harness.notice_lines()[-2:]) == (
        ExitCode.FAILURE,
        [
            f"FAIL {folder}",
            "  match         fail: no candidates",
            "  completeness  blocked by match",
            "  library       blocked by match",
        ],
        [
            "beets-manager: imported 0 albums; skipped 1 in 0.0 s",
            f"  {folder}: match failed",
        ],
    )


def test_a_match_below_the_threshold_shows_its_best_candidate(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    other = FakeRelease(
        album_id="rel-glassworks",
        artist="Philip Glass",
        album="Glassworks",
        year=1982,
        tracks=[
            FakeTrack(title=title, medium_index=index, length=400)
            for index, title in enumerate(("Opening", "Floe", "Island"), start=1)
        ],
    )
    beets_env.write_releases(FakeCatalog(releases=[other]))
    folder = tmp_path / "downloads/drumming"
    recordings = _album(folder)
    harness = Harness(tmp_path, f'beets.config_dir = "{beets_env.root}"')
    code = _run(harness, [folder], recordings, options=IMPORT)
    lines = harness.output_lines()
    assert (
        code,
        lines[0],
        lines[1].startswith("  match         fail: best match "),
        lines[-1].startswith("  best          "),
    ) == (ExitCode.FAILURE, f"FAIL {folder}", True, True)


def test_a_second_import_runs_no_component_that_has_a_fresh_result(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    beets_env.write_releases(FakeCatalog(releases=[RELEASE]))
    folder = tmp_path / "downloads/drumming"
    recordings = _album(folder)
    harness = Harness(tmp_path, f'beets.config_dir = "{beets_env.root}"')
    first = _run(harness, [folder], recordings)
    # No lookup could find the release now, so a passing plan comes from the cache.
    beets_env.write_releases(FakeCatalog())
    seen = len(_notices(harness))
    second = _run(harness, [folder], recordings)
    assert (first, second, _notices(harness)[seen:]) == (
        ExitCode.OK,
        ExitCode.OK,
        ["beets-manager: would import 1 album; skipped 0 in 0.0 s"],
    )


def _unreachable(tmp_path: Path, names: list[str]) -> list[Path]:
    return [tmp_path / "downloads" / name for name in names]


STOPPED = (
    "beets-manager: FakeSource failed on 2 releases in a row, so the lookups"
    " stopped before 1 release; look each release below up with"
    " beets-manager import --no-source fakesource:"
)


def test_lookups_stop_after_a_source_fails_on_releases_in_a_row(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    beets_env.write_releases(FakeCatalog(releases=[RELEASE], unreachable=True))
    folders = _unreachable(tmp_path, ["a", "b", "c"])
    recordings = [entry for folder in folders for entry in _album(folder)]
    harness = Harness(tmp_path, f'beets.config_dir = "{beets_env.root}"')
    code = _run(harness, [tmp_path / "downloads"], recordings, options=IMPORT)
    notices = harness.notice_lines()
    stopped = notices.index(STOPPED)
    assert (code, notices[stopped + 1]) == (ExitCode.FAILURE, f"  {folders[2]}")


def test_a_match_that_a_source_error_failed_is_looked_up_again(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    beets_env.write_releases(FakeCatalog(releases=[RELEASE], unreachable=True))
    folder = tmp_path / "downloads/drumming"
    recordings = _album(folder)
    harness = Harness(tmp_path, f'beets.config_dir = "{beets_env.root}"')
    failed = _run(harness, [folder], recordings, options=IMPORT)
    beets_env.write_releases(FakeCatalog(releases=[RELEASE]))
    harness.clear_output()
    passed = _run(harness, [folder], recordings)
    assert (failed, passed, harness.output_lines()[0]) == (
        ExitCode.FAILURE,
        ExitCode.OK,
        f"PASS {folder}",
    )
