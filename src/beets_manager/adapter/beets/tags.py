from functools import cache
from typing import Protocol

from beets.plugins import BeetsPlugin

from beets_manager.lookup.sources import MUSICBRAINZ_ID_FIELDS, MUSICBRAINZ_ID_LISTS

TAGS_NAME = "beets_manager_tags"


class Tagged(Protocol):
    """An item as the write listener reads it.

    beets inspects each listener's signature at run time, so its annotations name
    only what exists at run time.
    """

    def get(self, key: str, default: object = None) -> object: ...


class MusicBrainzTags(BeetsPlugin):
    """Leaves out each MusicBrainz ID tag of an item from a source in ``bare``.

    beets writes an empty field as an empty tag; this listener deletes the tag. It
    joins beets' event system through ``register_listener`` alone, so it is not a
    configured plugin; beets keeps listeners per class, so one instance serves the
    whole process.
    """

    def __init__(self) -> None:
        super().__init__(TAGS_NAME)
        # The data sources, by the name of their candidates.
        self.bare: frozenset[str] = frozenset()
        self.register_listener("write", self._write)

    def _write(self, item: Tagged, tags: dict[str, object]) -> None:
        if item.get("data_source", "") in self.bare:
            for field in (*MUSICBRAINZ_ID_FIELDS, *MUSICBRAINZ_ID_LISTS):
                tags[field] = None


@cache
def musicbrainz_tags() -> MusicBrainzTags:
    return MusicBrainzTags()
