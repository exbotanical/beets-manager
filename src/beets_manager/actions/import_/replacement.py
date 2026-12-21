import errno
import shutil
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar, override

from music_manager_runtime.transaction import Phase, PhaseKind

from beets_manager.actions.import_.images import free_path
from beets_manager.actions.import_.journal.events import ReplaceStep
from beets_manager.actions.import_.phase import AlbumRun, AlbumState

if TYPE_CHECKING:
    from beets_manager.actions.import_.journal.events import ReplaceStepName
    from beets_manager.core.albums.album import Replacement
    from beets_manager.core.library.backend import LibraryBackend


def replaced_target(old: Path, library: Path, run_directory: Path) -> Path:
    """Return the free path under ``run_directory`` that ``old`` moves to.

    It is ``old``'s path in the library, below the run's directory.
    """
    return free_path(run_directory / old.relative_to(library), Path.exists)


def kept_in_place(library: LibraryBackend, replacement: Replacement) -> bool:
    """Return whether the replaced album's folder stays where it is.

    It stays when the items of another album lie in it, or when it is no folder,
    as ReplacePhase decides once the album's own rows are removed.
    """
    folder = replacement.folder
    others = [
        item
        for item in library.items_under(folder)
        if item.album_id != replacement.album_id
    ]
    return bool(others) or not folder.is_dir()


class ReplacePhase(Phase[AlbumRun, AlbumState]):
    """Retires the album the import replaces, once the new album is committed.

    It removes the old album's rows, keeping its files, moves its folder to the
    run's replaced directory unless other library items lie in it, and moves the
    new album to the path it gets without the old one beside it.
    """

    name: ClassVar[str] = "replace"
    kind: ClassVar[PhaseKind] = "roll_forward"

    @override
    def run(self, unit: AlbumRun) -> None:
        self.recover(unit.state)

    @override
    def recover(self, state: AlbumState) -> None:
        replacement = state.begin.replacement
        if replacement is None:
            return
        done = {step.step for step in state.journal.of_kind(ReplaceStep)}
        library = state.services.library
        if "old_removed" not in done:
            library.remove_album(replacement.album_id)
            _record(state, "old_removed")
        if not done & {"old_kept", "old_moved"}:
            self._retire_folder(state, replacement)
        _ = library.move_album(state.album_id)

    def _retire_folder(self, album: AlbumState, replacement: Replacement) -> None:
        services = album.services
        old = replacement.folder
        if services.library.items_under(old):
            services.notify(
                f"left {old} in place, because other library tracks lie in it"
            )
            _record(album, "old_kept")
            return
        steps = album.journal.of_kind(ReplaceStep)
        moving = [step.destination for step in steps if step.step == "old_moving"]
        target = moving[-1] if moving else None
        if target is None:
            if not old.is_dir():
                _record(album, "old_kept")
                return
            target = replaced_target(old, services.library.directory, services.replaced)
            _record(album, "old_moving", target)
        _move_folder(album, old, target)
        services.notify(f"  replaced: {old} moved to {target}")


def _move_folder(album: AlbumState, old: Path, target: Path) -> None:
    # Within one filesystem a rename moves the folder at once; across two, the copy
    # is journaled before the original goes, so recovery never deletes both.
    done = {step.step for step in album.journal.of_kind(ReplaceStep)}
    if not old.exists():
        return
    if "old_copied" not in done:
        target.parent.mkdir(parents=True, exist_ok=True)
        # Only an interrupted copy, never the sole copy, is at the target here.
        if target.exists():
            shutil.rmtree(target)
        try:
            _ = old.rename(target)
        except OSError as error:
            if error.errno != errno.EXDEV:
                raise
            _copy_folder(old, target)
            _record(album, "old_copied", target)
    if old.exists():
        shutil.rmtree(old)
    _record(album, "old_moved", target)


def _copy_folder(old: Path, target: Path) -> None:
    # A copy that fails, as on a full tmpfs, leaves the original and no partial copy.
    try:
        _ = shutil.copytree(old, target, symlinks=True)
    except OSError:
        shutil.rmtree(target, ignore_errors=True)
        raise


def _record(
    album: AlbumState, step: ReplaceStepName, destination: Path | None = None
) -> None:
    album.journal.append(ReplaceStep(step=step, destination=destination))
