import os
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path
from typing import TYPE_CHECKING

from music_manager_runtime.errors import UsageError
from music_manager_runtime.scan import GLOB_CHARACTERS

from beets_manager.core.releases.release import Release, Shape, shape

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator, Sequence

    from music_manager_runtime.scan import ScannedFile

    from beets_manager.core.releases.release import ReleaseScanner


@dataclass(frozen=True, slots=True)
class TooDeep:
    """The folder has audio files more than one folder below it."""


@dataclass(frozen=True, slots=True)
class NoAudio:
    """The folder has no audio files."""


@dataclass(frozen=True, slots=True)
class HoldsReleases:
    """The folder's audio files are in folders that are not named as discs."""


@dataclass(frozen=True, slots=True)
class InsideRelease:
    """The folder is inside the release ``outer``."""

    outer: Path


# Why a candidate folder is not a release.
type Rejection = TooDeep | NoAudio | HoldsReleases | InsideRelease


@dataclass(frozen=True, slots=True)
class Rejected:
    """A candidate folder that is not a release, and why."""

    path: Path
    reason: Rejection


@dataclass(frozen=True, slots=True)
class Selection:
    releases: tuple[Release, ...]
    rejected: tuple[Rejected, ...]


@dataclass(frozen=True, slots=True)
class ReleaseSelector:
    """Finds the releases that the PATH arguments of a command name.

    A PATH that is a release is that release; any other PATH stands for each folder
    directly in it. A PATH that does not exist is taken as a glob. ``excludes``
    globs leave out candidate folders: a glob without a ``/`` matches the folder's
    name, any other glob its absolute path, in which ``*`` also matches ``/``.
    """

    scanner: ReleaseScanner

    def select(self, paths: Sequence[Path], excludes: Sequence[str]) -> Selection:
        releases: dict[Path, Release] = {}
        rejected: dict[Path, Rejected] = {}
        for root in _roots(paths or [Path()]):
            if self.scanner.ignore.matches(root):
                continue
            for candidate in self._candidates(root):
                if _excluded(candidate.path, excludes):
                    continue
                if isinstance(candidate, Release):
                    _ = releases.setdefault(candidate.path, candidate)
                else:
                    _ = rejected.setdefault(candidate.path, candidate)
        kept, nested = _without_nested(releases.values())
        return Selection(tuple(kept), (*rejected.values(), *nested))

    def _candidates(self, root: Path) -> Iterator[Release | Rejected]:
        files = self.scanner.files(root)
        audio = self.scanner.audio_extensions
        match shape(root, files, audio):
            case Shape.RELEASE:
                yield Release(root, tuple(files))
            case Shape.TOO_DEEP:
                yield Rejected(root, TooDeep())
            case Shape.CONTAINER | Shape.EMPTY:
                yield from self._children(root, files)

    def _children(
        self, root: Path, files: Sequence[ScannedFile]
    ) -> Iterator[Release | Rejected]:
        by_child = _by_child(root, files)
        for child in sorted(root.iterdir(), key=lambda path: os.fsencode(path.name)):
            if not child.is_dir() or self.scanner.ignore.matches(child):
                continue
            inside = by_child.get(child.name, [])
            match shape(child, inside, self.scanner.audio_extensions):
                case Shape.RELEASE:
                    yield Release(child, tuple(inside))
                case Shape.TOO_DEEP:
                    yield Rejected(child, TooDeep())
                case Shape.CONTAINER:
                    yield Rejected(child, HoldsReleases())
                case Shape.EMPTY:
                    yield Rejected(child, NoAudio())


def _by_child(root: Path, files: Sequence[ScannedFile]) -> dict[str, list[ScannedFile]]:
    """Return the files below each folder directly in ``root``, by its name."""
    by_child: dict[str, list[ScannedFile]] = {}
    for scanned in files:
        parts = scanned.path.relative_to(root).parts
        if len(parts) > 1:
            by_child.setdefault(parts[0], []).append(scanned)
    return by_child


def _roots(paths: Iterable[Path]) -> list[Path]:
    roots: dict[Path, None] = {}
    for path in paths:
        for root in _expand(path):
            roots[Path(os.path.normpath(root.absolute()))] = None
    return list(roots)


def _expand(path: Path) -> list[Path]:
    expanded = path.expanduser()
    if expanded.exists() or not GLOB_CHARACTERS & set(str(expanded)):
        if not expanded.is_dir():
            message = f"not a folder: {path}"
            raise UsageError(message)
        return [expanded]
    base = Path(expanded.anchor) if expanded.is_absolute() else Path()
    matches = sorted(base.glob(str(expanded.relative_to(base))))
    folders = [match for match in matches if match.is_dir()]
    if not folders:
        message = f"no folder matches {path}"
        raise UsageError(message)
    return folders


def _excluded(path: Path, excludes: Sequence[str]) -> bool:
    # In a glob that matches the absolute path, * also matches /.
    return any(
        fnmatchcase(str(path), str(Path(exclude).expanduser()))
        if "/" in exclude
        else fnmatchcase(path.name, exclude)
        for exclude in excludes
    )


def _without_nested(
    releases: Iterable[Release],
) -> tuple[list[Release], list[Rejected]]:
    listed = list(releases)
    kept: list[Release] = []
    nested: list[Rejected] = []
    for release in listed:
        outer = next(
            (
                other.path
                for other in listed
                if other.path != release.path
                and release.path.is_relative_to(other.path)
            ),
            None,
        )
        if outer is None:
            kept.append(release)
        else:
            nested.append(Rejected(release.path, InsideRelease(outer)))
    return kept, nested
