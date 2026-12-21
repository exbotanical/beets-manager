from pathlib import PurePosixPath

import pytest

from beets_manager.adapters.device.listing import FileState, Listing
from beets_manager.adapters.device.mirror import MirrorPlan, plan_mirror
from beets_manager.common.errors import DeviceError

P = PurePosixPath
SONG = P("A/B/01.flac")
STATE = FileState(100, 1_700_000_000.75)


def _listing(files: dict[str, FileState], folders: tuple[str, ...]) -> Listing:
    return Listing(
        {P(name): state for name, state in files.items()}, frozenset(map(P, folders))
    )


@pytest.mark.parametrize(
    ("local", "device", "expected"),
    [
        (
            _listing({str(SONG): STATE}, ("A", "A/B")),
            _listing({str(SONG): FileState(100, 1_700_000_000.0)}, ("A", "A/B")),
            MirrorPlan((), (), ()),
        ),
        (
            _listing({str(SONG): STATE}, ("A", "A/B")),
            _listing({str(SONG): FileState(100, 1_700_000_001.75)}, ("A", "A/B")),
            MirrorPlan((), (), (SONG,)),
        ),
        (
            _listing({str(SONG): STATE}, ("A", "A/B")),
            _listing({str(SONG): FileState(99, STATE.modified)}, ("A", "A/B")),
            MirrorPlan((), (), (SONG,)),
        ),
        (
            _listing({str(SONG): STATE}, ("A", "A/B")),
            _listing({}, ()),
            MirrorPlan((), (), (SONG,)),
        ),
        (
            _listing({}, ()),
            _listing(
                {
                    str(SONG): STATE,
                    "A/B/.syncthing.01.flac.tmp": STATE,
                    "C/x.flac": STATE,
                },
                ("A", "A/B", "C"),
            ),
            MirrorPlan(
                (P("A/B/.syncthing.01.flac.tmp"), SONG, P("C/x.flac")),
                (P("A/B"), P("A"), P("C")),
                (),
            ),
        ),
        (
            _listing({"a/B/01.flac": STATE}, ("a", "a/B")),
            _listing({str(SONG): STATE}, ("A", "A/B")),
            MirrorPlan((SONG,), (P("A/B"), P("A")), (P("a/B/01.flac"),)),
        ),
    ],
    ids=[
        "same size, under a second apart",
        "a second apart",
        "other size",
        "missing",
        "extra files and folders, deepest folders first",
        "case-only rename",
    ],
)
def test_plan_mirror(local: Listing, device: Listing, expected: MirrorPlan) -> None:
    assert plan_mirror(local, device) == expected


@pytest.mark.parametrize(
    "local",
    [
        _listing({"A/x.flac": STATE, "a/y.flac": STATE}, ("A", "a")),
        _listing({"A/x.flac": STATE, "A/X.flac": STATE}, ("A",)),
    ],
    ids=["folders", "files"],
)
def test_plan_mirror_refuses_paths_that_differ_only_in_case(local: Listing) -> None:
    with pytest.raises(DeviceError):
        _ = plan_mirror(local, _listing({}, ()))
