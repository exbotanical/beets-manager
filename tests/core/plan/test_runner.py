import signal
from typing import TYPE_CHECKING

import pytest
from music_manager_runtime.signals import ShutdownController

from beets_manager.core.plan.component import (
    ChangedWhileChecked,
    DamagedCache,
    Gone,
    Loss,
    Store,
)
from beets_manager.core.plan.plan import Blocked, NotRun, Plan, Skipped
from beets_manager.core.plan.runner import ComponentRunner
from beets_manager.core.plan.store import ResultStore
from tests.core.plan.fakes import Counting, RunResult, release

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence
    from pathlib import Path

    from beets_manager.core.plan.component import Component
    from beets_manager.core.plan.plan import State
    from beets_manager.core.releases.release import Release

type Shown = dict[str, dict[str, str] | Loss]


def _runner(
    tmp_path: Path,
    components: Sequence[Component],
    shutdown: ShutdownController | None = None,
) -> ComponentRunner:
    stores = {
        Store.CHECKS: ResultStore(tmp_path / "cache/checks"),
        Store.LOOKUPS: ResultStore(tmp_path / "cache/lookups"),
    }
    return ComponentRunner(
        components, stores, shutdown or ShutdownController(list[str]().append)
    )


def _chain(run_name: str = "first") -> list[Counting]:
    return [
        Counting("check", run_name=run_name),
        Counting("match", ("check",), store=Store.LOOKUPS, run_name=run_name),
        Counting("completeness", ("match",), store=Store.LOOKUPS, run_name=run_name),
    ]


def _shown(state: State) -> str:
    match state:
        case Blocked(by=by):
            return f"blocked by {by}"
        case NotRun():
            return "not run"
        case RunResult(status=status, run=run):
            return f"{status.value} {run}"
        case _:
            raise TypeError(state)


def _states(planned: Iterable[Plan | Skipped]) -> Shown:
    shown: Shown = {}
    for outcome in planned:
        if isinstance(outcome, Skipped):
            shown[outcome.path.name] = outcome.reason
        else:
            states = outcome.states.items()
            shown[outcome.release.path.name] = {n: _shown(s) for n, s in states}
    return shown


def _run(
    runner: ComponentRunner, releases: Sequence[Release], rerun: Sequence[str] = ()
) -> Shown:
    return _states(runner.run(releases, rerun))


def _all(text: str) -> dict[str, str]:
    return dict.fromkeys(("check", "match", "completeness"), text)


def test_each_component_runs_after_its_dependencies(tmp_path: Path) -> None:
    runner = _runner(tmp_path, list(reversed(_chain())))
    assert [spec.name for spec in runner.specs] == ["check", "match", "completeness"]


@pytest.mark.parametrize(
    "components",
    [
        [Counting("match", ("check",))],
        [Counting("a", ("b",)), Counting("b", ("a",))],
    ],
    ids=["missing", "cycle"],
)
def test_a_missing_or_circular_dependency_is_an_error(
    tmp_path: Path, components: list[Component]
) -> None:
    with pytest.raises(ValueError, match=r"."):
        _ = _runner(tmp_path, components)


def test_a_component_whose_dependency_fails_is_blocked_by_it(tmp_path: Path) -> None:
    check, match, completeness = _chain()
    check.fails = frozenset({"bad"})
    runner = _runner(tmp_path, [check, match, completeness])
    good = release(tmp_path / "good")
    bad = release(tmp_path / "bad")
    assert _run(runner, [good, bad]) == {
        "good": _all("pass first"),
        "bad": {
            "check": "fail first",
            "match": "blocked by check",
            "completeness": "blocked by match",
        },
    }


def test_a_fresh_cached_result_is_not_computed_again(tmp_path: Path) -> None:
    one = release(tmp_path / "one")
    _ = _run(_runner(tmp_path, _chain()), [one])
    assert _run(_runner(tmp_path, _chain("second")), [one]) == {
        "one": _all("pass first")
    }


def test_changed_files_make_every_result_stale(tmp_path: Path) -> None:
    _ = _run(_runner(tmp_path, _chain()), [release(tmp_path / "one")])
    changed = release(tmp_path / "one", "01.flac", "02.flac")
    assert _run(_runner(tmp_path, _chain("second")), [changed]) == {
        "one": _all("pass second")
    }


@pytest.mark.parametrize(
    ("changed", "expected"),
    [
        # A new result of match is new input to completeness.
        ("match", ("pass first", "pass second", "pass second")),
        ("completeness", ("pass first", "pass first", "pass second")),
    ],
)
def test_a_new_version_reruns_the_component_and_the_dependents_it_changes(
    tmp_path: Path, changed: str, expected: tuple[str, str, str]
) -> None:
    one = release(tmp_path / "one")
    _ = _run(_runner(tmp_path, _chain()), [one])
    components = _chain()
    for component in components:
        if component.name == changed:
            component.version = "2"
            component.run_name = "second"
        elif component.name == "completeness":
            component.run_name = "second"
    names = ("check", "match", "completeness")
    assert _run(_runner(tmp_path, components), [one]) == {
        "one": dict(zip(names, expected, strict=True))
    }


