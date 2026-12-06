from collections import Counter, defaultdict
from itertools import groupby
from typing import TYPE_CHECKING

from music_manager_runtime.errors import AppError
from rich.filesize import decimal
from rich.text import Text

from beets_manager.checks.checks import NOT_MEDIA, Severity, TypeCheck
from beets_manager.doctor.probes import Status
from beets_manager.files import file_extension
from beets_manager.importing.proposals import describe_candidate, missing_note
from beets_manager.text import plural

PERCENT = 100
# The number of runner-up candidates printed after the best match.
ALTERNATIVES = 2
PASSED = Text("PASS", style="bold green")
FAILED = Text("FAIL", style="bold red")

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence
    from pathlib import Path

    from music_manager_runtime.scan import ScannedFile

    from beets_manager.cache.store import CacheStats
    from beets_manager.checks.checks import Finding
    from beets_manager.checks.engine import CheckReport
    from beets_manager.doctor.probes import ProbeResult
    from beets_manager.importing.apply import (
        AlbumChanges,
        ApplyReport,
        FailedAlbum,
        Refused,
    )
    from beets_manager.importing.leftovers import Leftovers
    from beets_manager.importing.plan import ImportPlan, Proposed
    from beets_manager.importing.propose import (
        FolderProposal,
        Matched,
        MusicBrainzStopped,
    )
    from beets_manager.importing.questions import Skipped
    from beets_manager.importing.unmatched import UnmatchedFolder
    from beets_manager.library.backend import FieldValue
    from beets_manager.sharing.rules import ShareRule
    from beets_manager.sharing.service import Selection, SyncPlan, SyncReport


def check_start(files: Sequence[ScannedFile], workers: int) -> str:
    total = decimal(sum(scanned.stamp.size for scanned in files))
    counted = plural(len(files), "file")
    return f"checking {counted} ({total}) with {plural(workers, 'worker')}"


def check_findings(findings: Iterable[Finding]) -> list[str]:
    return [finding.render() for finding in findings]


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


def share_stopped(rule: ShareRule) -> str:
    return f"the rule {rule.describe()} matches no album"


def share_summary(report: SyncReport) -> str:
    shared = "would be shared" if report.dry_run else "shared"
    changed = "would change" if report.dry_run else "changed"
    return (
        f"{plural(report.shared, 'album')} {shared};"
        f" {plural(report.changes, 'link')} {changed};"
        f" checked {plural(report.checked, 'album')}"
    )


def propose_start(folders: Sequence[Path], files: Sequence[ScannedFile]) -> str:
    total = decimal(sum(scanned.stamp.size for scanned in files))
    counted = plural(len(files), "file")
    return f"proposing {plural(len(folders), 'folder')} ({counted}, {total})"


def outcome(*, passed: bool, subject: str) -> Text:
    return Text.assemble(PASSED if passed else FAILED, " ", subject)


def proposal(
    proposed: FolderProposal, notes: Sequence[Finding], *, files: bool
) -> list[str | Text]:
    """Return the folder's outcome line, the reason it failed, then its match.

    ``notes`` are the findings of the folder's files that do not fail it; a passing
    folder ends with one line per kind of them. ``files`` adds the file of each
    track.
    """
    folder = str(proposed.folder)
    passed = proposed.plan is not None
    lines: list[str | Text] = [outcome(passed=passed, subject=folder)]
    if proposed.reason is not None:
        lines.append(f"  reason    {proposed.reason}")
    if (matched := proposed.matched) is not None:
        lines.extend(_matched_lines(matched, files=files))
    if passed:
        lines.extend(_note_lines(notes))
    return lines


def failed_folder(proposed: FolderProposal) -> str:
    return f"  {proposed.folder}: {proposed.reason}"


def musicbrainz_stopped(stopped: MusicBrainzStopped) -> str:
    return (
        f"MusicBrainz failed on {plural(stopped.errors, 'folder')} in a row, so the"
        f" run stopped before {plural(len(stopped.remaining), 'folder')}; match each"
        " folder below with beets-manager import --no-musicbrainz:"
    )


def propose_summary(
    folders: int, proposed: int, failed: Sequence[FolderProposal], *, stopped: bool
) -> str:
    """Return the run's outcome; ``stopped`` tells that MusicBrainz errors ended it."""
    if failed:
        return (
            f"{len(failed)} of {plural(folders, 'folder')} failed; fix or remove them,"
            " then run beets-manager import again:"
        )
    if proposed < folders:
        cause = "stopped after MusicBrainz errors" if stopped else "interrupted"
        return f"proposed {proposed} of {plural(folders, 'folder')}; {cause}"
    return (
        f"every folder of {folders} passed;"
        " import them with beets-manager import --apply"
    )


