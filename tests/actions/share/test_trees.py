from typing import TYPE_CHECKING

import pytest
from music_manager_runtime.actions import ActionRunner

from beets_manager.actions.share.links import link_name
from beets_manager.common.errors import ShareError
from beets_manager.core.config.model import LinkKind
from tests.actions.share.scenario import TRACK, Scenario

if TYPE_CHECKING:
    from pathlib import Path

NOTES = "notes.txt"


def _wanted(scenario: Scenario, *album_ids: int) -> dict[Path, Path]:
    return {
        link_name(scenario.album(i), scenario.library_dir): scenario.album(i)
        for i in album_ids
    }


def _apply(scenario: Scenario, *album_ids: int) -> int:
    actions = scenario.tree().reconcile(_wanted(scenario, *album_ids))
    return ActionRunner(dry_run=False, emit=lambda _: None).run(actions)


def _files(root: Path) -> list[str]:
    return sorted(str(p.relative_to(root)) for p in root.rglob("*") if p.is_file())


@pytest.mark.parametrize("kind", LinkKind)
def test_reconcile_shares_the_wanted_albums_and_removes_the_rest(
    tmp_path: Path, kind: LinkKind
) -> None:
    scenario = Scenario(tmp_path, kind)
    _ = _apply(scenario, 1, 2)
    _ = (scenario.share / NOTES).write_text("notes\n")
    _ = _apply(scenario, 3)
    # The folder that held only the removed albums goes; the regular file stays.
    top = sorted(path.name for path in scenario.share.iterdir())
    assert (scenario.shared(), top) == (
        ["The Godz/Contact High (1966)"],
        ["The Godz", NOTES],
    )


@pytest.mark.parametrize("kind", LinkKind)
def test_a_share_that_matches_needs_no_change(tmp_path: Path, kind: LinkKind) -> None:
    scenario = Scenario(tmp_path, kind)
    _ = _apply(scenario, 1, 2)
    tree = scenario.tree()
    wanted = _wanted(scenario, 1, 2)
    assert (tree.reconcile(wanted), tree.unshared(wanted)) == ([], ())


@pytest.mark.parametrize("kind", LinkKind)
def test_unshared_names_the_albums_not_yet_shared(
    tmp_path: Path, kind: LinkKind
) -> None:
    scenario = Scenario(tmp_path, kind)
    _ = _apply(scenario, 1)
    unshared = scenario.tree().unshared(_wanted(scenario, 1, 2, 5))
    assert unshared == (scenario.album(2), scenario.album(5))


@pytest.mark.parametrize("kind", LinkKind)
def test_an_absent_root_shares_nothing(tmp_path: Path, kind: LinkKind) -> None:
    scenario = Scenario(tmp_path, kind)
    tree = scenario.tree()
    assert (tree.unshared(_wanted(scenario, 1)), tree.reconcile({})) == (
        (scenario.album(1),),
        [],
    )


@pytest.mark.parametrize(
    ("kind", "occupied"),
    [
        (LinkKind.SYMLINK, "Nurse With Wound/Chance (1979)"),
        (LinkKind.HARDLINK, f"Nurse With Wound/Chance (1979)/{TRACK}"),
    ],
)
def test_reconcile_refuses_a_regular_file_at_a_wanted_path(
    tmp_path: Path, kind: LinkKind, occupied: str
) -> None:
    scenario = Scenario(tmp_path, kind)
    path = scenario.share / occupied
    path.parent.mkdir(parents=True)
    _ = path.write_bytes(b"audio")
    with pytest.raises(ShareError):
        _ = scenario.tree().reconcile(_wanted(scenario, 1))
    assert (_files(scenario.share), path.stat().st_nlink) == ([occupied], 1)
