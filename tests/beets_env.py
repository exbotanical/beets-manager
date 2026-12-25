import json
import os
import shutil
from contextlib import ExitStack, closing
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from beets.library import Item
from music_manager_runtime.logs import RedactingFilter
from music_manager_runtime.testing import RecordedRunner
from pydantic import TypeAdapter

from beets_manager.adapters.beets.compatibility import BeetsGuard
from beets_manager.adapters.beets.gateway import ClosableLibrary
from beets_manager.adapters.beets.runtime import Additions, BeetsRuntime
from beets_manager.core.config.model import BeetsSettings
from beets_manager.core.lookup.sources import MANUAL
from tests.sources import TEST_SOURCES

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    import pytest

    from beets_manager.adapters.beets.gateway import BeetsLibrary, OpenLibrary
    from tests.plugins.fakesource import FakeCatalog

PLUGINS = Path(__file__).parent / "plugins"
DEFAULT_FORMAT = "$albumartist/$album%aunique{}/$track $title"
# Checks the bundled beets alone: no program resolves on a search path that names
# no directory.
BUNDLED_ONLY = BeetsGuard(RecordedRunner(()), os.devnull, list[str]().append)


@dataclass(frozen=True, slots=True)
class AlbumSpec:
    albumartist: str
    album: str
    folder: Path
    titles: Sequence[str] = ("One",)
    mb_albumid: str = ""
    year: int = 2000
    genres: Sequence[str] = ()
    # beets reads the format from the file; these items have no file.
    format: str = "FLAC"
    flexible: Mapping[str, str] = field(default_factory=dict[str, str])


@dataclass(frozen=True, slots=True)
class BeetsEnv:
    """A beets configuration and an empty library, both in a temporary directory.

    ``close`` closes each library that ``open`` opened.
    """

    root: Path
    music: Path
    library_path: Path
    releases: Path
    runtime: BeetsRuntime
    resources: ExitStack = field(default_factory=ExitStack)

    @classmethod
    def create(
        cls, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, template: Path
    ) -> BeetsEnv:
        """Create the environment; ``template`` caches an empty migrated library."""
        root = tmp_path / "beets"
        music = tmp_path / "music"
        root.mkdir()
        music.mkdir()
        monkeypatch.setenv("BEETSDIR", str(root))
        library_path = root / "library.db"
        releases = tmp_path / "releases.json"
        config = {
            "library": str(library_path),
            "directory": str(music),
            "plugins": ["fakesource", "fetchart"],
            "pluginpath": [str(PLUGINS)],
            # Plugins read their options once per process; the first test's count.
            "fetchart": {"sources": ["filesystem"]},
            # Plugin defaults are added once per process; a later test clears them.
            "fakesource": {
                "releases": str(releases),
                "data_source_mismatch_penalty": 0.5,
                "search_limit": 5,
                "search_query_ascii": False,
            },
            MANUAL.name: {"data_source_mismatch_penalty": 0.5},
            "paths": {"default": DEFAULT_FORMAT},
            "create_backup_before_migrations": False,
        }
        # JSON is valid YAML.
        _ = (root / "config.yaml").write_text(json.dumps(config))
        settings = BeetsSettings(config_dir=root, disabled_plugins=())
        manual = {f"{MANUAL.name}.directory": str(root / "manual")}
        runtime = BeetsRuntime.start(
            settings,
            RedactingFilter(),
            BUNDLED_ONLY,
            manual,
            Additions(plugins=(MANUAL.name,), sources=TEST_SOURCES),
        )
        # A new database commits each schema migration with its own fsync.
        if not template.exists():
            ClosableLibrary(template, str(music)).close()
        _ = shutil.copyfile(template, library_path)
        return cls(root, music, library_path, releases, runtime)

    def open(self) -> BeetsLibrary:
        return self.resources.enter_context(closing(self.runtime.open_library()))

    def beets_library(self) -> ClosableLibrary:
        """Open the library as beets does, without the runtime."""
        library = ClosableLibrary(self.library_path, str(self.music))
        return self.resources.enter_context(closing(library))

    def owns(self, library: OpenLibrary) -> None:
        """Have ``close`` close ``library``, which the runtime opened."""
        _ = self.resources.callback(library.close)

    def close(self) -> None:
        self.resources.close()

    def write_releases(self, catalog: FakeCatalog) -> None:
        _ = self.releases.write_text(catalog.model_dump_json())

    def write_path_format(self, template: str) -> None:
        """Set the default path format, which beets reads when it next starts."""
        config_file = self.root / "config.yaml"
        user = TypeAdapter(dict[str, object]).validate_json(config_file.read_text())
        _ = config_file.write_text(json.dumps({**user, "paths": {"default": template}}))

    def add_album(self, spec: AlbumSpec) -> int:
        with closing(ClosableLibrary(self.library_path, str(self.music))) as library:
            return _added(library, spec)


def _added(library: ClosableLibrary, spec: AlbumSpec) -> int:
    items = [
        Item(
            path=os.fsencode(spec.folder / f"{number:02} {title}.flac"),
            title=title,
            track=number,
            artist=spec.albumartist,
            albumartist=spec.albumartist,
            album=spec.album,
            mb_albumid=spec.mb_albumid,
            year=spec.year,
            genres=list(spec.genres),
            format=spec.format,
        )
        for number, title in enumerate(spec.titles, start=1)
    ]
    added = library.add_album(items)
    for key, value in spec.flexible.items():
        added[key] = value
    added.store(inherit=True)
    assert added.id is not None
    return added.id
