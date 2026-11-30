import logging
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar, override

from music_manager_runtime.transaction import Phase, PhaseKind

from beets_manager.importing.images import free_path
from beets_manager.importing.phase import AlbumRun, AlbumState
from beets_manager.journal.events import ReplaceStep

if TYPE_CHECKING:
    from beets_manager.importing.phase import ReplacedPlaces
    from beets_manager.importing.plan import Replacement
    from beets_manager.journal.events import ReplaceStepName

log = logging.getLogger(__name__)


def log_line(old: Path, target: Path, now: datetime) -> str:
    return f"{now.isoformat(timespec='seconds')}\t{old}\t{target}\n"


def replaced_target(old: Path, library: Path, places: ReplacedPlaces) -> Path:
    """Return the free path in the replaced directory that ``old`` moves to."""
    return free_path(places.directory / old.relative_to(library), Path.exists)


class ReplacePhase(Phase[AlbumRun, AlbumState]):
    """Retires the album the import replaces, once the new album is committed.

    It removes the old album's rows, keeping its files, moves its folder to the
    replaced directory unless other library items lie in it, logs that move, and
    moves the new album to the path it gets without the old one beside it.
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
        if not done & {"old_kept", "logged"}:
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
        _append_log(services.replaced.log, old, target)
        _record(album, "logged")
        services.notify(f"  replaced: {old} moved to {target}")


def _move_folder(album: AlbumState, old: Path, target: Path) -> None:
    # Within one filesystem a rename moves the folder at once; across two, the copy
    # is journaled before the original goes, so recovery never deletes both.
    done = {step.step for step in album.journal.of_kind(ReplaceStep)}
    if "old_moved" in done or not old.exists():
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    if old.stat().st_dev == target.parent.stat().st_dev:
        _ = old.rename(target)
    else:
        if "old_copied" not in done:
            if target.exists():
                shutil.rmtree(target)
            _ = shutil.copytree(old, target, symlinks=True)
            _record(album, "old_copied", target)
        shutil.rmtree(old)
    _record(album, "old_moved", target)


def _append_log(path: Path, old: Path, target: Path) -> None:
    # A crash after the append and before its record must not log the move twice.
    entry = f"\t{old}\t{target}\n"
    if path.is_file() and any(
        line.endswith(entry) for line in path.read_text().splitlines(keepends=True)
    ):
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as handle:
        _ = handle.write(log_line(old, target, datetime.now(UTC).astimezone()))
    log.info("logged the move of %s to %s in %s", old, target, path)


def _record(
    album: AlbumState, step: ReplaceStepName, destination: Path | None = None
) -> None:
    album.journal.append(ReplaceStep(step=step, destination=destination))
