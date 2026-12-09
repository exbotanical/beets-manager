from typing import ClassVar

from beets_manager.lookup.sources import SOURCES, Discogs, MetadataSource


class FakeSource(MetadataSource):
    """The source of tests/plugins/fakesource.py, which answers from a JSON file."""

    name: ClassVar[str] = "fakesource"
    label: ClassVar[str] = "FakeSource"
    id_field: ClassVar[str] = "mb_albumid"


class FakeDiscogs(Discogs):
    """The source of tests/plugins/fakesource.py, registered as Discogs is."""

    name: ClassVar[str] = "fakesource"
    label: ClassVar[str] = "FakeSource"


# Adding a source takes its class and this one entry.
TEST_SOURCES = (*SOURCES, FakeSource())
DISCOGS_SOURCES = (*SOURCES, FakeDiscogs())
