import logging
import os
from collections import Counter
from collections.abc import Iterable
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, override

from beets import config
from beets import logging as beets_logging
from beets.autotag.match import AlbumMatch, tag_album
from beets.autotag.source import Source
from beets.dbcore.query import MatchQuery, Query
from beets.library import Album, Item
from beets.library.exceptions import ReadError
from beets.util import unique_path

from beets_manager.adapters.beets.gateway import BeetsLibrary
from beets_manager.adapters.beets.paths import rendered_segments
from beets_manager.adapters.beets.records import (
    album_fields,
    album_record,
    assign_fields,
    release_id_text,
)
from beets_manager.adapters.beets.retag import planned_tags, raw_genre_changes
from beets_manager.common.errors import LibraryError
from beets_manager.core.library.backend import (
    AssignedFile,
    Candidate,
    ChosenFile,
    EmptyGroup,
    MatchedFile,
    MatchReport,
    NoCandidates,
    NoMatch,
    PlannedFile,
    SourceError,
    SourceFailed,
    SourceFailure,
    Track,
    UnreadableFiles,
    source_failure_text,
)
from beets_manager.core.lookup.groups import SIDED_FIELD, Version, candidate_ids, sided

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Mapping, Sequence
    from contextlib import AbstractContextManager

    from beets.autotag.hooks import AlbumInfo, TrackInfo
    from beets.library import Library

    from beets_manager.core.library.backend import FieldValue, MatchOutcome, StoredValue
    from beets_manager.core.library.records import AlbumRecord
    from beets_manager.core.lookup.groups import GroupLookup
    from beets_manager.core.lookup.sources import MetadataSource, Sources

log = logging.getLogger(__name__)

# beets logs a metadata source's exception with one of these prefixes and drops it:
# "Error in 'MusicBrainz.candidates': ..." (beets/metadata_plugins.py:74), and
# "Error searching MusicBrainz: ..." (beets/metadata_plugins.py:431).
CALL_ERROR_PREFIX = "Error in '"
SEARCH_ERROR_PREFIX = "Error searching "
# The fields of an item that a match result does not keep: its rows and its file.
UNSTORED_FIELDS = frozenset({"id", "album_id", "path"})
GENRES = "genres"


class _SourceErrors(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.ERROR)
        self.messages: list[str] = []
        self.sources: dict[str, None] = {}
        self.first: SourceFailure | None = None

    @override
    def emit(self, record: logging.LogRecord) -> None:
        message = record.getMessage()
        if (source := _failed_source(message)) is not None:
            self.messages.append(message)
            self.sources[source] = None
            if self.first is None:
                error = SourceError(source=source, message=message)
                self.first = SourceFailure(problem=error)


