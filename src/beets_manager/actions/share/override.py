from collections import defaultdict
from dataclasses import dataclass
from typing import TYPE_CHECKING

from music_manager_runtime.errors import UsageError

from beets_manager.core.checks.checks import Severity, overridable
from beets_manager.core.checks.details import detail_text
from beets_manager.core.checks.overrides import Justified, override_line, suggestion

if TYPE_CHECKING:
    from collections.abc import Sequence
    from datetime import date
    from pathlib import Path

    from music_manager_runtime.scan import PathPatterns

    from beets_manager.core.checks.checks import Finding
    from beets_manager.core.checks.overrides import AlbumOverrides, Justify


# The severities of a failure before and after an override accepts it.
_FAILING = frozenset({Severity.FAILURE, Severity.OVERRIDDEN})


@dataclass(frozen=True, slots=True)
class CheckedFiles:
    """The findings of one check run, and each file that it read."""

    findings: tuple[Finding, ...]
    files: tuple[Path, ...]


@dataclass(frozen=True, slots=True)
class Overriding:
    """The failures that a sync overrides beside those that its albums record.

    ``skip`` matches the files whose failures need a justification, which
    ``justify`` returns; ``day`` dates each record.
    """

    skip: PathPatterns
    day: date
    justify: Justify

    def overrides(self, recorded: AlbumOverrides, finding: Finding) -> bool:
        return recorded.recorded(finding) or self.skip.matches(finding.path)

    def ensure_overridable(self, findings: Sequence[Finding]) -> None:
        """Refuse a ``skip`` that matches only failures that no override accepts.

        The usage error names each file of ``findings`` that ``skip`` matches.
        """
        matched = [
            finding
            for finding in findings
            if finding.severity in _FAILING and self.skip.matches(finding.path)
        ]
        if not matched or any(overridable(finding.check) for finding in matched):
            return
        checks = ", ".join(sorted({finding.check for finding in matched}))
        files = ", ".join(sorted({str(finding.path) for finding in matched}))
        message = f"--skip-check cannot override a failure of {checks}: {files}"
        raise UsageError(message)

    def records(
        self, album: Path, checked: CheckedFiles, recorded: AlbumOverrides
    ) -> list[str]:
        """Return the record lines of the overrides that ``album`` newly needs.

        Each check whose failures this sync overrides gets one justification.
        """
        new: defaultdict[str, list[Finding]] = defaultdict(list)
        for finding in checked.findings:
            if (
                finding.severity is Severity.OVERRIDDEN
                and finding.path.is_relative_to(album)
                and not recorded.recorded(finding)
            ):
                new[finding.check].append(finding)
        files = sum(path.is_relative_to(album) for path in checked.files)
        return [
            line
            for check, findings in new.items()
            for line in self._lines(album, check, findings, files)
        ]

    def _lines(
        self, album: Path, check: str, findings: Sequence[Finding], files: int
    ) -> list[str]:
        details = [detail_text(finding.detail) for finding in findings]
        reason = self.justify(album, check, suggestion(check, details, files))
        lines: list[str] = []
        for finding in findings:
            path = finding.path.relative_to(album)
            justified = Justified(
                day=self.day,
                check=check,
                path=path,
                detail=detail_text(finding.detail),
                justification=reason,
                key=finding.key,
            )
            lines.append(override_line(justified, path, finding.key))
        return lines
