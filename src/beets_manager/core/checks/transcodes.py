import math
from dataclasses import replace
from fractions import Fraction
from pathlib import Path
from typing import TYPE_CHECKING

from beets_manager.core.checks.checks import Severity, TranscodeCheck

if TYPE_CHECKING:
    from collections.abc import Iterable

    from beets_manager.core.checks.checks import Finding
    from beets_manager.core.checks.engine import CheckReport


def transcode_allowance(measured: int, max_share: float) -> int:
    """Return floor(``max_share`` * ``measured``), reading ``max_share`` in decimal.

    The decimal reading makes 0.29 * 100 equal 29; the float product is below 29.
    """
    return math.floor(Fraction(str(max_share)) * measured)


def within_transcode_share(
    report: CheckReport, folders: Iterable[Path], max_share: float
) -> CheckReport:
    """Return ``report`` with the cutoffs of each folder within its share as warnings.

    A folder of N files that the transcode check measured allows
    ``transcode_allowance(N, max_share)`` files with a cutoff; when more have one,
    each of their cutoffs stays a failure.
    """
    measured = report.measured.get(TranscodeCheck.name, frozenset[Path]())
    warned: set[Path] = set()
    for folder in folders:
        cutoffs = {
            f.path
            for f in report.findings
            if _is_cutoff(f) and f.path.is_relative_to(folder)
        }
        files = sum(path.is_relative_to(folder) for path in measured)
        if len(cutoffs) <= transcode_allowance(files, max_share):
            warned |= cutoffs
    findings = tuple(
        replace(f, severity=Severity.WARNING)
        if _is_cutoff(f) and f.path in warned
        else f
        for f in report.findings
    )
    return replace(report, findings=findings)


def _is_cutoff(finding: Finding) -> bool:
    return finding.check == TranscodeCheck.name and finding.severity is Severity.FAILURE
