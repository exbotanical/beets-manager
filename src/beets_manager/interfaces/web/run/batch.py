from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from beets_manager.common.text import plural
from beets_manager.core.albums.vocabulary import genre_key

if TYPE_CHECKING:
    from collections.abc import Mapping

    from beets_manager.interfaces.web.run.entries import Choice
    from beets_manager.interfaces.web.run.state import (
        Batch,
        CheckOverride,
        ChoiceChange,
    )


@dataclass(frozen=True, slots=True)
class UndoRecord:
    """The last batch, and each of its releases' overrides and choice before it."""

    description: str
    before: Mapping[str, tuple[Mapping[str, str], Choice | None]]


def merged(choice: Choice, change: ChoiceChange) -> Choice:
    """Return ``choice`` with ``change`` applied.

    Removed genres go by ``genre_key`` and the others stay; each added genre whose
    ``genre_key`` the genres lack follows them, in order.
    """
    removed = {genre_key(genre) for genre in change.remove_genres}
    genres = [genre for genre in choice.genres if genre_key(genre) not in removed]
    present = {genre_key(genre) for genre in genres}
    for genre in change.add_genres:
        if genre_key(genre) not in present:
            present.add(genre_key(genre))
            genres.append(genre)
    return replace(
        choice,
        category=choice.category if change.category is None else change.category,
        genres=tuple(genres),
        replace=choice.replace if change.replace is None else change.replace,
        include=choice.include if change.include is None else change.include,
    )


def describe(batch: Batch) -> str:
    """Return what ``batch`` changes, such as "set category Jazz on 2 releases"."""
    overrides = [_describe_override(override) for override in batch.overrides]
    choice = _describe_change(batch.change)
    chosen = [f"{choice} on {plural(len(batch.chosen), 'release')}"] if choice else []
    return "; ".join([*chosen, *overrides])


def _describe_override(override: CheckOverride) -> str:
    verb = "override" if override.enabled else "stop overriding"
    return f"{verb} {override.check} on {plural(len(override.releases), 'release')}"


def _describe_change(change: ChoiceChange) -> str:
    parts: list[str] = []
    if change.category is not None:
        parts.append(f"set category {change.category}")
    if change.add_genres:
        parts.append(f"add {', '.join(change.add_genres)}")
    if change.remove_genres:
        parts.append(f"remove {', '.join(change.remove_genres)}")
    if change.replace is not None:
        parts.append("replace" if change.replace else "do not replace")
    if change.include is not None:
        parts.append("import" if change.include else "skip")
    return "; ".join(parts)
