from pathlib import Path

from beets_manager.core.discs.crcs import TrackCrcs
from beets_manager.core.discs.databases import CtdbEntry, ctdb_toc
from beets_manager.core.discs.toc import Toc

# amos and sara, Sing The Private World Of Amos (MusicBrainz
# 0c4cdf35-b778-4014-8e6b-16061ea8b0d1): the TOC of its EAC log, and AccurateRip's
# and CTDB's answers for it on 2026-12-09.
TOC = Toc(
    (
        0,
        6137,
        11020,
        19043,
        25654,
        32038,
        38927,
        52699,
        65446,
        72290,
        77378,
        85911,
        95886,
        102015,
        109907,
        114010,
    ),
    129518,
)
ACCURATERIP_PATH = "7/3/6/dBAR-016-000fd637-00c178dd-c106be10.bin"
DBAR = (Path(__file__).parent / "dBAR-016-000fd637-00c178dd-c106be10.bin").read_bytes()
CTDB_ANSWER = (Path(__file__).parent / "ctdb-0-6137-129518.xml").read_bytes()
# The AccurateRip v2 CRC of each track, which the rip's audio has.
ACCURATERIP_V2 = (
    0xBB7F1C29,
    0xA2D28F16,
    0x16B3E8E5,
    0x288A7D11,
    0x2248EAA3,
    0x59B9A347,
    0x29AA22A9,
    0x5F1E15F1,
    0x8BE36086,
    0xA5432012,
    0x0778595A,
    0x5C50637E,
    0xC295E413,
    0x56353BAD,
    0xDA693BF6,
    0x95B40A1E,
)
CTDB_CRCS = (
    0x0EBA909A,
    0x33F7351F,
    0xC8CE5AEE,
    0xE537A48B,
    0xE273CC22,
    0x228015AD,
    0x205A0F8D,
    0x0BE76FE4,
    0xC9430FA4,
    0x6F75DBF6,
    0x6AFB2D2E,
    0xD749CE69,
    0x352A87F6,
    0x6D17BE8F,
    0x81111E51,
    0xF581465E,
)
CTDB_ENTRY = CtdbEntry(id="6009623", confidence=5, toc=ctdb_toc(TOC), crcs=CTDB_CRCS)
# The CRCs of the rip; its AccurateRip v1 CRCs are not recorded.
TRACKS = tuple(
    TrackCrcs(accuraterip_v1=0, accuraterip_v2=v2, ctdb=ctdb)
    for v2, ctdb in zip(ACCURATERIP_V2, CTDB_CRCS, strict=True)
)
# The TOC as the "TOC of the extracted CD" table of an EAC log writes it.
EAC_TOC_TABLE = """TOC of the extracted CD

     Track |   Start  |  Length  | Start sector | End sector
    ---------------------------------------------------------
        1  |  0:00.00 |  1:21.62 |         0    |     6136
        2  |  1:21.62 |  1:05.08 |      6137    |    11019
        3  |  2:26.70 |  1:46.73 |     11020    |    19042
        4  |  4:13.68 |  1:28.11 |     19043    |    25653
        5  |  5:42.04 |  1:25.09 |     25654    |    32037
        6  |  7:07.13 |  1:31.64 |     32038    |    38926
        7  |  8:39.02 |  3:03.47 |     38927    |    52698
        8  | 11:42.49 |  2:49.72 |     52699    |    65445
        9  | 14:32.46 |  1:31.19 |     65446    |    72289
       10  | 16:03.65 |  1:07.63 |     72290    |    77377
       11  | 17:11.53 |  1:53.58 |     77378    |    85910
       12  | 19:05.36 |  2:13.00 |     85911    |    95885
       13  | 21:18.36 |  1:21.54 |     95886    |   102014
       14  | 22:40.15 |  1:45.17 |    102015    |   109906
       15  | 24:25.32 |  0:54.53 |    109907    |   114009
       16  | 25:20.10 |  3:26.58 |    114010    |   129517
"""
