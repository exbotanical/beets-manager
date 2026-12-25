from pathlib import Path

import pytest

from beets_manager.core.plan.component import Result, Spec, Status, Store
from beets_manager.core.plan.plan import (
    Blocked,
    NotAccepted,
    NotRun,
    Plan,
    Skipping,
    Stopper,
    judge,
    not_accepted,
    skip_all,
    skip_none,
)
from beets_manager.core.releases.release import Release

SPECS = (
    Spec("malware", "1", Store.CHECKS, Result),
    Spec("transcode", "1", Store.CHECKS, Result, skippable=True),
    Spec("match", "1", Store.LOOKUPS, Result, ("malware",)),
    Spec("completeness", "1", Store.LOOKUPS, Result, ("match",), skippable=True),
)
PASS = Result(status=Status.PASSED)
FAIL = Result(status=Status.FAILED)


def _plan(*states: Result | NotRun | Blocked) -> Plan:
    by_name = {spec.name: state for spec, state in zip(SPECS, states, strict=True)}
    return Plan(Release(Path("/r"), ()), SPECS, by_name, stale=False)


@pytest.mark.parametrize(
    ("states", "skipping", "blocking", "overridden"),
    [
        ((PASS, PASS, PASS, PASS), skip_none, (), ()),
        ((PASS, FAIL, PASS, FAIL), skip_none, ("transcode", "completeness"), ()),
        ((PASS, FAIL, PASS, FAIL), skip_all, (), ("transcode", "completeness")),
        (
            (FAIL, PASS, Blocked("malware"), Blocked("match")),
            skip_all,
            ("malware", "match", "completeness"),
            (),
        ),
        ((PASS, PASS, FAIL, Blocked("match")), skip_all, ("match", "completeness"), ()),
        ((PASS, NotRun(), PASS, PASS), skip_all, ("transcode",), ()),
        (
            (PASS, FAIL, PASS, FAIL),
            {"transcode"}.__contains__,
            ("completeness",),
            ("transcode",),
        ),
    ],
    ids=[
        "every-pass",
        "skippable-failures",
        "skip-check-overrides",
        "malware-not-skippable",
        "match-not-skippable",
        "not-run-not-skippable",
        "per-name",
    ],
)
def test_judge(
    states: tuple[Result | NotRun | Blocked, ...],
    skipping: Skipping,
    blocking: tuple[str, ...],
    overridden: tuple[str, ...],
) -> None:
    verdict = judge(_plan(*states), skipping=skipping)
    assert (verdict.accepted, verdict.blocking, verdict.overridden) == (
        not blocking,
        blocking,
        overridden,
    )


@pytest.mark.parametrize(
    ("states", "stoppers"),
    [
        ((PASS, PASS, PASS, PASS), ()),
        (
            (FAIL, NotRun(), Blocked("malware"), Blocked("match")),
            (Stopper("malware", failed=True), Stopper("transcode", failed=False)),
        ),
        ((PASS, PASS, FAIL, Blocked("match")), (Stopper("match", failed=True),)),
        (
            (PASS, PASS, PASS, NotRun()),
            (Stopper("completeness", failed=False),),
        ),
    ],
    ids=["accepted", "blocked-left-out", "failed", "not-run"],
)
def test_not_accepted_names_each_component_that_stops_the_import(
    states: tuple[Result | NotRun | Blocked, ...], stoppers: tuple[Stopper, ...]
) -> None:
    verdict = judge(_plan(*states), skipping=skip_none)
    assert not_accepted(verdict) == NotAccepted(stoppers)
