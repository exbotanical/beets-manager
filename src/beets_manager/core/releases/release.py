import hashlib
import os
import re
from dataclasses import dataclass
from enum import Enum, auto
from typing import TYPE_CHECKING

from music_manager_runtime.errors import UsageError
from music_manager_runtime.scan import FolderScanner, PathPatterns

from beets_manager.common.files import file_extension

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from music_manager_runtime.scan import ScannedFile

# A file directly in the release has depth 0; one in a disc folder, depth 1.
MAX_AUDIO_DEPTH = 1
NOTHING_SKIPPED = PathPatterns(())
# The name of a folder of one disc or side: beets' markers of a multi-disc folder
# (beets/importer/tasks.py:1493-1508), lp, and side with a number or a letter.
DISC_MARKER = r"(?:dis[ck]|cd|cassette|digital\s+media|vinyl|lp)[\W_]*\d"
SIDE_MARKER = r"side[\W_]*(?:\d|[a-z]\b)"
DISC_FOLDER = re.compile(rf"^.*?(?:{DISC_MARKER}|{SIDE_MARKER})", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class Release:
    """A release folder and every file under it, as one scan found them.

    Its audio files are directly in ``path``, or in folders directly in it, one per
    disc or side.
    """

    path: Path
    files: tuple[ScannedFile, ...]

    def fingerprint(self) -> str:
        """Return the SHA-256 of each file's path, size, and modification time."""
        digest = hashlib.sha256()
        for scanned in self.files:
            relative = os.fsencode(scanned.path.relative_to(self.path))
            stamp = scanned.stamp
            digest.update(b"%b\0%d\0%d\n" % (relative, stamp.size, stamp.mtime_ns))
        return digest.hexdigest()

    def audio(self, extensions: frozenset[str]) -> list[Path]:
        return [f.path for f in self.files if file_extension(f.path) in extensions]


class Shape(Enum):
    RELEASE = auto()
    # A release whose audio is also more than one folder below it.
    TOO_DEEP = auto()
    # Neither audio directly in it nor only disc folders: releases, or no release.
    CONTAINER = auto()
    # No audio at all.
    EMPTY = auto()


def shape(
    directory: Path, files: Sequence[ScannedFile], audio_extensions: frozenset[str]
) -> Shape:
    """Tell a release folder from a folder of releases by where its audio files are.

    A release has audio files directly in it, or only in folders named as discs or
    sides, such as CD1, Disc 2, or Side A.
    """
    audio = [
        scanned.path.relative_to(directory).parts
        for scanned in files
        if file_extension(scanned.path) in audio_extensions
    ]
    if not audio:
        return Shape.EMPTY
    folders = {parts[0] for parts in audio if len(parts) > 1}
    direct = any(len(parts) == 1 for parts in audio)
    if not direct and not all(DISC_FOLDER.match(folder) for folder in folders):
        return Shape.CONTAINER
    deep = any(len(parts) - 1 > MAX_AUDIO_DEPTH for parts in audio)
    return Shape.TOO_DEEP if deep else Shape.RELEASE


@dataclass(frozen=True, slots=True)
class ReleaseScanner:
    """Lists the files of folders, leaving out what ``ignore`` matches."""

    ignore: PathPatterns
    audio_extensions: frozenset[str]

    def files(self, directory: Path) -> list[ScannedFile]:
        return FolderScanner(self.ignore).scan([directory], NOTHING_SKIPPED)

    def rescan(self, release: Release) -> Release | None:
        """Return ``release`` as it is now, or None when its folder is gone."""
        if not release.path.is_dir():
            return None
        try:
            files = self.files(release.path)
        except OSError, UsageError:
            # The folder, or a folder in it, was removed during the scan.
            return None
        return Release(release.path, tuple(files))
