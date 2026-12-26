from typing import TYPE_CHECKING, Literal

from beets_manager.actions.import_.overrides import suggested_justification
from beets_manager.actions.import_.questions import (
    Decision,
    ReplacedAlbum,
    replaced_album,
)
from beets_manager.actions.import_.replacement import kept_in_place
from beets_manager.common.text import label
from beets_manager.core.checks.checks import overridable
from beets_manager.core.library.retag import TagChange
from beets_manager.core.plan.component import Result
from beets_manager.core.plan.components.checks import CheckResult
from beets_manager.core.plan.components.lookups import MatchResult
from beets_manager.core.plan.plan import Blocked, NotRun, passed
from beets_manager.core.plan.plan import Skipped as Unplanned
from beets_manager.interfaces.web.candidates import candidate_view
from beets_manager.interfaces.web.labels import name_label, release_key, text_label
from beets_manager.interfaces.web.models import (
    CandidateView,
    ChoiceView,
    ComponentView,
    Control,
    FilePreviewView,
    FindingView,
    ImagesView,
    LibraryFieldView,
    MatchState,
    NotAcceptedView,
    Outcome,
    PathSegmentView,
    PreviewView,
    ProposalView,
    ReasonView,
    ReleaseView,
    RenameView,
    ReplacedAlbumView,
    ReplacementView,
    StopperView,
    TagRowView,
)
from beets_manager.interfaces.web.outcomes import (
    component_label,
    detail_view,
    failure_view,
    loss_view,
    reason_view,
)
from beets_manager.interfaces.web.queue.entries import section

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence
    from pathlib import Path

    from beets_manager.actions.import_.apply import AlbumChanges
    from beets_manager.core.albums.album import AlbumImport, Proposed
    from beets_manager.core.library.backend import (
        ChosenFile,
        FieldValue,
        LibraryBackend,
        PathSegment,
        PlannedFile,
    )
    from beets_manager.core.plan.component import Spec
    from beets_manager.core.plan.plan import Plan, State, Verdict
    from beets_manager.core.releases.release import Release
    from beets_manager.interfaces.web.models import FailureView
    from beets_manager.interfaces.web.queue.entries import Choice, Entry

GENRES_FIELD = "genres"
type Change = Literal["added", "removed", "changed"]


def release_view(entry: Entry, library: LibraryBackend) -> ReleaseView:
    """Return the view of a planned release."""
    planned = entry.planned
    path = entry_path(entry)
    album = entry.album
    name = name_label(path)
    return ReleaseView(
        id=release_key(path),
        name=name.text,
        not_utf8=name.not_utf8,
        raw_name=name.raw,
        path=label(path),
        section=section(entry),
        reason=_reason(entry),
        components=[]
        if isinstance(planned, Unplanned)
        else component_views(planned, entry.overrides),
        match=None if isinstance(planned, Unplanned) else _best(planned.plan),
        match_state=None
        if isinstance(planned, Unplanned)
        else _match_state(planned.plan),
        others=[] if isinstance(planned, Unplanned) else _others(planned.plan, entry),
        destination=_segments(entry.chosen[0].segments[:-1]) if entry.chosen else [],
        preview=_preview(entry, library),
        category=None
        if album is None or album.category is None
        else _proposal(album.category),
        genres=[] if album is None else [_proposal(genre) for genre in album.genres],
        choice=None if entry.choice is None else _choice(entry.choice),
    )


def pending_view(release: Release, template: Sequence[PathSegment]) -> ReleaseView:
    """Return the view of a release that is not planned yet.

    Its destination is the album folder's segments of the path format ``template``.
    """
    path = release.path
    name = name_label(path)
    return ReleaseView(
        id=release_key(path),
        name=name.text,
        not_utf8=name.not_utf8,
        raw_name=name.raw,
        path=label(path),
        section="planning",
        reason=None,
        components=[],
        match=None,
        match_state=None,
        others=[],
        destination=_segments(template[:-1]),
        preview=None,
        category=None,
        genres=[],
        choice=None,
    )


def entry_path(entry: Entry) -> Path:
    planned = entry.planned
    return planned.path if isinstance(planned, Unplanned) else planned.plan.release.path


def album_folder(entry: Entry) -> Path | None:
    """Return the album folder of a ready release, which other releases may share."""
    if section(entry) != "ready" or not entry.chosen or entry.choice is None:
        return None
    return entry.chosen[0].destination.parent


