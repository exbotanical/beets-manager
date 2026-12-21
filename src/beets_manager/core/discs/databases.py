from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

from defusedxml.ElementTree import ParseError, fromstring
from music_manager_runtime.errors import AppError

if TYPE_CHECKING:
    from beets_manager.core.discs.toc import Toc

# CDDB counts the 2-second lead-in before the first track.
LEAD_IN_SECONDS = 2
SECTORS_PER_SECOND = 75
CDDB_DIGIT_SUM_MODULUS = 255
WORD_MASK = 0xFFFF_FFFF
# A dBAR file holds one or more entries: a header of the track count and the three
# disc IDs, then per track its confidence, CRC, and the CRC of frame 450; each ID
# and CRC is 4 bytes, little-endian (CUETools AccurateRip.cs ContactAccurateRip).
DBAR_HEADER_BYTES = 13
DBAR_TRACK_BYTES = 9
DBAR_CRC = slice(1, 5)
CTDB_ENTRY = "{http://db.cuetools.net/ns/mmd-1.0#}entry"


class DiscDatabaseError(AppError):
    """A disc database did not answer, or its answer cannot be read.

    The message names the database.
    """


@dataclass(frozen=True, slots=True)
class AccurateRipTrack:
    confidence: int
    crc: int


type AccurateRipEntry = tuple[AccurateRipTrack, ...]


@dataclass(frozen=True, slots=True)
class CtdbEntry:
    """One of CTDB's entries: a rip that it stores, by its TOC and track CRCs."""

    id: str
    confidence: int
    toc: str
    crcs: tuple[int, ...]


class DiscDatabases(Protocol):
    """Looks a disc up in AccurateRip and CTDB.

    Each lookup returns the database's entries for the disc's TOC, or None when
    it has none, and raises DiscDatabaseError when the database does not answer.
    """

    def accuraterip(self, toc: Toc) -> tuple[AccurateRipEntry, ...] | None: ...

    def ctdb(self, toc: Toc) -> tuple[CtdbEntry, ...] | None: ...


def accuraterip_path(toc: Toc) -> str:
    """Return the path of the disc's dBAR file in AccurateRip's database.

    The disc IDs are those of CUETools AccurateRip.cs CalculateAccurateRipId.
    """
    starts = toc.starts
    first = (sum(starts) + toc.leadout) & WORD_MASK
    weighted = sum(max(start, 1) * number for number, start in enumerate(starts, 1))
    second = (weighted + toc.leadout * (len(starts) + 1)) & WORD_MASK
    folders = f"{first & 0xF:x}/{first >> 4 & 0xF:x}/{first >> 8 & 0xF:x}"
    name = f"dBAR-{len(starts):03d}-{first:08x}-{second:08x}-{cddb_id(toc):08x}.bin"
    return f"{folders}/{name}"


def cddb_id(toc: Toc) -> int:
    """Return the disc's CDDB ID (CUETools AccurateRip.cs CalculateCDDBId)."""
    digits = sum(
        sum(map(int, str(start // SECTORS_PER_SECOND + LEAD_IN_SECONDS)))
        for start in toc.starts
    )
    seconds = toc.leadout // SECTORS_PER_SECOND - toc.starts[0] // SECTORS_PER_SECOND
    return (digits % CDDB_DIGIT_SUM_MODULUS) << 24 | seconds << 8 | len(toc.starts)


def ctdb_toc(toc: Toc) -> str:
    """Return the TOC as CTDB writes it: each track's start, then the lead-out."""
    return ":".join(map(str, (*toc.starts, toc.leadout)))


def parse_accuraterip(data: bytes) -> tuple[AccurateRipEntry, ...]:
    """Return the tracks of each entry of a dBAR file."""
    entries: list[AccurateRipEntry] = []
    offset = 0
    while offset < len(data):
        count = data[offset]
        offset += DBAR_HEADER_BYTES
        end = offset + count * DBAR_TRACK_BYTES
        if end > len(data):
            message = "AccurateRip sent a truncated dBAR file"
            raise DiscDatabaseError(message)
        records = [
            data[at : at + DBAR_TRACK_BYTES]
            for at in range(offset, end, DBAR_TRACK_BYTES)
        ]
        entries.append(
            tuple(
                AccurateRipTrack(record[0], int.from_bytes(record[DBAR_CRC], "little"))
                for record in records
            )
        )
        offset = end
    return tuple(entries)


def parse_ctdb(data: bytes) -> tuple[CtdbEntry, ...]:
    """Return the entries of CTDB's answer, an XML document of entry elements.

    The document is parsed without its DTD's entities or external references.
    """
    try:
        return tuple(
            CtdbEntry(
                id=entry.attrib["id"],
                confidence=int(entry.attrib["confidence"]),
                toc=entry.attrib["toc"],
                crcs=tuple(int(crc, 16) for crc in entry.attrib["trackcrcs"].split()),
            )
            for entry in fromstring(data).iter(CTDB_ENTRY)
        )
    except ParseError, KeyError, ValueError:
        message = "CTDB sent an answer that is not its XML"
        raise DiscDatabaseError(message) from None
