import re
from itertools import pairwise
from pathlib import Path
from typing import Annotated, ClassVar, Literal

from music_manager_runtime.priority import IoClass
from music_manager_runtime.scan import GLOB_CHARACTERS
from pydantic import AfterValidator, BaseModel, ConfigDict, Field


def _expand_absolute(path: Path) -> Path:
    expanded = path.expanduser()
    if not expanded.is_absolute():
        message = "must be an absolute path"
        raise ValueError(message)
    return expanded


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


type AbsolutePath = Annotated[Path, AfterValidator(_expand_absolute)]
type PathPattern = Annotated[str, AfterValidator(_expand_pattern)]
type Extensions = Annotated[frozenset[str], AfterValidator(_lowercase)]
type BandEdges = Annotated[
    tuple[Annotated[int, Field(gt=0)], ...],
    Field(min_length=2),
    AfterValidator(_strictly_increasing),
]


class FrozenModel(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="forbid")


class PathSettings(FrozenModel):
    downloads: AbsolutePath | None = None
    ignore: tuple[PathPattern, ...]
    share: AbsolutePath
    replaced: AbsolutePath
    replaced_log: AbsolutePath
    archive_subfolder: Annotated[str, Field(min_length=1)]
    legacy_check_cache: AbsolutePath


class BeetsSettings(FrozenModel):
    config_dir: AbsolutePath | None = None
    disabled_plugins: tuple[str, ...]


class CheckSettings(FrozenModel):
    audio_extensions: Extensions
    image_extensions: Extensions
    note_extensions: Extensions
    lossless_codecs: tuple[str, ...]
    audio_content_pattern: re.Pattern[str]
    image_content_pattern: re.Pattern[str]
    band_edges_hz: BandEdges
    cutoff_drop_db: Annotated[float, Field(gt=0)]
    audible_dbfs: float
    min_sample_rate_hz: Annotated[int, Field(gt=0)]
    max_damaged_frames: Annotated[int, Field(ge=0)]
    signature_max_age_days: Annotated[int, Field(ge=0)]


class ImportSettings(FrozenModel):
    image_types: dict[str, str]


class ResourceSettings(FrozenModel):
    workers: Annotated[int, Field(ge=0)]
    nice: Annotated[int, Field(ge=-20, le=19)]
    io_class: IoClass


class LoggingSettings(FrozenModel):
    level: Literal["DEBUG", "INFO", "WARNING", "ERROR"]
    max_bytes: Annotated[int, Field(gt=0)]
    backup_count: Annotated[int, Field(ge=0)]


class OutputSettings(FrozenModel):
    heartbeat_seconds: Annotated[float, Field(gt=0)]


class Settings(FrozenModel):
    paths: PathSettings
    beets: BeetsSettings
    check: CheckSettings
    import_: Annotated[ImportSettings, Field(alias="import")]
    resources: ResourceSettings
    logging: LoggingSettings
    output: OutputSettings
