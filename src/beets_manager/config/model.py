import re
from enum import StrEnum
from itertools import pairwise
from pathlib import Path, PurePosixPath
from typing import Annotated

from music_manager_runtime.config import (
    AbsolutePath,
    FrozenModel,
    LoggingSettings,
    OutputSettings,
    ResourceSettings,
)
from music_manager_runtime.scan import GLOB_CHARACTERS
from pydantic import AfterValidator, BeforeValidator, Field, PlainSerializer


def _expand_pattern(pattern: str) -> str:
    expanded = str(Path(pattern).expanduser())
    if not GLOB_CHARACTERS & set(expanded) and not Path(expanded).is_absolute():
        message = "a path without glob characters must be absolute"
        raise ValueError(message)
    return expanded


def _strictly_increasing(edges: tuple[int, ...]) -> tuple[int, ...]:
    if any(upper <= lower for lower, upper in pairwise(edges)):
        message = "must be strictly increasing"
        raise ValueError(message)
    return edges


def _lowercase(values: frozenset[str]) -> frozenset[str]:
    return frozenset(value.lower() for value in values)


def _sorted(values: frozenset[str]) -> list[str]:
    return sorted(values)


def _genres_of_file(value: object) -> object:
    """Return the genres of the file that ``value`` names, when it is a string.

    The file has one genre per line; blank lines and lines starting with "#" are
    skipped.
    """
    if not isinstance(value, str):
        return value
    path = Path(value).expanduser()
    if not path.is_absolute():
        message = "must be a list of genres, or the absolute path of a file of them"
        raise ValueError(message)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        message = f"{path}: {error.strerror}"
        raise ValueError(message) from None
    except UnicodeDecodeError:
        message = f"{path}: is not UTF-8 text"
        raise ValueError(message) from None
    lines = (line.strip() for line in text.splitlines())
    return tuple(line for line in lines if line and not line.startswith("#"))


type PathPattern = Annotated[str, AfterValidator(_expand_pattern)]
# A frozenset iterates in an order that PYTHONHASHSEED sets per process, so its
# JSON lists the extensions sorted, as the check components' versions need.
type Extensions = Annotated[
    frozenset[str], AfterValidator(_lowercase), PlainSerializer(_sorted)
]
type GenreList = Annotated[tuple[str, ...], BeforeValidator(_genres_of_file)]
type BandEdges = Annotated[
    tuple[Annotated[int, Field(gt=0)], ...],
    Field(min_length=2),
    AfterValidator(_strictly_increasing),
]


class PathSettings(FrozenModel):
    ignore: tuple[PathPattern, ...]
    replaced: AbsolutePath


class LinkKind(StrEnum):
    SYMLINK = "symlink"
    HARDLINK = "hardlink"


# A target's name is the stem of its rules file.
type TargetName = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]*$")]


def _absolute_device_path(path: PurePosixPath) -> PurePosixPath:
    if not path.is_absolute():
        message = "must be an absolute path on the device"
        raise ValueError(message)
    return path


type DevicePath = Annotated[PurePosixPath, AfterValidator(_absolute_device_path)]


class DeviceSettings(FrozenModel):
    """The Android device, attached over USB, that receives a copy of the share root.

    Syncthing-Fork on the device also syncs the root from the Syncthing of this
    computer, through the folder ``syncthing_folder``.
    """

    # The model that adb devices -l reports, such as FiiO_M21.
    model: str
    # The folder on the device that holds the copy.
    path: DevicePath
    # The ID of the Syncthing folder that sends the share root to the device.
    syncthing_folder: str
    # The device ID of the device in this computer's Syncthing.
    syncthing_device: str
    # The Android package of Syncthing-Fork, which receives the STOP and FOLLOW
    # broadcasts.
    syncthing_package: str
    # The config.xml of this computer's Syncthing, which holds the API key.
    syncthing_config: AbsolutePath


class ShareTarget(FrozenModel):
    links: LinkKind
    root: AbsolutePath
    device: DeviceSettings | None = None


class SharingSettings(FrozenModel):
    targets: dict[TargetName, ShareTarget]


class BeetsSettings(FrozenModel):
    config_dir: AbsolutePath | None = None
    disabled_plugins: tuple[str, ...]


class LookupSettings(FrozenModel):
    musicbrainz_search_limit: Annotated[int, Field(ge=1)]
    # None keeps the discogs.search_limit of the beets configuration.
    discogs_search_limit: Annotated[int, Field(ge=1)] | None = None
    stop_after_source_errors: Annotated[int, Field(ge=1)]
    # The most releases of a release group that a match against the group scores.
    group_release_limit: Annotated[int, Field(ge=1)]


class CheckSettings(FrozenModel):
    audio_extensions: Extensions
    image_extensions: Extensions
    note_extensions: Extensions
    lossless_codecs: tuple[str, ...]
    audio_content_pattern: re.Pattern[str]
    image_content_pattern: re.Pattern[str]
    band_edges_hz: BandEdges
    cutoff_drop_db: Annotated[float, Field(gt=0)]
    # The share of a release's measured lossless files that may have a cutoff.
    transcode_max_share: Annotated[float, Field(ge=0, lt=1)]
    # Ask AccurateRip and CTDB whether a release that fails the transcode check is
    # a CD rip.
    transcode_disc_verification: bool
    audible_dbfs: float
    min_sample_rate_hz: Annotated[int, Field(gt=0)]
    max_damaged_frames: Annotated[int, Field(ge=0)]
    signature_max_age_days: Annotated[int, Field(ge=0)]
    malware_parallel_scans: Annotated[int, Field(gt=0)]


class ImportSettings(FrozenModel):
    image_types: dict[str, str]
    # Sync every share target after an import that imports an album.
    share_on_import: bool


class VocabularySettings(FrozenModel):
    # Each genre that names a category, and that category.
    category_names: dict[str, str]
    # The genres that no proposal has.
    denied_genres: GenreList


class Settings(FrozenModel):
    paths: PathSettings
    share: SharingSettings
    beets: BeetsSettings
    lookup: LookupSettings
    check: CheckSettings
    import_: Annotated[ImportSettings, Field(alias="import")]
    vocabulary: VocabularySettings
    resources: ResourceSettings
    logging: LoggingSettings
    output: OutputSettings
