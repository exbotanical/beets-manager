import os
import uuid
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING

from beets_manager.checks.analyzers import FileSubject
from beets_manager.checks.checks import Severity, TypeCheck
from beets_manager.importing.plan import ImportPlan, Replacement, manifest
from beets_manager.importing.proposals import (
    GenreProposal,
    Tally,
    failure_reason,
    missing_note,
    most_common,
    proposed_genres,
    replacement_target,
)
from beets_manager.library.backend import NoMatch
from beets_manager.library.selectors import FieldEquals
from beets_manager.runtime.errors import UsageError
from beets_manager.runtime.fs import PathPatterns, file_extension, sha256_file

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping, Sequence

    from beets_manager.checks.engine import CheckReport
    from beets_manager.config.model import PathSettings
    from beets_manager.importing.plan import PlanStore
    from beets_manager.library.backend import (
        LibraryBackend,
        Matcher,
        MatchReport,
        PlannedFile,
    )
    from beets_manager.library.records import AlbumRecord
    from beets_manager.runtime.fs import ScannedFile
    from beets_manager.runtime.progress import ProgressSink
    from beets_manager.runtime.signals import ShutdownController

LOOKING_UP = "looking up releases"


@dataclass(frozen=True, slots=True)
class Matched:
    report: MatchReport
    files: tuple[PlannedFile, ...]
    replacement: AlbumRecord | None
    category: Tally
    genres: GenreProposal


@dataclass(frozen=True, slots=True)
class FolderProposal:
    folder: Path
    matched: Matched | None
    reason: str | None
    plan: ImportPlan | None


def resolve_folders(paths: Sequence[Path], settings: PathSettings) -> list[Path]:
    """Return the folders to propose: ``paths``, or else each one in the downloads."""
    if not paths:
        if settings.downloads is None:
            message = "give a FOLDER, or set paths.downloads in the config"
            raise UsageError(message)
        ignore = PathPatterns(settings.ignore)
        paths = sorted(
            child
            for child in settings.downloads.iterdir()
            if child.is_dir() and not ignore.matches(child)
        )
    folders = [Path(os.path.normpath(path.absolute())) for path in paths]
    if missing := [folder for folder in folders if not folder.is_dir()]:
        message = f"not a folder: {', '.join(map(str, missing))}"
        raise UsageError(message)
    return list(dict.fromkeys(folders))


@dataclass(frozen=True, slots=True)
class ProposeService:
    """Checks and matches folders, and saves a plan for each folder that passes."""

    library: LibraryBackend
    matcher: Matcher
    plans: PlanStore
    progress: ProgressSink
    shutdown: ShutdownController
    audio_extensions: frozenset[str]

    def propose(
        self,
        folders: Sequence[Path],
        files: Sequence[ScannedFile],
        check: CheckReport,
        release_id: str | None,
    ) -> Iterator[FolderProposal]:
        """Yield one proposal per folder until a signal asks to stop."""
        subjects = {subject.path: subject for subject in check.subjects}
        failing = {
            finding.path
            for finding in check.findings
            if finding.severity is Severity.FAILURE and finding.check != TypeCheck.name
        }
        passed: dict[tuple[str, ...], Path] = {}
        by_folder = {folder: _files_in(folder, files) for folder in folders}
        total = sum(f.stamp.size for group in by_folder.values() for f in group)
        self.progress.begin(LOOKING_UP, len(folders), total, unit="folders")
        try:
            for folder in folders:
                if self.shutdown.draining:
                    return
                self.progress.started(folder)
                proposal = self._propose(
                    folder, by_folder[folder], failing, release_id, passed
                )
                plan = self._store(proposal, by_folder[folder], subjects)
                self.progress.advanced(
                    folder, sum(f.stamp.size for f in by_folder[folder])
                )
                yield replace(proposal, plan=plan)
        finally:
            self.progress.end()

    def _propose(
        self,
        folder: Path,
        files: Sequence[ScannedFile],
        failing: set[Path],
        release_id: str | None,
        passed: dict[tuple[str, ...], Path],
    ) -> FolderProposal:
        if failed := sum(path.is_relative_to(folder) for path in failing):
            reason = f"{failed} of its files failed the checks"
            return FolderProposal(folder, None, reason, None)
        audio = [
            f.path for f in files if file_extension(f.path) in self.audio_extensions
        ]
        if not audio:
            return FolderProposal(folder, None, "no audio files", None)
        outcome = self.matcher.match(audio, release_id)
        if isinstance(outcome, NoMatch):
            return FolderProposal(folder, None, outcome.reason, None)
        matched = self._matched(outcome)
        reason = failure_reason(
            outcome, forced=release_id is not None, replaced=matched.replacement
        )
        earlier = passed.get(outcome.duplicate_key)
        if reason is None and earlier is not None:
            reason = f"beets would skip it as a duplicate of {earlier} of this run"
        if reason is None:
            passed[outcome.duplicate_key] = folder
        return FolderProposal(folder, matched, reason, None)

    def _matched(self, report: MatchReport) -> Matched:
        artist = report.best.artist
        # Read before the preview, which removes a replaced album from the copy.
        by_artist = self.library.albums(FieldEquals("albumartist", artist))
        replacement = replacement_target(
            report, self.library.album_items, self.library.directory
        )
        files = self.matcher.preview(None if replacement is None else replacement.id)
        return Matched(
            report=report,
            files=files,
            replacement=replacement,
            category=most_common(album.category for album in by_artist),
            genres=proposed_genres(report.tag_genres, by_artist, artist),
        )

    def _store(
        self,
        proposal: FolderProposal,
        files: Sequence[ScannedFile],
        hashed: Mapping[Path, FileSubject],
    ) -> ImportPlan | None:
        # A failing folder loses any plan of an earlier run.
        matched = proposal.matched
        if proposal.reason is not None or matched is None or not matched.files:
            self.plans.remove(proposal.folder)
            return None
        plan = _plan(proposal.folder, matched, _subjects(files, hashed))
        self.plans.save(plan)
        return plan


def _plan(
    folder: Path, matched: Matched, subjects: Sequence[FileSubject]
) -> ImportPlan:
    report = matched.report
    replacement = matched.replacement
    missing = [track for track in report.tracks if not track.matched]
    return ImportPlan(
        plan_id=uuid.uuid4().hex,
        folder=folder,
        release_id=report.best.release_id,
        manifest=manifest(folder, subjects),
        tracks=len(matched.files),
        destination=matched.files[0].destination.parent,
        files=matched.files,
        category=matched.category.value,
        genres=matched.genres.genres,
        missing=len(missing),
        missing_note=missing_note(report.tracks),
        replacement=None
        if replacement is None or replacement.path is None
        else Replacement(album_id=replacement.id, folder=replacement.path),
    )


def _files_in(folder: Path, files: Sequence[ScannedFile]) -> list[ScannedFile]:
    return [scanned for scanned in files if scanned.path.is_relative_to(folder)]


def _subjects(
    files: Sequence[ScannedFile], hashed: Mapping[Path, FileSubject]
) -> list[FileSubject]:
    # The checks skip some files; the manifest covers them too.
    return [
        hashed.get(f.path) or FileSubject(f.path, sha256_file(f.path), f.stamp)
        for f in files
    ]