class BeetsMatcher:
    """Matches folders with beets' autotagger and previews their library paths.

    Only the candidates of registered ``sources`` count. A release ID that names a
    release group of a searched source matches against the releases of that group
    that ``groups`` selects. The library is a scratch copy: a preview adds the
    album to it and removes it again.
    """

    def __init__(
        self,
        library: Library,
        fork: Callable[[], AbstractContextManager[Library]],
        sources: Sources,
        groups: GroupLookup,
    ) -> None:
        self._library: Library = library
        self._fork: Callable[[], AbstractContextManager[Library]] = fork
        self._sources: Sources = sources
        self._groups: GroupLookup = groups
        self._last: AlbumMatch | None = None
        self._source: MetadataSource | None = None
        self._sided: bool = False

    def match(self, files: Sequence[Path], release_id: str | None) -> MatchOutcome:
        self._last = None
        self._source = None
        self._sided = False
        try:
            items = [Item.from_path(os.fsencode(path)) for path in files]
        except ReadError as error:
            return NoMatch(UnreadableFiles(error=str(error)))
        tag_genres = _most_frequent(genre for item in items for genre in item.genres)
        search_ids = self._search_ids(release_id)
        if isinstance(search_ids, NoMatch):
            return search_ids
        with source_errors() as errors:
            proposal = tag_album(Source.from_items(items), search_ids=search_ids)
        matches = [
            (match, source)
            for match in proposal.candidates
            if isinstance(match, AlbumMatch)
            and (source := self._sources.by_label(match.info.data_source or ""))
        ]
        failed = tuple(errors.sources)
        if not matches:
            if errors.first is not None:
                return NoMatch(SourceFailed(failure=errors.first), failed)
            return NoMatch(NoCandidates())
        best, source = matches[0]
        self._last = best
        self._source = source
        self._sided = self._release_sided(best.info, source)
        return self._report(
            best, source, [match for match, _ in matches], tag_genres, failed
        )

    def _search_ids(self, release_id: str | None) -> list[str] | NoMatch:
        """Return the release IDs that beets matches against; none makes it search."""
        if release_id is None:
            return []
        for source in self._sources.searched:
            group_id = source.group_id(release_id)
            if group_id is None:
                continue
            versions = self._groups.groups.versions(source, group_id)
            if isinstance(versions, SourceFailure):
                return NoMatch(SourceFailed(failure=versions), (source.label,))
            if not versions:
                return NoMatch(EmptyGroup(source=source.label, group_id=group_id))
            return list(candidate_ids(versions, self._groups.limit))
        return [release_id]

    def _release_sided(self, info: AlbumInfo, source: MetadataSource) -> bool:
        """Return whether every release of the group of ``info`` has sides.

        A release of no group is the only release of its music. A group whose
        releases cannot be listed counts as one without sides.
        """
        group_id = info.releasegroup_id
        if not group_id:
            alone = Version(release_id_text(info.album_id), (info.media or "",))
            return sided((alone,))
        versions = self._groups.groups.versions(source, str(group_id))
        if isinstance(versions, SourceFailure):
            log.warning(
                "%s; its tracks are numbered without sides",
                source_failure_text(versions),
            )
            return False
        return sided(versions)

    def _report(
        self,
        best: AlbumMatch,
        source: MetadataSource,
        matches: Sequence[AlbumMatch],
        tag_genres: tuple[str, ...],
        failed: tuple[str, ...],
    ) -> MatchReport:
        info = best.info
        threshold = config["match"]["medium_rec_thresh"].as_number()
        release_album = self._release_album(info)
        keys = config["import"]["duplicate_keys"]["album"].as_str_seq()
        release_id = release_id_text(info.album_id)
        stored_id = int(release_id) if source.integer_ids else release_id
        return MatchReport(
            candidates=tuple(_candidate(match) for match in matches),
            assigned=tuple(
                AssignedFile(path=_path(item), track=track_of(track))
                for item, track in best.mapping.items()
            ),
            unassigned=tuple(_path(item) for item in best.extra_items),
            tag_genres=tag_genres,
            release_genres=tuple(info.genres or ()),
            existing=self._albums(
                MatchQuery(
                    source.id_field,
                    stored_id,
                    fast=source.id_field in Album.all_db_fields,
                )
            ),
            duplicates=self._albums(release_album.duplicates_query(keys)),
            duplicate_fields=tuple(keys),
            duplicate_key=tuple(str(release_album.get(key)) for key in keys),
            release_field=source.id_field,
            minimum_similarity=1 - float(threshold),
            failed_sources=failed,
            sided=self._sided,
        )

    def preview(self) -> tuple[MatchedFile, ...]:
        match, source = self._last, self._source
        if match is None or source is None:
            message = "no match to preview"
            raise LibraryError(message)
        fields = source.import_fields()
        return _matched(self._library, match, sided=self._sided, fields=fields)

    def destinations(
        self, files: Sequence[MatchedFile], replacing: int | None
    ) -> tuple[PlannedFile, ...]:
        if replacing is None:
            return _planned(self._library, files)
        # Later folders must still find the album that this one would replace.
        with self._fork() as library:
            BeetsLibrary(library).remove_album(replacing)
            return _planned(library, files)

    def chosen(
        self,
        files: Sequence[PlannedFile],
        fields: Mapping[str, FieldValue],
        replacing: int | None,
    ) -> tuple[ChosenFile, ...]:
        if replacing is None:
            return _chosen(self._library, files, fields, None)
        with self._fork() as library:
            retired = _retired_folder(library, replacing)
            return _chosen(library, files, fields, retired)

    def _release_album(self, info: AlbumInfo) -> Album:
        # As ImportTask.find_duplicates builds it, so that computed fields resolve.
        data = dict(info.copy())
        data["albumartist"] = data["artist"]
        return Album(self._library, **data)

    def _albums(self, query: Query) -> tuple[AlbumRecord, ...]:
        return tuple(album_record(album) for album in self._library.albums(query))


def _matched(
    library: Library,
    match: AlbumMatch,
    *,
    sided: bool,
    fields: Mapping[str, FieldValue],
) -> tuple[MatchedFile, ...]:
    """Return each file's beets fields and tag changes for ``match``.

    It reads the tag changes with the album added, then removes the album again.
    The stored fields are the item's after the match; the tag changes are those of
    an import that also assigns the source's ``fields``.
    """
    if not match.items:
        return ()
    match.apply_metadata()
    for item in match.items:
        assign_fields(item, {SIDED_FIELD: sided})
    stored = [_stored_fields(item) for item in match.items]
    album = library.add_album(match.items)
    for item in match.items:
        assign_fields(item, fields)
    files = tuple(
        sorted(
            (
                MatchedFile(source=_path(item), fields=kept, tags=planned_tags(item))
                for item, kept in zip(match.items, stored, strict=True)
            ),
            key=lambda matched: matched.source,
        )
    )
    if album.id is not None:
        BeetsLibrary(library).remove_album(album.id)
    return files


def _planned(library: Library, files: Sequence[MatchedFile]) -> tuple[PlannedFile, ...]:
    """Return each of ``files`` with its path relative to the library folder.

    It adds the album to compute the paths, then removes it again.
    """
    if not files:
        return ()
    items = [_item(matched) for matched in files]
    album = library.add_album(items)
    planned = tuple(
        PlannedFile(
            source=matched.source,
            fields=matched.fields,
            tags=matched.tags,
            destination=Path(os.fsdecode(item.destination(relative_to_libdir=True))),
        )
        for matched, item in zip(files, items, strict=True)
    )
    if album.id is not None:
        BeetsLibrary(library).remove_album(album.id)
    return planned


