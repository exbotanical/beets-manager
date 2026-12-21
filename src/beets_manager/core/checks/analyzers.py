import hashlib
import heapq
import re
import tempfile
import threading
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from fnmatch import fnmatchcase
from functools import cached_property
from typing import TYPE_CHECKING, BinaryIO, ClassVar, Protocol, override

import numpy as np
from music_manager_runtime.processes import (
    CommandRunner,
    CompletedCommand,
    FileSlice,
    ToolSet,
    capture,
)
from pydantic import BaseModel, ConfigDict

from beets_manager.common.errors import ToolError
from beets_manager.common.files import file_extension
from beets_manager.common.tools import Tool, status_of
from beets_manager.core.checks.flacfile import UNSET_MD5, stream_bounds, streaminfo_md5
from beets_manager.core.checks.measurements import (
    MALWARE_ANALYZER,
    AudioMeasurement,
    ContentMeasurement,
    FlacMeasurement,
    MalwareMeasurement,
    Measurement,
    StreamMeasurement,
)
from beets_manager.core.checks.spectrum import CHUNK_BYTES, BandAccumulator

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence
    from pathlib import Path

    from music_manager_runtime.dependencies import DependencyReport
    from music_manager_runtime.fs import Digest, FileStamp

    from beets_manager.core.config.model import CheckSettings

VERSION_DIGEST_LENGTH = 16
IMAGE_DECODER_LINE = re.compile(r"^\[(png|mjpeg|bmp|gif|webp|tiff) @ ")
DAMAGED_FRAME_LINE = "Error submitting packet to decoder"
CLAMAV_FOUND_SUFFIX = " FOUND"
CLAMAV_STATUSES = frozenset({0, 1})
CLAMAV_DATE_FORMAT = "%a %b %d %H:%M:%S %Y"
SECONDS_PER_DAY = 86_400
# Each clamdscan process scans its files one at a time, so several run at once; with
# this many chunks per process, the progress advances as each chunk finishes.
CHUNKS_PER_SCAN = 16
# The output options of the decode: mono float32 PCM on stdout, or every audio stream
# decoded and hashed, which prints SHA256=HEX on stdout.
PCM_OUTPUT = ("-map", "0:a:0", "-ac", "1", "-f", "f32le", "-")
HASH_OUTPUT = ("-map", "0:a", "-f", "hash", "-hash", "sha256", "-")
HASH_LINE = re.compile(r"^SHA256=([0-9a-f]{64})$", re.MULTILINE)


@dataclass(frozen=True, slots=True)
class FileSubject:
    path: Path
    digest: Digest
    stamp: FileStamp

    @property
    def size(self) -> int:
        return self.stamp.size

    @property
    def extension(self) -> str:
        return file_extension(self.path)


@dataclass(frozen=True, slots=True)
class AnalyzerContext:
    runner: CommandRunner
    programs: DependencyReport[Tool]
    settings: CheckSettings
    notify: Callable[[str], None]
    clock: Callable[[], float] = time.time

    @property
    def tools(self) -> ToolSet[Tool]:
        return self.programs.tools

    def version_line(self, tool: Tool) -> str:
        status = status_of(self.programs, tool)
        if status.version_line is None or status.severity == "failure":
            raise ToolError(status.describe())
        return status.version_line


@dataclass(frozen=True, slots=True)
class BatchPlan:
    """The chunks that ``measure_many`` measures, and how many it measures at once."""

    chunks: tuple[tuple[FileSubject, ...], ...]
    concurrency: int


class MeasurementSource(Protocol):
    def get[M: Measurement](self, model: type[M]) -> M: ...


