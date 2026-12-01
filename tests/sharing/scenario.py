from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from music_manager_runtime.actions import ActionRunner

from beets_manager.checks.checks import Finding
from beets_manager.sharing.links import LinkTree
from beets_manager.sharing.service import ShareService, ShareSettings
from beets_manager.sharing.store import RuleStore
from tests.fakes import FakeLibrary, album_record

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from music_manager_runtime.scan import PathPatterns

# The albums of soulseek_share's shpec, by id: the library directory is "lib".
# Albums 3 and 6 share a folder, so they would share as one link.
ALBUMS: tuple[tuple[int, str, str, str], ...] = (
    (1, "Nurse With Wound", "Chance", "Nurse With Wound/Chance (1979)"),
    (2, "Nurse With Wound", "Live", "Nurse With Wound/Live (1984)"),
    (3, "The Godz", "Contact High", "The Godz/Contact High (1966)"),
    (4, "Flagged", "Video", "Flagged/Video (2001)"),
    (5, "Steve Reich", "Drumming", "Steve Reich/Drumming (1974)"),
    (6, "The Godz", "Contact High", "The Godz/Contact High (1966)"),
)
QUERIES: Mapping[str, frozenset[int]] = {
    'albumartist:"Nurse With Wound"': frozenset({1, 2}),
    "albumartist:Godz album::^Contact": frozenset({3}),
    "album::(?i)live": frozenset({2}),
    "albumartist:Flagged": frozenset({4}),
    'albumartist:"Steve Reich"': frozenset({5}),
    "album:Contact": frozenset({3, 6}),
    "albumartist:Nobody": frozenset(),
}


@dataclass
class FakeChecker:
    """Fails the files that ``failing`` lists, unless a skip glob matches them."""

    failing: Sequence[Path]
    error: Exception | None = None
    checked: list[Path] = field(default_factory=list[Path])

    def __call__(self, paths: Sequence[Path], skip: PathPatterns) -> list[Finding]:
        if self.error is not None:
            raise self.error
        self.checked.extend(paths)
        return [
            Finding(path, "content", "data")
            for path in self.failing
            if any(path.is_relative_to(album) for album in paths)
            and not skip.matches(path)
        ]


@dataclass
class Scenario:
    root: Path
    emitted: list[str] = field(default_factory=list[str])

    @property
    def library_dir(self) -> Path:
        return self.root / "lib"

    @property
    def share(self) -> Path:
        return self.root / "share"

    def album(self, album_id: int) -> Path:
        return self.library_dir / ALBUMS[album_id - 1][3]

    def library(self) -> FakeLibrary:
        library = FakeLibrary.of(
            self.library_dir,
            [
                album_record(album_id, artist, title, self.library_dir / folder)
                for album_id, artist, title, folder in ALBUMS
            ],
        )
        library.queries = QUERIES
        return library

    def service(
        self, checker: FakeChecker | None = None, *, dry_run: bool = False
    ) -> ShareService:
        failing = [self.album(4) / "video.mp4"]
        return ShareService(
            library=self.library(),
            store=RuleStore(self.root / "share.toml"),
            links=LinkTree(self.share),
            checker=checker or FakeChecker(failing),
            runner=ActionRunner(dry_run=dry_run, emit=self.emitted.append, echo=True),
            settings=ShareSettings(dry_run),
        )

    def links(self) -> dict[str, str]:
        return {
            str(name): str(target)
            for name, target in LinkTree(self.share).links().items()
        }
