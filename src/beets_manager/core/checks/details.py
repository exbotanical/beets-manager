import math
from typing import Annotated, Literal, assert_never

from music_manager_runtime.config import FrozenModel
from pydantic import Field

from beets_manager.core.checks.flacfile import Trailer

NOT_MEDIA = "neither audio nor artwork"
HZ_PER_KHZ = 1000


class NotMedia(FrozenModel):
    """The file is neither audio nor artwork."""

    kind: Literal["not_media"] = "not_media"


class ContentMismatch(FrozenModel):
    """The file's content is not of its kind; ``description`` is what file names."""

    kind: Literal["content_mismatch"] = "content_mismatch"
    description: str


class Undecodable(FrozenModel):
    kind: Literal["undecodable"] = "undecodable"


class DamagedFrames(FrozenModel):
    kind: Literal["damaged_frames"] = "damaged_frames"
    count: int


class TagsAfterStream(FrozenModel):
    """The tags after the FLAC stream, which flac -t skips."""

    kind: Literal["tags_after_stream"] = "tags_after_stream"
    trailers: tuple[Trailer, ...]


class FlacTestFailed(FrozenModel):
    kind: Literal["flac_test_failed"] = "flac_test_failed"


class LowpassCutoff(FrozenModel):
    """A lossy source's lowpass: the drop in dB at the band edge ``edge_hz``."""

    kind: Literal["lowpass_cutoff"] = "lowpass_cutoff"
    drop_db: float
    edge_hz: int


class MalwareFound(FrozenModel):
    """ClamAV found malware; ``signature`` is the name it reports."""

    kind: Literal["malware_found"] = "malware_found"
    signature: str


# What a check found in one file.
type Detail = Annotated[
    NotMedia
    | ContentMismatch
    | Undecodable
    | DamagedFrames
    | TagsAfterStream
    | FlacTestFailed
    | LowpassCutoff
    | MalwareFound,
    Field(discriminator="kind"),
]


def detail_text(detail: Detail) -> str:
    """Return the text that override records and the CLI give ``detail``."""
    match detail:
        case NotMedia() | Undecodable() | FlacTestFailed():
            return _fixed_text(detail)
        case ContentMismatch(description=description):
            return description
        case MalwareFound(signature=signature):
            return signature
        case DamagedFrames() | TagsAfterStream() | LowpassCutoff():
            return _measured_text(detail)
        case _:
            assert_never(detail)


def _fixed_text(detail: NotMedia | Undecodable | FlacTestFailed) -> str:
    match detail:
        case NotMedia():
            return NOT_MEDIA
        case Undecodable():
            return "ffmpeg cannot decode the file"
        case FlacTestFailed():
            return "flac -t reports an error"
        case _:
            assert_never(detail)


def _measured_text(detail: DamagedFrames | TagsAfterStream | LowpassCutoff) -> str:
    match detail:
        case DamagedFrames(count=count):
            return f"{count} damaged {'frame' if count == 1 else 'frames'}"
        case TagsAfterStream(trailers=trailers):
            listed = ", ".join(trailers)
            return f"flac -t skips the tags after the FLAC stream: {listed}"
        case LowpassCutoff(drop_db=drop_db, edge_hz=edge_hz):
            return f"{math.trunc(drop_db)} dB drop at {edge_hz // HZ_PER_KHZ} kHz"
        case _:
            assert_never(detail)
