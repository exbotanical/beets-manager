import os
import uuid
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from music_manager_runtime.errors import UsageError
from music_manager_runtime.scan import PathPatterns

from beets_manager.checks.checks import Severity
from beets_manager.files import file_extension
from beets_manager.importing.plan import (
    ImportPlan,
    Proposed,
    Replacement,
    files_in,
    folder_manifest,
)
from beets_manager.importing.proposals import (
    GenreSource,
    Tally,
    Unreplaceable,
    artist_genres,
    match_failure,
    missing_note,
    most_common,
    proposed_category,
    proposed_genres,
    replacement_target,
)
from beets_manager.importing.unmatched import UnmatchedFolder
from beets_manager.importing.vocabulary import Vocabulary
from beets_manager.library.backend import NO_CANDIDATES, NoMatch
from beets_manager.library.selectors import FieldEquals

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping, Sequence

    from music_manager_runtime.progress import ProgressSink
    from music_manager_runtime.scan import ScannedFile
    from music_manager_runtime.signals import ShutdownController

    from beets_manager.checks.analyzers import FileSubject
    from beets_manager.checks.checks import Finding
    from beets_manager.checks.engine import CheckReport
    from beets_manager.config.model import PathSettings
    from beets_manager.importing.plan import ManifestEntry, PlanStore
    from beets_manager.importing.unmatched import UnmatchedStore
    from beets_manager.library.backend import (
        LibraryBackend,
        Matcher,
        MatchReport,
        PlannedFile,
    )
    from beets_manager.library.records import AlbumRecord

LOOKING_UP = "looking up releases"
NO_PLANNED_FILE = "the release matches no file of the folder"
MUSICBRAINZ = "MusicBrainz"
IN_LIBRARY = "it is in the library"


@dataclass(frozen=True, slots=True)
class Matched:
    report: MatchReport
    files: tuple[PlannedFile, ...]
    replacement: AlbumRecord | None
    unreplaceable: Unreplaceable | None
    # The source name of the album artist's library albums.
    artist_albums: str
    # The categories of the album artist's library albums.
    artist_categories: Tally
    category: Proposed
    genres: tuple[Proposed, ...]


@dataclass(slots=True)
class _MusicBrainzErrors:
    """Counts the folders in a row whose lookup had a MusicBrainz error."""

    count: int = 0

    def record(self, failed_sources: tuple[str, ...]) -> None:
        self.count = self.count + 1 if MUSICBRAINZ in failed_sources else 0


@dataclass(frozen=True, slots=True)
class _Run:
    """What one propose run knows of every folder, and the folders it passed."""

    failing: set[Path]
    release_id: str | None
    passed: dict[tuple[str, ...], Path]
    vocabulary: Vocabulary
    musicbrainz_errors: _MusicBrainzErrors


@dataclass(frozen=True, slots=True)
class FolderProposal:
    folder: Path
    matched: Matched | None
    reason: str | None
    plan: ImportPlan | None
    # Whether the folder failed only for its match, in a lookup without errors.
    unmatched: bool = False
    # The metadata sources whose search or lookup failed.
    failed_sources: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class MusicBrainzStopped:
    """Ends a run after ``errors`` folders in a row had a MusicBrainz error."""

    errors: int
    remaining: tuple[Path, ...]


def blocks_import(finding: Finding) -> bool:
    """Return whether ``finding`` stops an import; a type finding does not."""
    return finding.severity is Severity.FAILURE


def blocking_paths(check: CheckReport) -> set[Path]:
    return {finding.path for finding in check.findings if blocks_import(finding)}


def resolve_folders(paths: Sequence[Path], settings: PathSettings) -> list[Path]:
    """Return the folders to propose: ``paths``, or else each one in the downloads."""
    if not paths:
        if settings.downloads is None:
            message = "give a FOLDER, or set paths.downloads in the config"
            raise UsageError(message)
        paths = child_folders(settings.downloads, settings.ignore)
    folders = [Path(os.path.normpath(path.absolute())) for path in paths]
    if missing := [folder for folder in folders if not folder.is_dir()]:
        message = f"not a folder: {', '.join(map(str, missing))}"
        raise UsageError(message)
    return list(dict.fromkeys(folders))


