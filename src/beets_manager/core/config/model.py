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
type GenreList = Annotated[
    tuple[str, ...],
    BeforeValidator(_genres_of_file, json_schema_input_type=tuple[str, ...] | str),
]
type BandEdges = Annotated[
    tuple[Annotated[int, Field(gt=0)], ...],
    Field(min_length=2),
    AfterValidator(_strictly_increasing),
]


class PathSettings(FrozenModel):
    ignore: Annotated[
        tuple[PathPattern, ...],
        Field(
            description=(
                "Paths or globs that no command scans or selects, such as the"
                " folder of a download client's partial downloads."
            )
        ),
    ]
    replaced: Annotated[
        AbsolutePath,
        Field(
            description="Where import moves the folder of each album that it replaces."
        ),
    ]


class LinkKind(StrEnum):
    SYMLINK = "symlink"
    HARDLINK = "hardlink"


# A target's name is the stem of its rules file.
type TargetName = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]*$")]

# A theme's ID is the stem of its file in the themes folder.
THEME_ID_PATTERN = r"^[a-z0-9][a-z0-9_-]*$"
type ThemeId = Annotated[str, Field(pattern=THEME_ID_PATTERN)]

# A lowercase DNS name (RFC 1123): dot-separated labels of letters, digits, and
# inner hyphens, each of at most 63 characters.
type HostName = Annotated[
    str,
    Field(
        max_length=253,
        pattern=(
            r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?"
            r"(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*$"
        ),
    ),
]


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

    model: Annotated[
        str,
        Field(description="The model that adb devices -l reports, such as FiiO_M21."),
    ]
    path: Annotated[
        DevicePath, Field(description="The folder on the device that holds the copy.")
    ]
    syncthing_folder: Annotated[
        str,
        Field(
            description=(
                "The ID of the Syncthing folder that sends the share root to"
                " the device."
            )
        ),
    ]
    syncthing_device: Annotated[
        str,
        Field(description="The device ID of the device in this computer's Syncthing."),
    ]
    syncthing_package: Annotated[
        str,
        Field(
            description=(
                "The Android package of Syncthing-Fork, which receives the STOP"
                " and FOLLOW broadcasts."
            )
        ),
    ]
    syncthing_config: Annotated[
        AbsolutePath,
        Field(
            description=(
                "The config.xml of this computer's Syncthing, which holds the API key."
            )
        ),
    ]


class ShareTarget(FrozenModel):
    links: Annotated[
        LinkKind,
        Field(
            description=(
                "The kind of link that shares an album: a symbolic link or a hard link."
            )
        ),
    ]
    root: Annotated[
        AbsolutePath, Field(description="The folder that the target shares albums in.")
    ]
    device: DeviceSettings | None = None


class SharingSettings(FrozenModel):
    targets: Annotated[
        dict[TargetName, ShareTarget],
        Field(
            description=(
                "Each target by name: its root folder, and the kind of link"
                " that shares an album there."
            )
        ),
    ]


class BeetsSettings(FrozenModel):
    config_dir: Annotated[
        AbsolutePath | None,
        Field(
            description=(
                "The beets configuration directory; when not set, beets looks"
                " for it as it does by default."
            )
        ),
    ] = None
    disabled_plugins: tuple[str, ...]


class LookupSettings(FrozenModel):
    musicbrainz_search_limit: Annotated[int, Field(ge=1)]
    discogs_search_limit: Annotated[
        Annotated[int, Field(ge=1)] | None,
        Field(
            description=(
                "When not set, the Discogs search limit of beets' own"
                " configuration applies."
            )
        ),
    ] = None
    stop_after_source_errors: Annotated[
        int,
        Field(
            ge=1,
            description=(
                "After one source fails on this many releases in a row, import"
                " looks up no further release."
            ),
        ),
    ]
    group_release_limit: Annotated[
        int,
        Field(
            ge=1,
            description=(
                "The most releases of a Discogs master or MusicBrainz release"
                " group that a match against the group looks up and scores."
            ),
        ),
    ]


class CheckSettings(FrozenModel):
    audio_extensions: Extensions
    image_extensions: Extensions
    note_extensions: Extensions
    lossless_codecs: tuple[str, ...]
    audio_content_pattern: re.Pattern[str]
    image_content_pattern: re.Pattern[str]
    band_edges_hz: BandEdges
    cutoff_drop_db: Annotated[float, Field(gt=0)]
    transcode_max_share: Annotated[
        float,
        Field(
            ge=0,
            lt=1,
            description=(
                "The share of a release's measured lossless files that may"
                " have a cutoff."
            ),
        ),
    ]
    transcode_disc_verification: Annotated[
        bool,
        Field(
            description=(
                "A release that fails the transcode check passes when"
                " AccurateRip or CTDB confirms that its audio is bit-identical to a CD."
            )
        ),
    ]
    audible_dbfs: float
    min_sample_rate_hz: Annotated[int, Field(gt=0)]
    max_damaged_frames: Annotated[int, Field(ge=0)]
    signature_max_age_days: Annotated[int, Field(ge=0)]
    malware_parallel_scans: Annotated[
        int,
        Field(
            gt=0,
            description=(
                "The clamdscan processes that run at once, at most the number"
                " of Workers; keep it at or below clamd's MaxThreads."
            ),
        ),
    ]


