from typing import TYPE_CHECKING

import pytest

from beets_manager.core.checks.flacfile import streaminfo_md5
from beets_manager.interfaces.cli.commands.import_ import import_releases
from beets_manager.interfaces.cli.commands.write import write
from beets_manager.workflows.codes import ExitCode
from tests.audio import vorbis_comments
from tests.beets_env import AlbumSpec
from tests.editor import sheet
from tests.interfaces.cli.albums import AlbumFolder
from tests.interfaces.cli.harness import Harness
from tests.plugins.fakesource import FakeCatalog, FakeRelease, FakeTrack
from tests.sources import DISCOGS_SOURCES, TEST_SOURCES

if TYPE_CHECKING:
    from pathlib import Path

    from beets_manager.core.lookup.sources import MetadataSource
    from tests.beets_env import BeetsEnv
    from tests.interfaces.cli.albums import Recordings

# The fields that beets' Discogs source gives a release, and its IDs.
RELEASE_FIELDS: dict[str, str | int | list[str]] = {
    "albumtype": "album",
    "albumtypes": ["album"],
    "albumstatus": "Official",
    "albumdisambig": "remaster",
    "artist_id": "456",
    "releasegroup_id": "77",
}
DISCOGS_IDS: dict[str, str | int | list[str]] = {
    "discogs_albumid": 123,
    "discogs_artistid": 456,
    "discogs_labelid": 789,
}
SOURCE_TAGS = ("musicbrainz_", "discogs_", "releasetype", "releasestatus")


def _release(extra: dict[str, str | int | list[str]]) -> FakeRelease:
    return FakeRelease(
        album_id="123",
        artist="Steve Reich",
        album="Drumming",
        year=1974,
        tracks=[
            FakeTrack(title="Part I", medium_index=1),
            FakeTrack(title="Part II", medium_index=2),
        ],
        extra=extra,
    )


class Library:
    """A library that imported one release through the fake source."""

    def __init__(
        self,
        env: BeetsEnv,
        root: Path,
        sources: tuple[MetadataSource, ...],
        extra: dict[str, str | int | list[str]],
    ) -> None:
        self.env: BeetsEnv = env
        self.root: Path = root
        folder = root / "downloads/drumming"
        release = _release(extra)
        self.recordings: Recordings = AlbumFolder(folder, release).write()
        env.write_releases(FakeCatalog(releases=[release], integer_ids=True))
        self.imported: ExitCode = self.harness(sources).run(
            lambda ctx: import_releases([folder], ctx=ctx),
            self.recordings,
            ["y"],
            [sheet((folder, "noise", "-"))],
        )

    def harness(self, sources: tuple[MetadataSource, ...]) -> Harness:
        harness = Harness(self.root, f'beets.config_dir = "{self.env.root}"')
        harness.sources = sources
        return harness

    def files(self) -> list[Path]:
        library = self.env.open()
        return [
            item.path
            for album in library.albums()
            for item in library.album_items(album.id)
        ]

    def tags(self) -> list[dict[str, list[str]]]:
        return [
            {
                key: values
                for key, values in vorbis_comments(path).items()
                if key.startswith(SOURCE_TAGS)
            }
            for path in self.files()
        ]

    def ids(self) -> tuple[str, int, str]:
        album = self.env.open().albums()[0]
        return album.mb_albumid, album.discogs_albumid, album.manual_id


DISCOGS_TAGS = {
    "discogs_artist_id": ["456"],
    "discogs_label_id": ["789"],
    "discogs_release_id": ["123"],
    "releasestatus": ["Official"],
    "releasetype": ["album"],
}


def _musicbrainz_tags(track: int) -> dict[str, list[str]]:
    return {
        "musicbrainz_albumartistid": ["456"],
        "musicbrainz_albumcomment": ["remaster"],
        "musicbrainz_albumid": ["123"],
        "musicbrainz_albumstatus": ["Official"],
        "musicbrainz_albumtype": ["album"],
        "musicbrainz_artistid": ["456"],
        "musicbrainz_releasegroupid": ["77"],
        "musicbrainz_releasetrackid": [f"123-{track}"],
        "musicbrainz_trackid": [f"123-{track}"],
        "musicbrainz_workid": [""],
        "releasestatus": ["Official"],
        "releasetype": ["album"],
    }


