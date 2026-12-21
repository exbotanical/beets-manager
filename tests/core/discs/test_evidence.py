from dataclasses import replace
from typing import TYPE_CHECKING

import pytest

from beets_manager.core.discs.crcs import TrackCrcs
from beets_manager.core.discs.databases import parse_accuraterip
from beets_manager.core.discs.evidence import (
    Evidence,
    accuraterip_evidence,
    ctdb_evidence,
)
from tests.core.discs import amos
from tests.core.discs.fakes import accuraterip_entry

if TYPE_CHECKING:
    from beets_manager.core.discs.databases import AccurateRipEntry

TOC = amos.CTDB_ENTRY.toc
TRACKS = (TrackCrcs(1, 11, 21), TrackCrcs(2, 12, 22))


def test_the_example_rip_has_one_accuraterip_submission_per_track() -> None:
    entries = parse_accuraterip(amos.DBAR)
    assert accuraterip_evidence(amos.TRACKS, entries) == Evidence(
        confirmed=False, detail="AccurateRip v2 16/16 tracks, confidence 1"
    )


def test_ctdb_confirms_the_example_rip_with_five_submissions() -> None:
    assert ctdb_evidence(TOC, amos.TRACKS, [amos.CTDB_ENTRY]) == Evidence(
        confirmed=True, detail="CTDB 6009623 confidence 5, 16/16 tracks"
    )


@pytest.mark.parametrize(
    ("entries", "expected"),
    [
        (None, Evidence(confirmed=False, detail="AccurateRip has no entry")),
        (
            [accuraterip_entry([11, 12], 2)],
            Evidence(confirmed=True, detail="AccurateRip v2 2/2 tracks, confidence 2"),
        ),
        (
            [accuraterip_entry([1, 2], 7)],
            Evidence(confirmed=True, detail="AccurateRip v1 2/2 tracks, confidence 7"),
        ),
        # Each track's highest confidence counts, of the entries of other pressings.
        (
            [accuraterip_entry([11, 99], 3), accuraterip_entry([11, 12], 2)],
            Evidence(confirmed=True, detail="AccurateRip v2 2/2 tracks, confidence 2"),
        ),
        (
            [accuraterip_entry([11, 99], 9)],
            Evidence(confirmed=False, detail="AccurateRip v2 1/2 tracks, confidence 9"),
        ),
        # A v1 CRC of one track and a v2 CRC of the other confirm no version.
        (
            [accuraterip_entry([1, 12], 4)],
            Evidence(confirmed=False, detail="AccurateRip v2 1/2 tracks, confidence 4"),
        ),
        (
            [accuraterip_entry([5, 6], 9)],
            Evidence(confirmed=False, detail="AccurateRip v2 0/2 tracks"),
        ),
    ],
    ids=["none", "v2", "v1", "pressings", "one-track", "mixed", "other-rip"],
)
def test_accuraterip_confirms_when_every_track_has_two_submissions(
    entries: list[AccurateRipEntry] | None, expected: Evidence
) -> None:
    assert accuraterip_evidence(TRACKS, entries) == expected


def test_a_zero_crc_matches_no_entry() -> None:
    tracks = (TrackCrcs(0, 0, 0),)
    entry = accuraterip_entry([0], 9)
    assert accuraterip_evidence(tracks, [entry]) == Evidence(
        confirmed=False, detail="AccurateRip v2 0/1 tracks"
    )


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"confidence": 1}, "CTDB 6009623 confidence 1, 16/16 tracks"),
        ({"crcs": (0, *amos.CTDB_CRCS[1:])}, "CTDB 6009623 confidence 5, 15/16 tracks"),
        ({"crcs": amos.CTDB_CRCS[1:]}, "CTDB 6009623 confidence 5, 0/16 tracks"),
        ({"toc": "0:6137:129518"}, "CTDB has no entry of this TOC"),
    ],
    ids=["one-submission", "one-track", "other-tracks", "other-toc"],
)
def test_ctdb_confirms_only_an_entry_of_the_toc_with_every_track(
    changes: dict[str, object], expected: str
) -> None:
    entry = replace(amos.CTDB_ENTRY, **changes)
    assert ctdb_evidence(TOC, amos.TRACKS, [entry]) == Evidence(
        confirmed=False, detail=expected
    )


def test_ctdb_names_the_entry_that_confirms_the_rip() -> None:
    weaker = replace(amos.CTDB_ENTRY, id="1", confidence=40, crcs=amos.CTDB_CRCS[1:])
    assert ctdb_evidence(TOC, amos.TRACKS, [weaker, amos.CTDB_ENTRY]) == Evidence(
        confirmed=True, detail="CTDB 6009623 confidence 5, 16/16 tracks"
    )


def test_ctdb_without_an_entry_confirms_nothing() -> None:
    assert ctdb_evidence(TOC, amos.TRACKS, None) == Evidence(
        confirmed=False, detail="CTDB has no entry of this TOC"
    )
