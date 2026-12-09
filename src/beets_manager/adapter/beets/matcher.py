import logging
import os
from collections import Counter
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

from beets_manager.adapter.beets.gateway import BeetsLibrary
from beets_manager.adapter.beets.records import album_record, release_id_text
from beets_manager.errors import LibraryError
from beets_manager.library.backend import (
    NO_CANDIDATES,
    AssignedFile,
    Candidate,
    MatchReport,
    NoMatch,
    PlannedFile,
    Track,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Iterable, Sequence
    from contextlib import AbstractContextManager

    from beets.autotag.hooks import AlbumInfo, TrackInfo
    from beets.library import Library

    from beets_manager.library.backend import MatchOutcome
    from beets_manager.library.records import AlbumRecord
    from beets_manager.lookup.sources import MetadataSource, Sources

# beets logs a metadata source's exception with one of these prefixes and drops it:
# "Error in 'MusicBrainz.candidates': ..." (beets/metadata_plugins.py:74), and
# "Error searching MusicBrainz: ..." (beets/metadata_plugins.py:431).
CALL_ERROR_PREFIX = "Error in '"
SEARCH_ERROR_PREFIX = "Error searching "


class _SourceErrors(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.ERROR)
        self.messages: list[str] = []
        self.sources: dict[str, None] = {}

    @override
    def emit(self, record: logging.LogRecord) -> None:
        message = record.getMessage()
        if (source := _failed_source(message)) is not None:
            self.messages.append(message)
            self.sources[source] = None


class BeetsMatcher:
    """Matches folders with beets' autotagger and previews their library paths.

    Only the candidates of registered ``sources`` count. The library is a scratch
    copy: a preview adds the album to it and removes it again.
    """

    def __init__(
        self,
        library: Library,
        fork: Callable[[], AbstractContextManager[Library]],
        sources: Sources,
    ) -> None:
        self._library: Library = library
        self._fork: Callable[[], AbstractContextManager[Library]] = fork
        self._sources: Sources = sources
        self._last: AlbumMatch | None = None

    def match(self, files: Sequence[Path], release_id: str | None) -> MatchOutcome:
        self._last = None
        try:
            items = [Item.from_path(os.fsencode(path)) for path in files]
        except ReadError as error:
            return NoMatch(f"error: {error}")
        tag_genres = _most_frequent(genre for item in items for genre in item.genres)
        with source_errors() as errors:
            proposal = tag_album(
                Source.from_items(items),
                search_ids=[release_id] if release_id else [],
            )
        matches = [
            (match, source)
            for match in proposal.candidates
            if isinstance(match, AlbumMatch)
            and (source := self._sources.by_label(match.info.data_source or ""))
        ]
        failed = tuple(errors.sources)
        if not matches:
            if errors.messages:
                reason = f"metadata source error: {errors.messages[0]}"
                return NoMatch(reason, failed)
            return NoMatch(NO_CANDIDATES)
        best, source = matches[0]
        self._last = best
        return self._report(
            best, source, [match for match, _ in matches], tag_genres, failed
        )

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
            duplicate_key=tuple(str(release_album.get(key)) for key in keys),
            minimum_similarity=1 - float(threshold),
            failed_sources=failed,
        )

    def preview(self, replacing: int | None) -> tuple[PlannedFile, ...]:
        match = self._last
        if match is None:
            message = "no match to preview"
            raise LibraryError(message)
        if replacing is None:
            return _destinations(self._library, match)
        # Later folders must still find the album that this one would replace.
        with self._fork() as library:
            BeetsLibrary(library).remove_album(replacing)
            return _destinations(library, match)

    def _release_album(self, info: AlbumInfo) -> Album:
        # As ImportTask.find_duplicates builds it, so that computed fields resolve.
        data = dict(info.copy())
        data["albumartist"] = data["artist"]
        return Album(self._library, **data)

    def _albums(self, query: Query) -> tuple[AlbumRecord, ...]:
        return tuple(album_record(album) for album in self._library.albums(query))


def _destinations(library: Library, match: AlbumMatch) -> tuple[PlannedFile, ...]:
    # Adds the album to compute its paths, then removes it again.
    if not match.items:
        return ()
    match.apply_metadata()
    album = library.add_album(match.items)
    files = tuple(
        sorted(
            (
                PlannedFile(
                    source=Path(os.fsdecode(item.path)),
                    destination=Path(
                        os.fsdecode(item.destination(relative_to_libdir=True))
                    ),
                )
                for item in match.items
            ),
            key=lambda planned: planned.source,
        )
    )
    if album.id is not None:
        BeetsLibrary(library).remove_album(album.id)
    return files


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
