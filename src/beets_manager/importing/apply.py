import time
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from beets_manager.errors import PlanMismatchError
from beets_manager.importing.images import image_renames
from beets_manager.importing.leftovers import Leftovers, plan_leftovers
from beets_manager.importing.phase import walk_files
from beets_manager.importing.plan import folder_manifest
from beets_manager.importing.propose import blocking_paths
from beets_manager.importing.questions import Decision, InUse, Skipped
from beets_manager.library.backend import ItemCopied, ItemWritten

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Sequence
    from pathlib import Path

    from music_manager_runtime.progress import ProgressSink
    from music_manager_runtime.scan import ScannedFile
    from music_manager_runtime.signals import ShutdownController

    from beets_manager.checks.engine import CheckReport
    from beets_manager.importing.phase import FolderRules
    from beets_manager.importing.plan import ImportPlan
    from beets_manager.importing.questions import Questions
    from beets_manager.importing.transaction import AlbumTransaction
    from beets_manager.journal.events import ImageRenamed
    from beets_manager.library.backend import (
        AlbumImporter,
        ImportEvent,
        ImportRequest,
        LibraryBackend,
        PlannedFile,
    )

CHECKS_CHANGED = (
    "files failed the checks since the proposal; run beets-manager import again"
)


def verify_plans(
    plans: Sequence[ImportPlan],
    files: Sequence[ScannedFile],
    check: CheckReport,
    library_dir: Path,
) -> None:
    """Refuse the plans if a file changed or fails now, or a folder is in the library.

    The manifests are compared with the digests that the checks computed.
    """
    if blocking_paths(check):
        raise PlanMismatchError(CHECKS_CHANGED)
    hashed = {subject.path: subject for subject in check.subjects}
    for plan in plans:
        if plan.folder.is_relative_to(library_dir):
            message = f"refusing to import {plan.folder}, which is in the library"
            raise PlanMismatchError(message)
        if folder_manifest(plan.folder, files, hashed) != plan.manifest:
            message = (
                f"the files of {plan.folder} changed since the proposal;"
                " run beets-manager import on it again"
            )
            raise PlanMismatchError(message)


def values_in_use(library: LibraryBackend) -> InUse:
    albums = library.albums()
    return InUse(
        categories=frozenset(album.category for album in albums if album.category),
        genres=frozenset(genre for album in albums for genre in album.genres),
    )


def decide(
    plans: Iterable[ImportPlan], questions: Questions
) -> list[Decision | Skipped]:
    """Ask every question of every album before the first import."""
    return [questions.ask(plan) for plan in plans]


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
    """Compute the changes from the folder as it is, without changing it.

    The image that beets copies as the album art is unknown until the import, so
    the leftovers count it among the images moved.
    """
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
    failed: FailedAlbum | None


class ApplyFailedError(Exception):
    """An album failed and was rolled back; ``report`` counts the run up to it."""

    def __init__(self, report: ApplyReport, failed: FailedAlbum) -> None:
        super().__init__(f"importing {failed.folder} failed")
        self.report: ApplyReport = report
        self.failed: FailedAlbum = failed


@dataclass(frozen=True, slots=True)
class ApplyService:
    """Imports each decided album in turn; the first failure stops the run.

    The failure is raised as ``ApplyFailedError``, after the album's rollback.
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
        for number, decision in enumerate(chosen, start=1):
            if self.shutdown.draining:
                break
            plan = decision.plan
            phase = f"album {number}/{len(chosen)}: copying and tagging"
            self.progress.begin(phase, plan.tracks, _audio_bytes(plan), unit="files")
            try:
                replacement = plan.replacement if decision.replace else None
                _ = transaction.run(plan, decision.fields(), replacement)
            except Exception as error:
                failed = FailedAlbum(plan.folder, error)
                report = self._report(decisions, imported, started, failed)
                raise ApplyFailedError(report, failed) from error
            finally:
                self.progress.end()
            imported += 1
        return self._report(decisions, imported, started, None)

    def _report(
        self,
        decisions: Sequence[Decision | Skipped],
        imported: int,
        started: float,
        failed: FailedAlbum | None,
    ) -> ApplyReport:
        return ApplyReport(
            imported=imported,
            skipped=sum(isinstance(d, Skipped) for d in decisions),
            duration_seconds=time.perf_counter() - started,
            interrupted=self.shutdown.draining,
            failed=failed,
        )


def _audio_bytes(plan: ImportPlan) -> int:
    sizes = {plan.folder / entry.path: entry.size for entry in plan.manifest}
    return sum(sizes.get(planned.source, 0) for planned in plan.files)