def shared_folders(entries: Iterable[Entry]) -> dict[Path, list[str]]:
    """Return the names of the ready releases by their album folder."""
    shared: dict[Path, list[str]] = {}
    for entry in entries:
        folder = album_folder(entry)
        if folder is not None:
            shared.setdefault(folder, []).append(name_label(entry_path(entry)).text)
    return shared


def control(spec: Spec, state: State) -> Control:
    """Return the override that a component's state takes.

    A failing check that an override accepts takes a justification; completeness,
    the other component that an override accepts, takes only consent.
    """
    if passed(state) or not (spec.skippable and overridable(spec.name)):
        return "none"
    if isinstance(state, CheckResult):
        return "justify"
    return "incomplete" if isinstance(state, Result) else "none"


def field_values(value: FieldValue) -> list[str]:
    """Return a library field's value as text: a tuple's items, a bool as yes or no.

    An empty value has no text.
    """
    if isinstance(value, tuple):
        return list(value)
    if isinstance(value, bool):
        return ["yes" if value else "no"]
    return [] if value == "" else [str(value)]


def verdict_reason(verdict: Verdict) -> ReasonView:
    """Return each component that stops the verdict's import, with its facts."""
    states = verdict.plan.states
    return NotAcceptedView(
        kind="not_accepted",
        stoppers=[
            StopperView(
                name=name,
                label=component_label(name),
                outcome=stopped,
                failure=_failure(states[name]),
                blocked_by=_blocker(states[name]),
            )
            for name in verdict.blocking
            if (stopped := _stopped(states[name])) is not None
        ],
    )


def _reason(entry: Entry) -> ReasonView | None:
    planned = entry.planned
    if isinstance(planned, Unplanned):
        return loss_view(planned.reason)
    if entry.refused is not None:
        return reason_view(entry.refused)
    return None if planned.accepted else verdict_reason(planned)


def component_views(
    verdict: Verdict, overrides: Mapping[str, str]
) -> list[ComponentView]:
    plan = verdict.plan
    return [
        ComponentView(
            name=spec.name,
            label=component_label(spec.name),
            outcome=_outcome(plan.states[spec.name]),
            failure=_failure(plan.states[spec.name]),
            blocked_by=_blocker(plan.states[spec.name]),
            findings=_findings(plan.states[spec.name]),
            control=control(spec, plan.states[spec.name]),
            suggestion=suggested_justification(plan, spec.name),
            overridden=spec.name in verdict.overridden,
            justification=overrides.get(spec.name, ""),
        )
        for spec in plan.specs
    ]


def _outcome(state: State) -> Outcome:
    match state:
        case Blocked():
            return "blocked"
        case NotRun():
            return "not_run"
        case Result() if state.passed:
            return "pass"
        case Result():
            return "fail"


def _stopped(state: State) -> Literal["fail", "not_run", "blocked"] | None:
    outcome = _outcome(state)
    return None if outcome == "pass" else outcome


def _failure(state: State) -> FailureView | None:
    if isinstance(state, Result) and not state.passed:
        return failure_view(state)
    return None


def _blocker(state: State) -> str | None:
    return state.by if isinstance(state, Blocked) else None


def _findings(state: State) -> list[FindingView]:
    if not isinstance(state, CheckResult):
        return []
    return [
        FindingView(
            severity=finding.severity,
            path=label(finding.path),
            detail=detail_view(finding.detail),
        )
        for finding in state.findings
    ]


def _best(plan: Plan) -> CandidateView | None:
    match = plan.result(MatchResult)
    if match is None or match.best is None:
        return None
    return candidate_view(match.best)


def _match_state(plan: Plan) -> MatchState | None:
    """Return how the release's best candidate stands; None without one."""
    match = plan.result(MatchResult)
    if match is None or match.best is None:
        return None
    if match.forced:
        return "chosen"
    return "matched" if match.passed else "below_threshold"


def _others(plan: Plan, entry: Entry) -> list[CandidateView]:
    """Return the other candidates; a forced match's are those of the last search."""
    match = plan.result(MatchResult)
    if match is None:
        return []
    if not match.forced:
        return [candidate_view(other) for other in match.others]
    best = match.best
    return [
        candidate_view(other)
        for other in entry.searched
        if best is None
        or (other.source, other.release_id) != (best.source, best.release_id)
    ]


