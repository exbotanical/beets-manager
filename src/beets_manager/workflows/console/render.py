from collections import Counter, defaultdict
from pathlib import Path
from typing import TYPE_CHECKING

from music_manager_runtime.errors import AppError
from rich.filesize import decimal
from rich.text import Text

from beets_manager.actions.doctor.probes import Status
from beets_manager.actions.import_.phase import SkippedImportError
from beets_manager.common.files import file_extension
from beets_manager.common.text import plural
from beets_manager.core.albums.proposals import describe_candidate
from beets_manager.core.checks.checks import Severity, TypeCheck, overridable
from beets_manager.core.checks.details import NOT_MEDIA, detail_text
from beets_manager.core.discs.verification import evidence_text
from beets_manager.core.plan.component import Result
from beets_manager.core.plan.components.checks import CheckResult
from beets_manager.core.plan.components.discs import TranscodeResult
from beets_manager.core.plan.components.lookups import LibraryResult, MatchResult
from beets_manager.core.plan.plan import Blocked, NotRun, judge, passed, skip_none
from beets_manager.workflows.console.outcomes import (
    failure_text,
    import_skip_text,
    match_failure_text,
    skip_text,
)

PASSED = Text("PASS", style="bold green")
FAILED = Text("FAIL", style="bold red")
# The width of the label that starts each line of a release, after its indent.
LABEL_WIDTH = 13
FINDING_INDENT = " " * (LABEL_WIDTH + 4)
SKIP_HINT = " (--skip-check skips it)"
NO_RELEASE = "no release selected"
EMPTY = "(empty)"
ABSENT = "(absent)"
SHARE_CHECK_FAILED = "a file failed a check, so it is not shared"
VERIFIED = "verified"
WARNING_SUFFIX = " (warning)"
OVERRIDDEN_SUFFIX = " (overridden)"
NOT_OVERRIDABLE_SUFFIX = " (cannot be overridden)"
FINDING_SUFFIXES = {
    Severity.WARNING: WARNING_SUFFIX,
    Severity.OVERRIDDEN: OVERRIDDEN_SUFFIX,
}

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence
    from pathlib import PurePosixPath

    from music_manager_runtime.scan import ScannedFile

    from beets_manager.actions.doctor.probes import ProbeResult
    from beets_manager.actions.import_.apply import (
        AlbumChanges,
        ApplyReport,
        FailedAlbum,
    )
    from beets_manager.actions.import_.leftovers import Leftovers
    from beets_manager.actions.share.rules import ShareRule
    from beets_manager.actions.share.service import Selection, SyncPlan, SyncReport
    from beets_manager.adapters.device.mirror import MirrorPlan
    from beets_manager.adapters.device.session import DeviceReport
    from beets_manager.core.cache.store import CacheStats
    from beets_manager.core.checks.checks import Finding
    from beets_manager.core.checks.engine import CheckReport
    from beets_manager.core.discs.verification import DiscCheck
    from beets_manager.core.library.backend import FieldValue
    from beets_manager.core.library.rematch import AlbumRematch
    from beets_manager.core.library.retag import AlbumTags
    from beets_manager.core.plan.component import Spec
    from beets_manager.core.plan.components.checks import FileFinding
    from beets_manager.core.plan.plan import Plan, State, Verdict
    from beets_manager.workflows.console.outcomes import SkipReason


def check_start(files: Sequence[ScannedFile], workers: int) -> str:
    total = decimal(sum(scanned.stamp.size for scanned in files))
    counted = plural(len(files), "file")
    return f"checking {counted} ({total}) with {plural(workers, 'worker')}"


def check_findings(findings: Iterable[Finding]) -> list[str]:
    return [finding_line(finding) for finding in findings]


def finding_line(finding: Finding) -> str:
    """Return a finding's file, check, and detail, and a suffix for its severity."""
    suffix = FINDING_SUFFIXES.get(finding.severity, "")
    if finding.severity is Severity.FAILURE and not overridable(finding.check):
        suffix = NOT_OVERRIDABLE_SUFFIX
    return f"{finding.path}: {finding.check}: {detail_text(finding.detail)}{suffix}"


