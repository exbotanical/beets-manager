import glob
import os
import tomllib
from dataclasses import dataclass
from typing import TYPE_CHECKING

import tomlkit
from music_manager_runtime.testing import Recording

from beets_manager.core.plan.store import ResultStore
from tests.audio import id3v1
from tests.beets_env import AlbumSpec
from tests.fakes import piped
from tests.interfaces.cli.albums import JPEG, PNG, AlbumFolder, release
from tests.interfaces.web.harness import WebHarness
from tests.plugins.fakesource import FakeCatalog

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from tests.beets_env import BeetsEnv
    from tests.plugins.fakesource import FakeRelease

READY = release("rel-drumming", "Steve Reich", "Drumming", ["Part I", "Part II"])
WARNED = release("rel-18", "Steve Reich", "Music for 18 Musicians", ["Pulses"])
REPLACING = release("rel-trains", "Steve Reich", "Different Trains", ["America"])
INCOMPLETE = release("rel-in-c", "Terry Riley", "In C", ["In C", "Coda"])
# The catalog's In C has a track that the download lacks.
INCOMPLETE_LISTED = release(
    "rel-in-c", "Terry Riley", "In C", ["In C", "Coda", "Reprise"]
)
OVERRIDABLE = release("rel-phaedra", "Tangerine Dream", "Phaedra", ["Phaedra"])
INFECTED = release("rel-zuckerzeit", "Cluster", "Zuckerzeit", ["Hollywood"])
# Last in the catalog, past the catalog's search limit of six, so that only its ID
# finds it.
UNIDENTIFIED = release("rel-ralf", "Kraftwerk", "Ralf und Florian", ["Ananas"])
IGNORED = release("rel-tago", "Can", "Tago Mago", ["Mushroom"])
UNDECODABLE = release("rel-re", "Café Tacvba", "Re", ["La Ingrata"])
# A folder whose lookup cache file cannot be read, so that its release is skipped.
SKIPPED_NAME = "Popol Vuh - Hosianna Mantra"
HOSIANNA = release("rel-hosianna", "Popol Vuh", "Hosianna Mantra", ["Ah!"])
# A failed release in no catalog whose name, failed checks, and check error are long.
LONG_NAME = (
    "The Hilliard Ensemble [ECM New Series 1385] (2024 Remaster) [24-96 FLAC]"
    " {Deluxe Edition, Bonus Tracks} - Perotin Leonin"
)
LONG = release(
    "rel-perotin",
    "The Hilliard Ensemble",
    "Perotin",
    ["Viderunt omnes", "Sederunt principes", "Alleluia Posui adiutorium"],
)
# What `file` says of the content of LONG's third file: 300 characters that name no
# audio format.
LONG_CONTENT = (
    "ISO-8859 text, with very long lines (4096), with CRLF, LF line terminators, "
    + "with escape sequences, with overstriking, " * 6
)[:300]
RUBYCON = release("lib-rubycon", "Tangerine Dream", "Rubycon", ["Rubycon"])
MINGUS = release("lib-mingus", "Charles Mingus", "Mingus Ah Um", ["Fables"])

# Folder names that are not UTF-8, which the pages read as cp1252.
UNDECODABLE_NAME = os.fsdecode(b"Caf\xe9 Tacvba - Re")
UNDECODABLE_SCANS_NAME = os.fsdecode(b"Caf\xe9 Tacvba - Re (scans)")
KNOWN_GENRES = ("Zeuhl", "Krautrock")
KNOWN_CATEGORIES = ("Jazz", "Contemporary Experimental")
# Fewer than check.max_damaged_frames, so a warning; more, so a failure.
WARNED_FRAMES = 3
FAILED_FRAMES = 51


@dataclass(frozen=True, slots=True)
class Pace:
    """How long the recorded tools, the lookups, and the tag writes take."""

    tool_seconds: float = 0
    lookup_seconds: float = 0
    write_seconds: float = 0


INSTANT = Pace()
# Slow enough that the pages show each state of a row of a run.
DEV_PACE = Pace(tool_seconds=0.3, lookup_seconds=1.0, write_seconds=0.5)


@dataclass(frozen=True, slots=True)
class Folders:
    """The download folders of the environment, by what the web app shows of each.

    ``undecodable``, whose name is not UTF-8, is a ready release;
    ``undecodable_scans``, whose name is not UTF-8 either, and ``empty`` have no
    audio files; ``skipped`` has a lookup cache file that cannot be read; ``ignored``
    is in paths.ignore.
    """

    ready: Path
    warned: Path
    replacing: Path
    incomplete: Path
    unidentified: Path
    overridable: Path
    infected: Path
    undecodable: Path
    undecodable_scans: Path
    skipped: Path
    empty: Path
    ignored: Path
    long_failed: Path

    def listed(self) -> list[Path]:
        """Return the folders that the home view lists, in its order."""
        folders = [
            self.ready,
            self.warned,
            self.replacing,
            self.incomplete,
            self.unidentified,
            self.overridable,
            self.infected,
            self.undecodable,
            self.undecodable_scans,
            self.skipped,
            self.empty,
            self.long_failed,
        ]
        return sorted(folders, key=os.fsencode)


@dataclass(frozen=True, slots=True)
class Environment:
    """The web app on a seeded library and a folder of downloads in each state.

    The library has albums with genres and categories, one of which a download
    replaces; config.toml sets known genres and categories.
    """

    web: WebHarness
    folders: Folders
    # The album that the download in ``folders.replacing`` replaces.
    replaced: Path


