from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, ClassVar, override

from beets_manager.core.checks.analyzers import is_lossless
from beets_manager.core.checks.measurements import (
    AudioMeasurement,
    ContentMeasurement,
    FlacMeasurement,
    MalwareMeasurement,
    Measurement,
    StreamMeasurement,
)
from beets_manager.core.checks.spectrum import CutoffThresholds, find_cutoff

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator
    from pathlib import Path

    from beets_manager.core.checks.analyzers import FileSubject, MeasurementSource
    from beets_manager.core.checks.flacfile import Trailer
    from beets_manager.core.config.model import CheckSettings

WARNING_SUFFIX = " (warning)"
OVERRIDDEN_SUFFIX = " (overridden)"
NOT_OVERRIDABLE_SUFFIX = " (cannot be overridden)"
NOT_MEDIA = "neither audio nor artwork"
FLAC_EXTENSION = "flac"


class Severity(StrEnum):
    FAILURE = "failure"
    WARNING = "warning"
    # Counted apart from failures and warnings; no command fails because of it.
    INFO = "info"
    # A failure that a recorded or a requested override accepts.
    OVERRIDDEN = "overridden"


@dataclass(frozen=True, slots=True)
class Finding:
    """A check's finding on one file.

    The check engine sets ``key``, the file's override key, which names its audio
    apart from its tags, or else its content.
    """

    path: Path
    check: str
    detail: str
    severity: Severity = Severity.FAILURE
    key: str = ""

    def render(self) -> str:
        suffixes = {
            Severity.WARNING: WARNING_SUFFIX,
            Severity.OVERRIDDEN: OVERRIDDEN_SUFFIX,
        }
        suffix = suffixes.get(self.severity, "")
        if self.severity is Severity.FAILURE and not overridable(self.check):
            suffix = NOT_OVERRIDABLE_SUFFIX
        return f"{self.path}: {self.check}: {self.detail}{suffix}"


def trailers_note(trailers: Iterable[Trailer]) -> str:
    """Return the note that names the tags after a FLAC stream, which flac skips."""
    return f"flac -t skips the tags after the FLAC stream: {', '.join(trailers)}"


class FileKind(StrEnum):
    AUDIO = "audio"
    IMAGE = "image"
    NOTE = "note"
    OTHER = "other"


def file_kind(extension: str, settings: CheckSettings) -> FileKind:
    if extension in settings.audio_extensions:
        return FileKind.AUDIO
    if extension in settings.image_extensions:
        return FileKind.IMAGE
    if extension in settings.note_extensions:
        return FileKind.NOTE
    return FileKind.OTHER


class Check(ABC):
    """Judges measurements against the current settings; it measures nothing itself.

    ``revision`` changes whenever the check would judge the same measurements
    differently; ``skippable`` tells whether import --skip-check accepts its
    failures, and ``overridable`` whether any override accepts them.
    """

    name: ClassVar[str]
    revision: ClassVar[int] = 1
    skippable: ClassVar[bool] = True
    overridable: ClassVar[bool] = True
    requires: ClassVar[frozenset[str]] = frozenset()
    measurements: ClassVar[tuple[type[Measurement], ...]] = ()
    kinds: ClassVar[frozenset[FileKind]] = frozenset({FileKind.AUDIO})

    def __init__(self, settings: CheckSettings) -> None:
        self._settings: CheckSettings = settings

    def applies(self, subject: FileSubject) -> bool:
        return file_kind(subject.extension, self._settings) in self.kinds

    @abstractmethod
    def evaluate(
        self, subject: FileSubject, facts: MeasurementSource
    ) -> Iterator[Finding]: ...

    def measures(self, subject: FileSubject, facts: MeasurementSource) -> bool:
        """Return whether the check judged ``subject``, which it applies to."""
        del subject, facts
        return True

    def _finding(
        self,
        subject: FileSubject,
        detail: str,
        severity: Severity = Severity.FAILURE,
    ) -> Finding:
        return Finding(subject.path, self.name, detail, severity)


class TypeCheck(Check):
    name: ClassVar[str] = "type"
    kinds: ClassVar[frozenset[FileKind]] = frozenset({FileKind.OTHER})

    @override
    def evaluate(
        self, subject: FileSubject, facts: MeasurementSource
    ) -> Iterator[Finding]:
        yield self._finding(subject, NOT_MEDIA, Severity.INFO)


class ContentCheck(Check):
    name: ClassVar[str] = "content"
    skippable: ClassVar[bool] = False
    measurements: ClassVar[tuple[type[Measurement], ...]] = (ContentMeasurement,)
    kinds: ClassVar[frozenset[FileKind]] = frozenset({FileKind.AUDIO, FileKind.IMAGE})

    @override
    def evaluate(
        self, subject: FileSubject, facts: MeasurementSource
    ) -> Iterator[Finding]:
        description = facts.get(ContentMeasurement).description
        kind = file_kind(subject.extension, self._settings)
        pattern = (
            self._settings.audio_content_pattern
            if kind is FileKind.AUDIO
            else self._settings.image_content_pattern
        )
        if pattern.search(description.lower()) is None:
            yield self._finding(subject, description)