def _segments(segments: Iterable[PathSegment]) -> list[PathSegmentView]:
    return [
        PathSegmentView(
            text=text_label(segment.text),
            pending=segment.pending,
            waiting_on=list(segment.waiting_on),
        )
        for segment in segments
    ]


def _preview(entry: Entry, library: LibraryBackend) -> PreviewView | None:
    album, changes, choice = entry.album, entry.changes, entry.choice
    if album is None or changes is None or choice is None:
        return None
    chosen = {file.source: file for file in entry.chosen}
    album_dir = (
        entry.chosen[0].destination.parent if entry.chosen else album.destination
    )
    return PreviewView(
        files=[
            _file_preview(planned, chosen.get(planned.source), choice, entry)
            for planned in album.files
        ],
        fields=[
            LibraryFieldView(field=field, values=field_values(value))
            for field, value in Decision(album, choice.category, choice.genres)
            .fields()
            .items()
        ],
        images=_images(changes, album_dir),
        replacement=_replacement(album, changes, library),
    )


def _file_preview(
    planned: PlannedFile, chosen: ChosenFile | None, choice: Choice, entry: Entry
) -> FilePreviewView:
    tags = planned.tags
    normalized = list(tags.normalized)
    if not tags.error and tags.genres != choice.genres:
        normalized.append(TagChange(GENRES_FIELD, tags.genres, choice.genres))
    raw = [*tags.raw, *(() if chosen is None else chosen.genre_tags)]
    folder = entry_path(entry)
    return FilePreviewView(
        source=label(planned.source.relative_to(folder)),
        destination=[] if chosen is None else _segments(chosen.segments),
        tags=_tag_rows(normalized),
        raw_tags=_tag_rows(raw),
        stripped=list(entry.stripped.get(planned.source, ())),
        error=text_label(tags.error or ("" if chosen is None else chosen.error)),
    )


def _tag_rows(changes: Iterable[TagChange]) -> list[TagRowView]:
    return [
        TagRowView(
            tag=change.tag,
            before=[text_label(value) for value in change.before],
            after=[text_label(value) for value in change.after],
            change=_change(change),
        )
        for change in sorted(changes, key=lambda change: change.tag)
    ]


def _change(change: TagChange) -> Change:
    if not change.before:
        return "added"
    return "removed" if not change.after else "changed"


def _images(changes: AlbumChanges, album_dir: Path) -> ImagesView:
    folder = changes.decision.album.folder
    leftovers = changes.leftovers
    kept_for = leftovers.kept_for
    return ImagesView(
        renamed=[
            RenameView(
                source=label(rename.source.relative_to(folder)),
                destination=label(rename.destination.relative_to(folder)),
            )
            for rename in changes.renames
        ],
        moved=[
            RenameView(
                source=label(path.relative_to(folder)),
                destination=label(album_dir / path.relative_to(folder)),
            )
            for path in leftovers.images
        ],
        deleted=[label(path.relative_to(folder)) for path in leftovers.deleted],
        kept_for=None if kept_for is None else label(kept_for.relative_to(folder)),
    )


def _replacement(
    album: AlbumImport, changes: AlbumChanges, library: LibraryBackend
) -> ReplacementView | None:
    replacement = album.replacement
    if replacement is None:
        return None
    kept = kept_in_place(library, replacement)
    target = changes.replaced_target
    replaced = replaced_album(library, replacement)
    return ReplacementView(
        album=_replaced(replaced) if isinstance(replaced, ReplacedAlbum) else None,
        folder=label(replacement.folder),
        moved_to=None if kept or target is None else label(target),
        kept_in_place=kept,
    )


def _replaced(replaced: ReplacedAlbum) -> ReplacedAlbumView:
    return ReplacedAlbumView(
        artist=text_label(replaced.artist),
        album=text_label(replaced.album),
        year=replaced.year or None,
        formats=list(replaced.formats),
    )


def _proposal(proposed: Proposed) -> ProposalView:
    return ProposalView(value=proposed.value, source=proposed.source)


def _choice(choice: Choice) -> ChoiceView:
    return ChoiceView(
        category=choice.category, genres=list(choice.genres), replace=choice.replace
    )
