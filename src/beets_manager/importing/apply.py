import logging
import time
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from beets_manager.importing.images import image_renames
from beets_manager.importing.leftovers import Leftovers, plan_leftovers
from beets_manager.importing.phase import walk_files
from beets_manager.importing.plan import folder_manifest
from beets_manager.importing.propose import IN_LIBRARY, blocking_paths
from beets_manager.importing.questions import Decision, InUse, Skipped
from beets_manager.library.backend import ItemCopied, ItemWritten

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path

    from music_manager_runtime.progress import ProgressSink
    from music_manager_runtime.scan import ScannedFile
    from music_manager_runtime.signals import ShutdownController

    from beets_manager.checks.engine import CheckReport
    from beets_manager.importing.phase import FolderRules
    from beets_manager.importing.plan import ImportPlan
    from beets_manager.importing.transaction import AlbumTransaction
    from beets_manager.journal.events import ImageRenamed
    from beets_manager.library.backend import (
        AlbumImporter,
        ImportEvent,
        ImportRequest,
        LibraryBackend,
        PlannedFile,
    )

log = logging.getLogger(__name__)

CHANGED = "its files changed since the proposal; run beets-manager import on it again"
GONE = "it no longer exists"


@dataclass(frozen=True, slots=True)
class Refused:
    """A planned folder that is not imported, and why."""

    plan: ImportPlan
    reason: str


@dataclass(frozen=True, slots=True)
class Verified:
    passed: tuple[ImportPlan, ...]
    refused: tuple[Refused, ...]


def admit_plans(plans: Sequence[ImportPlan], library_dir: Path) -> Verified:
    """Refuse each plan whose folder cannot be checked against it.

    Such a folder is in the library, inside another planned folder, or gone.
    """
    folders = [plan.folder for plan in plans]
    passed: list[ImportPlan] = []
    refused: list[Refused] = []
    for plan in plans:
        reason = _admission(plan.folder, folders, library_dir)
        if reason is None:
            passed.append(plan)
        else:
            refused.append(Refused(plan, reason))
    return Verified(tuple(passed), tuple(refused))


def verify_plans(
    plans: Sequence[ImportPlan], files: Sequence[ScannedFile], check: CheckReport
) -> Verified:
    """Refuse each plan whose folder has a file that changed or fails the checks now.

    The manifests are compared with the digests that the checks computed.
    """
    failing = blocking_paths(check)
    hashed = {subject.path: subject for subject in check.subjects}
    passed: list[ImportPlan] = []
    refused: list[Refused] = []
    for plan in plans:
        folder = plan.folder
        if failed := sum(path.is_relative_to(folder) for path in failing):
            reason = (
                f"{failed} of its files failed the checks since the proposal;"
                " run beets-manager import on it again"
            )
            refused.append(Refused(plan, reason))
        elif folder_manifest(folder, files, hashed) != plan.manifest:
            refused.append(Refused(plan, CHANGED))
        else:
            passed.append(plan)
    return Verified(tuple(passed), tuple(refused))


def values_in_use(library: LibraryBackend) -> InUse:
    albums = library.albums()
    return InUse(
        categories=frozenset(album.category for album in albums if album.category),
        genres=frozenset(genre for album in albums for genre in album.genres),
    )


@dataclass(frozen=True, slots=True)
class AlbumChanges:
    """What importing one album changes, as a dry run reports it."""

    decision: Decision
    renames: tuple[ImageRenamed, ...]
    files: tuple[PlannedFile, ...]
    replaced_target: Path | None
    leftovers: Leftovers


