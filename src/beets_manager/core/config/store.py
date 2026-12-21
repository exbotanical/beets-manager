import threading
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import tomlkit
from music_manager_runtime.config import (
    TomlTable,
    deep_merge,
    describe_invalid,
    packaged_toml,
    read_toml,
)
from music_manager_runtime.errors import ConfigError
from music_manager_runtime.fs import atomic_write
from pydantic import TypeAdapter, ValidationError
from tomlkit.container import OutOfOrderTableProxy
from tomlkit.exceptions import TOMLKitError
from tomlkit.items import Array, InlineTable, Table

from beets_manager.core.albums.vocabulary import genre_key
from beets_manager.core.config.loader import (
    DEFAULTS_PACKAGE,
    DEFAULTS_RESOURCE,
    load_chosen_settings,
)
from beets_manager.core.config.model import Settings

if TYPE_CHECKING:
    from collections.abc import Sequence

    from tomlkit import TOMLDocument

type EditValue = str | int | float | bool | list[EditValue] | dict[str, EditValue]
type _Tables = TOMLDocument | Table | InlineTable

VOCABULARY = "vocabulary"
KNOWN_GENRES = "known_genres"
_TOML_TABLE = TypeAdapter[TomlTable](TomlTable)


@dataclass(frozen=True, slots=True)
class SettingProblem:
    """A validation error of the settings at ``path``: table names, keys, indexes."""

    path: tuple[str | int, ...]
    message: str


class InvalidSettingsError(ConfigError):
    """The settings are invalid; ``problems`` locates each error."""

    def __init__(self, message: str, problems: Sequence[SettingProblem]) -> None:
        super().__init__(message)
        self.problems: tuple[SettingProblem, ...] = tuple(problems)


@dataclass(frozen=True, slots=True)
class SettingEdit:
    """Sets the key at ``path``, table names then the key, or removes it if None."""

    path: tuple[str, ...]
    value: EditValue | None


class SettingsStore:
    """The user's config.toml, which a person may edit, so edits keep its comments.

    Each write validates the settings first and writes nothing when they are
    invalid; writes go to the file that a symlink at ``path`` names, one at a time.
    """

    def __init__(self, path: Path) -> None:
        self.path: Path = path
        self._lock: threading.Lock = threading.Lock()

    def load(self) -> Settings:
        return load_chosen_settings(None, self.path)

    def raw(self) -> tuple[TomlTable, TomlTable]:
        """Return the defaults merged with the user's values, and the user's values."""
        user = read_toml(self.path) if self.path.is_file() else {}
        return deep_merge(_defaults(), user), user

    def preview(self, edits: Sequence[SettingEdit]) -> tuple[Settings, Settings]:
        """Return the settings before and after ``edits``, writing nothing."""
        _, before, after = self._edited(edits)
        return before, after

    def edit(self, edits: Sequence[SettingEdit]) -> tuple[Settings, Settings]:
        """Apply ``edits``, and return the settings before and after them."""
        with self._lock:
            document, before, after = self._edited(edits)
            self._save(document)
        return before, after

    def add_known_genres(self, genres: Sequence[str]) -> tuple[str, ...]:
        """Add each genre whose ``genre_key`` no known genre has; return those added.

        The genres go where vocabulary.known_genres takes them from: the file it
        names, or its list, which is created when the key is unset.
        """
        with self._lock:
            document = self._document()
            known = self._validate(document).vocabulary.known_genres
            added = _new_genres(known, genres)
            if not added:
                return ()
            vocabulary = _ensure_table(document, (VOCABULARY,))
            listed = (
                vocabulary.item(KNOWN_GENRES) if KNOWN_GENRES in vocabulary else None
            )
            if isinstance(listed, str):
                _append_lines(Path(listed).expanduser().resolve(), added)
                return added
            if isinstance(listed, Array):
                for genre in added:
                    listed.insert(len(listed), genre)
            else:
                vocabulary[KNOWN_GENRES] = list(added)
            _ = self._validate(document)
            self._save(document)
        return added

    def _edited(
        self, edits: Sequence[SettingEdit]
    ) -> tuple[TOMLDocument, Settings, Settings]:
        document = self._document()
        before = self._validate(document)
        for edit in edits:
            _apply(document, edit)
        return document, before, self._validate(document)

    def _document(self) -> TOMLDocument:
        try:
            text = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return tomlkit.document()
        try:
            return tomlkit.parse(text)
        except TOMLKitError as error:
            message = f"{self.path}: {error}"
            raise ConfigError(message) from None

    def _validate(self, document: TOMLDocument) -> Settings:
        user = _TOML_TABLE.validate_python(document.unwrap())
        try:
            return Settings.model_validate(deep_merge(_defaults(), user))
        except ValidationError as error:
            message = describe_invalid(str(self.path), error)
            raise InvalidSettingsError(message, _problems(error)) from None

    def _save(self, document: TOMLDocument) -> None:
        target = self.path.resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(target, tomlkit.dumps(document).encode())


def _defaults() -> TomlTable:
    return packaged_toml(DEFAULTS_PACKAGE, DEFAULTS_RESOURCE)


def _problems(error: ValidationError) -> tuple[SettingProblem, ...]:
    details = error.errors(include_input=False, include_url=False)
    return tuple(SettingProblem(detail["loc"], detail["msg"]) for detail in details)


def _apply(document: TOMLDocument, edit: SettingEdit) -> None:
    *names, key = edit.path
    if edit.value is not None:
        _ensure_table(document, names)[key] = edit.value
        return
    parent = _found_table(document, names)
    if parent is not None and key in parent:
        del parent[key]


def _ensure_table(document: TOMLDocument, names: Sequence[str]) -> _Tables:
    """Return the table at ``names``, creating each one missing.

    A created table above the last is a super-table, which prints no header of its
    own.
    """
    table: _Tables = document
    for depth, name in enumerate(names, start=1):
        if name not in table:
            table[name] = tomlkit.table(is_super_table=depth < len(names))
        table = _child_table(table, names, depth)
    return table


def _found_table(document: TOMLDocument, names: Sequence[str]) -> _Tables | None:
    table: _Tables = document
    for depth, name in enumerate(names, start=1):
        if name not in table:
            return None
        table = _child_table(table, names, depth)
    return table


def _child_table(table: _Tables, names: Sequence[str], depth: int) -> _Tables:
    """Return the table ``names[depth - 1]`` of ``table``.

    A table whose sections are apart in the file is refused, as is a value.
    """
    name = ".".join(names[:depth])
    child = table.item(names[depth - 1])
    if isinstance(child, OutOfOrderTableProxy):
        message = (
            f"[{name}] cannot be edited: its sections must be placed next to each"
            " other in the file"
        )
        raise ConfigError(message)
    if not isinstance(child, Table | InlineTable):
        message = f"{name} is not a table"
        raise ConfigError(message)
    return child


def _new_genres(known: Sequence[str], genres: Sequence[str]) -> tuple[str, ...]:
    keys = {genre_key(genre) for genre in known}
    added: list[str] = []
    for genre in genres:
        key = genre_key(genre)
        if key not in keys:
            keys.add(key)
            added.append(genre)
    return tuple(added)


def _append_lines(path: Path, lines: Sequence[str]) -> None:
    text = path.read_text(encoding="utf-8")
    if text and not text.endswith("\n"):
        text += "\n"
    atomic_write(path, (text + "".join(f"{line}\n" for line in lines)).encode())