def _matched_lines(matched: Matched, *, files: bool) -> list[str]:
    report = matched.report
    destination = matched.files[0].destination.parent if matched.files else "?"
    lines = [
        f"  match     {describe_candidate(report.best)}",
        f"  folder    {destination}",
        *(
            f"  file      {planned.source.name} -> {planned.destination.name}"
            for planned in (matched.files if files else ())
        ),
        f"  missing   {missing_note(report.tracks) or 'none'}",
        f"  category  {_category(matched)}",
        f"  genres    {_sourced(matched.genres) or '?'}",
        *(
            f"  other     {describe_candidate(other)}"
            for other in report.candidates[1 : 1 + ALTERNATIVES]
        ),
    ]
    if (replaced := matched.replacement) is not None:
        lines.append(f"  replace   {replaced.path} (--apply asks first)")
    return lines


def _category(matched: Matched) -> str:
    category = matched.category
    if category.source != matched.artist_albums:
        return f"{category.value} (from {category.source})"
    counted = plural(matched.artist_categories.count, "album")
    return f"{category.value or '?'} (from {counted} by {matched.report.best.artist})"


def _note_lines(notes: Sequence[Finding]) -> list[str]:
    not_media = [note.path for note in notes if note.check == TypeCheck.name]
    warned = [note for note in notes if note.severity is Severity.WARNING]
    lines: list[str] = []
    if not_media:
        kept = "it" if len(not_media) == 1 else "them"
        extras = f"  extras    {_not_media(not_media)}, deleted after import"
        lines.append(f"{extras} unless import.image_types keeps {kept}")
    if warned:
        counted = plural(len({note.path for note in warned}), "file")
        lines.append(f"  warnings  {counted} ({_warning_details(warned)})")
    return lines


def _warning_details(warned: Sequence[Finding]) -> str:
    """Return each check's name followed by the details of its warnings."""
    details: defaultdict[str, list[str]] = defaultdict(list)
    for note in warned:
        details[note.check].append(note.detail)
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


def _sourced(proposals: Sequence[Proposed]) -> str:
    """Return the values, each run of values from one source followed by it."""
    runs = [
        f"{', '.join(proposed.value for proposed in run)} (from {source})"
        for source, run in groupby(proposals, key=lambda proposed: proposed.source)
    ]
    return "; ".join(runs)


def apply_start(plans: Sequence[ImportPlan], files: Sequence[ScannedFile]) -> str:
    total = decimal(sum(scanned.stamp.size for scanned in files))
    counted = plural(len(files), "file")
    return f"applying {plural(len(plans), 'plan')} ({counted}, {total})"


def stale_saved(noun: str, *, dry_run: bool) -> str:
    """Return the notice that lists the stale saved files; ``noun`` names them."""
    removed = "would remove" if dry_run else "removed"
    return f"{removed} the saved {noun} of each folder that no longer exists:"


def unselected_path(path: Path, noun: str) -> str:
    return f"skipped {path}: neither it nor a folder directly in it has a saved {noun}"


def unmatched_folder(record: UnmatchedFolder) -> list[str]:
    lines = [str(record.folder), f"  reason    {record.reason}"]
    if record.best is not None:
        lines.append(f"  match     {describe_candidate(record.best)}")
    return lines


def identify_summary(*, planned: int, skipped: int, unmatched: int) -> str:
    return (
        f"planned {plural(planned, 'folder')}; skipped {skipped};"
        f" {unmatched} still unmatched"
    )


def skipped(decision: Skipped | Refused) -> str:
    return f"skipped {decision.plan.folder}: {decision.reason}"


def skipped_folder(decision: Skipped | Refused) -> str:
    return f"  {decision.plan.folder}: {decision.reason}"


def apply_summary(report: ApplyReport, *, refused: int, dry_run: bool) -> str:
    """Return the run's outcome; ``refused`` counts the plans refused before it."""
    imported = "would import" if dry_run else "imported"
    parts = [
        f"{imported} {plural(report.imported, 'album')}",
        f"skipped {report.skipped + refused}",
    ]
    if report.failed:
        parts.append(f"failed {len(report.failed)}")
    if report.interrupted:
        parts.append("interrupted")
    return f"{'; '.join(parts)} in {report.duration_seconds:.1f} s"


def failed_album(failed: FailedAlbum) -> str:
    error = failed.error
    reason = (
        str(error)
        if isinstance(error, AppError | OSError)
        else f"unexpected {type(error).__name__}"
    )
    return f"  {failed.folder}: failed: {reason}"


def album_changes(changes: AlbumChanges) -> list[str]:
    decision = changes.decision
    plan = decision.plan
    folder = plan.folder
    lines = [str(folder), f"  -> {plan.destination}"]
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
    if plan.replacement is not None:
        old = plan.replacement
        target = changes.replaced_target or old.folder
        lines += [
            f"  remove album {old.album_id} from the library, keeping its files",
            f"  move {old.folder} -> {target}",
        ]
    return [*lines, *_leftover_lines(changes.leftovers, folder)]


def album_unmatched(plan: ImportPlan, reason: str) -> str:
    return f"{plan.folder}: beets would skip it: {reason}"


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
