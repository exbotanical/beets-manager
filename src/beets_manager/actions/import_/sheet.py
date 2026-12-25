import os
from collections import Counter
from dataclasses import dataclass
from itertools import dropwhile
from pathlib import Path
from typing import TYPE_CHECKING, Annotated

import tomlkit
from music_manager_runtime.config import FrozenModel, describe_invalid
from pydantic import AfterValidator, BeforeValidator, Field, ValidationError
from tomlkit.exceptions import TOMLKitError

from beets_manager.common.text import label, raw_text
from beets_manager.core.albums.proposals import describe_candidate

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Mapping, Sequence

    from tomlkit.items import Table

    from beets_manager.core.albums.album import AlbumImport

SHEET_NAME = "import.toml"
ALBUMS_KEY = "album"
ERROR_PREFIX = "# ERROR: "
NO_GENRES = "-"
# The comment of a category that no source proposes.
NO_CATEGORY = "no category proposed"
LINE_WIDTH = 88
# What precedes each line of a listing: the "# " of a comment and an indent.
LISTING_PREFIX = "#   "
HEADER = (
    "Set the category and the genres of each album, save the file, then press Enter",
    "at the beets-manager prompt. An unchanged file accepts every proposal.",
    'genres = [] or genres = "-" sets no genres. A category or genre that no library',
    "album has is confirmed after Enter. Answering q at the prompt imports nothing.",
)


def _no_genres(value: object) -> object:
    return () if value == NO_GENRES else value


def _distinct(genres: tuple[str, ...]) -> tuple[str, ...]:
    """Trim each genre, and drop empty and repeated genres."""
    trimmed = (genre.strip() for genre in genres)
    return tuple(dict.fromkeys(genre for genre in trimmed if genre))


class EditedAlbum(FrozenModel):
    folder: Path
    category: Annotated[str, Field(min_length=1)]
    genres: Annotated[
        tuple[str, ...], BeforeValidator(_no_genres), AfterValidator(_distinct)
    ]


class _SheetTables(FrozenModel):
    album: tuple[dict[str, object], ...] = ()


@dataclass(frozen=True, slots=True)
class SheetErrors:
    lines: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class NewValues:
    """The values of a sheet that no library album has yet."""

    categories: tuple[str, ...]
    genres: tuple[str, ...]

    def empty(self) -> bool:
        return not (self.categories or self.genres)

    def describe(self) -> str:
        parts = [f"category {value}" for value in self.categories]
        parts.extend(f"genre {value}" for value in self.genres)
        return "; ".join(parts)


def render_sheet(
    albums: Sequence[AlbumImport], categories: Collection[str], genres: Collection[str]
) -> str:
    """Return the TOML file that lists each album's proposed category and genres.

    ``categories`` and ``genres`` are the values that library albums have.
    """
    document = tomlkit.document()
    for line in HEADER:
        _ = document.add(tomlkit.comment(line))
    _ = document.add(tomlkit.nl())
    for title, values in (
        ("Categories in the library:", categories),
        ("Genres in the library:", genres),
    ):
        _ = document.add(tomlkit.comment(title))
        for line in _listing(values):
            _ = document.add(tomlkit.comment(f"  {line}"))
    tables = tomlkit.aot()
    for album in albums:
        tables.insert(len(tables), _album_table(album))
    _ = document.add(ALBUMS_KEY, tables)
    return tomlkit.dumps(document)


def parse_sheet(
    text: str, albums: Sequence[AlbumImport]
) -> dict[Path, EditedAlbum] | SheetErrors:
    """Return each of ``albums`` as the sheet sets it, or the sheet's errors.

    A table names its album by the folder's label, as ``render_sheet`` writes it;
    a sheet of two albums whose folders have one label cannot name them apart.
    """
    if shared := _shared_labels(albums):
        return SheetErrors(shared)
    try:
        document = tomlkit.parse(text)
    except TOMLKitError as error:
        return SheetErrors((f"{SHEET_NAME}: {error}",))
    try:
        tables = _SheetTables.model_validate(document.unwrap()).album
    except ValidationError as error:
        return SheetErrors(tuple(describe_invalid(SHEET_NAME, error).splitlines()))
    edited = _edited_albums(tables)
    if isinstance(edited, SheetErrors):
        return edited
    planned = {Path(label(album.folder)): album.folder for album in albums}
    if errors := _folder_errors([album.folder for album in edited], list(planned)):
        return SheetErrors(errors)
    return {planned[album.folder]: album for album in edited}


