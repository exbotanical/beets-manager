from typing import TYPE_CHECKING

import pytest
from music_manager_runtime.logs import RedactingFilter

from beets_manager.adapters.beets.importer import IMPORT_OVERLAY
from beets_manager.adapters.beets.runtime import BeetsRuntime
from beets_manager.core.config.model import BeetsSettings
from beets_manager.core.library.backend import AlbumAdded, ImportRequest
from tests.beets_env import BUNDLED_ONLY, AlbumSpec
from tests.interfaces.cli.albums import AlbumFolder, release
from tests.plugins.fakesource import FakeCatalog

if TYPE_CHECKING:
    from pathlib import Path

    from beets_manager.core.library.backend import ImportEvent
    from tests.beets_env import BeetsEnv

DRUMMING = release("rel-drumming", "Steve Reich", "Drumming", ["Part I", "Part II"])
FIELDS = {"category": "noise", "genres": ("Minimalism",)}


class RefusalError(Exception):
    """Raised by an observer that cannot record the album."""


def _import(
    env: BeetsEnv, tmp_path: Path, *, replacing: int | None = None, refuse: bool = False
) -> tuple[list[str], list[str], list[str]]:
    folder = tmp_path / "downloads/drumming"
    _ = AlbumFolder(folder, DRUMMING).write()
    env.write_releases(FakeCatalog(releases=[DRUMMING]))
    settings = BeetsSettings(config_dir=env.root, disabled_plugins=())
    runtime = BeetsRuntime.start(
        settings, RedactingFilter(), BUNDLED_ONLY, IMPORT_OVERLAY
    )
    library, importer = runtime.open_importer()
    events: list[ImportEvent] = []

    def observe(event: ImportEvent) -> None:
        if refuse and isinstance(event, AlbumAdded):
            raise RefusalError
        events.append(event)

    request = ImportRequest(folder, "rel-drumming", FIELDS, replacing)
    try:
        importer.import_album(request, observe)
    finally:
        rows = [f"{a.album} {a.category} {a.genres}" for a in library.albums()]
    return (
        [event.kind for event in events],
        rows,
        sorted(p.name for p in folder.iterdir()),
    )


DOWNLOADS = ["01.flac", "02.flac", "cover.jpg"]
# beets copies each item and writes its tags before it copies the next.
IMPORTED = [
    "album_added",
    "item_copied",
    "item_written",
    "item_copied",
    "item_written",
    "art_set",
    "album_imported",
]


def test_a_copy_mode_import_reports_each_event_and_keeps_the_folder(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    assert _import(beets_env, tmp_path) == (
        IMPORTED,
        ["Drumming noise ('Minimalism',)"],
        DOWNLOADS,
    )


def test_an_observer_that_raises_leaves_no_rows(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    with pytest.raises(RefusalError):
        _ = _import(beets_env, tmp_path, refuse=True)
    assert beets_env.open().albums() == []


@pytest.mark.parametrize(("keep", "expected"), [(True, IMPORTED), (False, [])])
def test_a_duplicate_is_kept_only_when_it_is_the_replaced_album(
    beets_env: BeetsEnv, tmp_path: Path, *, keep: bool, expected: list[str]
) -> None:
    old = beets_env.add_album(
        AlbumSpec("Steve Reich", "Drumming", beets_env.music / "Old", year=1971)
    )
    kinds, _, _ = _import(beets_env, tmp_path, replacing=old if keep else None)
    assert kinds == expected
