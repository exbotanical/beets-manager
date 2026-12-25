from typing import TYPE_CHECKING

from beets import metadata_plugins
from beets.util.id_extractors import extract_release_id

from beets_manager.adapters.beets.matcher import source_errors, track_of
from beets_manager.core.library.backend import ReleaseNotFound, SourceFailure

if TYPE_CHECKING:
    from beets_manager.core.library.backend import Track
    from beets_manager.core.lookup.sources import MetadataSource


class BeetsCatalog:
    """A ``ReleaseCatalog`` that looks releases up through beets' source plugins."""

    def tracks(self, source: str, release_id: str) -> tuple[Track, ...] | SourceFailure:
        with source_errors() as errors:
            info = metadata_plugins.album_for_id(release_id, source)
        if info is not None:
            return tuple(track_of(track) for track in info.tracks)
        if errors.first is not None:
            return errors.first
        return SourceFailure(
            problem=ReleaseNotFound(source=source, release_id=release_id)
        )


def parse_release_id(source: MetadataSource, text: str) -> str | None:
    """Return the release ID that ``text`` gives for ``source``, as beets reads it.

    MusicBrainz takes any text that contains a release ID; Discogs takes 123, r123,
    [r123], or a discogs.com release URL (beets/util/id_extractors.py:20-30).
    """
    return extract_release_id(source.name, text)
