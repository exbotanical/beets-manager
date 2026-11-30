from typing import TYPE_CHECKING

from rich.filesize import decimal

if TYPE_CHECKING:
    from collections.abc import Sequence

    from beets_manager.checks.engine import CheckReport
    from beets_manager.runtime.fs import ScannedFile


def plural(count: int, noun: str, nouns: str | None = None) -> str:
    return f"{count} {noun}" if count == 1 else f"{count} {nouns or noun + 's'}"


def check_start(files: Sequence[ScannedFile], workers: int) -> str:
    total = decimal(sum(scanned.stamp.size for scanned in files))
    counted = plural(len(files), "file")
    return f"checking {counted} ({total}) with {plural(workers, 'worker')}"


def check_findings(report: CheckReport) -> list[str]:
    return [finding.render() for finding in report.findings]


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
