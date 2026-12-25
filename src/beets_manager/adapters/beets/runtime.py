import logging
import os
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Self

from beets import config, plugins
from beets.context import music_dir
from confuse import NotFoundError
from music_manager_runtime.errors import ConfigError

from beets_manager.adapters.beets.gateway import (
    ClosableLibrary,
    OpenLibrary,
)
from beets_manager.adapters.beets.importer import BeetsAlbumImporter
from beets_manager.adapters.beets.matcher import BeetsMatcher
from beets_manager.adapters.beets.rematch import BeetsRematcher
from beets_manager.adapters.beets.retag import BeetsRetagger
from beets_manager.adapters.beets.scratch import copy_library
from beets_manager.adapters.beets.tags import source_tags
from beets_manager.adapters.beets.views import OverlayValue, config_view
from beets_manager.common.errors import LibraryError

if TYPE_CHECKING:
    from collections.abc import Generator, Iterator, Mapping

    from music_manager_runtime.logs import RedactingFilter

    from beets_manager.adapters.beets.compatibility import BeetsGuard
    from beets_manager.core.config.model import BeetsSettings
    from beets_manager.core.lookup.groups import GroupLookup
    from beets_manager.core.lookup.sources import MetadataSource, Sources

log = logging.getLogger(__name__)

BEETS_DIR_VARIABLE = "BEETSDIR"
SCRATCH_DATABASE = "scratch.db"
FORK_DATABASE = "fork.db"
NO_OVERLAY: Mapping[str, OverlayValue] = MappingProxyType({})


@dataclass(frozen=True, slots=True)
class Additions:
    """What beets-manager adds to the beets configuration, for its own beets only.

    ``plugins`` adds to the plugins that the configuration names; each item is
    written with the tags that the source of its release in ``sources`` has.
    """

    plugins: tuple[str, ...] = ()
    sources: tuple[MetadataSource, ...] = ()


NO_ADDITIONS = Additions()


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
        additions: Additions = NO_ADDITIONS,
    ) -> Self:
        """Set up beets with the plugins that ``settings`` does not disable."""
        # The order of beet's own setup: config, overlay, plugins, then the library.
        if settings.config_dir is not None:
            os.environ[BEETS_DIR_VARIABLE] = str(settings.config_dir)
        config.clear()
        config.read()
        plugins_on = config_view(("plugins",)).as_str_seq()
        config_view(("plugins",)).set([*plugins_on, *additions.plugins])
        config_view(("disabled_plugins",)).set(list(settings.disabled_plugins))
        for key, value in overlay.items():
            config_view(tuple(key.split("."))).set(
                list(value) if isinstance(value, tuple) else value
            )
        # Plugins read their options when constructed, so the overlay comes first.
        plugins.load_plugins()
        source_tags().use(additions.sources)
        redactor.add(_redacted_values())
        return cls(guard)

    @property
    def library_path(self) -> Path:
        return config["library"].as_path()

    @property
    def directory(self) -> Path:
        return Path(config["directory"].as_filename())

    def open_library(self) -> OpenLibrary:
        return OpenLibrary(self._open_live())

    @contextmanager
    def bound(self) -> Generator[None]:
        """Have the calling thread resolve stored paths in the music directory.

        beets stores each item's path relative to the music directory, which a
        context variable names; opening a library sets it in the opening thread
        alone. Each other thread that uses a library binds it first.
        """
        with music_dir(self.directory):
            yield

    def open_importer(self) -> tuple[OpenLibrary, BeetsAlbumImporter]:
        """Open the live library and an importer into it.

        The runtime must have started with ``IMPORT_OVERLAY``.
        """
        library = self._open_live()
        return OpenLibrary(library), BeetsAlbumImporter(library)

    def open_retagger(self, sources: Sources) -> tuple[OpenLibrary, BeetsRetagger]:
        library = self._open_live()
        return OpenLibrary(library), BeetsRetagger(library, sources)

    def loaded_plugins(self) -> frozenset[str]:
        return frozenset(plugin.name for plugin in plugins.find_plugins())

    def open_scratch(
        self, scratch_dir: Path, sources: Sources, groups: GroupLookup
    ) -> tuple[OpenLibrary, BeetsMatcher]:
        """Open a copy of the live library; previews change only the copy."""
        library = self._open_copy(scratch_dir)
        scratch = scratch_dir / SCRATCH_DATABASE
        return OpenLibrary(library), BeetsMatcher(
            library, partial(self._fork, scratch), sources, groups
        )

    def open_rematcher(
        self, sources: Sources, groups: GroupLookup, scratch_dir: Path | None
    ) -> tuple[OpenLibrary, BeetsRematcher]:
        """Open the live library, or a copy in ``scratch_dir``, and a rematcher."""
        library = (
            self._open_live() if scratch_dir is None else self._open_copy(scratch_dir)
        )
        return OpenLibrary(library), BeetsRematcher(library, sources, groups)

    def _open_copy(self, scratch_dir: Path) -> ClosableLibrary:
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
        return self._open(scratch)

    @contextmanager
    def _fork(self, scratch: Path) -> Generator[ClosableLibrary]:
        # A copy of the scratch library, deleted after use.
        fork = scratch.with_name(FORK_DATABASE)
        copy_library(scratch, fork)
        try:
            library = self._open(fork)
            try:
                yield library
            finally:
                library.close()
        finally:
            fork.unlink(missing_ok=True)

    def _open_live(self) -> ClosableLibrary:
        path = self.library_path
        if not path.is_file():
            message = f"no beets library at {path}"
            raise ConfigError(message)
        return self._open(path)

    def _open(self, path: Path) -> ClosableLibrary:
        # Opening a library migrates its schema to the version of this beets.
        if not self._guarded:
            self._guard.ensure()
            self._guarded = True
        directory = self.directory
        try:
            library = ClosableLibrary(path, str(directory))
            try:
                # As beet does: the first query reports a database it cannot read.
                _ = library.get_item(0)
            except sqlite3.Error:
                library.close()
                raise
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
