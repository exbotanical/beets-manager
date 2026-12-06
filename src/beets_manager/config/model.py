import re
from itertools import pairwise
from pathlib import Path
from typing import Annotated

from music_manager_runtime.config import (
    AbsolutePath,
    FrozenModel,
    LoggingSettings,
    OutputSettings,
    ResourceSettings,
)
from music_manager_runtime.scan import GLOB_CHARACTERS
from pydantic import AfterValidator, Field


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


type PathPattern = Annotated[str, AfterValidator(_expand_pattern)]
type Extensions = Annotated[frozenset[str], AfterValidator(_lowercase)]
type BandEdges = Annotated[
    tuple[Annotated[int, Field(gt=0)], ...],
    Field(min_length=2),
    AfterValidator(_strictly_increasing),
]


class PathSettings(FrozenModel):
    ignore: tuple[PathPattern, ...]
    share: AbsolutePath
    replaced: AbsolutePath
    legacy_check_cache: AbsolutePath


class BeetsSettings(FrozenModel):
    config_dir: AbsolutePath | None = None
    disabled_plugins: tuple[str, ...]


class LookupSettings(FrozenModel):
    # The metadata sources that no lookup uses, by beets plugin name.
    disabled_sources: tuple[str, ...]
    musicbrainz_search_limit: Annotated[int, Field(ge=1)]
    # None keeps the discogs.search_limit of the beets configuration.
    discogs_search_limit: Annotated[int, Field(ge=1)] | None = None
    stop_after_source_errors: Annotated[int, Field(ge=1)]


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
    malware_parallel_scans: Annotated[int, Field(gt=0)]


class ImportSettings(FrozenModel):
    image_types: dict[str, str]


class VocabularySettings(FrozenModel):
    # Each genre that names a category, and that category.
    category_names: dict[str, str]


class Settings(FrozenModel):
    paths: PathSettings
    beets: BeetsSettings
    lookup: LookupSettings
    check: CheckSettings
    import_: Annotated[ImportSettings, Field(alias="import")]
    vocabulary: VocabularySettings
    resources: ResourceSettings
    logging: LoggingSettings
    output: OutputSettings
