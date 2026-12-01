from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

from beets_manager.importing.sheet import (
    SheetErrors,
    new_values,
    parse_sheet,
    render_sheet,
    with_errors,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path

    from beets_manager.importing.plan import ImportPlan, Replacement
    from beets_manager.importing.sheet import EditedAlbum, NewValues
    from beets_manager.library.backend import FieldValue, LibraryBackend

YES = frozenset({"y", "yes"})
ARCHIVE_FIELD = "archive"


class Prompter(Protocol):
    def ask(self, prompt: str) -> str:
        """Return the answer to ``prompt``; raise ``NoAnswerError`` without one."""
        ...


class Editor(Protocol):
    def edit(self, text: str) -> str:
        """Return ``text`` as the person who edited it saved it."""
        ...

    def finish(self) -> None:
        """Release what the edits used, once the sheet is accepted."""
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
    """Asks how each album is imported, before any import.

    The yes-or-no questions of each album come first; then one edited sheet
    sets the category and the genres of every album that those answers keep.
    """

    prompter: Prompter
    editor: Editor
    say: Callable[[str], None]
    in_use: InUse
    library: LibraryBackend
    # Receives the heading of each album that gets no question.
    aside: Callable[[str], None]

    def decide(self, plans: Sequence[ImportPlan]) -> list[Decision | Skipped]:
        skipped = {
            plan.folder: Skipped(plan, reason)
            for plan in plans
            if (reason := self._screen(plan)) is not None
        }
        kept = [plan for plan in plans if plan.folder not in skipped]
        edited = self._edit(kept) if kept else {}
        return [
            skipped[plan.folder]
            if plan.folder in skipped
            else _decision(plan, edited[plan.folder])
            for plan in plans
        ]

    def _screen(self, plan: ImportPlan) -> str | None:
        """Return why the album is skipped, or None to import it."""
        asks = bool(plan.missing) or plan.replacement is not None
        (self.say if asks else self.aside)(f"\n{plan.folder}\n  -> {plan.destination}")
        if plan.missing and not self._yes(
            f"  {plan.missing_note}; import it incomplete?"
        ):
            return "it is incomplete"
        if plan.replacement is not None:
            self.say(f"  WARNING: this replaces {self._replaced(plan.replacement)}")
            if not self._yes("  replace it?"):
                return f"not replacing {plan.replacement.folder}"
        return None

    def _edit(self, plans: Sequence[ImportPlan]) -> dict[Path, EditedAlbum]:
        in_use = self.in_use
        text = render_sheet(plans, in_use.categories, in_use.genres)
        while True:
            text = self.editor.edit(text)
            edited = parse_sheet(text, plans)
            if isinstance(edited, SheetErrors):
                text = with_errors(text, edited.lines)
                continue
            new = new_values(edited.values(), in_use.categories, in_use.genres)
            if new.empty() or self._confirm(new):
                self.editor.finish()
                return edited
            text = with_errors(text, [f"refused the new values: {new.describe()}"])

    def _confirm(self, new: NewValues) -> bool:
        self.say(f"no library album has these values yet: {new.describe()}")
        return self._yes("use them?")

    def _replaced(self, replacement: Replacement) -> str:
        """Return the album's artist, title, year, file formats, and folder."""
        folder = replacement.folder
        album = self.library.album(replacement.album_id)
        if album is None:
            return f"the library album in {folder}"
        items = self.library.album_items(album.id)
        formats = sorted({item.format for item in items} - {""})
        details = [str(album.year)] if album.year else []
        if formats:
            details.append("/".join(formats))
        named = f"{album.albumartist} - {album.album}"
        if details:
            named += f" ({', '.join(details)})"
        return f"{named} in {folder}"

    def _yes(self, question: str) -> bool:
        return self.prompter.ask(f"{question} [y/N]: ").lower() in YES


def _decision(plan: ImportPlan, album: EditedAlbum) -> Decision:
    return Decision(plan, album.category, album.genres)
