from collections import Counter
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Annotated, Literal, override

from music_manager_runtime.config import FrozenModel
from pydantic import Field

from beets_manager.common.stored_paths import StoredPath
from beets_manager.core.albums.album import Replacement
from beets_manager.core.albums.proposals import (
    BelowThreshold,
    Blockers,
    Unreplaceable,
    match_failure,
    replacement_target,
)
from beets_manager.core.checks.checks import CHECK_TYPES
from beets_manager.core.library.backend import (
    AssignedFile,
    Candidate,
    EmptyGroup,
    MatchedFile,
    NoCandidates,
    NoMatch,
    PlannedFile,
    SourceFailed,
    SourceFailure,
    Track,
    UnreadableFiles,
)
from beets_manager.core.library.records import AlbumRecord
from beets_manager.core.library.selectors import AllOf, FieldEquals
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
# The other candidates that a match keeps, after the best one.
ALTERNATIVES = 2
MATCH = "match"
MATCH_VERSION = "7"

# Why a match failed.
type MatchFailure = Annotated[
    NoCandidates | UnreadableFiles | SourceFailed | EmptyGroup | BelowThreshold,
    Field(discriminator="kind"),
]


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

    failure: MatchFailure | None = None
    best: Candidate | None = None
    others: tuple[Candidate, ...] = ()
    forced: bool = False
    assigned: tuple[AssignedFile, ...] = ()
    unassigned: tuple[StoredPath, ...] = ()
    # The beets fields and tag changes of each assigned file.
    files: tuple[MatchedFile, ...] = ()
    tag_genres: tuple[str, ...] = ()
    release_genres: tuple[str, ...] = ()
    # The fields of beets' duplicate keys, and the best candidate's values of them.
    duplicate_fields: tuple[str, ...] = ()
    duplicate_key: tuple[str, ...] = ()
    # The album field that stores the release ID of the best candidate's source.
    release_field: str = ""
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
                failure=outcome.reason,
                forced=self.release_id is not None,
                failed_sources=outcome.failed_sources,
            )
            return Ran(release, result, durable=not outcome.failed_sources)
        result = self._matched(lookup, outcome)
        return Ran(release, result, durable=result.passed or not result.failed_sources)

    def _matched(self, lookup: Lookup, report: MatchReport) -> MatchResult:
        files = lookup.matcher.preview()
        failure = match_failure(report, forced=self.release_id is not None)
        return MatchResult(
            status=Status.PASSED if failure is None else Status.FAILED,
            failure=failure,
            best=report.best,
            others=report.candidates[1 : 1 + ALTERNATIVES],
            forced=self.release_id is not None,
            assigned=report.assigned,
            unassigned=report.unassigned,
            files=files,
            tag_genres=report.tag_genres,
            release_genres=report.release_genres,
            duplicate_fields=report.duplicate_fields,
            duplicate_key=report.duplicate_key,
            release_field=report.release_field,
            failed_sources=report.failed_sources,
            sided=report.sided,
        )


class TracksUnavailable(FrozenModel):
    """The source of the match, ``source``, did not return the release's tracks."""

    kind: Literal["tracks_unavailable"] = "tracks_unavailable"
    source: str
    failure: SourceFailure


class CompletenessResult(Result):
    """The tracks of the matched release, those without a file, and stray files.

    ``unassigned`` counts the files that match no track of the release; ``failure``
    is set when the release's tracks could not be read.
    """

    tracks: tuple[Track, ...] = ()
    missing: tuple[Track, ...] = ()
    unassigned: int = 0
    failure: TracksUnavailable | None = None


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
            "2",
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
                unavailable = TracksUnavailable(source=best.source, failure=tracks)
                failed = CompletenessResult(status=Status.FAILED, failure=unavailable)
                yield Ran(job.release, failed, durable=False)
                continue
            assigned = {(f.track.disc, f.track.number) for f in match.assigned}
            missing = tuple(t for t in tracks if (t.disc, t.number) not in assigned)
            unassigned = len(match.unassigned)
            result = CompletenessResult(
                status=Status.FAILED if missing or unassigned else Status.PASSED,
                tracks=tracks,
                missing=missing,
                unassigned=unassigned,
            )
            yield Ran(job.release, result)


class InLibrary(FrozenModel):
    """The release's folder is in the library folder."""

    kind: Literal["in_library"] = "in_library"


# Why a release may not enter the library.
type LibraryFailure = Annotated[InLibrary | Unreplaceable, Field(discriminator="kind")]


class LibraryResult(Result):
    """The album that the release replaces, and where each of its files goes.

    ``files`` are the match's files, each with the path that it gets in the
    library as it is now.
    """

    replacement: Replacement | None = None
    failure: LibraryFailure | None = None
    files: tuple[PlannedFile, ...] = ()


@dataclass(frozen=True, slots=True)
class LibraryComponent(Component):
    """Passes when the release may enter the library as the library is now.

    It may not when it is in the library folder already, or when library albums
    block it that the import cannot replace. The library changes apart from the
    release, so the component runs again in each run; it looks nothing up.
    """

    lookup: Callable[[], Lookup]

    @property
    @override
    def spec(self) -> Spec:
        return Spec(
            "library", "4", Store.LOOKUPS, LibraryResult, (MATCH,), always_runs=True
        )

    @override
    def run(self, jobs: Iterable[Job]) -> Iterator[Ran | Lost]:
        for job in jobs:
            match = job.upstream.get(MatchResult)
            lookup = self.lookup()
            if job.release.path.is_relative_to(lookup.library.directory):
                placed = LibraryResult(status=Status.FAILED, failure=InLibrary())
            else:
                placed = _placed(lookup.library, match)
            replacement = placed.replacement
            files = lookup.matcher.destinations(
                match.files, None if replacement is None else replacement.album_id
            )
            yield Ran(job.release, placed.model_copy(update={"files": files}))


def _placed(library: LibraryBackend, match: MatchResult) -> LibraryResult:
    """Return the album that the release replaces, or why it cannot enter at all."""
    best = match.best
    if best is None:
        raise LookupError(MATCH)
    existing = library.albums(FieldEquals(match.release_field, best.release_id))
    keys = zip(match.duplicate_fields, match.duplicate_key, strict=True)
    same_keys = tuple(FieldEquals(field, value) for field, value in keys)
    duplicates = library.albums(AllOf(same_keys)) if same_keys else []
    target = replacement_target(
        best,
        Blockers(existing, duplicates),
        library.albums(),
        library.album_items,
        library.directory,
    )
    if target is None:
        return LibraryResult(status=Status.PASSED)
    if not isinstance(target, AlbumRecord):
        return LibraryResult(status=Status.FAILED, failure=target)
    replacement = (
        None
        if target.path is None
        else Replacement(album_id=target.id, folder=target.path)
    )
    return LibraryResult(status=Status.PASSED, replacement=replacement)
