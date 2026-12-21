import os
import shutil
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from music_manager_runtime.actions import ActionRunner
from pydantic import TypeAdapter

from beets_manager.actions.share.hardlinks import HardlinkTree
from beets_manager.actions.share.links import link_name
from beets_manager.actions.share.record import LinkRecord
from beets_manager.common.errors import ShareError
from beets_manager.core.config.model import LinkKind
from tests.actions.share.scenario import TRACK, Scenario

if TYPE_CHECKING:
    from collections.abc import Callable

    from beets_manager.actions.share.links import LinkTree

CHANCE = f"Nurse With Wound/Chance (1979)/{TRACK}"
LIVE = f"Nurse With Wound/Live (1984)/{TRACK}"


def _scenario(tmp_path: Path) -> Scenario:
    return Scenario(tmp_path, LinkKind.HARDLINK)


def _wanted(scenario: Scenario, *album_ids: int) -> dict[Path, Path]:
    return {
        link_name(scenario.album(i), scenario.library_dir): scenario.album(i)
        for i in album_ids
    }


def _apply(scenario: Scenario, *album_ids: int) -> list[str]:
    return _sync(scenario.tree(), _wanted(scenario, *album_ids))


def _sync(tree: LinkTree, wanted: dict[Path, Path]) -> list[str]:
    emitted: list[str] = []
    actions = tree.reconcile(wanted)
    _ = ActionRunner(dry_run=False, emit=emitted.append, echo=True).run(actions)
    return emitted


def _tree(scenario: Scenario, device: Callable[[Path], int]) -> HardlinkTree:
    return HardlinkTree(
        scenario.share, scenario.library_dir, LinkRecord(scenario.record), device
    )


def _files(root: Path) -> list[str]:
    return sorted(str(p.relative_to(root)) for p in root.rglob("*") if p.is_file())


def _recorded(scenario: Scenario) -> dict[str, bool]:
    """Map each recorded path to whether the share file there is the recorded one."""
    return {
        str(name): (scenario.share / name).exists()
        and (scenario.share / name).stat().st_ino == inode
        for name, inode in LinkRecord(scenario.record).links().items()
    }


def _replace(path: Path, data: bytes) -> None:
    """Write ``data`` to a new file that takes the place of ``path``."""
    new = path.with_name(f".{path.name}.new")
    _ = new.write_bytes(data)
    _ = new.replace(path)


def test_each_link_is_the_library_file_and_is_recorded(tmp_path: Path) -> None:
    scenario = _scenario(tmp_path)
    _ = _apply(scenario, 1)
    link = (scenario.share / CHANCE).stat()
    file = (scenario.library_dir / CHANCE).stat()
    record = TypeAdapter(dict[str, object]).validate_json(scenario.record.read_text())
    assert (os.path.samestat(link, file), link.st_nlink, record) == (
        True,
        2,
        {"links": {CHANCE: file.st_ino}},
    )


def test_links_stay_managed_when_the_device_number_changes(tmp_path: Path) -> None:
    scenario = _scenario(tmp_path)
    wanted = _wanted(scenario, 1, 2)
    _ = _sync(_tree(scenario, lambda _: 32), wanted)
    tree = _tree(scenario, lambda _: 49)
    assert (tree.unshared(wanted), _sync(tree, wanted), _recorded(scenario)) == (
        (),
        [],
        {CHANCE: True, LIVE: True},
    )


def test_every_regular_file_of_nested_folders_is_linked(tmp_path: Path) -> None:
    scenario = _scenario(tmp_path)
    album = scenario.album(5)
    (album / "CD2").mkdir()
    _ = (album / "CD2/01.flac").write_bytes(b"audio")
    _ = (album / "cover.jpg").write_bytes(b"image")
    (album / "elsewhere.flac").symlink_to(album / TRACK)
    names = ("01.flac", "CD2/01.flac", "cover.jpg")
    emitted = _apply(scenario, 5)
    assert (emitted, _files(scenario.share / "Steve Reich")) == (
        [f"+ Steve Reich/Drumming (1974)/{name}" for name in names],
        [f"Drumming (1974)/{name}" for name in names],
    )


