import logging
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar, override

from music_manager_runtime.fs import sha256_file
from music_manager_runtime.transaction import Phase, PhaseKind

from beets_manager.actions.import_.images import free_path, image_extension
from beets_manager.actions.import_.journal.events import LeftoverStep
from beets_manager.actions.import_.phase import AlbumRun, AlbumState, walk_files
from beets_manager.common.files import file_extension
from beets_manager.common.text import plural
from beets_manager.core.library.backend import AlbumAdded

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable

    from beets_manager.actions.import_.phase import FolderRules
    from beets_manager.core.library.records import AlbumRecord

log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Leftovers:
    """What happens to a download folder's files once its album is imported.

    The folder stays whole when ``kept_for``, an audio file, remains in it.
    """

    kept_for: Path | None
    images: tuple[Path, ...]
    deleted: tuple[Path, ...]


def plan_leftovers(
    files: Iterable[Path], consumed: Collection[Path], rules: FolderRules
) -> Leftovers:
    """Plan the folder's remaining files; ``consumed`` are those the import copied."""
    remaining = [path for path in files if path not in consumed]
    audio = next(
        (p for p in remaining if file_extension(p) in rules.audio_extensions), None
    )
    if audio is not None:
        return Leftovers(audio, (), ())
    images = tuple(p for p in remaining if image_extension(p, rules) is not None)
    deleted = tuple(p for p in remaining if p not in images)
    return Leftovers(None, images, deleted)


class LeftoversPhase(Phase[AlbumRun, AlbumState]):
    """Moves the folder's other images into the album and deletes the folder.

    In copy mode the audio files and the art image stay in the download folder, so
    they go first, as if beets had moved them.
    """

    name: ClassVar[str] = "leftovers"
    kind: ClassVar[PhaseKind] = "roll_forward"

    @override
    def run(self, unit: AlbumRun) -> None:
        services = unit.state.services
        record = services.library.album(unit.state.album_id)
        if record is not None:
            art = record.artpath.name if record.artpath is not None else "none"
            services.emit(f"imported {record.path}")
            services.emit(f"  art: {art}")
        self.recover(unit.state)

    @override
    def recover(self, state: AlbumState) -> None:
        folder = state.folder
        services = state.services
        record = services.library.album(state.album_id)
        if not folder.is_dir() or record is None or record.path is None:
            return
        if folder.is_relative_to(services.library.directory):
            services.notify(f"left {folder}, which is in the library")
            return
        for path in _consumed(state, record):
            if path.is_file():
                path.unlink()
                state.journal.append(LeftoverStep(step="source_deleted", path=path))
        leftovers = plan_leftovers(walk_files(folder), (), services.folders)
        if leftovers.kept_for is not None:
            kept = leftovers.kept_for.relative_to(folder)
            services.notify(f"kept {folder}, which still contains {kept}")
            return
        self._move_images(state, leftovers.images, record.path)
        for path in leftovers.deleted:
            services.detail(f"  deleted: {path.relative_to(folder)}")
        if summary := _summary(leftovers):
            services.emit(summary)
        shutil.rmtree(folder)
        state.journal.append(LeftoverStep(step="folder_removed", path=folder))

    @staticmethod
    def _move_images(
        album: AlbumState, images: Iterable[Path], album_dir: Path
    ) -> None:
        folder = album.folder
        moving = {
            step.path: step.destination
            for step in album.journal.of_kind(LeftoverStep)
            if step.step == "image_moving"
        }
        for image in images:
            target = moving.get(image)
            if target is None:
                target = free_path(album_dir / image.relative_to(folder), Path.exists)
                album.journal.append(
                    LeftoverStep(step="image_moving", path=image, destination=target)
                )
            target.parent.mkdir(parents=True, exist_ok=True)
            _ = shutil.move(image, target)
            album.services.detail(f"  image: {target.relative_to(album_dir)}")


def _summary(leftovers: Leftovers) -> str:
    """Return the count of images moved and of files deleted, or "" for neither."""
    parts = [
        f"{verb} {plural(len(paths), noun)}"
        for verb, noun, paths in (
            ("moved", "image", leftovers.images),
            ("deleted", "file", leftovers.deleted),
        )
        if paths
    ]
    return f"  {' and '.join(parts)}" if parts else ""


def _consumed(album: AlbumState, record: AlbumRecord) -> list[Path]:
    # The files beets copied: each item's source, and each image equal to the art.
    sources = [
        path for added in album.journal.of_kind(AlbumAdded) for path in added.sources
    ]
    if record.artpath is None or not record.artpath.is_file():
        return sources
    art = sha256_file(record.artpath)
    rules = album.services.folders
    copied_art = [
        path
        for path in walk_files(album.folder)
        if image_extension(path, rules) is not None and sha256_file(path) == art
    ]
    return [*sources, *copied_art]
