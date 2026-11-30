from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from beets_manager.actions import ActionRunner
from beets_manager.runtime.errors import ShareError
from beets_manager.sharing.links import LinkTree, link_name

if TYPE_CHECKING:
    from collections.abc import Mapping

NOTES = "notes.txt"


def _prepare(share: Path, existing: Mapping[str, str]) -> None:
    share.mkdir()
    _ = (share / NOTES).write_text("notes\n")
    for name, target in existing.items():
        link = share / name
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to(target)


def _state(share: Path) -> tuple[dict[str, str], list[str], list[str]]:
    links = {str(name): str(target) for name, target in LinkTree(share).links().items()}
    entries = [path for path in share.rglob("*") if not path.is_symlink()]
    files = sorted(str(p.relative_to(share)) for p in entries if p.is_file())
    folders = sorted(str(p.relative_to(share)) for p in entries if p.is_dir())
    return links, files, folders


@pytest.mark.parametrize(
    ("existing", "wanted", "expected", "folders"),
    [
        # A link to an album no longer wanted goes, with the folder it emptied.
        (
            {"Old Artist/Gone (1970)": "/lib/Old Artist/Gone (1970)"},
            {"The Godz/Contact High": "/lib/The Godz/Contact High"},
            {"The Godz/Contact High": "/lib/The Godz/Contact High"},
            ["The Godz"],
        ),
        # A link to a folder that beets has since renamed points at the new name.
        (
            {"The Godz/Contact High": "/lib/The Godz/Contact High (old name)"},
            {"The Godz/Contact High": "/lib/The Godz/Contact High"},
            {"The Godz/Contact High": "/lib/The Godz/Contact High"},
            ["The Godz"],
        ),
        # A folder that still holds a link stays.
        (
            {"A/B": "/lib/A/B", "A/C": "/lib/A/C"},
            {"A/C": "/lib/A/C"},
            {"A/C": "/lib/A/C"},
            ["A"],
        ),
        ({"A/B": "/lib/A/B"}, {}, {}, []),
    ],
)
def test_reconcile(
    tmp_path: Path,
    existing: Mapping[str, str],
    wanted: Mapping[str, str],
    expected: dict[str, str],
    folders: list[str],
) -> None:
    share = tmp_path / "share"
    _prepare(share, existing)
    actions = LinkTree(share).reconcile(
        {Path(name): Path(target) for name, target in wanted.items()}
    )
    _ = ActionRunner(dry_run=False, emit=lambda _: None).run(actions)
    assert _state(share) == (expected, [NOTES], folders)


@pytest.mark.parametrize(
    ("existing", "wanted", "expected"),
    [
        ({"Old/Gone": "/lib/Old/Gone"}, {}, ["- Old/Gone"]),
        ({}, {"New/Here": "/lib/New/Here"}, ["+ New/Here"]),
        # As soulseek_share prints a link whose target changed: removed, then added.
        (
            {"A/B": "/lib/A/B (old name)"},
            {"A/B": "/lib/A/B"},
            ["- A/B", "+ A/B"],
        ),
        ({"A/B": "/lib/A/B"}, {"A/B": "/lib/A/B"}, []),
    ],
)
def test_reconcile_prints_each_change(
    tmp_path: Path,
    existing: Mapping[str, str],
    wanted: Mapping[str, str],
    expected: list[str],
) -> None:
    share = tmp_path / "share"
    _prepare(share, existing)
    actions = LinkTree(share).reconcile(
        {Path(name): Path(target) for name, target in wanted.items()}
    )
    emitted: list[str] = []
    _ = ActionRunner(dry_run=True, emit=emitted.append).run(actions)
    assert emitted == expected


def test_reconcile_refuses_a_regular_file_at_a_link_name(tmp_path: Path) -> None:
    share = tmp_path / "share"
    _prepare(share, {})
    with pytest.raises(ShareError):
        _ = LinkTree(share).reconcile({Path(NOTES): Path("/lib/A/B")})


def test_links_of_an_absent_share_are_none(tmp_path: Path) -> None:
    assert LinkTree(tmp_path / "absent").links() == {}


@pytest.mark.parametrize(
    ("album", "expected"),
    [
        (
            "/lib/music_archive/Steve Reich/Drumming (1974)",
            "Steve Reich/Drumming (1974)",
        ),
        ("/lib/The Godz/Contact High (1966)", "The Godz/Contact High (1966)"),
        ("/lib/music_archive", "music_archive"),
        ("/lib/Artist/music_archive", "Artist/music_archive"),
    ],
)
def test_link_names(album: str, expected: str) -> None:
    assert link_name(Path(album), Path("/lib"), "music_archive") == Path(expected)


@pytest.mark.parametrize("album", ["/elsewhere/A/B", "/lib"])
def test_link_name_refuses_albums_outside_the_library(album: str) -> None:
    with pytest.raises(ShareError):
        _ = link_name(Path(album), Path("/lib"), "music_archive")
