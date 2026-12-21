import os
from collections.abc import Iterable
from pathlib import Path
from typing import TYPE_CHECKING

from beets import config
from beets.library.exceptions import FileOperationError
from mediafile import MediaFile, UnreadableFileError

from beets_manager.adapters.beets.records import (
    album_fields,
    album_record,
    assign_fields,
)
from beets_manager.adapters.beets.tags import source_tags
from beets_manager.common.errors import LibraryError
from beets_manager.core.library.backend import PlannedTags
from beets_manager.core.library.retag import (
    AlbumTags,
    FieldChange,
    FileTags,
    TagChange,
)
from beetsplug.manualrelease import manual_tags

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from beets.library import Album, Item, Library
    from mutagen import FileType

    from beets_manager.core.library.backend import FieldValue
    from beets_manager.core.lookup.sources import Sources

# The data source of an album that names none (beetsplug/mbsync.py, albums()).
DEFAULT_SOURCE = "MusicBrainz"
UNREADABLE_TAGS = "cannot read the tags"
# The fields that the review chooses, which a preview of an import leaves out; beets
# 2.14 items have genres and no genre field.
GENRE_FIELDS = frozenset({"genres"})


class BeetsRetagger:
    """A ``Retagger`` of the albums of one beets library.

    An album of a source without ``musicbrainz_fields`` gets each of the source's
    ID fields that is empty from the MusicBrainz field that beets filled, then
    empty MusicBrainz ID fields. Its files then get the tags that beets writes and
    that the write listeners of beets-manager set; other plugins' write listeners
    run only when a file is written.
    """

    def __init__(self, library: Library, sources: Sources) -> None:
        self._library: Library = library
        self._sources: Sources = sources

    def retag(self, album_id: int, *, write: bool) -> AlbumTags:
        album = self._library.get_album(album_id)
        if album is None:
            message = f"the library has no album {album_id}"
            raise LibraryError(message)
        items = list(album.items())
        fields = self._fields(album, items)
        changes = _field_changes(album, fields)
        for item in items:
            assign_fields(item, fields)
        assign_fields(album, album_fields(fields))
        files = tuple(_file_tags(item) for item in items)
        if write:
            files = self._write(album, items, files)
        return AlbumTags(album_record(album), changes, files)

    def _fields(self, album: Album, items: list[Item]) -> dict[str, FieldValue]:
        first = items[0].get("data_source", "") if items else ""
        label = album.get("data_source", "") or first or DEFAULT_SOURCE
        source = self._sources.by_label(label)
        if source is None or source.musicbrainz_fields:
            return {}
        fields: dict[str, FieldValue] = {
            target: str(value)
            for target, origin in source.id_sources.items()
            if not album.get(target) and (value := album.get(origin))
        }
        fields.update(source.import_fields())
        return fields

    def _write(
        self, album: Album, items: list[Item], files: tuple[FileTags, ...]
    ) -> tuple[FileTags, ...]:
        with self._library.transaction():
            for item in items:
                item.store()
            album.store()
        return tuple(
            _written(item, file) if file.changes else file
            for item, file in zip(items, files, strict=True)
        )


def _field_changes(
    album: Album, fields: dict[str, FieldValue]
) -> tuple[FieldChange, ...]:
    changes: list[FieldChange] = []
    for field, value in album_fields(fields).items():
        before = _text(album.get(field, ""))
        after = _text(value)
        if before != after:
            changes.append(FieldChange(field, before, after))
    return tuple(changes)


def _text(value: FieldValue | list[str] | None) -> str:
    if isinstance(value, list | tuple):
        return "; ".join(value)
    return "" if value in {None, 0} else str(value)


def _file_tags(item: Item) -> FileTags:
    """Return how writing ``item`` changes its file, which stays as it is."""
    path = Path(os.fsdecode(item.path))
    try:
        mediafile = _media_file(path)
    except UnreadableFileError as error:
        return FileTags(path, (), f"{UNREADABLE_TAGS}: {error}")
    tags = _written_tags(item, frozenset())
    before = _raw(mediafile.mgfile)
    mediafile.update(tags)
    return FileTags(path, _raw_changes(before, _raw(mediafile.mgfile)))


def planned_tags(item: Item) -> PlannedTags:
    """Return how importing ``item`` changes its file's tags, apart from its genres.

    The file stays as it is.
    """
    try:
        mediafile = _media_file(Path(os.fsdecode(item.path)))
    except UnreadableFileError as error:
        return PlannedTags(
            normalized=(), raw=(), genres=(), error=f"{UNREADABLE_TAGS}: {error}"
        )
    tags = _written_tags(item, GENRE_FIELDS)
    raw_before = _raw(mediafile.mgfile)
    fields_before = {key: _field_values(getattr(mediafile, key)) for key in tags}
    genres = tuple(mediafile.genres or ())
    mediafile.update(tags)
    fields_after = {key: _field_values(getattr(mediafile, key)) for key in tags}
    normalized = tuple(
        TagChange(key, fields_before[key], fields_after[key])
        for key in sorted(tags)
        if fields_before[key] != fields_after[key]
    )
    raw = _raw_changes(raw_before, _raw(mediafile.mgfile))
    return PlannedTags(normalized=normalized, raw=raw, genres=genres)


def raw_genre_changes(
    source: Path, genres: Sequence[str]
) -> tuple[tuple[TagChange, ...], str]:
    """Return how writing ``genres`` changes the tags of ``source``, by raw key.

    The second value says why the file's tags were not read; the file stays as it is.
    """
    try:
        mediafile = _media_file(source)
    except UnreadableFileError as error:
        return (), f"{UNREADABLE_TAGS}: {error}"
    before = _raw(mediafile.mgfile)
    mediafile.update({"genres": list(genres)})
    return _raw_changes(before, _raw(mediafile.mgfile)), ""


def _media_file(path: Path) -> MediaFile:
    return MediaFile(str(path), id3v23=config["id3v23"].get(bool))


def _written_tags(item: Item, omitted: frozenset[str]) -> dict[str, object]:
    """Return the tags that writing ``item`` gives its file, without ``omitted``."""
    writable = set(MediaFile.fields()) - source_tags().added - omitted
    tags: dict[str, object] = {k: v for k, v in dict(item).items() if k in writable}
    source_tags().retag(item, tags)
    manual_tags(item, tags)
    return tags


def _raw_changes(
    before: Mapping[str, tuple[str, ...]], after: Mapping[str, tuple[str, ...]]
) -> tuple[TagChange, ...]:
    keys = sorted(before.keys() | after.keys())
    return tuple(
        TagChange(key, before.get(key, ()), after.get(key, ()))
        for key in keys
        if before.get(key, ()) != after.get(key, ())
    )


def _field_values(value: object) -> tuple[str, ...]:
    """Return a mediafile field's value as text: none, each value of a list, or one."""
    if value is None:
        return ()
    if isinstance(value, Iterable) and not isinstance(value, str | bytes):
        return tuple(map(str, value))
    return (str(value),)


def _written(item: Item, file: FileTags) -> FileTags:
    try:
        item.write()
    except FileOperationError as error:
        return FileTags(file.path, file.changes, f"cannot write the tags: {error}")
    item.store()
    return file


def _raw(file: FileType) -> dict[str, tuple[str, ...]]:
    """Return the values of each tag of ``file``, by its upper-case key.

    mutagen prints a file's stream, then one ``key=value`` line per tag value.
    """
    raw: dict[str, tuple[str, ...]] = {}
    for line in file.pprint().splitlines()[1:]:
        key, _, value = line.partition("=")
        raw[key.upper()] = (*raw.get(key.upper(), ()), value)
    return raw
