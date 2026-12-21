from collections import Counter
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, override

from beets_manager.common.stored_paths import StoredPath
from beets_manager.common.text import plural
from beets_manager.core.albums.album import Replacement
from beets_manager.core.albums.proposals import (
    Unreplaceable,
    match_failure,
    missing_note,
    replacement_target,
)
from beets_manager.core.checks.checks import CHECK_TYPES
from beets_manager.core.library.backend import (
    AssignedFile,
    Candidate,
    NoMatch,
    PlannedFile,
    SourceFailure,
)
from beets_manager.core.plan.component import (
    Component,
    Ran,
    Result,
    Spec,
    Status,
    Store,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator, Sequence

    from music_manager_runtime.progress import ProgressSink
    from music_manager_runtime.signals import ShutdownController

    from beets_manager.core.library.backend import (
        LibraryBackend,
        Matcher,
        MatchReport,
        ReleaseCatalog,
    )
    from beets_manager.core.plan.component import Job, Lost

LOOKING_UP = "looking up releases"
IN_LIBRARY = "it is in the library"
# The other candidates that a match keeps, after the best one.
ALTERNATIVES = 2
MATCH = "match"
MATCH_VERSION = "5"


@dataclass(frozen=True, slots=True)
class Lookup:
    """The services of the lookups: a scratch library, its matcher, and the sources."""

    library: LibraryBackend
    matcher: Matcher
    catalog: ReleaseCatalog


class MatchResult(Result):
    """The release that fits a folder best, and how beets would import it.

    A failure keeps the best candidate, if any, for import --identify to show.
    """

    best: Candidate | None = None
    others: tuple[Candidate, ...] = ()
    forced: bool = False
    assigned: tuple[AssignedFile, ...] = ()
    unassigned: tuple[StoredPath, ...] = ()
    # Where beets would copy each assigned file, relative to the library folder.
    files: tuple[PlannedFile, ...] = ()
    tag_genres: tuple[str, ...] = ()
    release_genres: tuple[str, ...] = ()
    replacement: Replacement | None = None
    unreplaceable: str = ""
    duplicate_key: tuple[str, ...] = ()
    # The sources whose search or lookup failed.
    failed_sources: tuple[str, ...] = ()
    # Whether every release of the best candidate's release group has sides.
    sided: bool = False


@dataclass(slots=True)
class SourceErrors:
    """Counts the releases in a row on which each metadata source failed.

    ``stopped`` names the source after which the lookups stopped, if any.
    """

    limit: int
    counts: Counter[str] = field(default_factory=Counter[str])
    stopped: str | None = None

    def record(self, failed: Sequence[str]) -> None:
        for source in {*self.counts, *failed}:
            self.counts[source] = self.counts[source] + 1 if source in failed else 0

    def exceeded(self) -> str | None:
        return next((s for s, n in self.counts.items() if n >= self.limit), None)


@dataclass(frozen=True, slots=True)
class MatchComponent(Component):
    """Matches each release with beets, against every enabled metadata source.

    It runs only once the checks that no option skips pass, so that no release
    that can never be imported is looked up. ``release_id`` matches the release
    against that one release at any similarity.
    """

    lookup: Callable[[], Lookup]
    progress: ProgressSink
    shutdown: ShutdownController
    errors: SourceErrors
    audio_extensions: frozenset[str]
    release_id: str | None = None

    @property
    @override
    def spec(self) -> Spec:
        """Return the match's spec; a forced match's version names its release ID.

        So only a run with the same ``release_id`` reads a forced match from the
        cache, and any other run matches the release again.
        """
        unskippable = tuple(check.name for check in CHECK_TYPES if not check.skippable)
        forced = "" if self.release_id is None else f":{self.release_id}"
        version = f"{MATCH_VERSION}{forced}"
        return Spec(MATCH, version, Store.LOOKUPS, MatchResult, unskippable)

    @override
    def run(self, jobs: Iterable[Job]) -> Iterator[Ran | Lost]:
        listed = list(jobs)
        if not listed:
            return
        lookup = self.lookup()
        total = sum(
            scanned.stamp.size for job in listed for scanned in job.release.files
        )
        self.progress.begin(LOOKING_UP, len(listed), total, unit="releases")
        try:
            for index, job in enumerate(listed):
                if self.shutdown.draining or self._stops(listed[index:]):
                    return
                release = job.release
                self.progress.started(release.path)
                yield self._match(lookup, job)
                self.progress.flushed(sum(f.stamp.size for f in release.files))
                self.progress.finished(release.path)
        finally:
            self.progress.end()

    def _stops(self, remaining: Sequence[Job]) -> bool:
        source = self.errors.exceeded()
        if source is not None and remaining:
            self.errors.stopped = source
            return True
        return False

    def _match(self, lookup: Lookup, job: Job) -> Ran:
        release = job.release
        audio = release.audio(self.audio_extensions)
        outcome = lookup.matcher.match(audio, self.release_id)
        self.errors.record(outcome.failed_sources)
        if isinstance(outcome, NoMatch):
            result = MatchResult(
                status=Status.FAILED,
                reason=outcome.reason,
                failed_sources=outcome.failed_sources,
            )
            return Ran(release, result, durable=not outcome.failed_sources)
        result = self._matched(lookup, outcome)
        return Ran(release, result, durable=result.passed or not result.failed_sources)

    def _matched(self, lookup: Lookup, report: MatchReport) -> MatchResult:
        library = lookup.library
        target = replacement_target(
            report, library.albums(), library.album_items, library.directory
        )
        replacing = None if isinstance(target, Unreplaceable) else target
        files = lookup.matcher.preview(None if replacing is None else replacing.id)
        reason = match_failure(report, forced=self.release_id is not None)
        return MatchResult(
            status=Status.FAILED if reason else Status.PASSED,
            reason=reason or "",
            best=report.best,
            others=report.candidates[1 : 1 + ALTERNATIVES],
            forced=self.release_id is not None,
            assigned=report.assigned,
            unassigned=report.unassigned,
            files=files,
            tag_genres=report.tag_genres,
            release_genres=report.release_genres,
            replacement=None
            if replacing is None or replacing.path is None
            else Replacement(album_id=replacing.id, folder=replacing.path),
            unreplaceable=target.reason if isinstance(target, Unreplaceable) else "",
            duplicate_key=report.duplicate_key,
            failed_sources=report.failed_sources,
            sided=report.sided,
        )


class CompletenessResult(Result):
    missing: int = 0
    missing_note: str = ""


@dataclass(frozen=True, slots=True)
class CompletenessComponent(Component):
    """Passes when each track of the matched release has a file, and each file a track.

    It reads the release's tracks from the source that matched it.
    """

    lookup: Callable[[], Lookup]

    @property
    @override
    def spec(self) -> Spec:
        return Spec(
            "completeness",
            "1",
            Store.LOOKUPS,
            CompletenessResult,
            (MATCH,),
            skippable=True,
        )

    @override
    def run(self, jobs: Iterable[Job]) -> Iterator[Ran | Lost]:
        for job in jobs:
            match = job.upstream.get(MatchResult)
            if match.best is None:
                raise LookupError(MATCH)
            best = match.best
            tracks = self.lookup().catalog.tracks(best.source, best.release_id)
            if isinstance(tracks, SourceFailure):
                reason = f"{best.source} lookup failed: {tracks.message}"
                failed = CompletenessResult(status=Status.FAILED, reason=reason)
                yield Ran(job.release, failed, durable=False)
                continue
            assigned = {(f.track.disc, f.track.number) for f in match.assigned}
            missing = [t for t in tracks if (t.disc, t.number) not in assigned]
            note = missing_note(tracks, missing)
            problems = [note] if note else []
            if unassigned := len(match.unassigned):
                verb = "matches" if unassigned == 1 else "match"
                count = plural(unassigned, "file")
                problems.append(f"{count} {verb} no track of the release")
            result = CompletenessResult(
                status=Status.FAILED if problems else Status.PASSED,
                reason="; ".join(problems),
                missing=len(missing),
                missing_note=note,
            )
            yield Ran(job.release, result)


class LibraryResult(Result):
    replacement: Replacement | None = None


@dataclass(frozen=True, slots=True)
class LibraryComponent(Component):
    """Passes when the release may enter the library.

    It may not when it is in the library folder already, or when library albums
    block it that the import cannot replace.
    """

    lookup: Callable[[], Lookup]

    @property
    @override
    def spec(self) -> Spec:
        return Spec("library", "1", Store.LOOKUPS, LibraryResult, (MATCH,))

    @override
    def run(self, jobs: Iterable[Job]) -> Iterator[Ran | Lost]:
        for job in jobs:
            match = job.upstream.get(MatchResult)
            directory = self.lookup().library.directory
            if job.release.path.is_relative_to(directory):
                result = LibraryResult(status=Status.FAILED, reason=IN_LIBRARY)
            elif match.unreplaceable:
                result = LibraryResult(status=Status.FAILED, reason=match.unreplaceable)
            else:
                result = LibraryResult(
                    status=Status.PASSED, replacement=match.replacement
                )
            yield Ran(job.release, result)
