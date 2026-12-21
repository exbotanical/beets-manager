from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence

    from beets_manager.core.discs.crcs import TrackCrcs
    from beets_manager.core.discs.databases import AccurateRipEntry, CtdbEntry

# The confidence that confirms a rip: at least one submission besides, possibly,
# this rip's own.
MIN_CONFIDENCE = 2
ACCURATERIP_VERSIONS = ("v2", "v1")


@dataclass(frozen=True, slots=True)
class Evidence:
    """What one database says of a disc's tracks, and whether it confirms them."""

    confirmed: bool
    detail: str


def accuraterip_evidence(
    tracks: Sequence[TrackCrcs], entries: Sequence[AccurateRipEntry] | None
) -> Evidence:
    """Judge the tracks by the AccurateRip entries of their TOC.

    One CRC version confirms the disc when each track's CRC equals that of an
    entry with at least MIN_CONFIDENCE, at read offset 0. The detail names the
    version that confirms the disc, else the one that matches more tracks, with
    the lowest confidence of a matched track.
    """
    if not entries:
        return Evidence(confirmed=False, detail="AccurateRip has no entry")
    by_version = {
        "v2": _confidences(entries, [track.accuraterip_v2 for track in tracks]),
        "v1": _confidences(entries, [track.accuraterip_v1 for track in tracks]),
    }
    version = max(
        ACCURATERIP_VERSIONS,
        key=lambda name: (_confirms(by_version[name]), _matched(by_version[name])),
    )
    confidences = by_version[version]
    matched = [confidence for confidence in confidences if confidence]
    detail = f"AccurateRip {version} {len(matched)}/{len(tracks)} tracks"
    if matched:
        detail += f", confidence {min(matched)}"
    return Evidence(confirmed=_confirms(confidences), detail=detail)


def ctdb_evidence(
    toc: str, tracks: Sequence[TrackCrcs], entries: Sequence[CtdbEntry] | None
) -> Evidence:
    """Judge the tracks by the CTDB entries of the TOC ``toc``.

    An entry of the same TOC with at least MIN_CONFIDENCE confirms the disc when
    each of its track CRCs equals the track's, at read offset 0. The detail names
    the entry that confirms the disc, else the one that matches the most tracks.
    """
    same = [entry for entry in entries or () if entry.toc == toc]
    if not same:
        return Evidence(confirmed=False, detail="CTDB has no entry of this TOC")
    ours = [track.ctdb for track in tracks]

    def matched(entry: CtdbEntry) -> int:
        if len(entry.crcs) != len(ours):
            return 0
        return sum(
            theirs == mine for theirs, mine in zip(entry.crcs, ours, strict=True)
        )

    def confirms(entry: CtdbEntry) -> bool:
        return matched(entry) == len(ours) and entry.confidence >= MIN_CONFIDENCE

    best = max(
        same, key=lambda entry: (confirms(entry), matched(entry), entry.confidence)
    )
    detail = (
        f"CTDB {best.id} confidence {best.confidence},"
        f" {matched(best)}/{len(ours)} tracks"
    )
    return Evidence(confirmed=confirms(best), detail=detail)


def _confidences(entries: Sequence[AccurateRipEntry], crcs: Sequence[int]) -> list[int]:
    """Return, per track, the highest confidence of an entry with the track's CRC."""
    return [
        max(
            (
                entry[number].confidence
                for entry in entries
                if number < len(entry) and entry[number].crc == crc and crc
            ),
            default=0,
        )
        for number, crc in enumerate(crcs)
    ]


def _matched(confidences: Sequence[int]) -> int:
    return sum(bool(confidence) for confidence in confidences)


def _confirms(confidences: Sequence[int]) -> bool:
    return bool(confidences) and min(confidences) >= MIN_CONFIDENCE
