from pathlib import Path

import pytest

from beets_manager.core.discs.crcs import DiscCrcs, TrackCrcs, disc_crcs
from beets_manager.core.discs.toc import SECTOR_FRAMES, DiscToc, FileToc, Toc
from tests.core.discs.fakes import FakeDecoder, cd_pcm, reference_crcs

ONE = Path("/rip/01.flac")
TWO = Path("/rip/02.flac")
THREE = Path("/rip/03.flac")
IMAGE = Path("/rip/Album.flac")
# Three tracks of 30, 12, and 25 sectors.
SECTORS = (30, 12, 25)
TRACKS = [cd_pcm(sectors, seed) for seed, sectors in enumerate(SECTORS)]
DISC = b"".join(TRACKS)
STARTS = (0, 30, 42)
TOC = Toc(STARTS, 67)
UNEVEN = "01.flac is not a whole number of CD sectors"


def _expected(toc: Toc, starts: tuple[int, ...]) -> DiscCrcs:
    v1, v2, ctdb = reference_crcs(DISC, [start * SECTOR_FRAMES for start in starts])
    tracks = tuple(
        TrackCrcs(accuraterip_v1=a, accuraterip_v2=b, ctdb=c)
        for a, b, c in zip(v1, v2, ctdb, strict=True)
    )
    return DiscCrcs(toc, tracks)


@pytest.mark.parametrize(
    ("layout", "pcm"),
    [
        (
            FileToc("", (ONE, TWO, THREE), ((0,), (0,), (0,))),
            dict(zip((ONE, TWO, THREE), TRACKS, strict=True)),
        ),
        (FileToc("Album.cue", (IMAGE,), ((0, 30, 42),)), {IMAGE: DISC}),
        # The second track starts 2 sectors into the second file.
        (
            FileToc("Album.cue", (ONE, TWO), ((0,), (2, 14))),
            {ONE: DISC[: 28 * 2352], TWO: DISC[28 * 2352 :]},
        ),
        (DiscToc("Album.log", (IMAGE,), Toc((150, 180, 192), 217)), {IMAGE: DISC}),
        (
            DiscToc("Album.log", (ONE, TWO, THREE), TOC),
            dict(zip((ONE, TWO, THREE), TRACKS, strict=True)),
        ),
    ],
    ids=["one-track-per-file", "image-and-cue", "gaps-prepended", "log", "log-files"],
)
def test_the_crcs_of_each_track_are_those_of_its_frames(
    layout: DiscToc | FileToc, pcm: dict[Path, bytes]
) -> None:
    toc = layout.toc if isinstance(layout, DiscToc) else TOC
    assert disc_crcs(layout, FakeDecoder(pcm)) == _expected(toc, STARTS)


def test_one_track_leaves_out_both_ends(tmp_path: Path) -> None:
    pcm = cd_pcm(40, 9)
    path = tmp_path / "01.flac"
    v1, v2, ctdb = reference_crcs(pcm, [0])
    expected = DiscCrcs(Toc((0,), 40), (TrackCrcs(v1[0], v2[0], ctdb[0]),))
    layout = FileToc("", (path,), ((0,),))
    assert disc_crcs(layout, FakeDecoder({path: pcm})) == expected


@pytest.mark.parametrize(
    ("layout", "pcm", "failing", "reason"),
    [
        (
            FileToc("", (ONE, TWO), ((0,), (0,))),
            {ONE: TRACKS[0], TWO: TRACKS[1]},
            frozenset({TWO}),
            "ffmpeg cannot decode 02.flac",
        ),
        (
            FileToc("", (ONE,), ((0,),)),
            {ONE: TRACKS[0] + b"\0\0"},
            frozenset[Path](),
            "01.flac does not decode to whole stereo frames",
        ),
        (
            FileToc("", (ONE,), ((0,),)),
            {ONE: TRACKS[0] + bytes(4)},
            frozenset[Path](),
            f"no rip log or cue sheet gives a TOC, and {UNEVEN}",
        ),
        (
            FileToc("Album.cue", (ONE,), ((0,),)),
            {ONE: TRACKS[0] + bytes(4)},
            frozenset[Path](),
            f"{UNEVEN}, as Album.cue needs",
        ),
        (
            FileToc("Album.cue", (ONE,), ((0, 40),)),
            {ONE: TRACKS[0]},
            frozenset[Path](),
            "Album.cue: the tracks of its TOC do not follow each other",
        ),
        (
            DiscToc("Album.log", (IMAGE,), Toc((0, 30, 42), 68)),
            {IMAGE: DISC},
            frozenset[Path](),
            "the audio is 39396 samples long, and the TOC of Album.log gives 39984",
        ),
    ],
    ids=["undecodable", "partial-frame", "uneven", "uneven-cue", "past-end", "short"],
)
def test_audio_that_does_not_fit_its_layout_gives_the_reason(
    layout: DiscToc | FileToc,
    pcm: dict[Path, bytes],
    failing: frozenset[Path],
    reason: str,
) -> None:
    assert disc_crcs(layout, FakeDecoder(pcm, failing)) == reason