def check_summary(report: CheckReport, *, deleted_on_import: bool = False) -> str:
    """Return the run's counts, with the files of no media apart from failures.

    ``deleted_on_import`` tells that an import deletes those files.
    """
    checked = (
        f"checked {report.checked} of {plural(report.files, 'file')}"
        if report.interrupted
        else f"checked {plural(report.files, 'file')}"
    )
    hits = plural(report.cache_hits, "hit")
    misses = plural(report.cache_misses, "miss", "misses")
    counts = (
        f"{plural(report.failures, 'failure')}, {plural(report.warnings, 'warning')}"
    )
    if report.overridden:
        counts += f", {report.overridden} overridden"
    not_media = sum(finding.check == TypeCheck.name for finding in report.findings)
    if not_media:
        counts += f", {plural(not_media, 'file')} {NOT_MEDIA}"
    if not_media and deleted_on_import:
        kept = "it" if not_media == 1 else "them"
        counts += f", deleted on import unless import.image_types keeps {kept}"
    parts = [
        f"{checked} in {report.duration_seconds:.1f} s",
        counts,
        f"cache {hits}, {misses}",
    ]
    if report.interrupted:
        parts.append("interrupted")
    return "; ".join(parts)


def verifying_discs(path: Path) -> str:
    return f"asking AccurateRip and CTDB about the transcode failures of {path}"


def share_selection(selection: Selection) -> list[str]:
    albums = [f"  {album.path}" for album in selection.albums if album.path is not None]
    return [selection.rule.describe(), *(albums or ["  (no album)"])]


def share_removed(rule: ShareRule) -> str:
    return f"removed the rule {rule.describe()}"


def share_rules_start(rules: Sequence[ShareRule], path: Path) -> str:
    return f"{plural(len(rules), 'rule')} in {path}"


def share_rules_summary(selections: Sequence[Selection]) -> str:
    albums = {album.id for selection in selections for album in selection.albums}
    return f"{plural(len(selections), 'rule')} select {plural(len(albums), 'album')}"


def share_start(plan: SyncPlan) -> str:
    rules = plural(len(plan.selections), "rule")
    return (
        f"{rules} select {plural(len(plan.wanted), 'album')};"
        f" {plural(len(plan.unshared), 'album')} not yet shared"
    )


def share_imported_target(name: str) -> str:
    return f"share {name}: the imported albums"


def share_imported_start(plan: SyncPlan) -> str:
    rules = plural(len(plan.selections), "rule")
    imported = plural(len(plan.wanted), "imported album")
    return f"{rules} select {imported}; {len(plan.unshared)} not yet shared"


def share_backlog(name: str, others: int) -> str:
    them = "it" if others == 1 else "them"
    return (
        f"{plural(others, 'other album')} of the rules not yet shared;"
        f" beets-manager share sync {name} shares {them}"
    )


def share_check_hint(name: str, findings: Iterable[Finding]) -> str:
    """Return the hint for the albums that the failures among ``findings`` skipped.

    The hint suggests --skip-check only when an override may accept a failure,
    and names each check whose failures no override accepts.
    """
    failing = [f.check for f in findings if f.severity is Severity.FAILURE]
    fixed = ", ".join(sorted({check for check in failing if not overridable(check)}))
    if fixed and all(not overridable(check) for check in failing):
        return (
            f"fix or replace the files above; a failure of {fixed} cannot be overridden"
        )
    hint = (
        "fix the files above, or run beets-manager share sync"
        f" {name} --skip-check GLOB to share them as they are"
    )
    if fixed:
        hint += f"; --skip-check cannot override a failure of {fixed}"
    return hint


def share_stopped(rule: ShareRule) -> str:
    return f"the rule {rule.describe()} matches no album"


