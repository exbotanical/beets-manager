from dataclasses import dataclass
from enum import Enum, auto
from typing import TYPE_CHECKING

from beets_manager.adapters.beets.sources import parse_release_id
from beets_manager.common.errors import NoAnswerError
from beets_manager.core.plan.components.lookups import MATCH, MatchResult
from beets_manager.core.plan.plan import Blocked, Skipped, judge
from beets_manager.workflows.console import render
from beets_manager.workflows.plan import emit_release

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path

    from beets_manager.actions.import_.questions import Prompter
    from beets_manager.core.lookup.sources import Sources
    from beets_manager.core.plan.plan import Plan, Skipping, Verdict
    from beets_manager.core.releases.release import Release
    from beets_manager.workflows.context import AppContext

QUIT = "q"
MANUAL = "m"
DRAIN_NOTICE = "stopping after the release in progress; at a prompt, press Enter"

# Plans a release again, matching it against the release that the ID names.
type Rerun = Callable[[Release, str], Plan | Skipped]
# Has a release described by hand and returns the ID of its description.
type Describe = Callable[[Release], str]


@dataclass(frozen=True, slots=True)
class Replanner:
    """Plans a release again, against a release ID or against its description.

    ``describe`` is None when beets did not load the manual source.
    """

    rerun: Rerun
    describe: Describe | None


class _Answer(Enum):
    IDENTIFIED = auto()
    SKIPPED = auto()
    QUIT = auto()


@dataclass(frozen=True, slots=True)
class _Asker:
    context: AppContext
    prompter: Prompter
    sources: Sources
    replanner: Replanner
    skipping: Skipping

    @property
    def prompt(self) -> str:
        manual = "" if self.replanner.describe is None else ", or m to describe it"
        return f"{self.sources.describe()} release ID{manual} (Enter skips, q quits): "

    def ask(self, verdict: Verdict) -> tuple[_Answer, Verdict]:
        """Match the release with each ID given until its plan is accepted.

        m describes the release in a sheet and matches it with that description.
        Enter skips the release; q, the end of standard input, or a signal stops.
        Each answer comes with the release's latest plan.
        """
        plan = verdict.plan
        match = plan.result(MatchResult)
        if match is not None:
            for line in render.identify_heading(plan.release.path, match):
                self.context.emit(line)
        latest = verdict
        while not self.context.shutdown.draining:
            try:
                answer = self.prompter.ask(self.prompt).strip()
            except NoAnswerError:
                return _Answer.QUIT, latest
            if self.context.shutdown.draining or answer.lower() == QUIT:
                return _Answer.QUIT, latest
            if not answer:
                return _Answer.SKIPPED, latest
            release_id = self._release_id(plan.release, answer)
            if release_id is None:
                continue
            replanned = self.replanner.rerun(plan.release, release_id)
            if isinstance(replanned, Skipped):
                reason = replanned.reason
                self.context.warn(render.skipped_release(replanned.path, reason))
                return _Answer.SKIPPED, latest
            latest = judge(replanned, skipping=self.skipping)
            emit_release(self.context, latest)
            if latest.accepted:
                return _Answer.IDENTIFIED, latest
        return _Answer.QUIT, latest

    def _release_id(self, release: Release, answer: str) -> str | None:
        """Return the release ID that ``answer`` gives, or None, warning, if none."""
        describe = self.replanner.describe
        if describe is not None and answer.lower() == MANUAL:
            return describe(release)
        if names_release(self.sources, answer):
            return answer
        self.context.warn(f"{answer} is no {self.sources.describe()} release ID")
        return None


def identify_releases(
    context: AppContext,
    verdicts: Sequence[Verdict],
    replanner: Replanner,
    sources: Sources,
    *,
    skipping: Skipping,
) -> list[Verdict]:
    """Ask for the release ID of each release whose plan fails only for its match.

    Only a match that every enabled source answered without an error counts.
    Returns ``verdicts`` with the latest plan of each release asked about.
    """
    asked = [verdict for verdict in verdicts if unmatched(verdict)]
    if not asked:
        return list(verdicts)
    context.shutdown.drain_notice = DRAIN_NOTICE
    asker = _Asker(context, context.prompter(), sources, replanner, skipping)
    latest: dict[Path, Verdict] = {}
    skipped = 0
    for verdict in asked:
        answer, replanned = asker.ask(verdict)
        latest[verdict.plan.release.path] = replanned
        if answer is _Answer.QUIT:
            break
        skipped += answer is _Answer.SKIPPED
    identified = sum(verdict.accepted for verdict in latest.values())
    context.notify(
        render.identify_summary(
            identified=identified,
            skipped=skipped,
            unmatched=len(asked) - identified,
        )
    )
    return [latest.get(verdict.plan.release.path, verdict) for verdict in verdicts]


def names_release(sources: Sources, answer: str) -> bool:
    """Return whether ``answer`` names a release or group of a searched source."""
    return any(
        parse_release_id(s, answer) or s.group_id(answer) for s in sources.searched
    )


def unmatched(verdict: Verdict) -> bool:
    """Return whether the plan fails only for a match that every source answered."""
    plan = verdict.plan
    match = plan.result(MatchResult)
    if match is None or match.passed or match.failed_sources:
        return False
    failed = [
        name for name in verdict.blocking if not isinstance(plan.states[name], Blocked)
    ]
    return failed == [MATCH]
