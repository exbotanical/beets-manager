import logging
import os
import sqlite3
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Self

from beets import config, plugins
from beets.library import Library
from confuse import ConfigView, NotFoundError

from beets_manager.adapter.beets.gateway import BeetsLibrary
from beets_manager.adapter.beets.matcher import BeetsMatcher
from beets_manager.adapter.beets.scratch import copy_library
from beets_manager.runtime.errors import ConfigError, LibraryError

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping

    from beets_manager.config.model import BeetsSettings
    from beets_manager.runtime.logs import RedactingFilter

log = logging.getLogger(__name__)

BEETS_DIR_VARIABLE = "BEETSDIR"
SCRATCH_DATABASE = "scratch.db"
NO_OVERLAY: Mapping[str, OverlayValue] = MappingProxyType({})

type OverlayValue = str | int | float | bool | tuple[str, ...]


class BeetsRuntime:
    """beets' process-wide configuration and plugins, set up before a library opens."""

    @classmethod
    def start(
        cls,
        settings: BeetsSettings,
        redactor: RedactingFilter,
        overlay: Mapping[str, OverlayValue] = NO_OVERLAY,
    ) -> Self:
        # The order of beet's own setup: config, overlay, plugins, then the library.
        if settings.config_dir is not None:
            os.environ[BEETS_DIR_VARIABLE] = str(settings.config_dir)
        config.clear()
        config.read()
        _view(("disabled_plugins",)).set(list(settings.disabled_plugins))
        for key, value in overlay.items():
            _view(tuple(key.split("."))).set(
                list(value) if isinstance(value, tuple) else value
            )
        # Plugins read their options when constructed, so the overlay comes first.
        plugins.load_plugins()
        redactor.add(_redacted_values())
        return cls()

    @property
    def library_path(self) -> Path:
        return config["library"].as_path()

    @property
    def directory(self) -> Path:
        return Path(config["directory"].as_filename())

    def open_library(self) -> BeetsLibrary:
        path = self.library_path
        if not path.is_file():
            message = f"no beets library at {path}"
            raise ConfigError(message)
        return BeetsLibrary(self._open(path))

    def open_scratch(self, scratch_dir: Path) -> tuple[BeetsLibrary, BeetsMatcher]:
        """Open a copy of the live library; previews change only the copy."""
        live = self.library_path
        if not live.is_file():
            message = f"no beets library at {live}"
            raise ConfigError(message)
        scratch = scratch_dir / SCRATCH_DATABASE
        # A backup of a throwaway copy before each schema migration has no use.
        _view(("create_backup_before_migrations",)).set(False)
        try:
            copy_library(live, scratch)
        except sqlite3.Error as error:
            message = f"cannot copy the beets library {live}: {error}"
            raise LibraryError(message) from None
        library = self._open(scratch)
        gateway = BeetsLibrary(library)
        return gateway, BeetsMatcher(library, gateway)

    def _open(self, path: Path) -> Library:
        directory = self.directory
        try:
            library = Library(path, str(directory))
            # As beet does: the first query reports a database it cannot read.
            _ = library.get_item(0)
        except sqlite3.Error as error:
            message = f"cannot open the beets library {path}: {error}"
            raise LibraryError(message) from None
        _ = plugins.send("library_opened", lib=library)
        log.info("opened the beets library %s with music in %s", path, directory)
        return library


def _view(keys: tuple[str, ...]) -> ConfigView:
    view: ConfigView = config
    for key in keys:
        view = view[key]
    return view


def _redacted_values() -> Iterator[str]:
    # Plugins mark their secrets, such as discogs.user_token, when constructed.
    for keys in config.redactions:
        try:
            value = _view(tuple(str(key) for key in keys)).get()
        except NotFoundError:
            continue
        if isinstance(value, str):
            yield value