def share_summary(report: SyncReport) -> str:
    shared = "would be shared" if report.dry_run else "shared"
    changed = "would change" if report.dry_run else "changed"
    summary = (
        f"{plural(report.shared, 'album')} {shared};"
        f" {plural(report.changes, 'link')} {changed};"
        f" checked {plural(report.checked, 'album')}"
    )
    if report.skipped:
        summary += f"; skipped {len(report.skipped)}"
    if report.recorded:
        summary += f"; recorded {plural(report.recorded, 'check override')}"
    return summary


def device_absent(name: str, model: str) -> str:
    return f"the {model} is not attached; share {name} changed the links only"


def device_start(model: str, path: PurePosixPath) -> str:
    return f"the {model} is attached; its copy of the share is {path}"


def device_preview(plan: MirrorPlan) -> str:
    removals = len(plan.deletions) + len(plan.folders)
    return (
        f"{plural(len(plan.copies), 'file')} would be copied;"
        f" {plural(removals, 'path')} would be removed"
    )


def device_summary(model: str, report: DeviceReport) -> str:
    return (
        f"copied {plural(report.copied, 'file')}; removed"
        f" {plural(report.removed, 'path')}; Syncthing on the {model} has the share"
    )


def outcome(*, passed: bool, subject: str) -> Text:
    return Text.assemble(PASSED if passed else FAILED, " ", subject)


def skipped_release(path: Path, reason: SkipReason) -> str:
    return f"skipped {path}: {skip_text(reason)}"


def skipped_share(album: Path) -> str:
    return f"skipped {album}: {SHARE_CHECK_FAILED}"


def skipped_line(path: Path, reason: SkipReason) -> str:
    return f"  {path}: {skip_text(reason)}"


def denied_genres_line(path: Path, genres: Sequence[str]) -> str:
    denied = plural(len(genres), "denied genre")
    return f"  {path}: not proposing {denied}: {', '.join(genres)}"


def release_lines(verdict: Verdict, *, verbose: bool) -> list[str | Text]:
    """Return a release's outcome line, then each component that did not pass.

    ``verbose`` adds every component, each finding of its checks, and the file of
    each track. The release's match, and the notes of its checks, end the lines.
    """
    plan = verdict.plan
    lines: list[str | Text] = [
        outcome(passed=verdict.accepted, subject=str(plan.release.path))
    ]
    for spec in plan.specs:
        state = plan.states[spec.name]
        if verbose or not passed(state):
            text = _state_text(spec, state, overridden=spec.name in verdict.overridden)
            lines.append(_labelled(spec.name, text))
        if isinstance(state, CheckResult):
            lines.extend(_finding_lines(state, verbose=verbose))
    if (match := plan.result(MatchResult)) is not None:
        lines.extend(_match_lines(match, plan.result(LibraryResult), verbose=verbose))
    lines.extend(_note_lines(plan))
    return lines


def status_table(plans: Sequence[Plan], specs: Sequence[Spec]) -> list[str]:
    """Return one row per plan: its state, each component's state, and its release."""
    header = ["plan", *(spec.name for spec in specs), "release"]
    rows = [
        [
            plan_state(plan),
            *(_cell(plan.states[s.name]) for s in specs),
            str(plan.release.path),
        ]
        for plan in plans
    ]
    table = [header, *rows]
    widths = [max(len(row[column]) for row in table) for column in range(len(header))]
    return [
        "  ".join(
            cell.ljust(width) for cell, width in zip(row, widths, strict=True)
        ).rstrip()
        for row in table
    ]


def plan_state(plan: Plan) -> str:
    """Name a plan's state: stale, accepted, failed, or pending a component's run."""
    if plan.stale:
        return "stale"
    if judge(plan, skipping=skip_none).accepted:
        return "accepted"
    if any(
        isinstance(state, Result) for state in plan.states.values() if not passed(state)
    ):
        return "failed"
    return "pending"


def checks_summary(verdicts: Sequence[Verdict], skipped: int) -> str:
    passing = sum(verdict.accepted for verdict in verdicts)
    failing = len(verdicts) - passing
    counted = plural(len(verdicts) + skipped, "release")
    return f"{counted}: {passing} passed, {failing} failed, {skipped} skipped"


