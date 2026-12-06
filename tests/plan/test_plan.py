from pathlib import Path

import pytest

from beets_manager.plan.component import Result, Spec, Status, Store
from beets_manager.plan.plan import Blocked, NotRun, Plan, judge
from beets_manager.releases.release import Release

SPECS = (
    Spec("malware", "1", Store.CHECKS, Result),
    Spec("transcode", "1", Store.CHECKS, Result, skippable=True),
    Spec("match", "1", Store.LOOKUPS, Result, ("malware",)),
    Spec("completeness", "1", Store.LOOKUPS, Result, ("match",), skippable=True),
)
PASS = Result(status=Status.PASSED)
FAIL = Result(status=Status.FAILED, reason="no")


def _plan(*states: Result | NotRun | Blocked) -> Plan:
    by_name = {spec.name: state for spec, state in zip(SPECS, states, strict=True)}
    return Plan(Release(Path("/r"), ()), SPECS, by_name, stale=False)


@pytest.mark.parametrize(
    ("states", "skip_check", "blocking", "overridden"),
    [
        ((PASS, PASS, PASS, PASS), False, (), ()),
        ((PASS, FAIL, PASS, FAIL), False, ("transcode", "completeness"), ()),
        ((PASS, FAIL, PASS, FAIL), True, (), ("transcode", "completeness")),
        (
            (FAIL, PASS, Blocked("malware"), Blocked("match")),
            True,
            ("malware", "match", "completeness"),
            (),
        ),
        ((PASS, PASS, FAIL, Blocked("match")), True, ("match", "completeness"), ()),
        ((PASS, NotRun(), PASS, PASS), True, ("transcode",), ()),
    ],
    ids=[
        "every-pass",
        "skippable-failures",
        "skip-check-overrides",
        "malware-not-skippable",
        "match-not-skippable",
        "not-run-not-skippable",
    ],
)
def test_judge(
    states: tuple[Result | NotRun | Blocked, ...],
    *,
    skip_check: bool,
    blocking: tuple[str, ...],
    overridden: tuple[str, ...],
) -> None:
    verdict = judge(_plan(*states), skip_check=skip_check)
    assert (verdict.accepted, verdict.blocking, verdict.overridden) == (
        not blocking,
        blocking,
        overridden,
    )