class Analyzer[M: Measurement](ABC):
    """Measures one property of a file; the measurement depends only on content."""

    name: ClassVar[str]
    model: ClassVar[type[Measurement]]
    tools: ClassVar[frozenset[Tool]] = frozenset()
    optional_tools: ClassVar[frozenset[Tool]] = frozenset()
    depends_on: ClassVar[tuple[type[Measurement], ...]] = ()

    def __init__(self, context: AnalyzerContext) -> None:
        self._context: AnalyzerContext = context

    @classmethod
    def version_tools(cls) -> frozenset[Tool]:
        return frozenset()

    @abstractmethod
    def version(self) -> str: ...

    @abstractmethod
    def measure(self, subject: FileSubject, facts: MeasurementSource) -> M: ...

    def _tool(self, tool: Tool) -> str:
        return self._context.tools.path(tool)


class BatchAnalyzer[M: Measurement](Analyzer[M], ABC):
    """Measures many files per tool invocation, on threads of its own."""

    @abstractmethod
    def plan(self, subjects: Sequence[FileSubject], workers: int) -> BatchPlan: ...

    @abstractmethod
    def measure_many(self, subjects: Sequence[FileSubject]) -> Mapping[Digest, M]: ...

    def reserved_cores(self) -> int:
        return 0

    @override
    def measure(self, subject: FileSubject, facts: MeasurementSource) -> M:
        return self.measure_many([subject])[subject.digest]


class ToolAnalyzer[M: Measurement](Analyzer[M], ABC):
    """Versions measurements by a revision, the tool's version line, and parameters."""

    revision: ClassVar[int]
    version_tool: ClassVar[Tool]

    @classmethod
    @override
    def version_tools(cls) -> frozenset[Tool]:
        return frozenset({cls.version_tool})

    @override
    def version(self) -> str:
        return self._version

    def parameters(self) -> tuple[str, ...]:
        return ()

    @cached_property
    def _version(self) -> str:
        first_line = self._context.version_line(self.version_tool)
        material = "\n".join((first_line, *self.parameters())).encode()
        digest = hashlib.sha256(material).hexdigest()[:VERSION_DIGEST_LENGTH]
        return f"{self.revision}:{digest}"


def decode_argv(ffmpeg: str, path: Path) -> list[str]:
    return [ffmpeg, "-nostdin", "-threads", "1", "-v", "repeat+error", "-i", str(path)]


def is_lossless(codec: str | None, patterns: Sequence[str]) -> bool:
    return codec is not None and any(fnmatchcase(codec, glob) for glob in patterns)


def count_damaged_frames(stderr: bytes) -> int:
    errors = [
        line
        for line in stderr.decode(errors="replace").splitlines()
        if line and not IMAGE_DECODER_LINE.match(line)
    ]
    return sum(DAMAGED_FRAME_LINE in line for line in errors) or len(errors)


class ContentAnalyzer(ToolAnalyzer[ContentMeasurement]):
    name: ClassVar[str] = "content"
    model: ClassVar[type[Measurement]] = ContentMeasurement
    tools: ClassVar[frozenset[Tool]] = frozenset({Tool.FILE})
    revision: ClassVar[int] = 1
    version_tool: ClassVar[Tool] = Tool.FILE

    @override
    def measure(
        self, subject: FileSubject, facts: MeasurementSource
    ) -> ContentMeasurement:
        argv = [self._tool(Tool.FILE), "-b", "--", str(subject.path)]
        result = capture(self._context.runner, argv)
        if result.returncode != 0:
            message = f"file exited with status {result.returncode} on {subject.path}"
            raise ToolError(message)
        description = result.stdout.decode(errors="replace").strip()
        return ContentMeasurement(description=description)


class _ProbedStream(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="ignore")
    codec_name: str | None = None
    sample_rate: int | None = None


class _ProbeOutput(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="ignore")
    streams: tuple[_ProbedStream, ...] = ()


