import os
import tomllib
from dataclasses import dataclass
from typing import TYPE_CHECKING

import tomlkit
from beets.library import Item
from beets.library.exceptions import ReadError
from music_manager_runtime.config import describe_invalid
from music_manager_runtime.fs import atomic_write
from pydantic import ValidationError

from beets_manager.text import plural
from beetsplug.manualrelease import parse_release, release_id

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from tomlkit.items import Table
    from tomlkit.toml_document import TOMLDocument

SHEET_NAME = "release.toml"
HEADER = (
    "Describe the release, save the file, then press Enter at the beets-manager",
    "prompt. source is a link to the release or a note on where it comes from.",
    "original_year and each track's artist are optional; a track without an artist",
    "gets albumartist. List each audio file as one track, once by disc and number.",
)
RELEASE_FIELDS = ("label", "catalognum", "albumtype", "media", "source")


@dataclass(frozen=True, slots=True)
class _File:
    """An audio file of the release and its tags, or None when beets cannot read it."""

    path: Path
    item: Item | None

    def text(self, field: str) -> str:
        value = "" if self.item is None else self.item.get(field, "")
        return value if isinstance(value, str) else ""

    def number(self, field: str) -> int:
        value = 0 if self.item is None else self.item.get(field, 0)
        return value if isinstance(value, int) else 0


class BeetsManualSheets:
    """The ``ManualSheets`` of the manualrelease plugin, stored in ``directory``."""

    def __init__(self, directory: Path) -> None:
        self._directory: Path = directory

    def release_id(self, files: Sequence[Path]) -> str:
        return release_id(files)

    def draft(self, release_id: str, files: Sequence[Path]) -> str:
        stored = self._path(release_id)
        if stored.is_file():
            return stored.read_text(encoding="utf-8")
        return tomlkit.dumps(_draft([_read(path) for path in files]))

    def problems(self, text: str, tracks: int) -> tuple[str, ...]:
        try:
            release = parse_release(text)
        except tomllib.TOMLDecodeError as error:
            return (f"{SHEET_NAME}: {error}",)
        except ValidationError as error:
            return tuple(describe_invalid(SHEET_NAME, error).splitlines())
        if (listed := len(release.tracks)) != tracks:
            problem = (
                f"{SHEET_NAME}: tracks: lists {plural(listed, 'track')}; the release"
                f" has {plural(tracks, 'audio file')}"
            )
            return (problem,)
        return ()

    def store(self, release_id: str, text: str) -> None:
        self._directory.mkdir(parents=True, exist_ok=True)
        atomic_write(self._path(release_id), text.encode())

    def _path(self, release_id: str) -> Path:
        return self._directory / f"{release_id}.toml"


def _read(path: Path) -> _File:
    try:
        return _File(path, Item.from_path(os.fsencode(path)))
    except ReadError:
        return _File(path, None)


def _draft(files: Sequence[_File]) -> TOMLDocument:
    """Return the sheet that the tags of ``files`` fill in, as far as they go.

    Each album field gets the first value that a file has for it.
    """
    ordered = sorted(
        files, key=lambda f: (f.number("disc") or 1, f.number("track"), f.path)
    )
    document = tomlkit.document()
    for line in HEADER:
        _ = document.add(tomlkit.comment(line))
    _ = document.add(tomlkit.nl())
    albumartist = _text(ordered, "albumartist") or _text(ordered, "artist")
    _ = document.add("albumartist", albumartist)
    _ = document.add("album", _text(ordered, "album"))
    _ = document.add("year", _number(ordered, "year"))
    if original := _number(ordered, "original_year"):
        _ = document.add("original_year", original)
    else:
        _ = document.add(tomlkit.comment("original_year = 1970"))
    for field in RELEASE_FIELDS:
        _ = document.add(field, _text(ordered, field))
    tracks = tomlkit.aot()
    for position, file in enumerate(ordered, start=1):
        tracks.insert(len(tracks), _track(file, position, albumartist))
    _ = document.add("tracks", tracks)
    return document


def _text(files: Sequence[_File], field: str) -> str:
    return next((text for file in files if (text := file.text(field))), "")


def _number(files: Sequence[_File], field: str) -> int:
    return next((number for file in files if (number := file.number(field))), 0)


def _track(file: _File, position: int, albumartist: str) -> Table:
    table = tomlkit.table()
    _ = table.add("disc", file.number("disc") or 1)
    _ = table.add("number", file.number("track") or position)
    _ = table.add("title", file.text("title") or file.path.stem)
    if (artist := file.text("artist")) and artist != albumartist:
        _ = table.add("artist", artist)
    return table
