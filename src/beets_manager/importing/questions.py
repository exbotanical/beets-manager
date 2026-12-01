from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

from beets_manager.files import file_extension

if TYPE_CHECKING:
    from collections.abc import Callable, Collection

    from beets_manager.importing.plan import ImportPlan, Replacement
    from beets_manager.library.backend import FieldValue, LibraryBackend

YES = frozenset({"y", "yes"})
NO_GENRES = "-"
ARCHIVE_FIELD = "archive"


class Prompter(Protocol):
    def ask(self, prompt: str) -> str:
        """Return the answer to ``prompt``; raise ``NoAnswerError`` without one."""
        ...


@dataclass(frozen=True, slots=True)
class InUse:
    """The values that library albums have, which need no confirmation."""

    categories: frozenset[str]
    genres: frozenset[str]


@dataclass(frozen=True, slots=True)
class Decision:
    plan: ImportPlan
    category: str
    genres: tuple[str, ...]
    replace: bool

    def fields(self) -> dict[str, FieldValue]:
        """Return the fields that the album and its items get, as literal values."""
        fields: dict[str, FieldValue] = {
            ARCHIVE_FIELD: 1,
            "category": self.category,
            "missing": self.plan.missing,
            "genres": self.genres,
        }
        if self.plan.missing_note:
            fields["missing_note"] = self.plan.missing_note
        return fields


@dataclass(frozen=True, slots=True)
class Skipped:
    plan: ImportPlan
    reason: str


@dataclass(frozen=True, slots=True)
class Questions:
    """Asks how each album is imported, as soulseek_import asked, before any import."""

    prompter: Prompter
    say: Callable[[str], None]
    in_use: InUse
    library: LibraryBackend

    def ask(self, plan: ImportPlan) -> Decision | Skipped:
        self.say(f"\n{plan.folder}\n  -> {plan.destination}")
        if plan.missing and not self._yes(
            f"  {plan.missing_note}; import it incomplete?"
        ):
            return Skipped(plan, "it is incomplete")
        if plan.replacement is not None:
            self.say(f"  WARNING: this replaces {self._replaced(plan.replacement)}")
            if not self._yes("  replace it?"):
                return Skipped(plan, f"not replacing {plan.replacement.folder}")
        category = self._value("category", plan.category.value, self.in_use.categories)
        genres = self._genres(tuple(genre.value for genre in plan.genres))
        return Decision(plan, category, genres, replace=plan.replacement is not None)

    def _replaced(self, replacement: Replacement) -> str:
        """Return the album's artist, title, year, file formats, and folder."""
        folder = replacement.folder
        album = self.library.album(replacement.album_id)
        if album is None:
            return f"the library album in {folder}"
        items = self.library.album_items(album.id)
        formats = sorted({file_extension(item.path).upper() for item in items} - {""})
        details = [str(album.year)] if album.year else []
        if formats:
            details.append("/".join(formats))
        named = f"{album.albumartist} - {album.album}"
        if details:
            named += f" ({', '.join(details)})"
        return f"{named} in {folder}"

    def _yes(self, question: str) -> bool:
        return self.prompter.ask(f"{question} [y/N]: ").lower() in YES

    def _value(self, field: str, proposal: str, in_use: Collection[str]) -> str:
        while True:
            answer = (
                self.prompter.ask(f"  {field} [{proposal or 'none'}]: ") or proposal
            )
            if not answer:
                continue
            if answer in in_use or self._confirm_new(
                f"  no album has {field} {answer}; in use: {_listed(in_use)}", answer
            ):
                return answer

    def _genres(self, proposal: tuple[str, ...]) -> tuple[str, ...]:
        while True:
            answer = self.prompter.ask(f"  genres [{', '.join(proposal) or 'none'}]: ")
            if not answer:
                answer = ",".join(proposal)
            genres = split_genres("" if answer == NO_GENRES else answer)
            if all(
                genre in self.in_use.genres
                or self._confirm_new(f"  no album has the genre {genre}", genre)
                for genre in genres
            ):
                return genres

    def _confirm_new(self, notice: str, value: str) -> bool:
        self.say(notice)
        return self._yes(f"  use {value} anyway?")


def split_genres(answer: str) -> tuple[str, ...]:
    """Split at commas, trim each genre, and drop empty and repeated genres."""
    genres = (genre.strip() for genre in answer.split(","))
    return tuple(dict.fromkeys(genre for genre in genres if genre))


def _listed(values: Collection[str]) -> str:
    return ", ".join(sorted(values)) or "none"
