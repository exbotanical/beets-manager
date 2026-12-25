from dataclasses import dataclass
from typing import TYPE_CHECKING, Annotated, Literal, assert_never

from music_manager_runtime.config import FrozenModel
from pydantic import Field

if TYPE_CHECKING:
    from collections.abc import Sequence

    from beets_manager.core.discs.crcs import TrackCrcs
    from beets_manager.core.discs.databases import AccurateRipEntry, CtdbEntry

# The confidence that confirms a rip: at least one submission besides, possibly,
# this rip's own.
MIN_CONFIDENCE = 2
type AccurateRipVersion = Literal["v2", "v1"]
ACCURATERIP_VERSIONS: tuple[AccurateRipVersion, ...] = ("v2", "v1")


class AccurateRipAbsent(FrozenModel):
    """AccurateRip has no entry of the disc."""

    kind: Literal["accuraterip_absent"] = "accuraterip_absent"


class AccurateRipMatch(FrozenModel):
    """The CRC version of AccurateRip that matches the most of the disc's tracks.

    ``confidence`` is the lowest confidence of a matched track; None when no track
    matches.
    """

    kind: Literal["accuraterip_match"] = "accuraterip_match"
    version: AccurateRipVersion
    matched: int
    tracks: int
    confidence: int | None


class CtdbAbsent(FrozenModel):
    """CTDB has no entry of the disc's TOC."""

    kind: Literal["ctdb_absent"] = "ctdb_absent"


class CtdbMatch(FrozenModel):
    """The CTDB entry ``entry`` that matches the most of the disc's tracks."""

    kind: Literal["ctdb_match"] = "ctdb_match"
    entry: str
    confidence: int
    matched: int
    tracks: int


class Unanswered(FrozenModel):
    """A database did not answer; ``message`` is the error that the request raised."""

    kind: Literal["unanswered"] = "unanswered"
    message: str


# What one database says of a disc's tracks.
type Answer = Annotated[
    AccurateRipAbsent | AccurateRipMatch | CtdbAbsent | CtdbMatch | Unanswered,
    Field(discriminator="kind"),
]


@dataclass(frozen=True, slots=True)
class Evidence:
    """What one database says of a disc's tracks, and whether it confirms them."""

    confirmed: bool
    answer: Answer


def answer_text(answer: Answer) -> str:
    """Return the text that override records and the CLI give ``answer``."""
    match answer:
        case AccurateRipAbsent():
            return "AccurateRip has no entry"
        case AccurateRipMatch(version=version, matched=matched, tracks=tracks):
            text = f"AccurateRip {version} {matched}/{tracks} tracks"
            confidence = answer.confidence
            return text if confidence is None else f"{text}, confidence {confidence}"
        case CtdbAbsent():
            return "CTDB has no entry of this TOC"
        case CtdbMatch(entry=entry, confidence=confidence):
            return (
                f"CTDB {entry} confidence {confidence},"
                f" {answer.matched}/{answer.tracks} tracks"
            )
        case Unanswered(message=message):
            return message
        case _:
            assert_never(answer)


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
        return Evidence(confirmed=False, answer=AccurateRipAbsent())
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
    answer = AccurateRipMatch(
        version=version,
        matched=len(matched),
        tracks=len(tracks),
        confidence=min(matched) if matched else None,
    )
    return Evidence(confirmed=_confirms(confidences), answer=answer)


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
        return Evidence(confirmed=False, answer=CtdbAbsent())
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
    answer = CtdbMatch(
        entry=best.id,
        confidence=best.confidence,
        matched=matched(best),
        tracks=len(ours),
    )
    return Evidence(confirmed=confirms(best), answer=answer)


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
