import os
from datetime import date
from pathlib import Path

from beets_manager.actions.import_.journal.events import (
    Begin,
    Committed,
    ImageRenamed,
    LeftoverStep,
    ReplaceStep,
    Snapshot,
)
from beets_manager.actions.import_.journal.journal import album_journals
from beets_manager.core.albums.album import ManifestEntry, Replacement
from beets_manager.core.checks.overrides import Justified
from beets_manager.core.library.backend import (
    AlbumAdded,
    AlbumImported,
    ArtSet,
    ItemCopied,
    ItemWritten,
)

EVENTS = (
    Begin(
        plan_id="plan-1",
        release_id="rel-1",
        folder=Path("/d/album"),
        manifest=(ManifestEntry(path=Path("01.flac"), sha256="ab" * 32, size=3),),
        replacement=Replacement(album_id=7, folder=Path("/m/Old")),
        overrides=(
            Justified(
                day=date(2026, 12, 9),
                check="decode",
                path=Path("01.flac"),
                detail="51 damaged frames",
                justification="the damage is on the source tape",
                key=f"pcm-sha256 {'cd' * 32}",
            ),
        ),
    ),
    ImageRenamed(source=Path("/d/album/a.png"), destination=Path("/d/album/a.jpg")),
    Snapshot(files=(Path("/d/album/01.flac"),)),
    AlbumAdded(
        album_id=1,
        item_ids=(2,),
        sources=(Path("/d/album/01.flac"),),
        planned_destinations=(Path("/m/A/01.flac"),),
        planned_art=(Path("/m/A/cover.jpg"),),
        created_dirs=(Path("/m/A"),),
    ),
    ItemCopied(item_id=2, destination=Path("/m/A/01.flac")),
    ItemWritten(item_id=2),
    ArtSet(path=Path("/m/A/cover.jpg")),
    AlbumImported(album_id=1),
    Committed(album_id=1),
    ReplaceStep(step="old_moving", destination=Path("/r/Old")),
    LeftoverStep(
        step="image_moving", path=Path("/d/album/b.png"), destination=Path("/m/A/b.png")
    ),
)

# The journal of EVENTS in the format that every release writes and reads.
WRITTEN = Path(__file__).with_name("written.jsonl").read_bytes()


def test_journals_keep_the_format_of_earlier_releases(tmp_path: Path) -> None:
    store = album_journals(tmp_path / "written")
    journal = store.create("plan-1")
    for event in EVENTS:
        journal.append(event)
    earlier = tmp_path / "earlier/plan-1.jsonl"
    earlier.parent.mkdir()
    _ = earlier.write_bytes(WRITTEN)
    loaded = album_journals(earlier.parent).load(earlier).events
    assert (journal.path.read_bytes(), loaded) == (WRITTEN, EVENTS)


def test_a_journal_keeps_a_folder_whose_name_is_not_utf_8(tmp_path: Path) -> None:
    folder = Path(os.fsdecode(b"/d/caf\xe9"))
    events = (
        Begin(
            plan_id="plan-2",
            release_id="rel-2",
            folder=folder,
            manifest=(),
            replacement=None,
            overrides=(),
        ),
        Snapshot(files=(folder / "01.flac",)),
    )
    journal = album_journals(tmp_path).create("plan-2")
    for event in events:
        journal.append(event)
    assert album_journals(tmp_path).load(journal.path).events == events
