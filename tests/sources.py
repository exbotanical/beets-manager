from typing import ClassVar

from beets_manager.lookup.sources import SOURCES, MetadataSource


class FakeSource(MetadataSource):
    """The source of tests/plugins/fakesource.py, which answers from a JSON file."""

    name: ClassVar[str] = "fakesource"
    label: ClassVar[str] = "FakeSource"
    id_field: ClassVar[str] = "mb_albumid"


# Adding a source takes its class and this one entry.
TEST_SOURCES = (*SOURCES, FakeSource())