def source_stopped(label: str, errors: int, remaining: int) -> str:
    return (
        f"{label} failed on {plural(errors, 'release')} in a row, so the lookups"
        f" stopped before {plural(remaining, 'release')}; import each release below"
        f" again once {label} answers:"
    )


def identify_heading(path: Path, match: MatchResult) -> list[str]:
    failure = "" if match.failure is None else match_failure_text(match.failure)
    lines = [str(path), _labelled("reason", failure)]
    if match.best is not None:
        lines.append(_labelled("best", describe_candidate(match.best)))
    return lines


def identify_summary(*, identified: int, skipped: int, unmatched: int) -> str:
    return (
        f"identified {plural(identified, 'release')}; skipped {skipped};"
        f" {unmatched} still unmatched"
    )


def apply_summary(report: ApplyReport, *, refused: int, dry_run: bool) -> str:
    """Return the run's outcome; ``refused`` counts the releases skipped before it."""
    imported = "would import" if dry_run else "imported"
    skipped = report.declined + refused + len(report.vanished)
    parts = [f"{imported} {plural(report.imported, 'album')}", f"skipped {skipped}"]
    if report.failed:
        parts.append(f"failed {len(report.failed)}")
    if report.interrupted:
        parts.append("interrupted")
    return f"{'; '.join(parts)} in {report.duration_seconds:.1f} s"


def failed_album(failed: FailedAlbum) -> str:
    error = failed.error
    if isinstance(error, SkippedImportError):
        reason = f"beets skipped it: {import_skip_text(error.skip)}"
    elif isinstance(error, AppError | OSError):
        reason = str(error)
    else:
        reason = f"unexpected {type(error).__name__}"
    return f"  {failed.folder}: failed: {reason}"


def album_changes(changes: AlbumChanges) -> list[str]:
    decision = changes.decision
    album = decision.album
    folder = album.folder
    lines = [str(folder), f"  -> {album.destination}"]
    lines.extend(
        f"  rename {r.source.relative_to(folder)} -> {r.destination.name}"
        for r in changes.renames
    )
    lines.extend(
        f"  copy {f.source.relative_to(folder)} -> {f.destination}"
        for f in changes.files
    )
    lines.extend(
        f"  set {name} = {_field(value)}" for name, value in decision.fields().items()
    )
    lines.extend(
        (
            f"  record override: {found.check} {found.path}: {found.detail};"
            f" justification: {found.justification}"
        )
        for found in album.overrides
    )
    if album.replacement is not None:
        old = album.replacement
        target = changes.replaced_target or old.folder
        lines += [
            f"  remove album {old.album_id} from the library, keeping its files",
            f"  move {old.folder} -> {target}",
        ]
    return [*lines, *_leftover_lines(changes.leftovers, folder)]


def _labelled(label: str, text: str) -> str:
    return f"  {label:<{LABEL_WIDTH}} {text}"


def _state_text(spec: Spec, state: State, *, overridden: bool) -> str:
    match state:
        case Blocked(by=by):
            return f"blocked by {by}"
        case NotRun():
            return "not run"
        case Result() if state.passed:
            return "pass"
        case Result() if overridden:
            return f"overridden: {failure_text(state)}"
        case Result():
            return f"fail: {failure_text(state)}{_fail_hint(spec)}"


def _fail_hint(spec: Spec) -> str:
    if not overridable(spec.name):
        return NOT_OVERRIDABLE_SUFFIX
    return SKIP_HINT if spec.skippable else ""


def _cell(state: State) -> str:
    match state:
        case Blocked():
            return "blocked"
        case NotRun():
            return "-"
        case TranscodeResult() if state.verified:
            return VERIFIED
        case Result():
            return state.status.value


def _finding_lines(result: CheckResult, *, verbose: bool) -> list[str]:
    if not verbose:
        return []
    return [
        f"{FINDING_INDENT}{finding.path}: {detail_text(finding.detail)}"
        + FINDING_SUFFIXES.get(finding.severity, "")
        for finding in result.findings
    ]


