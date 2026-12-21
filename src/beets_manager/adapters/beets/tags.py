from functools import cache
from typing import Protocol

from beets.plugins import BeetsPlugin
from mediafile import (
    ASFStorageStyle,
    ListMediaField,
    ListStorageStyle,
    MediaField,
    MediaFile,
    MP3DescStorageStyle,
    MP3ListDescStorageStyle,
    MP4ListStorageStyle,
    MP4StorageStyle,
    StorageStyle,
)

from beets_manager.core.lookup.sources import (
    MUSICBRAINZ_ID_FIELDS,
    MUSICBRAINZ_ID_LISTS,
    MetadataSource,
)

TAGS_NAME = "beets_manager_tags"
# The fields whose tags the MusicBrainz tags of a file include: beets writes
# albumtypes to RELEASETYPE and MUSICBRAINZ_ALBUMTYPE, albumstatus to RELEASESTATUS
# and MUSICBRAINZ_ALBUMSTATUS, and albumdisambig to MUSICBRAINZ_ALBUMCOMMENT
# (mediafile/__init__.py:559-565, 661-680).
MUSICBRAINZ_TAGGED = (
    *MUSICBRAINZ_ID_FIELDS,
    *MUSICBRAINZ_ID_LISTS,
    "albumtype",
    "albumtypes",
    "albumstatus",
    "albumdisambig",
)
# mediafile fields that write only the tag of their name; mediafile writes fields in
# the order of their names, so these follow the fields above.
RELEASE_TYPE = "releasetype"
RELEASE_STATUS = "releasestatus"


class Tagged(Protocol):
    """An item as the write listener reads it.

    beets inspects each listener's signature at run time, so its annotations name
    only what exists at run time.
    """

    def get(self, key: str, default: object = None) -> object: ...


class SourceTags(BeetsPlugin):
    """Writes the tags of each item as the source of its release has them.

    The items of a source without ``musicbrainz_fields`` get no MUSICBRAINZ_ tag,
    their album type as RELEASETYPE and their status as RELEASESTATUS alone, and a
    tag for each of the source's ``id_tags`` that is set. The fields of these tags
    are mediafile fields that beets reads into no item, so that a tag of a download
    never reaches the library. The listener joins beets' event system through
    ``register_listener`` alone, so it is not a configured plugin; beets keeps
    listeners per class, so one instance serves the whole process.
    """

    def __init__(self) -> None:
        super().__init__(TAGS_NAME)
        self.sources: tuple[MetadataSource, ...] = ()
        # The mediafile fields that this listener alone sets.
        self.added: set[str] = set()
        self._add(RELEASE_TYPE, _list_field("RELEASETYPE"))
        self._add(RELEASE_STATUS, _field("RELEASESTATUS"))
        self.register_listener("write", self.retag)

    def use(self, sources: tuple[MetadataSource, ...]) -> None:
        self.sources = sources
        for source in sources:
            for field, tag in source.id_tags.items():
                self._add(field, _field(tag, out_type=int))

    def retag(self, item: Tagged, tags: dict[str, object]) -> None:
        """Change ``tags``, which beets is about to write to ``item``'s file."""
        label = item.get("data_source", "")
        source = next((s for s in self.sources if s.label == label), None)
        if source is None or source.musicbrainz_fields:
            return
        for field in MUSICBRAINZ_TAGGED:
            tags[field] = None
        tags[RELEASE_TYPE] = item.get("albumtypes", [])
        tags[RELEASE_STATUS] = item.get("albumstatus", "") or None
        for field in source.id_tags:
            tags[field] = item.get(field, 0) or None

    def _add(self, name: str, descriptor: MediaField) -> None:
        if name not in MediaFile.fields():
            MediaFile.add_field(name, descriptor)
        self.added.add(name)


def _field(tag: str, out_type: type = str) -> MediaField:
    return MediaField(
        MP3DescStorageStyle(tag),
        MP4StorageStyle(f"----:com.apple.iTunes:{tag}"),
        StorageStyle(tag),
        ASFStorageStyle(tag),
        out_type=out_type,
    )


def _list_field(tag: str) -> ListMediaField:
    return ListMediaField(
        MP3ListDescStorageStyle(tag),
        MP4ListStorageStyle(f"----:com.apple.iTunes:{tag}"),
        ListStorageStyle(tag),
        ASFStorageStyle(tag),
    )


@cache
def source_tags() -> SourceTags:
    return SourceTags()