def child_folders(parent: Path, ignore: Sequence[str]) -> list[Path]:
    """Return the direct subfolders of ``parent`` that no ``ignore`` glob matches."""
    patterns = PathPatterns(ignore)
    return sorted(
        child
        for child in parent.iterdir()
        if child.is_dir() and not patterns.matches(child)
    )


@dataclass(frozen=True, slots=True)
class ProposeService:
    """Checks and matches folders, and saves a plan for each folder that passes.

    Each folder that fails only for its match gets a record for import --identify.
    """

    library: LibraryBackend
    matcher: Matcher
    plans: PlanStore
    unmatched: UnmatchedStore
    progress: ProgressSink
    shutdown: ShutdownController
    audio_extensions: frozenset[str]
    stop_after_musicbrainz_errors: int
    # Each genre that names a category, and that category.
    category_names: Mapping[str, str]

    def propose(
        self,
        folders: Sequence[Path],
        files: Sequence[ScannedFile],
        check: CheckReport,
        release_id: str | None,
    ) -> Iterator[FolderProposal | MusicBrainzStopped]:
        """Yield one proposal per folder until a signal asks to stop.

        After ``stop_after_musicbrainz_errors`` folders in a row had a MusicBrainz
        error, a ``MusicBrainzStopped`` that names the remaining folders ends the run.
        """
        subjects = {subject.path: subject for subject in check.subjects}
        run = _Run(
            failing=blocking_paths(check),
            release_id=release_id,
            passed={},
            vocabulary=Vocabulary.of(self.library.albums(), self.category_names),
            musicbrainz_errors=_MusicBrainzErrors(),
        )
        by_folder = {folder: files_in(folder, files) for folder in folders}
        total = sum(f.stamp.size for group in by_folder.values() for f in group)
        self.progress.begin(LOOKING_UP, len(folders), total, unit="folders")
        try:
            for index, folder in enumerate(folders):
                if self.shutdown.draining:
                    return
                self.progress.started(folder)
                proposal = self._propose(folder, by_folder[folder], run)
                plan = self._store(proposal, by_folder[folder], subjects)
                self._record(proposal)
                self.progress.flushed(sum(f.stamp.size for f in by_folder[folder]))
                self.progress.finished(folder)
                yield replace(proposal, plan=plan)
                errors = run.musicbrainz_errors.count
                remaining = tuple(folders[index + 1 :])
                if remaining and errors >= self.stop_after_musicbrainz_errors:
                    yield MusicBrainzStopped(errors, remaining)
                    return
        finally:
            self.progress.end()

    def _propose(
        self, folder: Path, files: Sequence[ScannedFile], run: _Run
    ) -> FolderProposal:
        if folder.is_relative_to(self.library.directory):
            return FolderProposal(folder, None, IN_LIBRARY, None)
        if failed := sum(path.is_relative_to(folder) for path in run.failing):
            reason = f"{failed} of its files failed the checks"
            return FolderProposal(folder, None, reason, None)
        audio = [
            f.path for f in files if file_extension(f.path) in self.audio_extensions
        ]
        if not audio:
            return FolderProposal(folder, None, "no audio files", None)
        outcome = self.matcher.match(audio, run.release_id)
        run.musicbrainz_errors.record(outcome.failed_sources)
        if isinstance(outcome, NoMatch):
            unmatched = outcome.reason == NO_CANDIDATES and not outcome.failed_sources
            return FolderProposal(
                folder,
                None,
                outcome.reason,
                None,
                unmatched=unmatched,
                failed_sources=outcome.failed_sources,
            )
        return self._matched_proposal(folder, outcome, run)

    def _matched_proposal(
        self, folder: Path, report: MatchReport, run: _Run
    ) -> FolderProposal:
        matched = self._matched(report, run.vocabulary)
        reason = match_failure(report, forced=run.release_id is not None)
        unmatched = reason is not None and not report.failed_sources
        if reason is None and matched.unreplaceable is not None:
            reason = matched.unreplaceable.reason
        if reason is None and not matched.files:
            reason = NO_PLANNED_FILE
        earlier = run.passed.get(report.duplicate_key)
        if reason is None and earlier is not None:
            reason = f"beets would skip it as a duplicate of {earlier} of this run"
        if reason is None:
            run.passed[report.duplicate_key] = folder
        return FolderProposal(
            folder,
            matched,
            reason,
            None,
            unmatched=unmatched,
            failed_sources=report.failed_sources,
        )

    def _matched(self, report: MatchReport, vocabulary: Vocabulary) -> Matched:
        best = report.best
        artist_albums = f"albums by {best.artist}"
        # Read before the preview, which removes a replaced album from the copy.
        by_artist = self.library.albums(FieldEquals("albumartist", best.artist))
        target = replacement_target(
            report, self.library.album_items, self.library.directory
        )
        replacement = None if isinstance(target, Unreplaceable) else target
        files = self.matcher.preview(None if replacement is None else replacement.id)
        artist_categories = most_common(album.category for album in by_artist)
        genres = proposed_genres(
            [
                GenreSource(f"{best.source} release", report.release_genres),
                GenreSource(artist_albums, artist_genres(by_artist)),
                GenreSource("the files' tags", report.tag_genres),
            ],
            vocabulary,
        )
        hints = [
            GenreSource(f"the {best.source} release's", report.release_genres),
            GenreSource("the files'", report.tag_genres),
        ]
        artist = Proposed(value=artist_categories.value, source=artist_albums)
        return Matched(
            report=report,
            files=files,
            replacement=replacement,
            unreplaceable=target if isinstance(target, Unreplaceable) else None,
            artist_albums=artist_albums,
            artist_categories=artist_categories,
            category=proposed_category(artist, hints, genres, vocabulary),
            genres=genres,
        )

    def _store(
        self,
        proposal: FolderProposal,
        files: Sequence[ScannedFile],
        hashed: Mapping[Path, FileSubject],
    ) -> ImportPlan | None:
        # A failing folder loses any plan of an earlier run.
        matched = proposal.matched
        if proposal.reason is not None or matched is None:
            self.plans.remove(proposal.folder)
            return None
        plan = _plan(
            proposal.folder, matched, folder_manifest(proposal.folder, files, hashed)
        )
        self.plans.save(plan)
        return plan

    def _record(self, proposal: FolderProposal) -> None:
        """Record a folder that failed only for its match, for import --identify.

        A lookup with a source error keeps any record, because the next import
        looks the folder up again; any other outcome removes it.
        """
        if proposal.unmatched:
            best = None if proposal.matched is None else proposal.matched.report.best
            record = UnmatchedFolder(
                folder=proposal.folder,
                reason=proposal.reason or "",
                best=best,
                recorded=datetime.now(UTC),
            )
            self.unmatched.save(record)
        elif proposal.reason is None or not proposal.failed_sources:
            self.unmatched.remove(proposal.folder)


def _plan(
    folder: Path, matched: Matched, entries: tuple[ManifestEntry, ...]
) -> ImportPlan:
    report = matched.report
    replacement = matched.replacement
    missing = [track for track in report.tracks if not track.matched]
    return ImportPlan(
        plan_id=uuid.uuid4().hex,
        folder=folder,
        release_id=report.best.release_id,
        match=report.best,
        manifest=entries,
        tracks=len(matched.files),
        destination=matched.files[0].destination.parent,
        files=matched.files,
        category=matched.category,
        genres=matched.genres,
        missing=len(missing),
        missing_note=missing_note(report.tracks),
        replacement=None
        if replacement is None or replacement.path is None
        else Replacement(album_id=replacement.id, folder=replacement.path),
    )
