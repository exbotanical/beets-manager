from dataclasses import dataclass
from typing import TYPE_CHECKING, override

from beets_manager.core.checks.checks import Severity
from beets_manager.core.discs.verification import DiscCheck
from beets_manager.core.plan.component import Component, Lost, Ran, Spec, Status
from beets_manager.core.plan.components.checks import CheckResult

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator

    from music_manager_runtime.signals import ShutdownController

    from beets_manager.core.discs.verification import DiscVerifier, Verified
    from beets_manager.core.plan.component import Job
    from beets_manager.core.plan.components.checks import CheckComponent, FileFinding
    from beets_manager.core.releases.release import Release

# The revision of the disc verification, which the component's version names.
DISC_REVISION = 1


class TranscodeResult(CheckResult):
    """The transcode check's result and the disc databases' verdict on its failures.

    ``discs`` holds the verdict on each disc with a failing file, empty when the
    check passed. When every such disc is verified, the check passes, and each
    failure is overridden.
    """

    discs: tuple[DiscCheck, ...] = ()

    @property
    def verified(self) -> bool:
        return bool(self.discs) and all(disc.verified for disc in self.discs)


@dataclass(frozen=True, slots=True)
class DiscVerifiedTranscodes(Component):
    """Runs the transcode check, then has the disc databases verify each failure.

    A verdict that is not durable is not cached, so the next run asks again. A
    signal stops the component before the next release that it would verify.
    """

    check: CheckComponent
    verifier: DiscVerifier
    shutdown: ShutdownController
    # Receives each release before its discs are verified.
    starting: Callable[[Release], None]

    @property
    @override
    def spec(self) -> Spec:
        checked = self.check.spec
        return Spec(
            name=checked.name,
            version=f"{checked.version}:discs-{DISC_REVISION}",
            store=checked.store,
            result=TranscodeResult,
            skippable=checked.skippable,
        )

    @override
    def run(self, jobs: Iterable[Job]) -> Iterator[Ran | Lost]:
        for outcome in self.check.run(jobs):
            if isinstance(outcome, Lost) or not isinstance(outcome.result, CheckResult):
                yield outcome
                continue
            result = outcome.result
            if result.passed:
                yield Ran(outcome.release, _transcode_result(result))
                continue
            if self.shutdown.draining:
                return
            self.starting(outcome.release)
            verified = self._verify(outcome.release, result.findings)
            if self.shutdown.draining:
                return
            yield Ran(
                outcome.release,
                _verdict(result, tuple(found.check for found in verified)),
                durable=all(found.durable for found in verified),
            )

    def _verify(
        self, release: Release, findings: tuple[FileFinding, ...]
    ) -> list[Verified]:
        failing = [f for f in findings if f.severity is Severity.FAILURE]
        folders = sorted({finding.path.parent for finding in failing})
        return [self.verifier.verify(release, folder) for folder in folders]


def _transcode_result(
    result: CheckResult, discs: tuple[DiscCheck, ...] = ()
) -> TranscodeResult:
    return TranscodeResult(
        status=result.status,
        reason=result.reason,
        findings=result.findings,
        discs=discs,
    )


def _verdict(result: CheckResult, discs: tuple[DiscCheck, ...]) -> TranscodeResult:
    """Pass ``result`` with its failures overridden when every disc is verified."""
    if not discs or not all(disc.verified for disc in discs):
        return _transcode_result(result, discs)
    findings = tuple(
        finding.model_copy(update={"severity": Severity.OVERRIDDEN})
        if finding.severity is Severity.FAILURE
        else finding
        for finding in result.findings
    )
    return TranscodeResult(status=Status.PASSED, findings=findings, discs=discs)
