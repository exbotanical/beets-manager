import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, ClassVar

from beets_manager.core.library.backend import GroupUnlisted, SourceError, SourceFailure
from beets_manager.core.lookup.groups import GroupLookup
from beets_manager.core.lookup.sources import SOURCES, Discogs, MetadataSource

if TYPE_CHECKING:
    from collections.abc import Mapping

    from beets_manager.core.lookup.groups import Version


class FakeSource(MetadataSource):
    """The source of tests/plugins/fakesource.py, which answers from a JSON file."""

    name: ClassVar[str] = "fakesource"
    label: ClassVar[str] = "FakeSource"
    id_field: ClassVar[str] = "mb_albumid"
    group_pattern: ClassVar[re.Pattern[str] | None] = re.compile(r"^group:(.+)$")


class FakeDiscogs(Discogs):
    """The source of tests/plugins/fakesource.py, registered as Discogs is."""

    name: ClassVar[str] = "fakesource"
    label: ClassVar[str] = "FakeSource"


@dataclass(frozen=True, slots=True)
class FakeGroups:
    """Lists the releases of each group by its ID, as a source's server would.

    A group that it does not list fails, as one that the server does not have.
    """

    listed: Mapping[str, tuple[Version, ...] | SourceFailure] = field(
        default_factory=dict[str, "tuple[Version, ...] | SourceFailure"]
    )

    def versions(
        self, source: MetadataSource, group_id: str
    ) -> tuple[Version, ...] | SourceFailure:
        unlisted = GroupUnlisted(source=source.label, group_id=group_id)
        return self.listed.get(group_id, SourceFailure(problem=unlisted))


# Adding a source takes its class and this one entry.
TEST_SOURCES = (*SOURCES, FakeSource())
DISCOGS_SOURCES = (*SOURCES, FakeDiscogs())
NO_GROUPS = GroupLookup(FakeGroups(), limit=10)


def source_error(message: str) -> SourceFailure:
    """Return the failure of a lookup of which FakeSource logged ``message``."""
    return SourceFailure(problem=SourceError(source="FakeSource", message=message))