def test_tags_written_in_place_keep_the_link(tmp_path: Path) -> None:
    scenario = _scenario(tmp_path)
    _ = _apply(scenario, 1)
    with (scenario.library_dir / CHANCE).open("r+b") as file:
        _ = file.write(b"AUDIO")
    assert (_apply(scenario, 1), (scenario.share / CHANCE).read_bytes()) == (
        [],
        b"AUDIO",
    )


def test_a_replaced_library_file_is_linked_again(tmp_path: Path) -> None:
    scenario = _scenario(tmp_path)
    _ = _apply(scenario, 1)
    _replace(scenario.library_dir / CHANCE, b"retagged")
    emitted = _apply(scenario, 1)
    assert (
        emitted,
        (scenario.share / CHANCE).read_bytes(),
        _recorded(scenario),
    ) == ([f"- {CHANCE}", f"+ {CHANCE}"], b"retagged", {CHANCE: True})


def test_an_album_deleted_from_the_library_loses_its_links(tmp_path: Path) -> None:
    scenario = _scenario(tmp_path)
    _ = _apply(scenario, 1, 2)
    shutil.rmtree(scenario.album(1))
    emitted = _apply(scenario, 2)
    assert (emitted, _files(scenario.share), _recorded(scenario)) == (
        [f"- {CHANCE}"],
        [LIVE],
        {LIVE: True},
    )


def test_removing_an_album_keeps_the_files_the_tree_does_not_manage(
    tmp_path: Path,
) -> None:
    scenario = _scenario(tmp_path)
    _ = _apply(scenario, 1, 2)
    unmanaged = [
        "Nurse With Wound/Chance (1979)/notes.txt",
        "Other/Folder/notes.txt",
    ]
    for name in unmanaged:
        (scenario.share / name).parent.mkdir(parents=True, exist_ok=True)
        _ = (scenario.share / name).write_text("notes\n")
    emitted = _apply(scenario)
    assert (emitted, _files(scenario.share), _recorded(scenario)) == (
        [f"- {CHANCE}", f"- {LIVE}"],
        unmanaged,
        {},
    )


def test_removing_the_last_album_removes_the_folders_it_emptied(
    tmp_path: Path,
) -> None:
    scenario = _scenario(tmp_path)
    album = scenario.album(5)
    (album / "CD2").mkdir()
    _ = (album / "CD2/01.flac").write_bytes(b"audio")
    _ = _apply(scenario, 5)
    (scenario.share / "Empty").mkdir()
    _ = _apply(scenario)
    assert sorted(p.name for p in scenario.share.iterdir()) == ["Empty"]


@pytest.mark.parametrize(
    "linked",
    [False, True],
    ids=["copy", "hard-link-of-the-library-file"],
)
def test_an_unrecorded_file_at_a_wanted_path_is_left_as_it_is(
    tmp_path: Path, *, linked: bool
) -> None:
    scenario = _scenario(tmp_path)
    file = scenario.share / CHANCE
    file.parent.mkdir(parents=True)
    library_file = scenario.library_dir / CHANCE
    if linked:
        file.hardlink_to(library_file)
    else:
        _ = file.write_bytes(library_file.read_bytes())
    before = file.stat()
    with pytest.raises(ShareError):
        _ = scenario.tree().reconcile(_wanted(scenario, 1))
    assert (_apply(scenario), os.path.samestat(file.stat(), before)) == ([], True)


def test_a_recorded_link_that_a_file_replaced_is_left_as_it_is(
    tmp_path: Path,
) -> None:
    scenario = _scenario(tmp_path)
    _ = _apply(scenario, 1)
    _replace(scenario.share / CHANCE, b"another file")
    with pytest.raises(ShareError):
        _ = scenario.tree().reconcile(_wanted(scenario, 1))
    unwanted = _apply(scenario)
    assert (unwanted, (scenario.share / CHANCE).read_bytes()) == (
        [],
        b"another file",
    )