def _match_lines(
    match: MatchResult, placed: LibraryResult | None, *, verbose: bool
) -> list[str]:
    """Return the match's lines, with the files where the library step placed them.

    ``placed`` is None while the library step has not run.
    """
    best = match.best
    if best is None:
        return []
    if not match.passed:
        return [_labelled("best", describe_candidate(best))]
    files = () if placed is None else placed.files
    replacement = None if placed is None else placed.replacement
    destination = files[0].destination.parent if files else "?"
    lines = [
        _labelled("release", describe_candidate(best)),
        _labelled("folder", str(destination)),
        *(
            _labelled("file", f"{planned.source.name} -> {planned.destination.name}")
            for planned in (files if verbose else ())
        ),
        *(_labelled("other", describe_candidate(other)) for other in match.others),
    ]
    if replacement is not None:
        lines.append(_labelled("replace", f"{replacement.folder} (asks first)"))
    return lines


def _note_lines(plan: Plan) -> list[str]:
    """Return a line for the files of no media, and one for the files with warnings."""
    notes = [
        (name, finding)
        for name, state in plan.states.items()
        if isinstance(state, CheckResult)
        for finding in state.findings
        if finding.severity is not Severity.FAILURE
    ]
    not_media = [finding.path for name, finding in notes if name == TypeCheck.name]
    warned = [(name, f) for name, f in notes if f.severity is Severity.WARNING]
    lines: list[str] = []
    if not_media:
        kept = "it" if len(not_media) == 1 else "them"
        extras = f"{_not_media(not_media)}, deleted after import"
        lines.append(
            _labelled("extras", f"{extras} unless import.image_types keeps {kept}")
        )
    if warned:
        counted = plural(len({finding.path for _, finding in warned}), "file")
        lines.append(_labelled("warnings", f"{counted} ({_warning_details(warned)})"))
    if (transcode := plan.result(TranscodeResult)) is not None:
        lines.extend(_disc_lines(transcode))
    return lines


def _disc_lines(result: TranscodeResult) -> list[str]:
    """Return a line per verified disc, or one line on the first unverified disc."""
    if result.verified:
        return [
            _labelled("discs", f"transcode failures verified: {_disc_detail(disc)}")
            for disc in result.discs
        ]
    unverified = next((disc for disc in result.discs if not disc.verified), None)
    if unverified is None:
        return []
    detail = _disc_detail(unverified)
    return [_labelled("discs", f"transcode failures not verified: {detail}")]


def _disc_detail(disc: DiscCheck) -> str:
    evidence = evidence_text(disc.evidence)
    return evidence if disc.folder == Path() else f"{disc.folder}: {evidence}"


def _warning_details(warned: Sequence[tuple[str, FileFinding]]) -> str:
    """Return each check's name followed by the details of its warnings."""
    details: defaultdict[str, list[str]] = defaultdict(list)
    for name, finding in warned:
        details[name].append(detail_text(finding.detail))
    return "; ".join(
        f"{check}: {', '.join(details[check])}" for check in sorted(details)
    )


def _not_media(paths: Sequence[Path]) -> str:
    """Return the count and the extensions of files that are neither audio nor art."""
    extensions = sorted(
        {
            f".{extension}" if (extension := file_extension(path)) else "no extension"
            for path in paths
        }
    )
    return f"{plural(len(paths), 'file')} {NOT_MEDIA} ({', '.join(extensions)})"


def _field(value: FieldValue) -> str:
    if isinstance(value, tuple):
        return "; ".join(value) or "(none)"
    return str(value)


def _leftover_lines(leftovers: Leftovers, folder: Path) -> list[str]:
    if leftovers.kept_for is not None:
        return [f"  keep {folder}, which still contains {leftovers.kept_for.name}"]
    return [
        *(f"  deleted: {path.relative_to(folder)}" for path in leftovers.deleted),
        f"  remove {folder}",
    ]


def cache_stats(stats: CacheStats) -> list[str]:
    return [
        f"{rows.analyzer}: {plural(rows.unknown, 'row')}, version unknown"
        if rows.unknown
        else f"{rows.analyzer}: {rows.current} current, {rows.stale} stale"
        for rows in stats.analyzers
    ]


