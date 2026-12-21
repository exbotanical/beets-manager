import logging
from itertools import count
from typing import TYPE_CHECKING, ClassVar, override

from music_manager_runtime.transaction import Phase, PhaseKind

from beets_manager.actions.import_.journal.events import ImageRenamed
from beets_manager.actions.import_.phase import AlbumRun, AlbumState, walk_files

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable
    from pathlib import Path

    from beets_manager.actions.import_.phase import FolderRules

log = logging.getLogger(__name__)

FIRST_COPY_NUMBER = 2


def _split(name: str) -> tuple[str, str]:
    # A name has an extension when a dot follows its first character, so ".hidden"
    # has none.
    if "." not in name[1:]:
        return name, ""
    stem, _, extension = name.rpartition(".")
    return stem, f".{extension}"


def with_extension(path: Path, extension: str) -> Path:
    """Return ``path`` with its extension replaced by ``extension``, or added."""
    return path.with_name(f"{_split(path.name)[0]}.{extension}")


def free_path(path: Path, exists: Callable[[Path], bool]) -> Path:
    """Return ``path``, or the first of ``name (2).ext``, ``name (3).ext``... free."""
    if not exists(path):
        return path
    stem, extension = _split(path.name)
    candidates = (
        path.with_name(f"{stem} ({number}){extension}")
        for number in count(FIRST_COPY_NUMBER)
    )
    return next(candidate for candidate in candidates if not exists(candidate))


def image_extension(path: Path, rules: FolderRules) -> str | None:
    """Return the extension the content of ``path`` calls for, if it is a kept image."""
    return rules.image_types.get(rules.mime_type(path))


def image_renames(files: Iterable[Path], rules: FolderRules) -> list[ImageRenamed]:
    """Plan the renames that give each image its content's extension, in order.

    Each rename sees the names that the renames before it took and freed.
    """
    taken = set(files)
    renames: list[ImageRenamed] = []
    for path in sorted(taken):
        extension = image_extension(path, rules)
        if extension is None or path.name.endswith(f".{extension}"):
            continue
        destination = free_path(with_extension(path, extension), taken.__contains__)
        taken.remove(path)
        taken.add(destination)
        renames.append(ImageRenamed(source=path, destination=destination))
    return renames


class ImagesPhase(Phase[AlbumRun, AlbumState]):
    """Renames each JPEG and PNG of the download folder by its content.

    The image that beets copies as the album art then has the right extension.
    """

    name: ClassVar[str] = "images"
    kind: ClassVar[PhaseKind] = "compensable"

    @override
    def run(self, unit: AlbumRun) -> None:
        rules = unit.state.services.folders
        for rename in image_renames(walk_files(unit.planned.folder), rules):
            unit.state.journal.append(rename)
            _ = rename.source.rename(rename.destination)

    @override
    def recover(self, state: AlbumState) -> None:
        for rename in reversed(state.journal.of_kind(ImageRenamed)):
            if rename.destination.exists() and not rename.source.exists():
                log.info("rollback: renaming %s back", rename.destination)
                _ = rename.destination.rename(rename.source)
