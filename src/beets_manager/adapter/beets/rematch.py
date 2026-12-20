import os
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING

from beets import config, metadata_plugins
from beets.autotag.match import AlbumMatch, tag_album
from beets.autotag.source import Source
from beets.library.exceptions import FileOperationError

from beets_manager.adapter.beets.matcher import source_errors
from beets_manager.adapter.beets.records import (
    album_fields,
    album_record,
    assign_fields,
    release_id_text,
)
from beets_manager.adapter.beets.retag import DEFAULT_SOURCE
from beets_manager.errors import LibraryError
from beets_manager.library.backend import SourceFailure
from beets_manager.library.rematching import (
    KEPT_FIELDS,
    AlbumRematch,
    FileMove,
    ReleaseChange,
    listing_change,
)
from beets_manager.lookup.groups import (
    SIDED_FIELD,
    Version,
    alternatives,
    has_sides,
    sided,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from beets.autotag.hooks import TrackInfo
    from beets.library import Album, Item, Library

    from beets_manager.library.backend import FieldValue
    from beets_manager.lookup.groups import GroupLookup
    from beets_manager.lookup.sources import MetadataSource, Sources


# The fields of an album's own release that beets compares with each candidate
# (beets/autotag/distance.py:426-533); a rematch blanks them in the copies that it
# scores, so that the files are scored as a download's are.
RELEASE_FIELDS: Mapping[str, str | int] = MappingProxyType(
    {
        "mb_albumid": "",
        "mb_trackid": "",
        "mb_releasetrackid": "",
        "media": "",
        "country": "",
        "label": "",
        "catalognum": "",
        "albumdisambig": "",
        "disc": 0,
        "disctotal": 0,
        "year": 0,
    }
)


class BeetsRematcher:
    """A ``Rematcher`` of the albums of one beets library.

    The library is the live one, or a scratch copy for a run that changes no file.
    """

    def __init__(self, library: Library, sources: Sources, groups: GroupLookup) -> None:
        self._library: Library = library
        self._sources: Sources = sources
        self._groups: GroupLookup = groups

    def rematch(self, album_id: int, *, keep: bool, write: bool) -> AlbumRematch:
        album = self._library.get_album(album_id)
        if album is None:
            message = f"the library has no album {album_id}"
            raise LibraryError(message)
        items = sorted(album.items(), key=lambda item: (item.disc, item.track))
        record = album_record(album)
        before = _text(album.get(SIDED_FIELD))
        label = album.get("data_source") or _first_source(items) or DEFAULT_SOURCE
        source = self._sources.by_label(label)
        if source is None:
            return AlbumRematch(record, before, None, review=f"{label} is no source")
        current = _current(album, items, source)
        versions = self._versions(album, source, current)
        if isinstance(versions, SourceFailure):
            return AlbumRematch(record, before, None, review=versions.message)
        group_sided = sided(versions)
        release: ReleaseChange | None = None
        review = ""
        if not keep and has_sides(current) and not group_sided:
            limit = self._groups.limit
            ids = alternatives(versions, current.release_id, limit)
            outcome = self._match(items, ids)
            if isinstance(outcome, str):
                review = outcome
            else:
                release = _apply(album, outcome, source, current)
        self._store(album, items, sided=group_sided)
        moves, failure = _move(album, items, write=write, retag=release is not None)
        return AlbumRematch(
            record, before, group_sided, release, moves, review or failure
        )

    def _versions(
        self, album: Album, source: MetadataSource, current: Version
    ) -> tuple[Version, ...] | SourceFailure:
        group_id = _group_id(album, source, current.release_id)
        if isinstance(group_id, SourceFailure):
            return group_id
        if group_id is None:
            return (current,)
        return self._groups.groups.versions(source, group_id)

    def _match(self, items: Sequence[Item], ids: Sequence[str]) -> AlbumMatch | str:
        """Return the best release of ``ids`` for ``items``, or why there is none.

        The release must fit as an import requires and keep the track listing.
        """
        originals = {_without_release(item): item for item in items}
        with source_errors() as errors:
            proposal = tag_album(
                Source.from_items(list(originals)), search_ids=list(ids)
            )
        matches = [
            match
            for match in proposal.candidates
            if isinstance(match, AlbumMatch)
            and self._sources.by_label(match.info.data_source or "")
        ]
        if not matches:
            if errors.messages:
                return f"metadata source error: {errors.messages[0]}"
            return "no release of its group without sides fits it"
        best = matches[0]
        name = _release_name(best.info.data_source or "", best.info.album_id)
        similarity = 1 - float(best.distance)
        minimum = 1 - float(config["match"]["medium_rec_thresh"].as_number())
        if similarity < minimum:
            return f"{name} fits it {similarity:.1%}, below {minimum:.1%}"
        new_order = sorted(best.mapping, key=lambda item: _position(best.mapping[item]))
        change = listing_change(
            [_path(item.path) for item in items],
            [_path(item.path) for item in new_order],
            unmatched_files=len(best.extra_items),
            unmatched_tracks=len(best.extra_tracks),
        )
        if change is not None:
            return f"{name}: {change}"
        return AlbumMatch(
            best.distance,
            best.info,
            {originals[copy]: track for copy, track in best.mapping.items()},
        )

    def _store(self, album: Album, items: Sequence[Item], *, sided: bool) -> None:
        with self._library.transaction():
            for item in items:
                assign_fields(item, {SIDED_FIELD: sided})
                item.store()
            assign_fields(album, {SIDED_FIELD: sided})
            album.store()


def _group_id(
    album: Album, source: MetadataSource, release_id: str
) -> str | SourceFailure | None:
    """Return the ID of the album's release group, or None when it has none.

    Only a source that keeps the MusicBrainz fields stores it; for another, the
    source is asked for the album's release.
    """
    if not source.searches:
        return None
    stored = album.get("mb_releasegroupid") if source.musicbrainz_fields else ""
    if stored:
        return str(stored)
    with source_errors() as errors:
        info = metadata_plugins.album_for_id(release_id, source.label)
    if info is None:
        message = errors.messages[0] if errors.messages else "it is not found"
        return SourceFailure(f"{source.label} release {release_id}: {message}")
    group_id = info.releasegroup_id
    return str(group_id) if group_id else None


def _apply(
    album: Album, match: AlbumMatch, source: MetadataSource, current: Version
) -> ReleaseChange:
    """Give the album and its items the metadata of ``match``'s release.

    They keep ``KEPT_FIELDS``, and get the fields of the source's imports.
    """
    kept = _kept(album)
    match.apply_metadata()
    match.apply_album_metadata(album)
    fields = {**source.import_fields(), **kept}
    for item in match.items:
        assign_fields(item, fields)
    assign_fields(album, album_fields(fields))
    info = match.info
    before = _release_name(source.label, current.release_id)
    after = _release_name(info.data_source or "", info.album_id)
    formats = ", ".join(filter(None, current.formats))
    return ReleaseChange(
        before=f"{before} ({formats})",
        after=f"{after} ({info.media or ''})",
        similarity=1 - float(match.distance),
    )


def _move(
    album: Album, items: Sequence[Item], *, write: bool, retag: bool
) -> tuple[tuple[FileMove, ...], str]:
    """Return the files whose path changes, and why writing them failed, if so.

    With ``write``, a retagged album's files are written, and every file moves.
    """
    moves = tuple(
        FileMove(source, destination)
        for item in items
        if (source := _path(item.path)) != (destination := _path(item.destination()))
    )
    if not write:
        return moves, ""
    try:
        if retag:
            for item in items:
                item.write()
        album.move()
    except FileOperationError as error:
        return moves, f"cannot write or move its files: {error}"
    return moves, ""


def _without_release(item: Item) -> Item:
    blank = item.copy()
    blank.update(dict(RELEASE_FIELDS))
    return blank


def _current(album: Album, items: Sequence[Item], source: MetadataSource) -> Version:
    formats = tuple(dict.fromkeys(str(item.get("media") or "") for item in items))
    return Version(release_id_text(album.get(source.id_field) or None), formats)


def _kept(album: Album) -> dict[str, FieldValue]:
    kept: dict[str, FieldValue] = {}
    for key in KEPT_FIELDS:
        if key == "genres":
            kept[key] = tuple(album.genres)
        elif (value := album.get(key)) is not None:
            kept[key] = value
    return kept


def _first_source(items: Sequence[Item]) -> str:
    return str(items[0].get("data_source") or "") if items else ""


def _position(track: TrackInfo) -> tuple[int, int]:
    return track.medium or 1, track.medium_index or track.index or 0


def _release_name(source: str, release_id: object) -> str:
    return f"{source} {release_id_text(release_id)}"


def _text(value: object) -> str:
    return "" if value is None else str(value)


def _path(value: bytes) -> Path:
    return Path(os.fsdecode(value))