def cache_summary(stats: CacheStats, path: Path) -> str:
    total = sum(rows.current + rows.stale + rows.unknown for rows in stats.analyzers)
    return f"{plural(total, 'row')} in {path} ({decimal(stats.file_bytes)})"


def settling(journals: int) -> str:
    return f"settling {plural(journals, 'import')} that an earlier run interrupted"


def audit_start(albums: int, files: int) -> str:
    return f"auditing {plural(files, 'file')} of {plural(albums, 'album')}"


def missing_file(path: Path) -> str:
    return f"{path}: audit: the library file is missing"


def doctor_summary(results: Sequence[ProbeResult]) -> str:
    counts = Counter(result.status for result in results)
    return (
        f"{counts[Status.OK]} ok, {plural(counts[Status.WARNING], 'warning')},"
        f" {plural(counts[Status.FAILURE], 'failure')}"
    )


def album_tags(tags: AlbumTags) -> list[str]:
    """Return the field and tag changes of an album, one file at a time."""
    album = tags.album
    lines = [f"{album.albumartist} - {album.album}: {album.path}"]
    lines.extend(
        f"  set {change.field}: {change.before or EMPTY} -> {change.after or EMPTY}"
        for change in tags.fields
    )
    for file in tags.files:
        if not file.changes and not file.error:
            continue
        lines.append(f"  {file.path.name}" + (f": {file.error}" if file.error else ""))
        lines.extend(
            f"    {c.tag}: {_tag_values(c.before)} -> {_tag_values(c.after)}"
            for c in file.changes
        )
    return lines


def write_summary(written: int, albums: int, unchanged: int, *, dry_run: bool) -> str:
    verb = "would rewrite" if dry_run else "rewrote"
    return (
        f"{verb} {plural(written, 'file')} of {plural(albums, 'album')};"
        f" {plural(unchanged, 'album')} unchanged"
    )


def album_rematch(result: AlbumRematch, library_dir: Path) -> list[str]:
    """Return the sided change, the release change, and each move of an album."""
    album = result.album
    lines = [f"{album.albumartist} - {album.album}: {album.path}"]
    if result.sided is not None and result.sided_before != str(result.sided):
        lines.append(f"  set sided: {result.sided_before or EMPTY} -> {result.sided}")
    if (release := result.release) is not None:
        change = f"{release.before} -> {release.after}"
        lines.append(f"  release: {change}, {release.similarity:.1%}")
    lines.extend(
        f"  {move.source.name} -> {_relative(move.destination, library_dir)}"
        for move in result.moves
    )
    return lines


def rematch_review(result: AlbumRematch) -> str:
    album = result.album
    return f"review {album.albumartist} - {album.album}: {album.path}: {result.review}"


def rematch_summary(results: Sequence[AlbumRematch], *, dry_run: bool) -> str:
    rematched = sum(result.release is not None for result in results)
    sided = sum(r.sided is not None and r.sided_before != str(r.sided) for r in results)
    moved = sum(bool(result.moves) for result in results)
    review = sum(bool(result.review) for result in results)
    unchanged = sum(not result.changed and not result.review for result in results)
    rematch, set_, move = (
        ("would rematch", "would set", "would move")
        if dry_run
        else ("rematched", "set", "moved")
    )
    return (
        f"{rematch} {plural(rematched, 'album')};"
        f" {set_} sided on {plural(sided, 'album')};"
        f" {move} the files of {plural(moved, 'album')};"
        f" {plural(review, 'album')} to review; {plural(unchanged, 'album')} unchanged"
    )


def rematch_shares(targets: Sequence[str]) -> str:
    commands = ", ".join(f"share sync {target}" for target in targets)
    return f"the share links name the old paths of moved files; run {commands}"


def _relative(path: Path, folder: Path) -> Path:
    return path.relative_to(folder) if path.is_relative_to(folder) else path


def _tag_values(values: tuple[str, ...]) -> str:
    return " / ".join(values) if values else ABSENT