def test_rerun_computes_a_component_again_despite_a_fresh_result(
    tmp_path: Path,
) -> None:
    one = release(tmp_path / "one")
    _ = _run(_runner(tmp_path, _chain()), [one])
    assert _run(_runner(tmp_path, _chain("second")), [one], ["match"]) == {
        "one": {
            "check": "pass first",
            "match": "pass second",
            "completeness": "pass second",
        }
    }


@pytest.mark.parametrize(
    ("names", "expected"),
    [
        ([], {"check", "match", "completeness", "notes"}),
        (["check"], {"check", "match", "completeness"}),
        (["match"], {"match", "completeness"}),
        (["notes"], {"notes"}),
        (["completeness", "notes"], {"completeness", "notes"}),
    ],
    ids=["none-names-all", "root", "middle", "leaf", "two"],
)
def test_with_dependents_adds_each_component_that_depends_at_any_depth(
    tmp_path: Path, names: list[str], expected: set[str]
) -> None:
    runner = _runner(tmp_path, [*_chain(), Counting("notes")])
    assert runner.with_dependents(names) == expected


def test_a_result_that_is_not_durable_is_computed_again(tmp_path: Path) -> None:
    one = release(tmp_path / "one")
    first = _chain()
    first[1].durable = False
    _ = _run(_runner(tmp_path, first), [one])
    assert _run(_runner(tmp_path, _chain("second")), [one]) == {
        "one": {
            "check": "pass first",
            "match": "pass second",
            "completeness": "pass second",
        }
    }


def test_a_release_that_vanishes_or_is_lost_is_skipped_alone(tmp_path: Path) -> None:
    gone = release(tmp_path / "gone")
    lost = release(tmp_path / "lost")
    kept = release(tmp_path / "kept")
    check, match, completeness = _chain()
    check.lost = {"lost": ChangedWhileChecked()}

    def remove_gone(current: Release) -> None:
        if current.path == gone.path:
            for scanned in current.files:
                scanned.path.unlink()
            current.path.rmdir()

    match.meanwhile = remove_gone
    runner = _runner(tmp_path, [check, match, completeness])
    assert _run(runner, [gone, lost, kept]) == {
        "lost": ChangedWhileChecked(),
        "gone": Gone(),
        "kept": _all("pass first"),
    }


@pytest.mark.parametrize("damaged", [b"{", b'{"schema_version": 1}'])
def test_a_damaged_cache_file_skips_only_its_release(
    tmp_path: Path, damaged: bytes
) -> None:
    one = release(tmp_path / "one")
    two = release(tmp_path / "two")
    file = ResultStore(tmp_path / "cache/lookups").path(one.path)
    file.parent.mkdir(parents=True)
    _ = file.write_bytes(damaged)
    planned = _run(_runner(tmp_path, _chain()), [one, two])
    assert planned == {"one": DamagedCache(file), "two": _all("pass first")}


def test_a_cached_result_that_no_longer_validates_is_damaged(tmp_path: Path) -> None:
    one = release(tmp_path / "one")
    _ = _run(_runner(tmp_path, _chain()), [one])
    file = ResultStore(tmp_path / "cache/checks").path(one.path)
    _ = file.write_text(file.read_text().replace('"pass"', '"maybe"'))
    planned = _run(_runner(tmp_path, _chain()), [one])
    assert planned["one"] == DamagedCache(file)


def test_a_cache_file_of_another_schema_reads_as_empty(tmp_path: Path) -> None:
    one = release(tmp_path / "one")
    file = ResultStore(tmp_path / "cache/checks").path(one.path)
    file.parent.mkdir(parents=True)
    _ = file.write_text('{"schema_version": 0, "plan_id": "old"}')
    assert _run(_runner(tmp_path, _chain()), [one]) == {"one": _all("pass first")}


def _stale(runner: ComponentRunner, one: Release) -> list[object]:
    return [
        (p.stale, _states([p])) if isinstance(p, Plan) else p.reason
        for p in runner.plans([one])
    ]


def test_plans_run_nothing_and_tell_a_stale_plan(tmp_path: Path) -> None:
    one = release(tmp_path / "one")
    runner = _runner(tmp_path, _chain())
    unplanned = {
        "one": {
            "check": "not run",
            "match": "blocked by check",
            "completeness": "blocked by match",
        }
    }
    before = _stale(runner, one)
    _ = _run(runner, [one])
    after = _stale(runner, one)
    stale = _stale(runner, release(tmp_path / "one", "01.flac", "02.flac"))
    assert (before, after, stale) == (
        [(False, unplanned)],
        [(False, {"one": _all("pass first")})],
        [(True, unplanned)],
    )


def test_a_signal_leaves_every_component_after_it_not_run(tmp_path: Path) -> None:
    shutdown = ShutdownController(list[str]().append)
    first = release(tmp_path / "first")
    second = release(tmp_path / "second")
    check, match, completeness = _chain()

    def interrupt(current: Release) -> None:
        if current.path == first.path:
            shutdown.receive(signal.SIGINT)

    match.meanwhile = interrupt
    runner = _runner(tmp_path, [check, match, completeness], shutdown)
    assert _run(runner, [first, second]) == {
        "first": {
            "check": "pass first",
            "match": "pass first",
            "completeness": "not run",
        },
        # Each release streams through the components, so none judged this one.
        "second": {
            "check": "not run",
            "match": "blocked by check",
            "completeness": "blocked by match",
        },
    }
