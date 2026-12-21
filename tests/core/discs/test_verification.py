from pathlib import Path

import pytest

from beets_manager.core.discs.databases import accuraterip_path, ctdb_toc
from beets_manager.core.discs.verification import DiscCheck, DiscVerifier, Verified
from tests.core.discs.fakes import (
    CONFIRMING_CTDB,
    CONFIRMING_DETAIL,
    RIP_TOC,
    RIP_TRACKS,
    RIP_V2,
    FakeDecoder,
    FakeDiscDatabases,
    accuraterip_entry,
)
from tests.core.plan.fakes import release

AUDIO = frozenset({"flac"})
TRACKS = RIP_TRACKS
TOC = RIP_TOC
CONFIRMING_ACCURATERIP = {accuraterip_path(TOC): (accuraterip_entry(RIP_V2, 2),)}
ROOT = Path()


def _verifier(
    folder: Path, databases: FakeDiscDatabases, *names: str
) -> tuple[DiscVerifier, FakeDecoder]:
    files = names or ("01.flac", "02.flac")
    pcm = {folder / name: TRACKS[number % 2] for number, name in enumerate(files)}
    decoder = FakeDecoder(pcm)
    return DiscVerifier(lambda: decoder, databases, AUDIO), decoder


@pytest.mark.parametrize(
    ("databases", "expected"),
    [
        (
            FakeDiscDatabases(ctdb_entries=CONFIRMING_CTDB),
            Verified(
                DiscCheck(
                    folder=ROOT,
                    verified=True,
                    detail=CONFIRMING_DETAIL,
                )
            ),
        ),
        (
            FakeDiscDatabases(
                accuraterip_entries=CONFIRMING_ACCURATERIP, down=frozenset({"ctdb"})
            ),
            Verified(
                DiscCheck(
                    folder=ROOT,
                    verified=True,
                    detail=(
                        "CTDB did not answer: timed out;"
                        " AccurateRip v2 2/2 tracks, confidence 2"
                    ),
                )
            ),
        ),
        (
            FakeDiscDatabases(),
            Verified(
                DiscCheck(
                    folder=ROOT,
                    verified=False,
                    detail="CTDB has no entry of this TOC; AccurateRip has no entry",
                )
            ),
        ),
        (
            FakeDiscDatabases(down=frozenset({"accuraterip"})),
            Verified(
                DiscCheck(
                    folder=ROOT,
                    verified=False,
                    detail=(
                        "CTDB has no entry of this TOC;"
                        " AccurateRip did not answer: timed out"
                    ),
                ),
                durable=False,
            ),
        ),
    ],
    ids=["ctdb", "accuraterip", "no-entry", "accuraterip-down"],
)
def test_either_database_verifies_a_disc(
    tmp_path: Path, databases: FakeDiscDatabases, expected: Verified
) -> None:
    rip = release(tmp_path, "01.flac", "02.flac", "cover.jpg")
    verifier, _ = _verifier(tmp_path, databases)
    assert (verifier.verify(rip, ROOT), databases.asked) == (
        expected,
        [f"ctdb {ctdb_toc(TOC)}", f"accuraterip {accuraterip_path(TOC)}"],
    )


def test_a_disc_folder_is_verified_from_its_own_files(tmp_path: Path) -> None:
    rip = release(tmp_path, "CD1/01.flac", "CD2/01.flac", "CD2/02.flac")
    databases = FakeDiscDatabases(ctdb_entries=CONFIRMING_CTDB)
    verifier, decoder = _verifier(tmp_path / "CD2", databases)
    verified = verifier.verify(rip, Path("CD2"))
    assert (verified.check.verified, decoder.decoded) == (
        True,
        [tmp_path / "CD2/01.flac", tmp_path / "CD2/02.flac"],
    )


def test_audio_that_gives_no_toc_asks_no_database(tmp_path: Path) -> None:
    rip = release(tmp_path, "01.flac")
    databases = FakeDiscDatabases(ctdb_entries=CONFIRMING_CTDB)
    decoder = FakeDecoder({tmp_path / "01.flac": TRACKS[0] + bytes(4)})
    verifier = DiscVerifier(lambda: decoder, databases, AUDIO)
    reason = (
        "no rip log or cue sheet gives a TOC, and 01.flac is not a whole number"
        " of CD sectors"
    )
    assert (verifier.verify(rip, ROOT), databases.asked) == (
        Verified(DiscCheck(folder=ROOT, verified=False, detail=reason)),
        [],
    )
