from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar, override

from music_manager_runtime.errors import UsageError

if TYPE_CHECKING:
    from collections.abc import Collection

    from beets_manager.config.model import LookupSettings

type SourceOption = str | int | bool

# The most sources that "or" alone joins.
PAIR = 2


class MetadataSource:
    """A beets metadata source plugin, and what beets does not unify across sources.

    beets searches every enabled source, scores the candidates, and tags the files;
    a source adds its plugin's name, the name beets gives its candidates, the album
    field that stores its release IDs, and the beets options that its settings set.
    """

    # The beets plugin, which --no-source also takes.
    name: ClassVar[str]
    # The data source that beets names each of its candidates by.
    label: ClassVar[str]
    # The library album field that stores the source's release ID.
    id_field: ClassVar[str]
    integer_ids: ClassVar[bool] = False

    def options(self, settings: LookupSettings) -> dict[str, SourceOption]:
        """Return the beets options that ``settings`` set for this source."""
        del settings
        return {}


class MusicBrainz(MetadataSource):
    name: ClassVar[str] = "musicbrainz"
    label: ClassVar[str] = "MusicBrainz"
    id_field: ClassVar[str] = "mb_albumid"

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

    @override
    def options(self, settings: LookupSettings) -> dict[str, SourceOption]:
        limit = settings.discogs_search_limit
        return {} if limit is None else {"discogs.search_limit": limit}


# Every source that beets-manager can match against; beets must load its plugin.
SOURCES: tuple[MetadataSource, ...] = (MusicBrainz(), Discogs())


@dataclass(frozen=True, slots=True)
class Sources:
    """The metadata sources of one run: those registered, and those it matches with."""

    registered: tuple[MetadataSource, ...]
    enabled: tuple[MetadataSource, ...]

    @classmethod
    def of(
        cls, registered: tuple[MetadataSource, ...], disabled: Collection[str]
    ) -> Sources:
        """Return ``registered`` without the sources that ``disabled`` names."""
        names = [source.name for source in registered]
        if unknown := sorted(set(disabled) - set(names)):
            message = (
                f"no metadata source {', '.join(unknown)}; the sources are"
                f" {', '.join(names)}"
            )
            raise UsageError(message)
        enabled = tuple(s for s in registered if s.name not in disabled)
        return cls(registered, enabled)

    @property
    def disabled(self) -> tuple[str, ...]:
        return tuple(s.name for s in self.registered if s not in self.enabled)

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

    def describe(self) -> str:
        """Name the enabled sources, as "A", "A or B", or "A, B, or C"."""
        labels = [s.label for s in self.enabled]
        if len(labels) <= PAIR:
            return " or ".join(labels)
        return f"{', '.join(labels[:-1])}, or {labels[-1]}"
