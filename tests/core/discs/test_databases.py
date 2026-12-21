import pytest

from beets_manager.core.discs.databases import (
    AccurateRipTrack,
    DiscDatabaseError,
    accuraterip_path,
    ctdb_toc,
    parse_accuraterip,
)
from beets_manager.core.discs.toc import Toc
from tests.core.discs import amos


def test_the_disc_ids_name_the_dbar_file_of_the_toc() -> None:
    assert accuraterip_path(amos.TOC) == amos.ACCURATERIP_PATH


@pytest.mark.parametrize(
    ("toc", "path"),
    [
        # A first track after sector 0 counts its start in every disc ID.
        (Toc((32, 18000), 30000), "0/a/b/dBAR-002-0000bba0-0001ec50-0a019002.bin"),
        (Toc((0,), 75), "b/4/0/dBAR-001-0000004b-00000097-02000101.bin"),
    ],
    ids=["offset-first-track", "one-track"],
)
def test_the_disc_ids_follow_cuetools(toc: Toc, path: str) -> None:
    assert accuraterip_path(toc) == path


def test_ctdb_writes_the_starts_and_the_leadout() -> None:
    assert ctdb_toc(Toc((0, 6137), 11020)) == "0:6137:11020"


def test_a_dbar_file_lists_the_confidence_and_crc_of_each_track() -> None:
    (entry,) = parse_accuraterip(amos.DBAR)
    expected = tuple(AccurateRipTrack(1, crc) for crc in amos.ACCURATERIP_V2)
    assert entry == expected


def test_a_dbar_file_of_two_entries_lists_both() -> None:
    header = bytes([1]) + bytes(12)
    first = header + bytes([3]) + (7).to_bytes(4, "little") + bytes(4)
    second = header + bytes([2]) + (9).to_bytes(4, "little") + bytes(4)
    assert parse_accuraterip(first + second) == (
        (AccurateRipTrack(3, 7),),
        (AccurateRipTrack(2, 9),),
    )


@pytest.mark.parametrize("length", [1, 12, 13, 156])
def test_a_truncated_dbar_file_is_an_error(length: int) -> None:
    with pytest.raises(DiscDatabaseError):
        _ = parse_accuraterip(amos.DBAR[:length])
