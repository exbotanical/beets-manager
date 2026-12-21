from typing import TYPE_CHECKING, Self

from beets_manager.core.checks.checks import CHECK_TYPES, Check, Finding, Severity

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Iterable, Sequence

    from beets_manager.core.checks.analyzers import FileSubject, MeasurementSource
    from beets_manager.core.checks.measurements import Measurement
    from beets_manager.core.config.model import CheckSettings


class CheckSuite:
    """Checks in table order; a check is skipped when a check it requires failed."""

    def __init__(self, checks: Sequence[Check]) -> None:
        self._checks: tuple[Check, ...] = tuple(checks)

    @classmethod
    def from_settings(
        cls, settings: CheckSettings, types: Iterable[type[Check]] = CHECK_TYPES
    ) -> Self:
        return cls([check_type(settings) for check_type in types])

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(check.name for check in self._checks)

    def select(self, names: Collection[str]) -> Self:
        return type(self)([check for check in self._checks if check.name in names])

    def partition(
        self, deferred: Callable[[type[Measurement]], bool]
    ) -> tuple[Self, Self]:
        # Splits off the checks that read a measurement for which ``deferred`` is true.
        later = [c for c in self._checks if any(map(deferred, c.measurements))]
        now = [c for c in self._checks if c not in later]
        return type(self)(now), type(self)(later)

    def measurements(self) -> frozenset[type[Measurement]]:
        return frozenset(m for check in self._checks for m in check.measurements)

    def evaluate(
        self,
        subject: FileSubject,
        facts: MeasurementSource,
        failed: set[str],
        measured: set[str],
    ) -> list[Finding]:
        # Adds the name of each check that reports a failure to ``failed``, and of
        # each check that judged the file to ``measured``.
        findings: list[Finding] = []
        for check in self._checks:
            if check.requires & failed or not check.applies(subject):
                continue
            produced = list(check.evaluate(subject, facts))
            if any(finding.severity is Severity.FAILURE for finding in produced):
                failed.add(check.name)
            if check.measures(subject, facts):
                measured.add(check.name)
            findings.extend(produced)
        return findings
