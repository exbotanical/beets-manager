import re
from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING, ClassVar, override

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping

    from beets_manager.core.config.model import LookupSettings
    from beets_manager.core.library.backend import FieldValue

type SourceOption = str | int | bool

# The fields in which beets stores the IDs of every candidate as MusicBrainz IDs
# (beets/autotag/hooks.py:225-238): text fields, then fields of several IDs.
MUSICBRAINZ_ID_FIELDS = (
    "mb_albumid",
    "mb_albumartistid",
    "mb_artistid",
    "mb_releasegroupid",
    "mb_releasetrackid",
    "mb_trackid",
    "mb_workid",
)
MUSICBRAINZ_ID_LISTS = ("mb_albumartistids", "mb_artistids")
NOTHING: Mapping[str, str] = MappingProxyType({})

# The most sources that "or" alone joins.
PAIR = 2


class MetadataSource:
    """A beets metadata source plugin, and what beets does not unify across sources.

    beets searches every enabled source, scores the candidates, and tags the files;
    a source adds its plugin's name, the name beets gives its candidates, the album
    field that stores its release IDs, and the beets options that its settings set.
    """

    # The beets plugin.
    name: ClassVar[str]
    # The data source that beets names each of its candidates by.
    label: ClassVar[str]
    # The library album field that stores the source's release ID.
    id_field: ClassVar[str]
    integer_ids: ClassVar[bool] = False
    # Whether beets finds the source's releases by a search; one that does not
    # finds them by ID alone.
    searches: ClassVar[bool] = True
    # Whether the source's releases keep the MusicBrainz fields that beets fills from
    # every candidate's IDs, and the MusicBrainz tags; when not, an import empties
    # those fields, and the files get no MUSICBRAINZ_ tag.
    musicbrainz_fields: ClassVar[bool] = True
    # The tag that each ID field of the source's albums is written to.
    id_tags: ClassVar[Mapping[str, str]] = NOTHING
    # The ID field that each ID field of the source's albums is filled from when
    # empty, among the MusicBrainz fields that beets filled.
    id_sources: ClassVar[Mapping[str, str]] = NOTHING
    # The text that names one of the source's release groups, whose first group is
    # its ID; None when the source has no release groups.
    group_pattern: ClassVar[re.Pattern[str] | None] = None

    def group_id(self, text: str) -> str | None:
        """Return the ID of the release group that ``text`` names, if it names one."""
        if self.group_pattern is None:
            return None
        found = self.group_pattern.search(text)
        return None if found is None else found[1]

    def options(self, settings: LookupSettings) -> dict[str, SourceOption]:
        """Return the beets options that ``settings`` set for this source."""
        del settings
        return {}

    def import_fields(self) -> dict[str, FieldValue]:
        """Return the fields that an imported album of this source and its items get.

        A source without ``musicbrainz_fields`` empties each MusicBrainz ID field.
        """
        if self.musicbrainz_fields:
            return {}
        fields: dict[str, FieldValue] = dict.fromkeys(MUSICBRAINZ_ID_FIELDS, "")
        fields.update(dict.fromkeys(MUSICBRAINZ_ID_LISTS, ()))
        return fields


class MusicBrainz(MetadataSource):
    name: ClassVar[str] = "musicbrainz"
    label: ClassVar[str] = "MusicBrainz"
    id_field: ClassVar[str] = "mb_albumid"
    # A bare MBID names a release, so a release group is named by its URL.
    group_pattern: ClassVar[re.Pattern[str] | None] = re.compile(
        r"musicbrainz\.org/release-group/(\w{8}(?:-\w{4}){3}-\w{12})"
    )

    @override
    def options(self, settings: LookupSettings) -> dict[str, SourceOption]:
        # beets' MusicBrainz source gives a release its genres only with genres on.
        return {
            "musicbrainz.genres": True,
            "musicbrainz.search_limit": settings.musicbrainz_search_limit,
        }


class Discogs(MetadataSource):
    name: ClassVar[str] = "discogs"
    label: ClassVar[str] = "Discogs"
    id_field: ClassVar[str] = "discogs_albumid"
    # beets stores the integer Discogs release ID (beetsplug/discogs/__init__.py:464).
    integer_ids: ClassVar[bool] = True
    musicbrainz_fields: ClassVar[bool] = False
    # beets' Discogs source fills the three ID fields
    # (beetsplug/discogs/__init__.py:487-489), and also stores the release ID as
    # mb_albumid and the album artist's ID as mb_albumartistid
    # (beets/autotag/hooks.py:225-238).
    id_tags: ClassVar[Mapping[str, str]] = MappingProxyType(
        {
            "discogs_albumid": "DISCOGS_RELEASE_ID",
            "discogs_artistid": "DISCOGS_ARTIST_ID",
            "discogs_labelid": "DISCOGS_LABEL_ID",
        }
    )
    id_sources: ClassVar[Mapping[str, str]] = MappingProxyType(
        {"discogs_albumid": "mb_albumid", "discogs_artistid": "mb_albumartistid"}
    )
    # A master, as m123 or [m123], the form that discogs.com prints, or its URL.
    group_pattern: ClassVar[re.Pattern[str] | None] = re.compile(
        r"(?:^\[?m|discogs\.com/(?:[^/]+/)?master/)(\d+)\b"
    )

    @override
    def options(self, settings: LookupSettings) -> dict[str, SourceOption]:
        limit = settings.discogs_search_limit
        return {} if limit is None else {"discogs.search_limit": limit}


class Manual(MetadataSource):
    """The releases that ``import --identify`` describes in a sheet, by hand.

    beets-manager adds its plugin, beetsplug.manualrelease, to those that beets
    loads; the beets configuration does not name it.
    """

    name: ClassVar[str] = "manualrelease"
    label: ClassVar[str] = "Manual"
    id_field: ClassVar[str] = "manual_id"
    searches: ClassVar[bool] = False
    musicbrainz_fields: ClassVar[bool] = False


MANUAL = Manual()
# Every source that beets-manager can match against; beets must load its plugin.
SOURCES: tuple[MetadataSource, ...] = (MusicBrainz(), Discogs(), MANUAL)


@dataclass(frozen=True, slots=True)
class Sources:
    """The metadata sources of one run: those registered, and those beets loaded."""

    registered: tuple[MetadataSource, ...]
    enabled: tuple[MetadataSource, ...]

    @classmethod
    def of(cls, registered: tuple[MetadataSource, ...]) -> Sources:
        return cls(registered, registered)

    def loaded(self, plugins: Collection[str]) -> Sources:
        """Return these sources with only the enabled ones whose plugin beets loaded."""
        enabled = tuple(s for s in self.enabled if s.name in plugins)
        return Sources(self.registered, enabled)

    def by_label(self, label: str) -> MetadataSource | None:
        folded = label.casefold()
        return next((s for s in self.registered if s.label.casefold() == folded), None)

    def options(self, settings: LookupSettings) -> dict[str, SourceOption]:
        options: dict[str, SourceOption] = {}
        for source in self.enabled:
            options.update(source.options(settings))
        return options

    @property
    def searched(self) -> tuple[MetadataSource, ...]:
        """Return the enabled sources that beets searches."""
        return tuple(s for s in self.enabled if s.searches)

    def describe(self) -> str:
        """Name the searched sources, as "A", "A or B", or "A, B, or C"."""
        labels = [s.label for s in self.searched]
        if len(labels) <= PAIR:
            return " or ".join(labels)
        return f"{', '.join(labels[:-1])}, or {labels[-1]}"
