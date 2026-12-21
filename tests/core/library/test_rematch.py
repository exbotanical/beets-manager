from pathlib import Path

import pytest

from beets_manager.core.library.rematch import listing_change

ONE, TWO = Path("1.flac"), Path("2.flac")


@pytest.mark.parametrize(
    ("after", "unmatched_files", "unmatched_tracks", "changed"),
    [
        ((ONE, TWO), 0, 0, False),
        ((TWO, ONE), 0, 0, True),
        ((ONE,), 1, 0, True),
        ((ONE, TWO), 0, 1, True),
    ],
    ids=["same-order", "reordered", "file-without-track", "track-without-file"],
)
def test_a_listing_changes_when_a_file_or_track_is_unmatched_or_the_order_differs(
    after: tuple[Path, ...],
    unmatched_files: int,
    unmatched_tracks: int,
    *,
    changed: bool,
) -> None:
    change = listing_change(
        (ONE, TWO),
        after,
        unmatched_files=unmatched_files,
        unmatched_tracks=unmatched_tracks,
    )
    assert (change is not None) is changed