class StreamAnalyzer(ToolAnalyzer[StreamMeasurement]):
    name: ClassVar[str] = "stream"
    model: ClassVar[type[Measurement]] = StreamMeasurement
    tools: ClassVar[frozenset[Tool]] = frozenset({Tool.FFPROBE})
    revision: ClassVar[int] = 1
    version_tool: ClassVar[Tool] = Tool.FFPROBE

    @override
    def measure(
        self, subject: FileSubject, facts: MeasurementSource
    ) -> StreamMeasurement:
        argv = [
            self._tool(Tool.FFPROBE),
            *("-v", "error", "-select_streams", "a"),
            *("-show_entries", "stream=codec_name,sample_rate", "-of", "json"),
            *("-i", str(subject.path)),
        ]
        result = capture(self._context.runner, argv)
        if result.returncode != 0:
            return StreamMeasurement(codec=None, sample_rate=None, audio_streams=0)
        streams = _ProbeOutput.model_validate_json(result.stdout).streams
        first = streams[0] if streams else _ProbedStream()
        return StreamMeasurement(
            codec=first.codec_name,
            sample_rate=first.sample_rate,
            audio_streams=len(streams),
        )


class AudioAnalyzer(ToolAnalyzer[AudioMeasurement]):
    """Decodes the audio once: to PCM for band levels when lossless, else to a hash.

    The audio key is the FLAC STREAMINFO MD5 when the file sets one; otherwise
    the SHA-256 of the decoded PCM: of the mono float32 samples that the band
    levels read, or of every stream that ffmpeg's hash muxer read.
    """

    name: ClassVar[str] = "audio"
    model: ClassVar[type[Measurement]] = AudioMeasurement
    tools: ClassVar[frozenset[Tool]] = frozenset({Tool.FFMPEG})
    depends_on: ClassVar[tuple[type[Measurement], ...]] = (StreamMeasurement,)
    revision: ClassVar[int] = 3
    version_tool: ClassVar[Tool] = Tool.FFMPEG

    @override
    def parameters(self) -> tuple[str, ...]:
        settings = self._context.settings
        return (
            f"numpy {np.__version__}",
            f"bands {list(settings.band_edges_hz)}",
            f"chunk {CHUNK_BYTES}",
            f"lossless {list(settings.lossless_codecs)}",
        )

    @override
    def measure(
        self, subject: FileSubject, facts: MeasurementSource
    ) -> AudioMeasurement:
        stream = facts.get(StreamMeasurement)
        settings = self._context.settings
        decode = decode_argv(self._tool(Tool.FFMPEG), subject.path)
        bands: tuple[float, ...] | None = None
        pcm_sha256: str | None = None
        if (
            stream.audio_streams == 1
            and stream.sample_rate is not None
            and is_lossless(stream.codec, settings.lossless_codecs)
        ):
            pcm = self._context.runner.stream([*decode, *PCM_OUTPUT], _accumulate)
            returncode, stderr = pcm.returncode, pcm.stderr
            if returncode == 0:
                edges = settings.band_edges_hz
                bands = pcm.value.bands.band_levels_dbfs(stream.sample_rate, edges)
                pcm_sha256 = pcm.value.sha256
        else:
            hashed = capture(self._context.runner, [*decode, *HASH_OUTPUT])
            returncode, stderr = hashed.returncode, hashed.stderr
            pcm_sha256 = hashed_pcm_sha256(hashed)
        decodable = returncode == 0
        return AudioMeasurement(
            decodable=decodable,
            damaged_frames=count_damaged_frames(stderr) if decodable else 0,
            band_levels_dbfs=bands,
            audio_key=audio_key(flac_streaminfo_md5(subject.path), pcm_sha256),
        )


class FlacAnalyzer(ToolAnalyzer[FlacMeasurement]):
    """Tests the FLAC stream without the tags after it, in which flac loses sync.

    flac reads the stream from a pipe, so that one run tests every file the same
    way, with or without trailing tags.
    """

    name: ClassVar[str] = "flac"
    model: ClassVar[type[Measurement]] = FlacMeasurement
    tools: ClassVar[frozenset[Tool]] = frozenset({Tool.FLAC})
    revision: ClassVar[int] = 2
    version_tool: ClassVar[Tool] = Tool.FLAC

    @override
    def measure(
        self, subject: FileSubject, facts: MeasurementSource
    ) -> FlacMeasurement:
        bounds = stream_bounds(subject.path)
        argv = [self._tool(Tool.FLAC), "-t", "-s", "-"]
        stream = FileSlice(subject.path, bounds.end)
        result = capture(self._context.runner, argv, stdin=stream)
        return FlacMeasurement(passed=result.returncode == 0, trailers=bounds.trailers)