def test_a_listed_file_on_another_file_system_is_left_as_it_is(
    tmp_path: Path,
) -> None:
    scenario = _scenario(tmp_path)
    _ = _apply(scenario, 1)
    link = scenario.share / CHANCE
    tree = _tree(scenario, lambda path: 2 if path == link else 1)
    with pytest.raises(ShareError):
        _ = tree.reconcile(_wanted(scenario, 1))
    assert (_sync(tree, {}), link.read_bytes(), _recorded(scenario)) == (
        [],
        b"audio",
        {CHANCE: True},
    )


@pytest.mark.parametrize(
    "target",
    [Path("lib", CHANCE), Path("absent")],
    ids=["symlink-to-the-library-file", "dangling-symlink"],
)
def test_a_listed_symlink_is_left_as_it_is(tmp_path: Path, target: Path) -> None:
    scenario = _scenario(tmp_path)
    link = scenario.share / CHANCE
    link.parent.mkdir(parents=True)
    link.symlink_to(tmp_path / target)
    LinkRecord(scenario.record).put(Path(CHANCE), link.lstat().st_ino)
    with pytest.raises(ShareError):
        _ = scenario.tree().reconcile(_wanted(scenario, 1))
    assert (_apply(scenario), link.is_symlink()) == ([], True)


@pytest.mark.parametrize(
    ("wanted", "expected"),
    [
        # An interruption after the record lists a link and before it is made:
        # the next sync makes it.
        ((1,), ([f"+ {CHANCE}"], {CHANCE: True})),
        # The same, or an interruption after a link is removed and before the
        # record forgets it: the next sync forgets it.
        ((), ([f"- {CHANCE} (already gone)"], dict[str, bool]())),
    ],
    ids=["still-wanted", "no-longer-wanted"],
)
def test_a_recorded_link_that_does_not_exist_is_settled(
    tmp_path: Path,
    wanted: tuple[int, ...],
    expected: tuple[list[str], dict[str, bool]],
) -> None:
    scenario = _scenario(tmp_path)
    _ = _apply(scenario, 1)
    (scenario.share / CHANCE).unlink()
    emitted = _apply(scenario, *wanted)
    assert (emitted, _recorded(scenario)) == expected


def test_a_file_that_appears_before_its_link_stays_unmanaged(
    tmp_path: Path,
) -> None:
    scenario = _scenario(tmp_path)
    actions = scenario.tree().reconcile(_wanted(scenario, 1))
    file = scenario.share / CHANCE
    file.parent.mkdir(parents=True)
    _ = file.write_bytes(b"another file")
    with pytest.raises(FileExistsError):
        _ = ActionRunner(dry_run=False, emit=lambda _: None).run(actions)
    with pytest.raises(ShareError):
        _ = scenario.tree().reconcile(_wanted(scenario, 1))
    assert (file.read_bytes(), _recorded(scenario)) == (
        b"another file",
        {CHANCE: False},
    )


def test_a_dry_run_leaves_the_record_as_it_is(tmp_path: Path) -> None:
    scenario = _scenario(tmp_path)
    actions = scenario.tree().reconcile(_wanted(scenario, 1))
    _ = ActionRunner(dry_run=True, emit=lambda _: None).run(actions)
    assert scenario.record.exists() is False


@pytest.mark.parametrize(
    "text", ["{", '{"links": {"a": [1]}}', '{"links": {"a": [1, 2]}}', "[]"]
)
def test_an_unreadable_record_is_a_share_error(tmp_path: Path, text: str) -> None:
    scenario = _scenario(tmp_path)
    _ = scenario.record.write_text(text)
    with pytest.raises(ShareError):
        _ = scenario.tree().reconcile({})


@pytest.mark.parametrize("root", ["share", "share/absent/below"])
def test_a_root_on_another_file_system_is_refused(tmp_path: Path, root: str) -> None:
    scenario = _scenario(tmp_path)
    library = scenario.library_dir
    scenario.share.mkdir()
    tree = HardlinkTree(
        tmp_path / root,
        library,
        LinkRecord(scenario.record),
        device=lambda path: 1 if path.is_relative_to(library) else 2,
    )
    wanted = _wanted(scenario, 1)
    with pytest.raises(ShareError):
        _ = tree.unshared(wanted)
    with pytest.raises(ShareError):
        _ = tree.reconcile(wanted)
    assert _files(scenario.share) == []