def new_values(
    albums: Iterable[EditedAlbum], categories: Collection[str], genres: Collection[str]
) -> NewValues:
    """Return the categories and genres of ``albums`` that no library album has."""
    listed = list(albums)
    return NewValues(
        categories=_absent((album.category for album in listed), categories),
        genres=_absent((genre for album in listed for genre in album.genres), genres),
    )


def with_errors(text: str, errors: Sequence[str]) -> str:
    """Return ``text`` with ``errors`` as its first comments, replacing earlier ones."""
    lines = text.splitlines(keepends=True)
    kept = dropwhile(lambda line: line.startswith(ERROR_PREFIX), lines)
    added = (line for error in errors for line in error.splitlines())
    return "".join([*(f"{ERROR_PREFIX}{_printable(line)}\n" for line in added), *kept])


def _album_table(album: AlbumImport) -> Table:
    table = tomlkit.table()
    _ = table.add(
        tomlkit.comment(_printable(f"match: {describe_candidate(album.match)}"))
    )
    _ = table.add("folder", label(album.folder))
    proposed = album.category
    category = tomlkit.string("" if proposed is None else proposed.value)
    if proposed is None:
        _ = category.comment(NO_CATEGORY)
    else:
        _ = category.comment(_printable(f"from {proposed.source}"))
    _ = table.add("category", category)
    genres = tomlkit.array()
    for genre in album.genres:
        genres.add_line(genre.value, comment=_printable(f"from {genre.source}"))
    if album.genres:
        genres.add_line(indent="")
    _ = table.add("genres", genres)
    return table


def _listing(values: Collection[str]) -> list[str]:
    """Return ``values`` as sorted TOML strings, in lines that fit their comment."""
    width = LINE_WIDTH - len(LISTING_PREFIX)
    lines: list[str] = []
    line = ""
    for value in sorted(values):
        quoted = tomlkit.string(value).as_string()
        joined = f"{line}, {quoted}" if line else quoted
        # The comma that ends a full line counts towards its width.
        if line and len(joined) + 1 > width:
            lines.append(f"{line},")
            joined = quoted
        line = joined
    return [*lines, line or "(none)"]


def _printable(text: str) -> str:
    """Escape each unprintable character, so that a comment has no control character."""
    return "".join(
        char if char.isprintable() else char.encode("unicode_escape").decode()
        for char in text
    )


def _edited_albums(
    tables: Sequence[Mapping[str, object]],
) -> list[EditedAlbum] | SheetErrors:
    albums: list[EditedAlbum] = []
    errors: list[str] = []
    for number, table in enumerate(tables, start=1):
        try:
            albums.append(EditedAlbum.model_validate(table))
        except ValidationError as error:
            source = f"{SHEET_NAME}: {_album_name(table, number)}"
            errors.extend(describe_invalid(source, error).splitlines())
    return SheetErrors(tuple(errors)) if errors else albums


def _album_name(table: Mapping[str, object], number: int) -> str:
    """Return the album's folder, or the position of its table without one."""
    folder = table.get("folder")
    if isinstance(folder, str) and folder:
        return str(Path(folder))
    return f"[[album]] table {number}"


def _shared_labels(albums: Sequence[AlbumImport]) -> tuple[str, ...]:
    """Return an error for each label that the folders of two albums share."""
    folders: dict[str, list[Path]] = {}
    for album in albums:
        folders.setdefault(label(album.folder), []).append(album.folder)
    return tuple(
        _shared_error(name, shared)
        for name, shared in folders.items()
        if len(shared) > 1
    )


def _shared_error(name: str, folders: Sequence[Path]) -> str:
    raw = " and ".join(raw_text(os.fsencode(folder)) for folder in folders)
    return (
        f"{SHEET_NAME}: {raw}: read as one name, {name}; import them in separate runs"
    )


def _folder_errors(edited: Sequence[Path], planned: Sequence[Path]) -> tuple[str, ...]:
    """Return the errors of the folders that the tables name, by label."""
    counts = Counter(edited)
    errors = [
        f"{SHEET_NAME}: {folder}: is listed twice"
        for folder, count in counts.items()
        if count > 1
    ]
    errors.extend(
        f"{SHEET_NAME}: {folder}: is no album of this import"
        for folder in counts
        if folder not in planned
    )
    errors.extend(
        f"{SHEET_NAME}: {folder}: has no [[album]] table"
        for folder in planned
        if folder not in counts
    )
    return tuple(errors)


def _absent(values: Iterable[str], known: Collection[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(value for value in values if value not in known))
