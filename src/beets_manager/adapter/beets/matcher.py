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
    Candidate,
    MatchReport,
    NoMatch,
    PlannedFile,
    ReleaseTrack,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Iterable, Sequence
    from contextlib import AbstractContextManager

    from beets.autotag.hooks import AlbumInfo
    from beets.library import Library

    from beets_manager.library.backend import MatchOutcome
    from beets_manager.library.records import AlbumRecord

# The flexible field that the archive path formats select on.
ARCHIVE_FIELD = "archive"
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

    The library is a scratch copy: a preview adds the album to it and removes it again.
    """

    def __init__(
        self, library: Library, fork: Callable[[], AbstractContextManager[Library]]
    ) -> None:
        self._library: Library = library
        self._fork: Callable[[], AbstractContextManager[Library]] = fork
        self._last: AlbumMatch | None = None

    def match(self, files: Sequence[Path], release_id: str | None) -> MatchOutcome:
        self._last = None
        try:
            items = [Item.from_path(os.fsencode(path)) for path in files]
        except ReadError as error:
            return NoMatch(f"error: {error}")
        tag_genres = _most_frequent(genre for item in items for genre in item.genres)
        with _source_errors() as errors:
            proposal = tag_album(
                Source.from_items(items),
                search_ids=[release_id] if release_id else [],
            )
        best = next(
            (match for match in proposal.candidates if isinstance(match, AlbumMatch)),
            None,
        )
        failed = tuple(errors.sources)
        if best is None:
            if errors.messages:
                reason = f"metadata source error: {errors.messages[0]}"
                return NoMatch(reason, failed)
            return NoMatch("no candidates")
        self._last = best
        info = best.info
        threshold = config["match"]["medium_rec_thresh"].as_number()
        release_album = self._release_album(info)
        keys = config["import"]["duplicate_keys"]["album"].as_str_seq()
        return MatchReport(
            candidates=tuple(
                _candidate(match)
                for match in proposal.candidates
                if isinstance(match, AlbumMatch)
            ),
            tracks=_tracks(best),
            unmatched_files=len(best.extra_items),
            tag_genres=tag_genres,
            release_genres=tuple(info.genres or ()),
            existing=self._albums(
                MatchQuery("mb_albumid", release_id_text(info.album_id))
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
    for item in match.items:
        item[ARCHIVE_FIELD] = 1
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
def _source_errors() -> Generator[_SourceErrors]:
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


def _tracks(match: AlbumMatch) -> tuple[ReleaseTrack, ...]:
    missing = {id(track) for track in match.extra_tracks}
    return tuple(
        ReleaseTrack(
            disc=track.medium or 1,
            number=track.medium_index or track.index or 0,
            title=track.title or "",
            matched=id(track) not in missing,
        )
        for track in match.info.tracks
    )


def _most_frequent(values: Iterable[str]) -> tuple[str, ...]:
    return tuple(value for value, _ in Counter(values).most_common())