@pytest.mark.parametrize(
    ("sources", "extra", "expected"),
    [
        (
            DISCOGS_SOURCES,
            {**RELEASE_FIELDS, **DISCOGS_IDS},
            ([DISCOGS_TAGS, DISCOGS_TAGS], ("", 123, "")),
        ),
        (
            TEST_SOURCES,
            RELEASE_FIELDS,
            ([_musicbrainz_tags(1), _musicbrainz_tags(2)], ("123", 0, "")),
        ),
    ],
    ids=["discogs", "musicbrainz"],
)
def test_only_a_musicbrainz_release_gets_musicbrainz_tags(
    beets_env: BeetsEnv,
    tmp_path: Path,
    sources: tuple[MetadataSource, ...],
    extra: dict[str, str | int | list[str]],
    expected: tuple[list[dict[str, list[str]]], tuple[str, int, str]],
) -> None:
    library = Library(beets_env, tmp_path, sources, extra)
    assert (library.imported, library.tags(), library.ids()) == (
        ExitCode.OK,
        *expected,
    )


def _write(library: Library, *, dry_run: bool) -> tuple[ExitCode, list[str], list[str]]:
    harness = library.harness(DISCOGS_SOURCES)
    code = harness.run(lambda ctx: write(dry_run=dry_run, ctx=ctx))
    return code, harness.output_lines(), harness.notice_lines()


def test_write_dry_run_lists_the_changes_and_changes_nothing(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    library = Library(beets_env, tmp_path, TEST_SOURCES, RELEASE_FIELDS)
    before = [path.read_bytes() for path in library.files()]
    code, output, notices = _write(library, dry_run=True)
    assert (
        code,
        [line for line in output if line.startswith("  set ")],
        [line for line in output if "DISCOGS" in line or "MUSICBRAINZ_ALBUMID" in line],
        notices[-1],
        [path.read_bytes() for path in library.files()] == before,
        library.ids(),
    ) == (
        ExitCode.OK,
        [
            "  set discogs_albumid: (empty) -> 123",
            "  set discogs_artistid: (empty) -> 456",
            "  set mb_albumid: 123 -> (empty)",
            "  set mb_albumartistid: 456 -> (empty)",
            "  set mb_releasegroupid: 77 -> (empty)",
            "  set mb_albumartistids: 456 -> (empty)",
        ],
        [
            "    DISCOGS_ARTIST_ID: (absent) -> 456",
            "    DISCOGS_RELEASE_ID: (absent) -> 123",
            "    MUSICBRAINZ_ALBUMID: 123 -> (absent)",
        ]
        * 2,
        "beets-manager: would rewrite 2 files of 1 album; 0 albums unchanged",
        True,
        ("123", 0, ""),
    )


def test_write_rewrites_only_the_tags_and_a_second_run_changes_nothing(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    library = Library(beets_env, tmp_path, TEST_SOURCES, RELEASE_FIELDS)
    streams = [streaminfo_md5(path) for path in library.files()]
    first = _write(library, dry_run=False)
    tags = library.tags()
    second = _write(library, dry_run=False)
    assert (
        first[0],
        first[2][-1],
        tags,
        library.ids(),
        [streaminfo_md5(path) for path in library.files()] == streams,
        second[2][-1],
    ) == (
        ExitCode.OK,
        "beets-manager: rewrote 2 files of 1 album; 0 albums unchanged",
        [
            {
                "discogs_artist_id": ["456"],
                "discogs_release_id": ["123"],
                "releasestatus": ["Official"],
                "releasetype": ["album"],
            }
        ]
        * 2,
        ("", 123, ""),
        True,
        "beets-manager: rewrote 0 files of 0 albums; 1 album unchanged",
    )


@pytest.mark.parametrize("data_source", ["Discogs", ""], ids=["discogs", "default"])
def test_write_fails_on_a_file_that_it_cannot_read(
    beets_env: BeetsEnv, tmp_path: Path, data_source: str
) -> None:
    folder = beets_env.music / "Steve Reich/Drumming"
    flexible = {"data_source": data_source} if data_source else {}
    spec = AlbumSpec("Steve Reich", "Drumming", folder, flexible=flexible)
    _ = beets_env.add_album(spec)
    harness = Harness(tmp_path, f'beets.config_dir = "{beets_env.root}"')
    assert harness.run(lambda ctx: write(ctx=ctx)) == ExitCode.FAILURE
