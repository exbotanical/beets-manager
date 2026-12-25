import os
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from beets_manager.core.checks.checks import Severity
from beets_manager.core.checks.details import DamagedFrames
from beets_manager.core.plan.component import DamagedCache, Spec, Status, Store
from beets_manager.core.plan.components.checks import CheckResult, FileFinding
from beets_manager.core.plan.plan import Plan, judge, skip_none
from beets_manager.core.plan.plan import Skipped as Unplanned
from beets_manager.core.releases.release import Release
from beets_manager.interfaces.web.queue.entries import Entry
from beets_manager.interfaces.web.queue.views import field_values, release_view
from tests.fakes import FakeLibrary

if TYPE_CHECKING:
    from beets_manager.core.library.backend import FieldValue


def test_an_unplanned_release_reads_its_name_and_reason_as_cp1252(
    tmp_path: Path,
) -> None:
    unplanned = Unplanned(
        Path(os.fsdecode(b"/d/caf\xe9")), DamagedCache(Path(os.fsdecode(b"/c/\xe9")))
    )
    view = release_view(Entry(unplanned), FakeLibrary.of(tmp_path, []), {})
    assert (view.name, view.not_utf8, view.reason) == (
        "café",
        True,
        "its cache file /c/é cannot be read; delete it to plan the release again",
    )


def test_a_check_s_reason_reads_as_cp1252(tmp_path: Path) -> None:
    spec = Spec("decode", "1", Store.CHECKS, CheckResult, skippable=True)
    damaged = FileFinding(
        path=Path(os.fsdecode(b"\xe9.flac")),
        detail=DamagedFrames(count=51),
        severity=Severity.FAILURE,
        key="",
    )
    state = CheckResult(status=Status.FAILED, findings=(damaged,))
    plan = Plan(Release(Path("/d/r"), ()), (spec,), {"decode": state}, stale=False)
    view = release_view(
        Entry(judge(plan, skipping=skip_none)), FakeLibrary.of(tmp_path, []), {}
    )
    assert [(c.outcome, c.detail) for c in view.components] == [
        ("fail", "é.flac: 51 damaged frames")
    ]


@pytest.mark.parametrize(
    ("value", "values"),
    [
        (True, ["yes"]),
        (False, ["no"]),
        ((), []),
        (("Zeuhl", "Krautrock"), ["Zeuhl", "Krautrock"]),
        ("", []),
        (2, ["2"]),
        (0, ["0"]),
    ],
    ids=["true", "false", "empty-tuple", "tuple", "empty-text", "int", "zero"],
)
def test_a_library_field_s_values_are_its_text(
    value: FieldValue, values: list[str]
) -> None:
    assert field_values(value) == values
