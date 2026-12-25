from typing import TYPE_CHECKING, ClassVar, override

from music_manager_runtime.fs import sha256_file
from music_manager_runtime.transaction import Phase, PhaseKind

from beets_manager.actions.import_.measurements import item_sources
from beets_manager.actions.import_.phase import AlbumRun, AlbumState
from beets_manager.core.checks.checks import Severity, TranscodeCheck
from beets_manager.core.checks.details import detail_text
from beets_manager.core.checks.overrides import (
    OVERRIDES_FIELD,
    Justified,
    is_content_key,
    override_key,
    override_line,
    suggestion,
    with_lines,
)
from beets_manager.core.discs.verification import evidence_text
from beets_manager.core.library.backend import AlbumAdded
from beets_manager.core.plan.components.checks import CheckResult
from beets_manager.core.plan.components.discs import TranscodeResult

if TYPE_CHECKING:
    from datetime import date
    from pathlib import Path

    from beets_manager.core.checks.overrides import Justify
    from beets_manager.core.plan.components.checks import FileFinding
    from beets_manager.core.plan.plan import Plan, Verdict


def justified(verdict: Verdict, day: date, justify: Justify) -> tuple[Justified, ...]:
    """Return each failure of a check that ``verdict`` overrides, justified.

    Each check gets one justification for all of its failing files.
    """
    plan = verdict.plan
    release = plan.release
    found: list[Justified] = []
    for name in verdict.overridden:
        suggested = suggested_justification(plan, name)
        if suggested is None:
            continue
        reason = justify(release.path, name, suggested)
        found.extend(
            Justified(
                day=day,
                check=name,
                path=failure.path,
                detail=detail_text(failure.detail),
                justification=reason,
                key=failure.key,
            )
            for failure in _failures(plan, name)
        )
    return tuple(found)


def suggested_justification(plan: Plan, name: str) -> str | None:
    """Return the justification suggested for the failures of check ``name``.

    None when ``name`` is no check of ``plan`` or has no failure.
    """
    failures = _failures(plan, name)
    if not failures:
        return None
    details = [detail_text(failure.detail) for failure in failures]
    return suggestion(name, details, len(plan.release.files))


def disc_verified(plan: Plan, day: date) -> tuple[Justified, ...]:
    """Return each transcode failure of ``plan`` that the disc databases verified.

    The justification of each is the evidence of the databases on its disc.
    """
    result = plan.result(TranscodeResult)
    if result is None or not result.verified:
        return ()
    evidence = {disc.folder: evidence_text(disc.evidence) for disc in result.discs}
    return tuple(
        Justified(
            day=day,
            check=TranscodeCheck.name,
            path=finding.path,
            detail=detail_text(finding.detail),
            justification=evidence[finding.path.parent],
            key=finding.key,
        )
        for finding in result.findings
        if finding.severity is Severity.OVERRIDDEN
    )


class OverridesPhase(Phase[AlbumRun, AlbumState]):
    """Records each override in the album's check_overrides field.

    A record names the imported file by its path in the album folder and by the
    override key of its release file, whose audio the import kept; a key of the
    file's content is taken again, after the import wrote the file's tags.
    """

    name: ClassVar[str] = "overrides"
    kind: ClassVar[PhaseKind] = "roll_forward"

    @override
    def run(self, unit: AlbumRun) -> None:
        self.recover(unit.state)

    @override
    def recover(self, state: AlbumState) -> None:
        overrides = state.begin.overrides
        library = state.services.library
        album = library.album(state.album_id)
        if not overrides or album is None or album.path is None:
            return
        folder = album.path
        sources = item_sources(state.journal.of_kind(AlbumAdded))
        imported = {
            sources[item.id]: item.path
            for item in library.album_items(album.id)
            if item.id in sources and item.path.is_relative_to(folder)
        }
        lines = [
            override_line(found, path.relative_to(folder), _key(found, path))
            for found in overrides
            if (path := imported.get(state.folder / found.path)) is not None
        ]
        text = with_lines(album.check_overrides, lines)
        library.set_fields(album.id, {OVERRIDES_FIELD: text})


def _failures(plan: Plan, name: str) -> list[FileFinding]:
    state = plan.states[name]
    if not isinstance(state, CheckResult):
        return []
    return [f for f in state.findings if f.severity is Severity.FAILURE]


def _key(found: Justified, imported: Path) -> str:
    if is_content_key(found.key):
        return override_key(sha256_file(imported), None)
    return found.key
