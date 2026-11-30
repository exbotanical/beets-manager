import tomllib
from datetime import date, datetime, time
from importlib.resources import files
from typing import TYPE_CHECKING

from pydantic import TypeAdapter, ValidationError

from beets_manager.config.model import Settings
from beets_manager.runtime.errors import ConfigError

if TYPE_CHECKING:
    from pathlib import Path

type TomlValue = (
    str
    | int
    | float
    | bool
    | datetime
    | date
    | time
    | list[TomlValue]
    | dict[str, TomlValue]
)
type TomlTable = dict[str, TomlValue]

_TOML_TABLE = TypeAdapter[TomlTable](TomlTable)
DEFAULTS_RESOURCE = "defaults.toml"


def load_settings(path: Path | None) -> Settings:
    defaults = _parse(
        files("beets_manager.config").joinpath(DEFAULTS_RESOURCE).read_text(),
        DEFAULTS_RESOURCE,
    )
    user = _read(path) if path is not None else {}
    try:
        return Settings.model_validate(deep_merge(defaults, user))
    except ValidationError as error:
        raise ConfigError(_describe(error, path)) from None


def deep_merge(base: TomlTable, override: TomlTable) -> TomlTable:
    merged = dict(base)
    for key, value in override.items():
        current = merged.get(key)
        if isinstance(current, dict) and isinstance(value, dict):
            merged[key] = deep_merge(current, value)
        else:
            merged[key] = value
    return merged


def _read(path: Path) -> TomlTable:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        message = f"{path}: {error.strerror}"
        raise ConfigError(message) from None
    return _parse(text, str(path))


def _parse(text: str, source: str) -> TomlTable:
    try:
        return _TOML_TABLE.validate_python(tomllib.loads(text))
    except tomllib.TOMLDecodeError as error:
        message = f"{source}: {error}"
        raise ConfigError(message) from None


def describe_invalid(source: str, error: ValidationError) -> str:
    # Without the input values, which may hold secrets.
    lines = (
        f"{'.'.join(str(part) for part in detail['loc'])}: {detail['msg']}"
        for detail in error.errors(include_input=False, include_url=False)
    )
    return "\n".join([f"{source} is not valid:", *lines])


def _describe(error: ValidationError, path: Path | None) -> str:
    return describe_invalid(str(path) if path is not None else DEFAULTS_RESOURCE, error)