class ImportSettings(FrozenModel):
    image_types: Annotated[
        dict[str, str],
        Field(
            description="The MIME type of each image kept, and the extension it gets."
        ),
    ]
    share_on_import: Annotated[
        bool,
        Field(
            description=(
                "After an import that imports an album, shares the imported"
                " albums in every share target and removes the links of the albums that"
                " it replaced."
            )
        ),
    ]


class VocabularySettings(FrozenModel):
    category_names: Annotated[
        dict[str, str],
        Field(
            description=(
                "Each genre that names a category, and that category; import"
                " drops such a genre from its proposals."
            )
        ),
    ]
    denied_genres: Annotated[
        GenreList,
        Field(
            description=(
                "The genres that import never proposes: a list, or the path of"
                " a file of them."
            )
        ),
    ]
    known_genres: Annotated[
        GenreList,
        Field(
            description=(
                "The genres that the pickers offer beside the library's: a"
                " list, or the path of a file of them."
            )
        ),
    ]
    known_categories: Annotated[
        GenreList,
        Field(
            description=(
                "The categories that the pickers offer beside the library's: a"
                " list, or the path of a file of them."
            )
        ),
    ]


class WebSettings(FrozenModel):
    folder: Annotated[
        AbsolutePath | None,
        Field(description="The folder whose releases the home view lists; no default."),
    ] = None
    port: Annotated[
        int,
        Field(
            ge=1,
            le=65535,
            description=(
                "A change takes effect the next time beets-manager serve starts."
            ),
        ),
    ]
    host: Annotated[
        HostName,
        Field(
            description=(
                "The name, besides 127.0.0.1 and localhost, at which a browser opens"
                " the web app, such as through a proxy on port 80; a change takes"
                " effect the next time beets-manager serve starts."
            ),
        ),
    ]


class AppearanceSettings(FrozenModel):
    theme: Annotated[
        ThemeId,
        Field(
            description=(
                "The theme of the web app while the selection file, which Settings"
                " writes, names none: default, or the ID of a custom theme, the name"
                " of its file without .toml."
            )
        ),
    ]
    themes_dir: Annotated[
        AbsolutePath | None,
        Field(
            description=(
                "The folder of the custom themes, one TOML file each; when not set,"
                " the themes folder of the configuration directory,"
                " $XDG_CONFIG_HOME/beets-manager/themes."
            )
        ),
    ] = None


class Settings(FrozenModel):
    paths: Annotated[
        PathSettings,
        Field(
            description="The paths that no command scans, and where replaced albums go."
        ),
    ]
    share: Annotated[
        SharingSettings,
        Field(description="The folders that share library albums as links."),
    ]
    beets: Annotated[
        BeetsSettings,
        Field(
            description=(
                "The beets configuration directory, and the beets plugins to disable."
            )
        ),
    ]
    lookup: Annotated[
        LookupSettings,
        Field(
            description=(
                "The search limits of the metadata sources, and the failures of"
                " one source in a row after which import looks up no further"
                " release."
            )
        ),
    ]
    check: Annotated[
        CheckSettings,
        Field(description="The extensions, patterns, and thresholds of the checks."),
    ]
    import_: Annotated[
        ImportSettings,
        Field(
            alias="import",
            description="The images that an import keeps, and the sharing after it.",
        ),
    ]
    vocabulary: Annotated[
        VocabularySettings,
        Field(
            description=(
                "The genres and categories that import proposes and the pickers offer."
            )
        ),
    ]
    resources: Annotated[
        ResourceSettings,
        Field(description="The worker count and the CPU and I/O priority of the work."),
    ]
    logging: Annotated[
        LoggingSettings, Field(description="The log level and the log file rotation.")
    ]
    output: Annotated[
        OutputSettings,
        Field(description="The progress lines when stderr is not a terminal."),
    ]
    web: Annotated[
        WebSettings,
        Field(description=("The home view's folder, the port, and the host name.")),
    ]
    appearance: Annotated[
        AppearanceSettings,
        Field(
            description=(
                "The web app's theme while the selection file names none, and the"
                " folder of the custom themes."
            )
        ),
    ]
