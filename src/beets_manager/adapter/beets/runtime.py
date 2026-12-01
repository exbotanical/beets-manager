import logging
import os
import sqlite3
from contextlib import contextmanager
from functools import partial
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Self

from beets import config, plugins
from beets.library import Library
from confuse import NotFoundError
from music_manager_runtime.errors import ConfigError

from beets_manager.adapter.beets.gateway import BeetsLibrary
from beets_manager.adapter.beets.importer import BeetsAlbumImporter
from beets_manager.adapter.beets.matcher import BeetsMatcher
from beets_manager.adapter.beets.scratch import copy_library
from beets_manager.adapter.beets.views import OverlayValue, config_view
from beets_manager.errors import LibraryError

if TYPE_CHECKING:
    from collections.abc import Collection, Generator, Iterator, Mapping

    from music_manager_runtime.logs import RedactingFilter

    from beets_manager.adapter.beets.compatibility import BeetsGuard
    from beets_manager.config.model import BeetsSettings, LookupSettings

log = logging.getLogger(__name__)

BEETS_DIR_VARIABLE = "BEETSDIR"
SCRATCH_DATABASE = "scratch.db"
FORK_DATABASE = "fork.db"
NO_OVERLAY: Mapping[str, OverlayValue] = MappingProxyType({})
# beets' MusicBrainz source gives a release its genres only with this option.
SOURCE_OVERLAY: Mapping[str, OverlayValue] = MappingProxyType(
    {"musicbrainz.genres": True}
)
MUSICBRAINZ_PLUGIN = "musicbrainz"


def lookup_overlay(settings: LookupSettings) -> dict[str, OverlayValue]:
    """Return the options that set how many candidates each source fetches."""
    overlay: dict[str, OverlayValue] = {
        "musicbrainz.search_limit": settings.musicbrainz_search_limit
    }
    if settings.discogs_search_limit is not None:
        overlay["discogs.search_limit"] = settings.discogs_search_limit
    return overlay


class BeetsRuntime:
    """beets' process-wide configuration and plugins, set up before a library opens."""

    def __init__(self, guard: BeetsGuard) -> None:
        self._guard: BeetsGuard = guard
        self._guarded: bool = False

    @classmethod
    def start(
        cls,
        settings: BeetsSettings,
        redactor: RedactingFilter,
        guard: BeetsGuard,
        overlay: Mapping[str, OverlayValue] = NO_OVERLAY,
        disabled: Collection[str] = (),
    ) -> Self:
        """Set up beets; ``disabled`` adds to the plugins that ``settings`` disables."""
        # The order of beet's own setup: config, overlay, plugins, then the library.
        if settings.config_dir is not None:
            os.environ[BEETS_DIR_VARIABLE] = str(settings.config_dir)
        config.clear()
        config.read()
        plugins_off = [*settings.disabled_plugins, *disabled]
        config_view(("disabled_plugins",)).set(plugins_off)
        for key, value in {**SOURCE_OVERLAY, **overlay}.items():
            config_view(tuple(key.split("."))).set(
                list(value) if isinstance(value, tuple) else value
            )
        # Plugins read their options when constructed, so the overlay comes first.
        plugins.load_plugins()
        redactor.add(_redacted_values())
        return cls(guard)

    @property
    def library_path(self) -> Path:
        return config["library"].as_path()

    @property
    def directory(self) -> Path:
        return Path(config["directory"].as_filename())

    def open_library(self) -> BeetsLibrary:
        return BeetsLibrary(self._open_live())

    def open_importer(self) -> tuple[BeetsLibrary, BeetsAlbumImporter]:
        """Open the live library and an importer into it.

        The runtime must have started with ``IMPORT_OVERLAY``.
        """
        library = self._open_live()
        return BeetsLibrary(library), BeetsAlbumImporter(library)

    def open_scratch(self, scratch_dir: Path) -> tuple[BeetsLibrary, BeetsMatcher]:
        """Open a copy of the live library; previews change only the copy."""
        live = self.library_path
        if not live.is_file():
            message = f"no beets library at {live}"
            raise ConfigError(message)
        scratch = scratch_dir / SCRATCH_DATABASE
        # A backup of a throwaway copy before each schema migration has no use.
        config_view(("create_backup_before_migrations",)).set(False)
        try:
            copy_library(live, scratch)
        except sqlite3.Error as error:
            message = f"cannot copy the beets library {live}: {error}"
            raise LibraryError(message) from None
        library = self._open(scratch)
        return BeetsLibrary(library), BeetsMatcher(
            library, partial(self._fork, scratch)
        )

    @contextmanager
    def _fork(self, scratch: Path) -> Generator[Library]:
        # A copy of the scratch library, deleted after use.
        fork = scratch.with_name(FORK_DATABASE)
        copy_library(scratch, fork)
        try:
            yield self._open(fork)
        finally:
            fork.unlink(missing_ok=True)

    def _open_live(self) -> Library:
        path = self.library_path
        if not path.is_file():
            message = f"no beets library at {path}"
            raise ConfigError(message)
        return self._open(path)

    def _open(self, path: Path) -> Library:
        # Opening a library migrates its schema to the version of this beets.
        if not self._guarded:
            self._guard.ensure()
            self._guarded = True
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


def _redacted_values() -> Iterator[str]:
    # Plugins mark their secrets, such as discogs.user_token, when constructed.
    for keys in config.redactions:
        try:
            value = config_view(tuple(str(key) for key in keys)).get()
        except NotFoundError:
            continue
        if isinstance(value, str):
            yield value