def album_changes(
    decision: Decision,
    files: tuple[PlannedFile, ...],
    replaced_target: Path | None,
    rules: FolderRules,
) -> AlbumChanges:
    """Compute the changes from the folder as it is, without changing it."""
    folder = decision.plan.folder
    listing = list(walk_files(folder))
    renames = tuple(image_renames(listing, rules))
    renamed = {rename.source: rename.destination for rename in renames}
    original = {rename.destination: rename.source for rename in renames}
    after = [renamed.get(path, path) for path in listing]
    consumed = {planned.source for planned in files}

    # Not yet renamed, an image is read by its present name.
    def renamed_mime_type(path: Path) -> str:
        return rules.mime_type(original.get(path, path))

    renamed_rules = replace(rules, mime_type=renamed_mime_type)
    return AlbumChanges(
        decision=decision,
        renames=renames,
        files=files,
        replaced_target=replaced_target,
        leftovers=plan_leftovers(after, consumed, renamed_rules),
    )


@dataclass(frozen=True, slots=True)
class ProgressImporter:
    """An ``AlbumImporter`` that reports each file copied and tagged to ``progress``.

    Each event reaches the journal first, so a signal stops before it is shown.
    """

    importer: AlbumImporter
    progress: ProgressSink

    def import_album(
        self, request: ImportRequest, observe: Callable[[ImportEvent], None]
    ) -> None:
        copied: dict[int, Path] = {}

        def report(event: ImportEvent) -> None:
            observe(event)
            match event:
                case ItemCopied(item_id=item_id, destination=destination):
                    copied[item_id] = destination
                    self.progress.started(destination)
                case ItemWritten(item_id=item_id) if item_id in copied:
                    path = copied[item_id]
                    self.progress.flushed(path.stat().st_size)
                    self.progress.finished(path)
                case _:
                    pass

        self.importer.import_album(request, report)


@dataclass(frozen=True, slots=True)
class FailedAlbum:
    folder: Path
    error: Exception


@dataclass(frozen=True, slots=True)
class ApplyReport:
    imported: int
    skipped: int
    duration_seconds: float
    interrupted: bool
    failed: tuple[FailedAlbum, ...]


@dataclass(frozen=True, slots=True)
class ApplyService:
    """Imports each decided album in turn.

    An album that fails is rolled back and reported, and the next album follows.
    """

    transaction: AlbumTransaction
    progress: ProgressSink
    shutdown: ShutdownController

    def apply(self, decisions: Sequence[Decision | Skipped]) -> ApplyReport:
        started = time.perf_counter()
        chosen = [d for d in decisions if isinstance(d, Decision)]
        importer = ProgressImporter(self.transaction.importer, self.progress)
        transaction = replace(self.transaction, importer=importer)
        imported = 0
        failed: list[FailedAlbum] = []
        for number, decision in enumerate(chosen, start=1):
            if self.shutdown.draining:
                break
            plan = decision.plan
            phase = f"album {number}/{len(chosen)}: copying and tagging"
            self.progress.begin(phase, plan.tracks, _audio_bytes(plan), unit="files")
            try:
                _ = transaction.run(plan, decision.fields(), plan.replacement)
            except Exception as error:
                log.exception("importing %s failed", plan.folder)
                failed.append(FailedAlbum(plan.folder, error))
                continue
            finally:
                self.progress.end()
            imported += 1
        return ApplyReport(
            imported=imported,
            skipped=sum(isinstance(d, Skipped) for d in decisions),
            duration_seconds=time.perf_counter() - started,
            interrupted=self.shutdown.draining,
            failed=tuple(failed),
        )


def _audio_bytes(plan: ImportPlan) -> int:
    sizes = {plan.folder / entry.path: entry.size for entry in plan.manifest}
    return sum(sizes.get(planned.source, 0) for planned in plan.files)


def _admission(folder: Path, folders: Sequence[Path], library_dir: Path) -> str | None:
    if folder.is_relative_to(library_dir):
        return IN_LIBRARY
    outer = next(
        (
            other
            for other in folders
            if other != folder and folder.is_relative_to(other)
        ),
        None,
    )
    if outer is not None:
        return f"it is inside {outer}, another selected folder"
    return None if folder.is_dir() else GONE
