from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol, assert_never

from beets_manager.actions.import_.sheet import (
    SheetErrors,
    new_values,
    parse_sheet,
    render_sheet,
    with_errors,
)
from beets_manager.core.lookup.groups import SIDED_FIELD

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path

    from beets_manager.actions.import_.sheet import EditedAlbum, NewValues
    from beets_manager.core.albums.album import AlbumImport, Replacement
    from beets_manager.core.library.backend import FieldValue, LibraryBackend

YES = frozenset({"y", "yes"})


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
    # The genres that the sheet lists: those of ``genres`` that are not denied.
    listed_genres: frozenset[str]


@dataclass(frozen=True, slots=True)
class Decision:
    album: AlbumImport
    category: str
    genres: tuple[str, ...]

    def fields(self) -> dict[str, FieldValue]:
        """Return the fields that the album and its items get, as literal values."""
        fields: dict[str, FieldValue] = {
            **self.album.source_fields,
            "category": self.category,
            "missing": self.album.missing,
            SIDED_FIELD: self.album.sided,
            "genres": self.genres,
        }
        if self.album.missing_note:
            fields["missing_note"] = self.album.missing_note
        return fields


@dataclass(frozen=True, slots=True)
class Incomplete:
    """The answer declined to import the album without its missing tracks."""


@dataclass(frozen=True, slots=True)
class NotReplacing:
    """The answer declined to replace the library album in ``folder``."""

    folder: Path


# Why an answer kept an album out of the import.
type Declined = Incomplete | NotReplacing


@dataclass(frozen=True, slots=True)
class Skipped:
    """An album that an answer kept out of the import, and why."""

    album: AlbumImport
    reason: Declined


@dataclass(frozen=True, slots=True)
class ReplacedAlbum:
    """The library album that an import replaces: its names, year, and formats.

    ``year`` is 0 when unset; ``formats`` are the file formats of its items.
    """

    folder: Path
    artist: str
    album: str
    year: int
    formats: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class UnknownAlbum:
    """The album that an import replaces, which the library no longer has."""

    folder: Path


type Replaced = ReplacedAlbum | UnknownAlbum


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

    def decide(self, albums: Sequence[AlbumImport]) -> list[Decision | Skipped]:
        skipped = {
            album.folder: Skipped(album, reason)
            for album in albums
            if (reason := self._screen(album)) is not None
        }
        kept = [album for album in albums if album.folder not in skipped]
        edited = self._edit(kept) if kept else {}
        return [
            skipped[album.folder]
            if album.folder in skipped
            else _decision(album, edited[album.folder])
            for album in albums
        ]

    def _screen(self, album: AlbumImport) -> Declined | None:
        """Return why the album is skipped, or None to import it."""
        asks = bool(album.missing) or album.replacement is not None
        heading = f"\n{album.folder}\n  -> {album.destination}"
        (self.say if asks else self.aside)(heading)
        if album.missing and not self._yes(
            f"  {album.missing_note}; import it incomplete?"
        ):
            return Incomplete()
        if album.replacement is not None:
            replaced = replaced_text(replaced_album(self.library, album.replacement))
            self.say(f"  WARNING: this replaces {replaced}")
            if not self._yes("  replace it?"):
                return NotReplacing(album.replacement.folder)
        return None

    def _edit(self, albums: Sequence[AlbumImport]) -> dict[Path, EditedAlbum]:
        in_use = self.in_use
        text = render_sheet(albums, in_use.categories, in_use.listed_genres)
        while True:
            text = self.editor.edit(text)
            edited = parse_sheet(text, albums)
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

    def _yes(self, question: str) -> bool:
        return self.prompter.ask(f"{question} [y/N]: ").lower() in YES


def replaced_album(library: LibraryBackend, replacement: Replacement) -> Replaced:
    """Return the replaced album's artist, title, year, file formats, and folder."""
    folder = replacement.folder
    album = library.album(replacement.album_id)
    if album is None:
        return UnknownAlbum(folder)
    items = library.album_items(album.id)
    formats = tuple(sorted({item.format for item in items} - {""}))
    return ReplacedAlbum(folder, album.albumartist, album.album, album.year, formats)


def replaced_text(replaced: Replaced) -> str:
    """Return the replaced album as the question before a replacement names it."""
    match replaced:
        case UnknownAlbum(folder=folder):
            return f"the library album in {folder}"
        case ReplacedAlbum():
            details = [str(replaced.year)] if replaced.year else []
            if replaced.formats:
                details.append("/".join(replaced.formats))
            named = f"{replaced.artist} - {replaced.album}"
            if details:
                named += f" ({', '.join(details)})"
            return f"{named} in {replaced.folder}"
        case _:
            assert_never(replaced)


def _decision(album: AlbumImport, edited: EditedAlbum) -> Decision:
    return Decision(album, edited.category, edited.genres)
