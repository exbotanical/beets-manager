from typing import TYPE_CHECKING

from rich.filesize import decimal

from beets_manager.importing.proposals import missing_note

PERCENT = 100
# The number of runner-up candidates printed after the best match.
ALTERNATIVES = 2

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence
    from pathlib import Path

    from beets_manager.checks.checks import Finding
    from beets_manager.checks.engine import CheckReport
    from beets_manager.importing.propose import FolderProposal, Matched
    from beets_manager.library.backend import Candidate
    from beets_manager.runtime.fs import ScannedFile
    from beets_manager.sharing.rules import ShareRule
    from beets_manager.sharing.service import Selection, SyncPlan, SyncReport


def plural(count: int, noun: str, nouns: str | None = None) -> str:
    return f"{count} {noun}" if count == 1 else f"{count} {nouns or noun + 's'}"


def check_start(files: Sequence[ScannedFile], workers: int) -> str:
    total = decimal(sum(scanned.stamp.size for scanned in files))
    counted = plural(len(files), "file")
    return f"checking {counted} ({total}) with {plural(workers, 'worker')}"


def check_findings(findings: Iterable[Finding]) -> list[str]:
    return [finding.render() for finding in findings]


def check_summary(report: CheckReport) -> str:
    checked = (
        f"checked {report.checked} of {plural(report.files, 'file')}"
        if report.interrupted
        else f"checked {plural(report.files, 'file')}"
    )
    hits = plural(report.cache_hits, "hit")
    misses = plural(report.cache_misses, "miss", "misses")
    parts = [
        f"{checked} in {report.duration_seconds:.1f} s",
        f"{plural(report.failures, 'failure')}, {plural(report.warnings, 'warning')}",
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


def candidate(match: Candidate) -> str:
    year = f" ({match.year})" if match.year else ""
    return (
        f"{match.similarity * PERCENT:.1f}%  {match.artist} - {match.album}{year},"
        f" {plural(match.tracks, 'track')}, {match.source} {match.release_id}"
    )


def proposal(proposed: FolderProposal) -> list[str]:
    lines = [str(proposed.folder)]
    if (matched := proposed.matched) is not None:
        lines.extend(_matched_lines(matched))
    result = "pass" if proposed.reason is None else f"FAIL: {proposed.reason}"
    return [*lines, f"  result    {result}"]


def propose_summary(folders: int, proposed: int, failed: Sequence[Path]) -> str:
    if failed:
        return (
            f"{len(failed)} of {plural(folders, 'folder')} failed; fix or remove them,"
            " then run beets-manager import again:"
        )
    if proposed < folders:
        return f"proposed {proposed} of {plural(folders, 'folder')}; interrupted"
    return (
        f"every folder of {folders} passed;"
        " import them with beets-manager import --apply"
    )


def _matched_lines(matched: Matched) -> list[str]:
    report = matched.report
    artist = report.best.artist
    destination = matched.files[0].destination.parent if matched.files else "?"
    category = matched.category
    counted = f"from {plural(category.count, 'album')}"
    genres = matched.genres
    lines = [
        f"  match     {candidate(report.best)}",
        f"  folder    {destination}",
        *(
            f"  file      {planned.source.name} -> {planned.destination.name}"
            for planned in matched.files
        ),
        f"  missing   {missing_note(report.tracks) or 'none'}",
        f"  category  {category.value or '?'} ({counted} by {artist})",
        f"  genres    {', '.join(genres.genres) or '?'} (from {genres.source})",
        *(
            f"  other     {candidate(other)}"
            for other in report.candidates[1 : 1 + ALTERNATIVES]
        ),
    ]
    if (replaced := matched.replacement) is not None:
        lines.append(f"  replace   {replaced.path} (--apply --replace asks first)")
    return lines
