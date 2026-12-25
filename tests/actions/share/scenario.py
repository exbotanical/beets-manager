import hashlib
from dataclasses import dataclass, field, replace
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING

from music_manager_runtime.actions import ActionRunner
from music_manager_runtime.fs import Digest, sha256_file
from music_manager_runtime.scan import PathPatterns

from beets_manager.actions.share.links import link_name
from beets_manager.actions.share.override import CheckedFiles, Overriding
from beets_manager.actions.share.service import ShareService, ShareSettings
from beets_manager.actions.share.store import RuleStore
from beets_manager.actions.share.trees import link_tree
from beets_manager.core.checks.checks import Finding, Severity
from beets_manager.core.checks.details import ContentMismatch
from beets_manager.core.checks.overrides import override_key
from beets_manager.core.config.model import LinkKind, ShareTarget
from tests.fakes import FakeLibrary, album_record

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from beets_manager.actions.share.links import LinkTree
    from beets_manager.core.checks.overrides import Overrides

# The albums of the library, by id: the library directory is "lib".
# Albums 3 and 6 share a folder, so they would share as one link. Each album folder
# holds one track.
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


DATA = ContentMismatch(description="data")


@dataclass
class FakeChecker:
    """Fails the files that ``failing`` lists, unless ``overridden`` accepts them.

    Each finding's key is the SHA-256 of the file's content, or, for a listed
    file that does not exist, of its name.
    """

    failing: Sequence[Path]
    error: Exception | None = None
    checked: list[Path] = field(default_factory=list[Path])

    def __call__(self, paths: Sequence[Path], overridden: Overrides) -> CheckedFiles:
        if self.error is not None:
            raise self.error
        self.checked.extend(paths)
        files = [file for album in paths for file in album.rglob("*") if file.is_file()]
        findings = tuple(
            _judged(Finding(path, "content", DATA, key=_key(path)), overridden)
            for path in self.failing
            if any(path.is_relative_to(album) for album in paths)
        )
        return CheckedFiles(findings, tuple(files))


def _key(path: Path) -> str:
    digest = (
        sha256_file(path)
        if path.is_file()
        else Digest(hashlib.sha256(path.name.encode()).digest())
    )
    return override_key(digest, None)


def _judged(finding: Finding, overridden: Overrides) -> Finding:
    if overridden(finding):
        return replace(finding, severity=Severity.OVERRIDDEN)
    return finding


@dataclass
class Justifications:
    """Answers each justification with ``reason`` and records what it was asked."""

    reason: str = "checked by ear"
    asked: list[tuple[Path, str, str]] = field(
        default_factory=list[tuple[Path, str, str]]
    )

    def __call__(self, folder: Path, check: str, suggested: str) -> str:
        self.asked.append((folder, check, suggested))
        return self.reason


DAY = date(2026, 12, 9)


def overriding(*skip: str, justifications: Justifications | None = None) -> Overriding:
    return Overriding(PathPatterns(skip), DAY, justifications or Justifications())


TRACK = "01.flac"


@dataclass
class Scenario:
    root: Path
    kind: LinkKind = LinkKind.SYMLINK
    emitted: list[str] = field(default_factory=list[str])

    def __post_init__(self) -> None:
        for album_id in range(1, len(ALBUMS) + 1):
            album = self.album(album_id)
            album.mkdir(parents=True, exist_ok=True)
            _ = (album / TRACK).write_bytes(b"audio")

    @property
    def library_dir(self) -> Path:
        return self.root / "lib"

    @property
    def share(self) -> Path:
        return self.root / "share"

    @property
    def record(self) -> Path:
        return self.root / "share.links"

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
        self,
        checker: FakeChecker | None = None,
        *,
        dry_run: bool = False,
        library: FakeLibrary | None = None,
    ) -> ShareService:
        failing = [self.album(4) / "video.mp4"]
        return ShareService(
            library=library or self.library(),
            store=RuleStore(self.root / "share.toml"),
            links=self.tree(),
            checker=checker or FakeChecker(failing),
            runner=ActionRunner(dry_run=dry_run, emit=self.emitted.append, echo=True),
            settings=ShareSettings(dry_run),
        )

    def tree(self) -> LinkTree:
        target = ShareTarget(links=self.kind, root=self.share)
        return link_tree(target, self.library_dir, self.record)

    def share_albums(self, *album_ids: int) -> None:
        wanted = {
            link_name(self.album(i), self.library_dir): self.album(i) for i in album_ids
        }
        _ = ActionRunner(dry_run=False, emit=lambda _: None).run(
            self.tree().reconcile(wanted)
        )

    def shared(self) -> list[str]:
        """Return the album folder names whose track the share serves."""
        folders = sorted({folder for _, _, _, folder in ALBUMS})
        return [folder for folder in folders if (self.share / folder / TRACK).is_file()]