class MalwareAnalyzer(BatchAnalyzer[MalwareMeasurement]):
    """Scans with clamd when it answers, else with clamscan; results never expire."""

    name: ClassVar[str] = MALWARE_ANALYZER
    model: ClassVar[type[Measurement]] = MalwareMeasurement
    tools: ClassVar[frozenset[Tool]] = frozenset({Tool.CLAMSCAN})
    optional_tools: ClassVar[frozenset[Tool]] = frozenset({Tool.CLAMDSCAN})

    def __init__(self, context: AnalyzerContext) -> None:
        super().__init__(context)
        # Each command builds one analyzer, which judges the signatures once.
        self._signatures_judged: bool = False
        self._signatures_lock: threading.Lock = threading.Lock()

    @override
    def version(self) -> str:
        return self.name

    @override
    def reserved_cores(self) -> int:
        return int(self._uses_clamscan)

    @override
    def plan(self, subjects: Sequence[FileSubject], workers: int) -> BatchPlan:
        if self._uses_clamscan:
            # clamscan loads the signatures in each process.
            return BatchPlan((tuple(subjects),), 1)
        scans = min(workers, self._context.settings.malware_parallel_scans)
        return BatchPlan(balanced_chunks(subjects, scans * CHUNKS_PER_SCAN), scans)

    @override
    def measure_many(
        self, subjects: Sequence[FileSubject]
    ) -> Mapping[Digest, MalwareMeasurement]:
        self._warn_old_signatures()
        paths = [str(subject.path) for subject in subjects]
        unlisted = [path for path in paths if "\n" in path]
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", errors="surrogateescape"
        ) as listing:
            _ = listing.writelines(f"{path}\n" for path in paths if "\n" not in path)
            listing.flush()
            argv = [
                *self._scanner,
                *("--infected", "--no-summary", f"--file-list={listing.name}"),
                *(["--", *unlisted] if unlisted else []),
            ]
            result = capture(self._context.runner, argv)
        if result.returncode not in CLAMAV_STATUSES:
            message = f"{argv[0]} exited with status {result.returncode}"
            raise ToolError(message)
        output = result.stdout.decode(errors="surrogateescape")
        signatures = parse_clamav_findings(output, paths)
        return {
            subject.digest: MalwareMeasurement(
                signature=signatures.get(str(subject.path))
            )
            for subject in subjects
        }

    @cached_property
    def _scanner(self) -> tuple[str, ...]:
        tools = self._context.tools
        if tools.has(Tool.CLAMDSCAN):
            clamdscan = tools.path(Tool.CLAMDSCAN)
            if (
                capture(self._context.runner, [clamdscan, "--ping", "1"]).returncode
                == 0
            ):
                return (clamdscan, "--fdpass")
        self._context.notify(
            "clamd does not answer, so clamscan scans the files one at a time"
        )
        return (self._tool(Tool.CLAMSCAN),)

    @property
    def _uses_clamscan(self) -> bool:
        return self._scanner[0] == self._tool(Tool.CLAMSCAN)

    def _warn_old_signatures(self) -> None:
        with self._signatures_lock:
            if self._signatures_judged:
                return
            self._signatures_judged = True
        version_line = self._context.version_line(Tool.CLAMSCAN)
        age_days = signature_age_days(version_line, self._context.clock())
        if (
            age_days is not None
            and age_days > self._context.settings.signature_max_age_days
        ):
            self._context.notify(old_signatures_notice(age_days))


