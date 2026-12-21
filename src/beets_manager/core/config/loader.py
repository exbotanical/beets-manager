from typing import TYPE_CHECKING

from music_manager_runtime.config import (
    deep_merge,
    describe_invalid,
    packaged_toml,
    read_toml,
)
from music_manager_runtime.errors import ConfigError
from pydantic import ValidationError

from beets_manager.core.config.model import Settings

if TYPE_CHECKING:
    from pathlib import Path

DEFAULTS_PACKAGE = "beets_manager.core.config"
DEFAULTS_RESOURCE = "defaults.toml"


def load_settings(path: Path | None) -> Settings:
    defaults = packaged_toml(DEFAULTS_PACKAGE, DEFAULTS_RESOURCE)
    user = read_toml(path) if path is not None else {}
    try:
        return Settings.model_validate(deep_merge(defaults, user))
    except ValidationError as error:
        source = str(path) if path is not None else DEFAULTS_RESOURCE
        raise ConfigError(describe_invalid(source, error)) from None


def load_chosen_settings(config: Path | None, default: Path) -> Settings:
    """Load ``config``; without one, ``default`` if it is a file, else the defaults."""
    if config is not None:
        return load_settings(config)
    return load_settings(default if default.is_file() else None)
