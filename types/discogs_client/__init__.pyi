# Mirrors python3-discogs-client 2.10 discogs_client/models.py for what beets-manager
# uses; the package has no annotations. A Master lists its versions as a
# PaginatedList of Release objects, whose data is the JSON of each version.

from collections.abc import Iterator
from typing import Any

class Client: ...

class Release:
    data: dict[str, Any]

class PaginatedList[T]:
    per_page: int
    def __iter__(self) -> Iterator[T]: ...

class Master:
    versions: PaginatedList[Release]
    def __init__(self, client: Client, dict_: dict[str, Any]) -> None: ...
