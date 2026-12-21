from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING

from music_manager_runtime.config import FrozenModel

from beets_manager.common.stored_paths import StoredPath
from beets_manager.common.text import plural

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Sequence

    from music_manager_runtime.fs import Digest

    from beets_manager.core.checks.checks import Finding
    from beets_manager.core.checks.measurements import AudioMeasurement
    from beets_manager.core.library.records import AlbumRecord

# The flexible album field of the beets library that records each override.
OVERRIDES_FIELD = "check_overrides"
DAY_LENGTH = len("2026-12-09")
# The kind of the key of a file without an audio key: the SHA-256 of its content.
FILE_KEY = "sha256"

# Whether a failing finding is overridden.
type Overrides = Callable[[Finding], bool]
# Returns the justification for overriding a check's failures in a release or
# album folder; the third argument is the suggested justification.
type Justify = Callable[[Path, str, str], str]


class Justified(FrozenModel):
    """A failure of one check on one file that a person accepted, and why.

    ``path`` is the file's path in its release or album folder, and ``key`` its
    override key.
    """

    day: date
    check: str
    path: StoredPath
    detail: str
    justification: str
    key: str


def override_key(digest: Digest, audio: AudioMeasurement | None) -> str:
    """Return the key that an override of a file matches.

    It is the file's audio key, which a rewrite of its tags keeps; without one,
    the SHA-256 of the file's content, ``digest``.
    """
    if audio is not None and audio.audio_key is not None:
        return audio.audio_key
    return f"{FILE_KEY} {digest.hex()}"


def is_content_key(key: str) -> bool:
    """Return whether ``key`` is the SHA-256 of a file's content."""
    return key.startswith(f"{FILE_KEY} ")


def override_line(override: Justified, path: Path, key: str) -> str:
    """Return the record of ``override`` for the album file ``path`` and its key.

    The line reads ``DAY CHECK PATH: DETAIL. Justification: TEXT [KEY]``.
    """
    detail = override.detail.removesuffix(".")
    return (
        f"{override.day.isoformat()} {override.check} {path}: {detail}."
        f" Justification: {override.justification} [{key}]"
    )


def is_recorded(record: str, check: str, path: Path, key: str) -> bool:
    """Return whether a line of ``record`` overrides ``check`` on the file.

    A line matches by its check, its path, and its key, so that a file whose
    audio changed is checked again.
    """
    prefix = f" {check} {path}: "
    suffix = f" [{key}]"
    return any(
        line[DAY_LENGTH:].startswith(prefix) and line.endswith(suffix)
        for line in record.splitlines()
    )


def with_lines(record: str, lines: Iterable[str]) -> str:
    """Return ``record`` followed by each line of ``lines`` that it lacks."""
    return "\n".join(dict.fromkeys([*record.splitlines(), *lines]))


def suggestion(check: str, details: Sequence[str], files: int) -> str:
    """Return a justification that names the first failure and counts the files."""
    return f"{check}: {details[0]} on {len(details)} of {plural(files, 'file')}"


def single_line(text: str) -> str:
    """Return ``text`` with each run of whitespace, newlines included, as a space."""
    return " ".join(text.split())


@dataclass(frozen=True, slots=True)
class AlbumOverrides:
    """The overrides that library albums record, matched by the album folder."""

    albums: Sequence[AlbumRecord]

    def recorded(self, finding: Finding) -> bool:
        for album in self.albums:
            if album.path is not None and finding.path.is_relative_to(album.path):
                path = finding.path.relative_to(album.path)
                record = album.check_overrides
                return is_recorded(record, finding.check, path, finding.key)
        return False