def _retired_folder(library: Library, album_id: int) -> Path | None:
    """Remove the replaced album; return its folder, unless the folder stays.

    As ReplacePhase does, the folder stays when other library items lie in it or
    when it is no folder; otherwise it moves away before the new album moves in.
    """
    backend = BeetsLibrary(library)
    album = backend.album(album_id)
    backend.remove_album(album_id)
    folder = None if album is None else album.path
    if folder is None or backend.items_under(folder) or not folder.is_dir():
        return None
    return folder


def _chosen(
    library: Library,
    files: Sequence[PlannedFile],
    fields: Mapping[str, FieldValue],
    retired: Path | None,
) -> tuple[ChosenFile, ...]:
    """Return where each file goes for an import that assigns ``fields``.

    As ManagedImportTask.add does, the items get the fields before the album is
    added. As the album's last move does, each path is made unique against the
    files that exist, apart from those of the ``retired`` folder.
    """
    items = [_item(planned) for planned in files]
    for item in items:
        assign_fields(item, fields)
    album = library.add_album(items)
    assign_fields(album, album_fields(fields))
    album.store()
    directory = library.directory
    genres = fields.get(GENRES, ())
    chosen = tuple(
        _chosen_file(
            library, planned, item, _destination(item, directory, retired), genres
        )
        for planned, item in zip(files, items, strict=True)
    )
    if album.id is not None:
        BeetsLibrary(library).remove_album(album.id)
    return chosen


def _item(matched: MatchedFile) -> Item:
    item = Item()
    item.update(
        {
            key: list(value) if isinstance(value, tuple) else value
            for key, value in matched.fields.items()
        }
    )
    item.path = os.fsencode(matched.source)
    return item


def _destination(item: Item, directory: Path, retired: Path | None) -> Path:
    """Return the item's path relative to ``directory``, unique as a move makes it.

    The files of the ``retired`` folder are gone by the time the album moves.
    """
    rendered = item.destination()
    absolute = Path(os.fsdecode(rendered))
    if retired is None or not absolute.is_relative_to(retired):
        absolute = Path(os.fsdecode(unique_path(rendered)))
    return absolute.relative_to(directory)


def _chosen_file(
    library: Library,
    planned: PlannedFile,
    item: Item,
    destination: Path,
    genres: FieldValue,
) -> ChosenFile:
    chosen_genres = genres if isinstance(genres, tuple) else ()
    genre_tags, error = raw_genre_changes(planned.source, chosen_genres)
    return ChosenFile(
        source=planned.source,
        destination=destination,
        segments=rendered_segments(item, library, destination),
        genre_tags=genre_tags,
        error=error,
    )


def _stored_fields(item: Item) -> dict[str, StoredValue]:
    """Return the item's fields without its IDs and path, as a match keeps them."""
    return {
        key: _stored(key, value)
        for key, value in dict(item).items()
        if key not in UNSTORED_FIELDS
    }


def _stored(key: str, value: object) -> StoredValue:
    """Return ``value`` as a match result keeps it: a list as a tuple of text.

    A value of another type, such as bytes, cannot be kept.
    """
    if value is None or isinstance(value, str | int | float):
        return value
    if isinstance(value, Iterable) and not isinstance(value, bytes):
        return tuple(map(str, value))
    message = f"the preview cannot keep the field {key}, a {type(value).__name__}"
    raise LibraryError(message)


@contextmanager
def source_errors() -> Generator[_SourceErrors]:
    handler = _SourceErrors()
    logger = beets_logging.getLogger("beets")
    logger.addHandler(handler)
    try:
        yield handler
    finally:
        logger.removeHandler(handler)


def _failed_source(message: str) -> str | None:
    """Return the data source that a beets source error names, if it is one."""
    if message.startswith(CALL_ERROR_PREFIX):
        return message.removeprefix(CALL_ERROR_PREFIX).partition(".")[0]
    if message.startswith(SEARCH_ERROR_PREFIX):
        return message.removeprefix(SEARCH_ERROR_PREFIX).partition(":")[0]
    return None


def _candidate(match: AlbumMatch) -> Candidate:
    info = match.info
    return Candidate(
        release_id=release_id_text(info.album_id),
        artist=info.artist or "",
        album=info.album or "",
        year=info.year or None,
        source=info.data_source or "",
        tracks=len(info.tracks),
        similarity=1 - float(match.distance),
    )


def track_of(track: TrackInfo) -> Track:
    return Track(
        disc=track.medium or 1,
        number=track.medium_index or track.index or 0,
        title=track.title or "",
    )


def _path(item: Item) -> Path:
    return Path(os.fsdecode(item.path))


def _most_frequent(values: Iterable[str]) -> tuple[str, ...]:
    return tuple(value for value, _ in Counter(values).most_common())
