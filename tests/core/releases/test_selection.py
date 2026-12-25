from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from music_manager_runtime.errors import UsageError
from music_manager_runtime.scan import PathPatterns

from beets_manager.core.releases.release import ReleaseScanner
from beets_manager.core.releases.selection import (
    HoldsReleases,
    InsideRelease,
    NoAudio,
    Rejection,
    ReleaseSelector,
    TooDeep,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

AUDIO = frozenset({"flac", "mp3"})


def _write(root: Path, *names: str) -> None:
    for name in names:
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        _ = (root / name).write_text(name)


@pytest.fixture
def downloads(tmp_path: Path) -> Path:
    root = tmp_path / "downloads"
    _write(
        root,
        "flat/01.flac",
        "flat/cover.jpg",
        "discs/CD1/01.flac",
        "discs/CD2/01.flac",
        "discs/scans/front.jpg",
        "deep/box/CD1/01.mp3",
        "mixed/01.flac",
        "mixed/extras/live/01.flac",
        "scans-only/front.jpg",
        "received/01.flac",
        "Bootleg Live/01.flac",
    )
    return root


def _select(
    root: Path,
    paths: Sequence[Path] = (),
    excludes: Sequence[str] = (),
    ignore: Sequence[str] = (),
) -> tuple[list[str], dict[str, Rejection]]:
    scanner = ReleaseScanner(PathPatterns(ignore), AUDIO)
    selection = ReleaseSelector(scanner).select(paths, excludes)
    return (
        [str(release.path.relative_to(root)) for release in selection.releases],
        {str(r.path.relative_to(root)): r.reason for r in selection.rejected},
    )


ALL = ["Bootleg Live", "discs", "flat", "received"]
REJECTED: dict[str, Rejection] = {
    "deep": HoldsReleases(),
    "mixed": TooDeep(),
    "scans-only": NoAudio(),
}


def test_a_folder_of_releases_selects_each_folder_directly_in_it(
    downloads: Path,
) -> None:
    assert _select(downloads, [downloads]) == (ALL, REJECTED)


def test_no_path_selects_the_releases_of_the_current_directory(
    downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(downloads)
    assert _select(downloads) == (ALL, REJECTED)


type Selected = tuple[list[str], dict[str, Rejection]]
PATHS: list[tuple[list[str], Selected]] = [
    (["flat"], (["flat"], {})),
    (["discs"], (["discs"], {})),
    (["discs/CD1"], (["discs/CD1"], {})),
    (["mixed"], ([], {"mixed": TooDeep()})),
    (["deep"], (["deep/box"], {})),
    (
        ["discs", "discs/CD1"],
        (["discs"], {"discs/CD1": InsideRelease(Path("discs"))}),
    ),
    (["f*", "*ed"], (["flat", "received"], {"mixed": TooDeep()})),
]


@pytest.mark.parametrize(
    ("names", "expected"),
    PATHS,
    ids=[
        "flat-release",
        "disc-folders",
        "disc-alone",
        "audio-too-deep",
        "folder-of-a-release",
        "nested",
        "globs",
    ],
)
def test_a_path_that_is_a_release_is_that_release(
    downloads: Path,
    names: list[str],
    expected: Selected,
) -> None:
    releases, rejected = expected
    formatted = {
        key: InsideRelease(downloads / reason.outer)
        if isinstance(reason, InsideRelease)
        else reason
        for key, reason in rejected.items()
    }
    paths = [downloads / name for name in names]
    assert _select(downloads, paths) == (releases, formatted)


@pytest.mark.parametrize(
    ("excludes", "ignore", "expected"),
    [
        (["Bootleg*"], [], ["discs", "flat", "received"]),
        (["*/received"], [], ["Bootleg Live", "discs", "flat"]),
        ([], ["*/received"], ["Bootleg Live", "discs", "flat"]),
        (["flat"], ["*/received"], ["Bootleg Live", "discs"]),
    ],
    ids=["exclude-by-name", "exclude-by-path", "config-ignore", "both"],
)
def test_excludes_and_the_ignored_paths_leave_folders_out(
    downloads: Path, excludes: list[str], ignore: list[str], expected: list[str]
) -> None:
    releases, _ = _select(downloads, [downloads], excludes, ignore)
    assert releases == expected


@pytest.mark.parametrize("name", ["missing", "missing*", "flat/01.flac"])
def test_a_path_that_names_no_folder_is_a_usage_error(
    downloads: Path, name: str
) -> None:
    with pytest.raises(UsageError):
        _ = _select(downloads, [downloads / name])


def test_a_release_lists_every_file_under_it(downloads: Path) -> None:
    scanner = ReleaseScanner(PathPatterns(()), AUDIO)
    (release,) = ReleaseSelector(scanner).select([downloads / "discs"], ()).releases
    assert [str(f.path.relative_to(release.path)) for f in release.files] == [
        "CD1/01.flac",
        "CD2/01.flac",
        "scans/front.jpg",
    ]
