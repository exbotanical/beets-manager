import os
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING

from beets import config, metadata_plugins
from beets.autotag.match import AlbumMatch, tag_album
from beets.autotag.source import Source
from beets.library.exceptions import FileOperationError

from beets_manager.adapters.beets.matcher import source_errors
from beets_manager.adapters.beets.records import (
    album_fields,
    album_record,
    assign_fields,
    release_id_text,
)
from beets_manager.adapters.beets.retag import DEFAULT_SOURCE
from beets_manager.common.errors import LibraryError
from beets_manager.core.library.backend import (
    GroupUnlisted,
    ReleaseUnread,
    SourceFailure,
    source_failure_text,
)
from beets_manager.core.library.rematch import (
    KEPT_FIELDS,
    AlbumRematch,
    FileMove,
    ReleaseChange,
    listing_change,
)
from beets_manager.core.lookup.groups import (
    SIDED_FIELD,
    Version,
    alternatives,
    candidate_ids,
    has_sides,
    sided,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from beets.autotag.hooks import TrackInfo
    from beets.library import Album, Item, Library

    from beets_manager.core.library.backend import FieldValue
    from beets_manager.core.lookup.groups import GroupLookup
    from beets_manager.core.lookup.sources import MetadataSource, Sources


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
        album, items = self._load(album_id)
        record = album_record(album)
        before = _text(album.get(SIDED_FIELD))
        label = _source_label(album, items)
        source = self._sources.by_label(label)
        if source is None:
            return AlbumRematch(record, before, None, review=f"{label} is no source")
        current = _current(album, items, source)
        versions = self._versions(album, source, current)
        if isinstance(versions, SourceFailure):
            return AlbumRematch(
                record, before, None, review=source_failure_text(versions)
            )
        group_sided = sided(versions)
        release: ReleaseChange | None = None
        review = ""
        if not keep and has_sides(current) and not group_sided:
            limit = self._groups.limit
            ids = alternatives(versions, current.release_id, limit)
            outcome = self._match(items, ids, forced=False)
            if isinstance(outcome, str):
                review = outcome
            else:
                release = _apply(album, outcome, (source, source), current)
        self._store(album, items, sided=group_sided)
        moves, failure = _move(album, items, write=write, retag=release is not None)
        return AlbumRematch(
            record, before, group_sided, release, moves, review or failure
        )

    def rematch_to(
        self, album_id: int, release_id: str, *, write: bool
    ) -> AlbumRematch:
        album, items = self._load(album_id)
        record = album_record(album)
        before = _text(album.get(SIDED_FIELD))
        chosen = self._chosen(release_id)
        if isinstance(chosen, SourceFailure):
            return AlbumRematch(
                record, before, None, review=source_failure_text(chosen)
            )
        ids, versions = chosen
        outcome = self._match(items, ids, forced=True)
        if isinstance(outcome, str):
            return AlbumRematch(record, before, None, review=outcome)
        new = self._sources.by_label(outcome.info.data_source or "")
        if new is None:
            raise LookupError(outcome.info.data_source)
        group_sided = (
            sided(versions) if versions is not None else self._sided(outcome, new)
        )
        if isinstance(group_sided, SourceFailure):
            return AlbumRematch(
                record, before, None, review=source_failure_text(group_sided)
            )
        old = self._sources.by_label(_source_label(album, items)) or new
        release = _apply(album, outcome, (old, new), _current(album, items, old))
        self._store(album, items, sided=group_sided)
        moves, failure = _move(album, items, write=write, retag=True)
        return AlbumRematch(record, before, group_sided, release, moves, failure)

    def _load(self, album_id: int) -> tuple[Album, list[Item]]:
        album = self._library.get_album(album_id)
        if album is None:
            message = f"the library has no album {album_id}"
            raise LibraryError(message)
        return album, sorted(album.items(), key=lambda item: (item.disc, item.track))

    def _chosen(
        self, text: str
    ) -> tuple[list[str], tuple[Version, ...] | None] | SourceFailure:
        """Return the release IDs that ``text`` names, and the releases of its group.

        A release group of a searched source names its releases, as an import
        orders them; any other text names one release, of a group not yet known.
        """
        for source in self._sources.searched:
            group_id = source.group_id(text)
            if group_id is None:
                continue
            versions = self._groups.groups.versions(source, group_id)
            if isinstance(versions, SourceFailure):
                return versions
            if not versions:
                unlisted = GroupUnlisted(source=source.label, group_id=group_id)
                return SourceFailure(problem=unlisted)
            return list(candidate_ids(versions, self._groups.limit)), versions
        return [text], None

    def _sided(self, match: AlbumMatch, source: MetadataSource) -> bool | SourceFailure:
        """Return whether every release of the matched release's group has sides."""
        info = match.info
        group_id = info.releasegroup_id
        if not group_id:
            alone = Version(release_id_text(info.album_id), (info.media or "",))
            return sided((alone,))
        versions = self._groups.groups.versions(source, str(group_id))
        return versions if isinstance(versions, SourceFailure) else sided(versions)

    def _versions(
        self, album: Album, source: MetadataSource, current: Version
    ) -> tuple[Version, ...] | SourceFailure:
        group_id = _group_id(album, source, current.release_id)
        if isinstance(group_id, SourceFailure):
            return group_id
        if group_id is None:
            return (current,)
        return self._groups.groups.versions(source, group_id)

    def _match(
        self, items: Sequence[Item], ids: Sequence[str], *, forced: bool
    ) -> AlbumMatch | str:
        """Return the best release of ``ids`` for ``items``, or why there is none.

        The release must keep the track listing, and, unless ``forced``, fit at the
        similarity that an import requires.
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
            return "no release that it was matched against fits it"
        best = matches[0]
        name = _release_name(best.info.data_source or "", best.info.album_id)
        similarity = 1 - float(best.distance)
        minimum = 1 - float(config["match"]["medium_rec_thresh"].as_number())
        if similarity < minimum and not forced:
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
        message = errors.messages[0] if errors.messages else None
        unread = ReleaseUnread(
            source=source.label, release_id=release_id, message=message
        )
        return SourceFailure(problem=unread)
    group_id = info.releasegroup_id
    return str(group_id) if group_id else None


def _apply(
    album: Album,
    match: AlbumMatch,
    sources: tuple[MetadataSource, MetadataSource],
    current: Version,
) -> ReleaseChange:
    """Give the album and its items the metadata of ``match``'s release.

    ``sources`` are the source of the album's release and that of the new one.
    They keep ``KEPT_FIELDS``, lose the ID fields of the old source when the
    source changes, and get the fields of the new source's imports.
    """
    old, new = sources
    kept = _kept(album)
    match.apply_metadata()
    match.apply_album_metadata(album)
    fields = {**_stale_ids(old, new), **new.import_fields(), **kept}
    for item in match.items:
        assign_fields(item, fields)
    assign_fields(album, album_fields(fields))
    info = match.info
    before = _release_name(old.label, current.release_id)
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


def _stale_ids(old: MetadataSource, new: MetadataSource) -> dict[str, FieldValue]:
    """Return the ID fields of ``old``, emptied, when the source changes to ``new``."""
    if old is new:
        return {}
    fields: dict[str, FieldValue] = dict.fromkeys(old.id_tags, "")
    if not old.musicbrainz_fields:
        fields[old.id_field] = ""
    return fields


def _source_label(album: Album, items: Sequence[Item]) -> str:
    return album.get("data_source") or _first_source(items) or DEFAULT_SOURCE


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
