from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path


@dataclass(frozen=True, slots=True)
class FieldEquals:
    field: str
    value: str


@dataclass(frozen=True, slots=True)
class AllOf:
    parts: tuple[Selector, ...]


@dataclass(frozen=True, slots=True)
class ItemsUnder:
    """Selects the albums that have an item in ``path`` or below it."""

    path: Path


@dataclass(frozen=True, slots=True)
class QueryWords:
    """A query in the syntax of the backend that parsed it; other backends reject it."""

    words: tuple[str, ...]


type Selector = FieldEquals | AllOf | ItemsUnder | QueryWords