def balanced_chunks(
    subjects: Sequence[FileSubject], count: int
) -> tuple[tuple[FileSubject, ...], ...]:
    """Split ``subjects`` into at most ``count`` chunks of similar total size.

    Each file, largest first, joins the chunk with the fewest bytes so far, and of
    those the chunk with the fewest files, so that no chunk is empty.
    """
    chunks: list[list[FileSubject]] = [[] for _ in range(min(count, len(subjects)))]
    loads = [(0, 0, index) for index in range(len(chunks))]
    for subject in sorted(subjects, key=lambda subject: subject.size, reverse=True):
        size, files, index = heapq.heappop(loads)
        chunks[index].append(subject)
        heapq.heappush(loads, (size + subject.size, files + 1, index))
    return tuple(tuple(chunk) for chunk in chunks)


def signature_age_days(version_line: str, now: float) -> int | None:
    """Return the age of the signatures that ``clamscan --version`` reports, if any.

    The line reads "ClamAV 1.5.4/28194/Tue Nov 24 22:26:59 2026".
    """
    built_text = version_line.strip().rpartition("/")[2]
    try:
        built = time.mktime(time.strptime(built_text, CLAMAV_DATE_FORMAT))
    except ValueError:
        return None
    return int((now - built) // SECONDS_PER_DAY)


def old_signatures_notice(age_days: int) -> str:
    return f"the ClamAV signatures are {age_days} days old; run sudo freshclam"


def parse_clamav_findings(output: str, paths: Sequence[str]) -> dict[str, str]:
    # Each finding reads "PATH: SIGNATURE FOUND". Longer paths match first, so that a
    # path that extends another path with ": " is attributed to itself.
    remaining = f"\n{output}"
    found: dict[str, str] = {}
    for path in sorted(set(paths), key=len, reverse=True):
        prefix = re.escape(f"\n{path}: ")
        suffix = re.escape(CLAMAV_FOUND_SUFFIX)
        if match := re.search(f"{prefix}([^\n]*){suffix}(?=\n|$)", remaining):
            found[path] = match.group(1)
            remaining = remaining[: match.start()] + remaining[match.end() :]
    return found


def flac_streaminfo_md5(path: Path) -> bytes | None:
    """Return the STREAMINFO MD5 of a FLAC file; None when unset or not FLAC.

    The FLAC stream starts after any ID3v2 tags. A file that cannot be read has
    none; the decode reports why.
    """
    try:
        start = stream_bounds(path).start
        md5 = None if start is None else streaminfo_md5(path, start)
    except OSError:
        return None
    return None if md5 == UNSET_MD5 else md5


def hashed_pcm_sha256(hashed: CompletedCommand) -> str | None:
    """Return the SHA-256 that ffmpeg's hash muxer printed; None when it failed."""
    found = HASH_LINE.search(hashed.stdout.decode(errors="replace"))
    return None if found is None or hashed.returncode else found.group(1)


def audio_key(streaminfo_md5: bytes | None, pcm_sha256: str | None) -> str | None:
    if streaminfo_md5 is not None:
        return f"flac-md5 {streaminfo_md5.hex()}"
    return None if pcm_sha256 is None else f"pcm-sha256 {pcm_sha256}"


@dataclass(frozen=True, slots=True)
class _Decoded:
    bands: BandAccumulator
    sha256: str


def _accumulate(output: BinaryIO) -> _Decoded:
    bands = BandAccumulator()
    digest = hashlib.sha256()
    while chunk := output.read(CHUNK_BYTES):
        digest.update(chunk)
        bands.add(np.frombuffer(chunk, dtype=np.float32))
    return _Decoded(bands, digest.hexdigest())


ANALYZER_TYPES: tuple[type[Analyzer[Measurement]], ...] = (
    ContentAnalyzer,
    StreamAnalyzer,
    AudioAnalyzer,
    FlacAnalyzer,
    MalwareAnalyzer,
)
