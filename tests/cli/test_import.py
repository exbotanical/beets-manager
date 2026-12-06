import logging
import os
import re
from typing import TYPE_CHECKING

import pytest
from beets import config
from music_manager_runtime.testing import Recording

from beets_manager.cli.codes import ExitCode
from beets_manager.cli.commands.importing import (
    ApplyOptions,
    MatchOptions,
    import_folders,
)
from beets_manager.importing.plan import PlanStore
from tests.audio import write_flac
from tests.cli.harness import Harness
from tests.editor import sheet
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
            (("*/ffmpeg", str(path), "null"), Recording()),
            (("*/flac", "-t", str(path)), Recording()),
        ]
    _ = (folder / "cover.jpg").write_text("jpeg\n")
    return recordings


def test_propose_prints_the_plan_and_saves_it(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    beets_env.write_releases(FakeCatalog(releases=[RELEASE]))
    folder = tmp_path / "downloads/drumming"
    recordings = _album(folder)
    harness = Harness(tmp_path, f'beets.config_dir = "{beets_env.root}"')
    code = harness.run(lambda ctx: import_folders([folder], ctx=ctx), recordings)
    notices = [re.sub(r"\d+ bytes", "B bytes", line) for line in harness.notice_lines()]
    assert (
        code,
        harness.output_lines(),
        notices,
        PlanStore(harness.dirs.plans).load(folder).release_id,
    ) == (
        ExitCode.OK,
        [
            f"PASS {folder}",
            (
                "  match     100.0%  Steve Reich - Drumming (1974), 2 tracks,"
                " FakeSource rel-drumming"
            ),
            "  folder    Steve Reich/Drumming",
            "  missing   none",
            "  category  ? (from 0 albums by Steve Reich)",
            "  genres    Minimalism, Percussion (from FakeSource release)",
        ],
        [
            "beets-manager: proposing 1 folder (3 files, B bytes)",
            "beets-manager: checking 3 files (B bytes) with 2 workers",
            (
                "beets-manager: checked 3 files in T s; 0 failures, 0 warnings;"
                " cache 0 hits, 12 misses"
            ),
            (
                "beets-manager: every folder of 1 passed;"
                " import them with beets-manager import --apply"
            ),
        ],
        "rel-drumming",
    )


def _extras(folder: Path) -> list[str]:
    """Write the ``EXTRAS`` into ``folder``; return their findings, sorted."""
    for name in EXTRAS:
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        _ = (folder / name).write_text("extra\n")
    return sorted(
        (f"{folder}/{name}: type: neither audio nor artwork" for name in EXTRAS),
        key=os.fsencode,
    )


@pytest.mark.parametrize("verbose", [False, True], ids=["default", "verbose"])
def test_propose_condenses_the_files_of_no_media_to_one_line_per_folder(
    beets_env: BeetsEnv,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    *,
    verbose: bool,
) -> None:
    beets_env.write_releases(FakeCatalog(releases=[RELEASE]))
    damaged = tmp_path / "downloads/damaged"
    damaged.mkdir(parents=True)
    _ = (damaged / "01.flac").write_bytes(b"\x00" * 64)
    folder = tmp_path / "downloads/drumming"
    recordings = [
        (("*/file", str(damaged / "01.flac")), Recording(stdout=b"data\n")),
        *_album(folder),
    ]
    not_media = sorted([*_extras(damaged), *_extras(folder)], key=os.fsencode)
    harness = Harness(
        tmp_path, f'beets.config_dir = "{beets_env.root}"', verbose=verbose
    )
    with caplog.at_level(logging.INFO):
        code = harness.run(
            lambda ctx: import_folders([damaged, folder], ctx=ctx), recordings
        )
    failure = f"{damaged}/01.flac: content: data"
    files = [
        "  file      01.flac -> 01 Part I.flac",
        "  file      02.flac -> 02 Part II.flac",
    ]
    assert (
        code,
        harness.output_lines(),
        [message for message in caplog.messages if ": type: " in message],
        [line for line in harness.notice_lines() if " checked " in line],
    ) == (
        ExitCode.FAILURE,
        [
            *(sorted([failure, *not_media], key=os.fsencode) if verbose else [failure]),
            f"FAIL {damaged}",
            "  reason    1 of its files failed the checks",
            f"PASS {folder}",
            (
                "  match     100.0%  Steve Reich - Drumming (1974), 2 tracks,"
                " FakeSource rel-drumming"
            ),
            "  folder    Steve Reich/Drumming",
            *(files if verbose else []),
            "  missing   none",
            "  category  ? (from 0 albums by Steve Reich)",
            "  genres    Minimalism, Percussion (from FakeSource release)",
            (
                "  extras    7 files neither audio nor artwork"
                " (.db, .ds_store, .m3u, .m3u8, .sfv, .url), deleted after import"
                " unless import.image_types keeps them"
            ),
        ],
        not_media,
        [
            (
                "beets-manager: checked 18 files in T s; 1 failure, 0 warnings,"
                " 14 files neither audio nor artwork, deleted on import unless"
                " import.image_types keeps them; cache 0 hits, 15 misses"
            )
        ],
    )


@pytest.mark.parametrize(
    ("damaged_frames", "warnings"),
    [
        ({"01.flac": 1}, "  warnings  1 file (decode: 1 damaged frame)"),
        (
            {"01.flac": 1, "02.flac": 3},
            "  warnings  2 files (decode: 1 damaged frame, 3 damaged frames)",
        ),
    ],
    ids=["one-file", "two-files"],
)
def test_a_warning_shows_as_a_count_in_its_passing_folder(
    beets_env: BeetsEnv,
    tmp_path: Path,
    damaged_frames: dict[str, int],
    warnings: str,
) -> None:
    beets_env.write_releases(FakeCatalog(releases=[RELEASE]))
    folder = tmp_path / "downloads/drumming"
    recordings = [
        (("*/ffmpeg", str(folder / name), "null"), Recording(stderr=DAMAGED * count))
        for name, count in damaged_frames.items()
    ]
    recordings += _album(folder)
    harness = Harness(tmp_path, f'beets.config_dir = "{beets_env.root}"')
    code = harness.run(lambda ctx: import_folders([folder], ctx=ctx), recordings)
    assert (code, harness.output_lines()[0], harness.output_lines()[-1]) == (
        ExitCode.OK,
        f"PASS {folder}",
        warnings,
    )


def test_propose_sets_the_search_limit_of_each_source(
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
    code = harness.run(lambda ctx: import_folders([folder], ctx=ctx), recordings)
    assert (
        code,
        config["musicbrainz"]["search_limit"].get(int),
        config["discogs"]["search_limit"].get(int),
    ) == (ExitCode.OK, 4, 6)


@pytest.mark.parametrize(
    ("setting", "flag", "loaded"),
    [
        ("true", False, True),
        ("true", True, False),
        ("false", False, False),
    ],
    ids=["default", "flag", "setting"],
)
def test_propose_without_musicbrainz_disables_its_plugin(
    beets_env: BeetsEnv, tmp_path: Path, setting: str, *, flag: bool, loaded: bool
) -> None:
    beets_env.write_releases(FakeCatalog(releases=[RELEASE]))
    folder = tmp_path / "downloads/drumming"
    recordings = _album(folder)
    harness = Harness(
        tmp_path,
        f'beets.config_dir = "{beets_env.root}"',
        'beets.disabled_plugins = ["chroma"]',
        f"lookup.musicbrainz = {setting}",
    )
    code = harness.run(
        lambda ctx: import_folders(
            [folder], matching=MatchOptions(no_musicbrainz=flag), ctx=ctx
        ),
        recordings,
    )
    disabled = config["disabled_plugins"].as_str_seq()
    assert (code, disabled) == (
        ExitCode.OK,
        ["chroma"] if loaded else ["chroma", "musicbrainz"],
    )


def test_failed_folders_are_listed_with_their_reasons_and_exit_1(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    beets_env.write_releases(FakeCatalog())
    folder = tmp_path / "downloads/drumming"
    recordings = _album(folder)
    harness = Harness(tmp_path, f'beets.config_dir = "{beets_env.root}"')
    code = harness.run(lambda ctx: import_folders([folder], ctx=ctx), recordings)
    assert (code, harness.output_lines(), harness.notice_lines()[-2:]) == (
        ExitCode.FAILURE,
        [f"FAIL {folder}", "  reason    no candidates"],
        [
            (
                "beets-manager: 1 of 1 folder failed; fix or remove them,"
                " then run beets-manager import again:"
            ),
            f"  {folder}: no candidates",
        ],
    )


def test_a_folder_with_a_match_prints_its_reason_beneath_the_folder(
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
    code = harness.run(lambda ctx: import_folders([folder], ctx=ctx), recordings)
    lines = harness.output_lines()
    reason = lines[1].removeprefix("  reason    ")
    assert (
        code,
        lines[0],
        reason.startswith("best match "),
        lines[2].startswith("  match "),
        harness.notice_lines()[-1],
    ) == (ExitCode.FAILURE, f"FAIL {folder}", True, True, f"  {folder}: {reason}")


def test_apply_lists_each_skipped_folder_with_its_reason(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    longer = [*RELEASE.tracks, FakeTrack(title="Part III", medium_index=3)]
    release = RELEASE.model_copy(update={"tracks": longer})
    beets_env.write_releases(FakeCatalog(releases=[release]))
    folder = tmp_path / "downloads/drumming"
    recordings = _album(folder)
    harness = Harness(tmp_path, f'beets.config_dir = "{beets_env.root}"')
    proposed = harness.run(lambda ctx: import_folders([folder], ctx=ctx), recordings)
    options = ApplyOptions(apply=True, dry_run=True)
    code = harness.run(
        lambda ctx: import_folders([folder], options=options, ctx=ctx),
        recordings,
        answers=["n"],
    )
    assert (proposed, code, harness.notice_lines()[-2:]) == (
        ExitCode.OK,
        ExitCode.OK,
        [
            "beets-manager: would import 0 albums; skipped 1 in 0.0 s",
            f"  {folder}: it is incomplete",
        ],
    )


@pytest.mark.parametrize("dry_run", [False, True], ids=["apply", "dry-run"])
def test_apply_without_paths_takes_the_planned_folders_of_the_downloads(
    beets_env: BeetsEnv, tmp_path: Path, *, dry_run: bool
) -> None:
    longer = [*RELEASE.tracks, FakeTrack(title="Part III", medium_index=3)]
    release = RELEASE.model_copy(update={"tracks": longer})
    beets_env.write_releases(FakeCatalog(releases=[release]))
    downloads = tmp_path / "downloads"
    folder = downloads / "drumming"
    ignored = downloads / "incomplete"
    elsewhere = tmp_path / "elsewhere"
    gone = downloads / "gone"
    recordings = _album(folder)
    harness = Harness(
        tmp_path,
        f'beets.config_dir = "{beets_env.root}"',
        f'paths.downloads = "{downloads}"',
        f'paths.ignore = ["{ignored}"]',
    )
    proposed = harness.run(lambda ctx: import_folders([folder], ctx=ctx), recordings)
    store = PlanStore(harness.dirs.plans)
    plan = store.load(folder)
    for other in (ignored, elsewhere, gone):
        store.save(plan.model_copy(update={"folder": other}))
    ignored.mkdir()
    elsewhere.mkdir()
    proposing = len(harness.notice_lines())
    options = ApplyOptions(apply=True, dry_run=dry_run)
    code = harness.run(
        lambda ctx: import_folders(options=options, ctx=ctx),
        recordings,
        answers=["n"],
    )
    notices = [
        re.sub(r"\d+ bytes", "B bytes", line)
        for line in harness.notice_lines()[proposing:]
    ]
    removed = "would remove" if dry_run else "removed"
    imported = "would import" if dry_run else "imported"
    assert (proposed, code, notices[:3], notices[-2:], store.folders()) == (
        ExitCode.OK,
        ExitCode.OK,
        [
            (
                f"beets-manager: {removed} the saved plan of each folder"
                " that no longer exists:"
            ),
            f"  {gone}",
            "beets-manager: applying 1 plan (3 files, B bytes)",
        ],
        [
            f"beets-manager: {imported} 0 albums; skipped 1 in 0.0 s",
            f"  {folder}: it is incomplete",
        ],
        sorted([folder, ignored, elsewhere, *([gone] if dry_run else [])]),
    )


@pytest.mark.parametrize("dry_run", [False, True], ids=["apply", "dry-run"])
def test_apply_takes_the_planned_folders_directly_in_a_path_without_a_plan(
    beets_env: BeetsEnv, tmp_path: Path, *, dry_run: bool
) -> None:
    longer = [*RELEASE.tracks, FakeTrack(title="Part III", medium_index=3)]
    release = RELEASE.model_copy(update={"tracks": longer})
    beets_env.write_releases(FakeCatalog(releases=[release]))
    folder = tmp_path / "downloads/drumming"
    parent = tmp_path / "elsewhere"
    copy = parent / "copy"
    ignored = parent / "ignored"
    gone = parent / "gone"
    empty = tmp_path / "empty"
    # The copy has the same files as the folder, so the folder's plan fits it.
    recordings = [*_album(folder), *_album(copy)]
    harness = Harness(
        tmp_path,
        f'beets.config_dir = "{beets_env.root}"',
        f'paths.ignore = ["{ignored}"]',
    )
    proposed = harness.run(lambda ctx: import_folders([folder], ctx=ctx), recordings)
    store = PlanStore(harness.dirs.plans)
    plan = store.load(folder)
    for other in (copy, ignored, gone):
        store.save(plan.model_copy(update={"folder": other}))
    ignored.mkdir()
    empty.mkdir()
    proposing = len(harness.notice_lines())
    options = ApplyOptions(apply=True, dry_run=dry_run)
    code = harness.run(
        lambda ctx: import_folders([parent, folder, empty], options=options, ctx=ctx),
        recordings,
        answers=["n", "n"],
    )
    notices = [
        re.sub(r"\d+ bytes", "B bytes", line)
        for line in harness.notice_lines()[proposing:]
    ]
    removed = "would remove" if dry_run else "removed"
    imported = "would import" if dry_run else "imported"
    assert (proposed, code, notices[:4], notices[-3:], store.folders()) == (
        ExitCode.OK,
        ExitCode.OK,
        [
            (
                f"beets-manager: {removed} the saved plan of each folder"
                " that no longer exists:"
            ),
            f"  {gone}",
            (
                f"beets-manager: skipped {empty}: neither it nor a folder directly"
                " in it has a saved plan"
            ),
            "beets-manager: applying 2 plans (6 files, B bytes)",
        ],
        [
            f"beets-manager: {imported} 0 albums; skipped 2 in 0.0 s",
            f"  {copy}: it is incomplete",
            f"  {folder}: it is incomplete",
        ],
        sorted([folder, copy, ignored, *([gone] if dry_run else [])]),
    )


def test_a_dry_run_skips_a_folder_inside_another_selected_folder(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    beets_env.write_releases(FakeCatalog(releases=[RELEASE]))
    folder = tmp_path / "downloads/drumming"
    inner = folder / "Scans"
    recordings = _album(folder)
    harness = Harness(tmp_path, f'beets.config_dir = "{beets_env.root}"')
    proposed = harness.run(lambda ctx: import_folders([folder], ctx=ctx), recordings)
    store = PlanStore(harness.dirs.plans)
    inner.mkdir()
    store.save(store.load(folder).model_copy(update={"folder": inner}))
    options = ApplyOptions(apply=True, dry_run=True)
    code = harness.run(
        lambda ctx: import_folders([inner, folder], options=options, ctx=ctx),
        recordings,
        answers=["y"],
        edits=[sheet((folder, "noise", "-"))],
    )
    reason = f"it is inside {folder}, another selected folder"
    assert (proposed, code, harness.notice_lines()[-2:], store.folders()) == (
        ExitCode.OK,
        ExitCode.FAILURE,
        [
            "beets-manager: would import 1 album; skipped 1 in 0.0 s",
            f"  {inner}: {reason}",
        ],
        [folder, inner],
    )