def environment(
    env: BeetsEnv, root: Path, *config: str, pace: Pace = INSTANT
) -> Environment:
    """Write the environment's library, downloads, and config.toml into ``root``."""
    downloads = root / "downloads"
    ignored = downloads / "Can - Tago Mago (incomplete)"
    web = WebHarness(
        env,
        root,
        f"paths.ignore = {_toml_array([str(ignored)])}",
        f"vocabulary.known_genres = {_toml_array(KNOWN_GENRES)}",
        f"vocabulary.known_categories = {_toml_array(KNOWN_CATEGORIES)}",
        *config,
    )
    web.tool_seconds = pace.tool_seconds
    _tabulate(web.config_file)
    replaced = _seed_library(env)
    folders = _write_downloads(web, ignored)
    web.releases = [
        READY,
        WARNED,
        REPLACING,
        INCOMPLETE_LISTED,
        OVERRIDABLE,
        UNDECODABLE,
        UNIDENTIFIED,
    ]
    catalog = FakeCatalog(
        releases=web.releases,
        search_limit=6,
        lookup_seconds=pace.lookup_seconds,
        write_seconds=pace.write_seconds,
    )
    env.write_releases(catalog)
    return Environment(web, folders, replaced)


def _write_downloads(web: WebHarness, ignored: Path) -> Folders:
    seconds = web.tool_seconds
    ready = web.write(
        AlbumFolder(
            web.downloads / "Steve Reich - Drumming",
            READY,
            seconds=seconds,
            trailer=id3v1(),
        )
    )
    warned = web.folder("Steve Reich - Music for 18 Musicians", WARNED)
    replacing = web.write(
        AlbumFolder(
            web.downloads / "Steve Reich - Different Trains",
            REPLACING,
            {"cover.jpg": JPEG, "back.png": PNG},
            ["notes.txt"],
            seconds=seconds,
        )
    )
    incomplete = web.folder("Terry Riley - In C", INCOMPLETE)
    unidentified = web.folder("Kraftwerk - Ralf und Florian", UNIDENTIFIED)
    overridable = web.folder("Tangerine Dream - Phaedra", OVERRIDABLE)
    infected = web.folder("Cluster - Zuckerzeit", INFECTED)
    undecodable = web.folder(UNDECODABLE_NAME, UNDECODABLE)
    undecodable_scans = web.downloads / UNDECODABLE_SCANS_NAME
    undecodable_scans.mkdir()
    notes = undecodable_scans / "notes.txt"
    _ = notes.write_text("scans to follow\n", encoding="utf-8")
    skipped = web.folder(SKIPPED_NAME, HOSIANNA)
    cache_file = ResultStore(web.harness.dirs.lookup_results).path(skipped)
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    _ = cache_file.write_text("{", encoding="utf-8")
    empty = web.downloads / "Untitled"
    empty.mkdir()
    long_failed = web.folder(LONG_NAME, LONG)
    _ = AlbumFolder(ignored, IGNORED).write()
    web.damage(warned / "01.flac", WARNED_FRAMES)
    web.damage(overridable / "01.flac", FAILED_FRAMES)
    _fail_three_checks(web, long_failed)
    web.infect(infected / "01.flac")
    return Folders(
        ready=ready,
        warned=warned,
        replacing=replacing,
        incomplete=incomplete,
        unidentified=unidentified,
        overridable=overridable,
        infected=infected,
        undecodable=undecodable,
        undecodable_scans=undecodable_scans,
        skipped=skipped,
        empty=empty,
        ignored=ignored,
        long_failed=long_failed,
    )


def _fail_three_checks(web: WebHarness, folder: Path) -> None:
    """Have the decode, flac, and content checks fail, each on one file of ``folder``.

    The content check reports LONG_CONTENT.
    """
    web.damage(folder / "01.flac", FAILED_FRAMES)
    untested = Recording(returncode=1, seconds=web.tool_seconds)
    content = Recording(stdout=LONG_CONTENT.encode() + b"\n")
    web.recordings = [
        (("*/flac", "-t", piped(glob.escape(str(folder / "02.flac")))), untested),
        (("*/file", "-b", "--", glob.escape(str(folder / "03.flac"))), content),
        *web.recordings,
    ]


def _seed_library(env: BeetsEnv) -> Path:
    """Add the library's albums; return the folder of the one that is replaced."""
    replaced = _library_album(env, REPLACING, ("Minimalism",), "Western Art Music")
    _ = _library_album(env, RUBYCON, ("Berlin School", "Ambient"), "Electronic")
    _ = _library_album(env, MINGUS, ("Hard Bop",), "Jazz")
    return replaced


def _library_album(
    env: BeetsEnv, album: FakeRelease, genres: tuple[str, ...], category: str
) -> Path:
    folder = env.music / album.artist / album.album
    titles = [track.title for track in album.tracks]
    spec = AlbumSpec(
        album.artist,
        album.album,
        folder,
        titles=titles,
        genres=genres,
        flexible={"category": category},
    )
    _ = env.add_album(spec)
    folder.mkdir(parents=True)
    for number, title in enumerate(titles, start=1):
        _ = (folder / f"{number:02} {title}.flac").write_bytes(b"16-bit")
    return folder


def _tabulate(config: Path) -> None:
    """Rewrite ``config`` with one table per section, as a person writes it.

    The harness writes dotted keys, which split a table in parts that the Settings
    page refuses to edit.
    """
    table = tomllib.loads(config.read_text(encoding="utf-8"))
    _ = config.write_text(tomlkit.dumps(table), encoding="utf-8")


def _toml_array(values: Sequence[str]) -> str:
    return tomlkit.item(list(values)).as_string()
