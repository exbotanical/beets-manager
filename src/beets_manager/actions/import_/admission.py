import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING

from beets_manager.core.albums.album import AlbumImport, manifest
from beets_manager.core.albums.proposals import (
    LibraryAlbums,
    album_proposals,
    missing_note,
)
from beets_manager.core.albums.vocabulary import name_key
from beets_manager.core.library.selectors import FieldEquals
from beets_manager.core.plan.component import Gone
from beets_manager.core.plan.components.lookups import (
    CompletenessResult,
    LibraryResult,
    MatchResult,
)

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from beets_manager.core.albums.vocabulary import Vocabulary
    from beets_manager.core.library.backend import Candidate, LibraryBackend
    from beets_manager.core.lookup.sources import Sources
    from beets_manager.core.plan.component import Loss
    from beets_manager.core.plan.plan import NotAccepted, Plan
    from beets_manager.core.releases.release import Release, ReleaseScanner
    from beets_manager.core.releases.selection import Rejection


@dataclass(frozen=True, slots=True)
class ChangedSincePlan:
    """The release's files changed since its plan."""


@dataclass(frozen=True, slots=True)
class Unreadable:
    """The release's files cannot be read."""


@dataclass(frozen=True, slots=True)
class SourceNotSearched:
    """The release is from ``source``, which this run does not look up."""

    source: str


@dataclass(frozen=True, slots=True)
class DuplicateInRun:
    """beets would skip the release as a duplicate of the release ``earlier``."""

    earlier: Path


# Why a release is no longer as its plan saw it.
type Unchanged = Gone | ChangedSincePlan
# Why a release that a run selected is not imported.
type Refusal = (
    Rejection
    | Loss
    | NotAccepted
    | ChangedSincePlan
    | Unreadable
    | SourceNotSearched
    | DuplicateInRun
)


@dataclass(frozen=True, slots=True)
class Refused:
    """A release that the import skips, and why."""

    folder: Path
    reason: Refusal


def unchanged(scanner: ReleaseScanner, release: Release) -> Unchanged | None:
    """Return why ``release`` is no longer as its plan saw it, or None."""
    now = scanner.rescan(release)
    if now is None:
        return Gone()
    return ChangedSincePlan() if now.fingerprint() != release.fingerprint() else None


@dataclass(frozen=True, slots=True)
class Admission:
    """Refuses the accepted plans that this run cannot import.

    beets imports each release through the source that matched it, so that source
    must be enabled; of two releases whose duplicate keys are equal under
    ``name_key``, only the first is imported; and a release must be as its plan
    saw it.
    """

    sources: Sources
    scanner: ReleaseScanner

    def admit(self, plans: Sequence[Plan]) -> tuple[list[Plan], list[Refused]]:
        admitted: list[Plan] = []
        refused: list[Refused] = []
        first: dict[tuple[str, ...], Path] = {}
        for plan in plans:
            match = _match(plan)
            reason: Refusal | None = self._source(_best(match))
            key = tuple(map(name_key, match.duplicate_key))
            earlier = first.get(key)
            if reason is None and earlier is not None:
                reason = DuplicateInRun(earlier)
            if reason is None:
                reason = unchanged(self.scanner, plan.release)
            if reason is None:
                first[key] = plan.release.path
                admitted.append(plan)
            else:
                refused.append(Refused(plan.release.path, reason))
        return admitted, refused

    def _source(self, best: Candidate) -> SourceNotSearched | None:
        source = self.sources.by_label(best.source)
        if source is not None and source in self.sources.enabled:
            return None
        return SourceNotSearched(best.source)


def album_import(
    plan: Plan, library: LibraryBackend, vocabulary: Vocabulary, sources: Sources
) -> AlbumImport:
    """Return what importing ``plan``'s release does, hashing each of its files."""
    match = _match(plan)
    best = _best(match)
    source = sources.by_label(best.source)
    completeness = plan.result(CompletenessResult)
    placed = _placed(plan)
    replacement = placed.replacement
    albums = LibraryAlbums(
        by_artist=library.albums(FieldEquals("albumartist", best.artist)),
        replaced=None if replacement is None else library.album(replacement.album_id),
    )
    proposals = album_proposals(
        best, albums, match.release_genres, match.tag_genres, vocabulary
    )
    release = plan.release
    return AlbumImport(
        import_id=uuid.uuid4().hex,
        folder=release.path,
        release_id=best.release_id,
        match=best,
        manifest=manifest(release.path, release.files),
        files=placed.files,
        category=proposals.category,
        genres=proposals.genres,
        missing=0 if completeness is None else len(completeness.missing),
        missing_note=""
        if completeness is None
        else missing_note(completeness.tracks, completeness.missing),
        sided=match.sided,
        replacement=replacement,
        denied_genres=proposals.denied,
        source_fields={} if source is None else source.import_fields(),
    )


def _match(plan: Plan) -> MatchResult:
    match = plan.result(MatchResult)
    if match is None:
        raise LookupError(MatchResult)
    return match


def _placed(plan: Plan) -> LibraryResult:
    placed = plan.result(LibraryResult)
    if placed is None:
        raise LookupError(LibraryResult)
    return placed


def _best(match: MatchResult) -> Candidate:
    if match.best is None:
        raise LookupError(MatchResult)
    return match.best