class DecodeCheck(Check):
    name: ClassVar[str] = "decode"
    requires: ClassVar[frozenset[str]] = frozenset({ContentCheck.name})
    measurements: ClassVar[tuple[type[Measurement], ...]] = (AudioMeasurement,)

    @override
    def evaluate(
        self, subject: FileSubject, facts: MeasurementSource
    ) -> Iterator[Finding]:
        audio = facts.get(AudioMeasurement)
        if not audio.decodable:
            yield self._finding(subject, "ffmpeg cannot decode the file")
            return
        damaged = audio.damaged_frames
        if damaged == 0:
            return
        unit = "frame" if damaged == 1 else "frames"
        severity = (
            Severity.WARNING
            if damaged <= self._settings.max_damaged_frames
            else Severity.FAILURE
        )
        yield self._finding(subject, f"{damaged} damaged {unit}", severity)


class FlacCheck(Check):
    name: ClassVar[str] = "flac"
    revision: ClassVar[int] = 2
    requires: ClassVar[frozenset[str]] = frozenset({ContentCheck.name})
    measurements: ClassVar[tuple[type[Measurement], ...]] = (FlacMeasurement,)

    @override
    def applies(self, subject: FileSubject) -> bool:
        return subject.extension == FLAC_EXTENSION

    @override
    def evaluate(
        self, subject: FileSubject, facts: MeasurementSource
    ) -> Iterator[Finding]:
        measured = facts.get(FlacMeasurement)
        if measured.trailers:
            yield self._finding(
                subject, trailers_note(measured.trailers), Severity.INFO
            )
        if not measured.passed:
            yield self._finding(subject, "flac -t reports an error")


class TranscodeCheck(Check):
    """Finds the cutoff of a lossy source in each lossless file with band levels."""

    name: ClassVar[str] = "transcode"
    revision: ClassVar[int] = 2
    requires: ClassVar[frozenset[str]] = frozenset({ContentCheck.name})
    measurements: ClassVar[tuple[type[Measurement], ...]] = (
        StreamMeasurement,
        AudioMeasurement,
    )

    @override
    def measures(self, subject: FileSubject, facts: MeasurementSource) -> bool:
        return self._levels(facts) is not None

    @override
    def evaluate(
        self, subject: FileSubject, facts: MeasurementSource
    ) -> Iterator[Finding]:
        stream = facts.get(StreamMeasurement)
        levels = self._levels(facts)
        if stream.sample_rate is None or levels is None:
            return
        thresholds = CutoffThresholds(
            drop_db=self._settings.cutoff_drop_db,
            audible_dbfs=self._settings.audible_dbfs,
            min_sample_rate_hz=self._settings.min_sample_rate_hz,
        )
        edges = self._settings.band_edges_hz
        cutoff = find_cutoff(levels, edges, stream.sample_rate, thresholds)
        if cutoff is not None:
            yield self._finding(subject, cutoff.describe())

    def _levels(self, facts: MeasurementSource) -> tuple[float, ...] | None:
        stream = facts.get(StreamMeasurement)
        if stream.sample_rate is None or not is_lossless(
            stream.codec, self._settings.lossless_codecs
        ):
            return None
        return facts.get(AudioMeasurement).band_levels_dbfs


class MalwareCheck(Check):
    name: ClassVar[str] = "malware"
    skippable: ClassVar[bool] = False
    overridable: ClassVar[bool] = False
    measurements: ClassVar[tuple[type[Measurement], ...]] = (MalwareMeasurement,)
    kinds: ClassVar[frozenset[FileKind]] = frozenset(FileKind)

    @override
    def evaluate(
        self, subject: FileSubject, facts: MeasurementSource
    ) -> Iterator[Finding]:
        signature = facts.get(MalwareMeasurement).signature
        if signature is not None:
            yield self._finding(subject, signature)


# Every check, each a component of a release's plan; a check runs after those it
# requires.
CHECK_TYPES: tuple[type[Check], ...] = (
    MalwareCheck,
    ContentCheck,
    DecodeCheck,
    FlacCheck,
    TranscodeCheck,
    TypeCheck,
)

_NOT_OVERRIDABLE = frozenset(
    check.name for check in CHECK_TYPES if not check.overridable
)


def overridable(name: str) -> bool:
    """Return whether an override may accept a failure of the component ``name``.

    Only a check whose ``overridable`` is False refuses every override.
    """
    return name not in _NOT_OVERRIDABLE
