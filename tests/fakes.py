import time
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from io import BytesIO
from typing import TYPE_CHECKING

from beets import __version__ as beets_version

from beets_manager.checks.analyzers import AnalyzerContext
from beets_manager.config.loader import load_settings
from beets_manager.errors import NoAnswerError, RuleError
from beets_manager.library.records import AlbumRecord, ItemRecord
from beets_manager.library.selectors import (
    AllOf,
    FieldEquals,
    ItemsUnder,
    QueryWords,
    Selector,
)
from beets_manager.runtime.processes import StreamedCommand, ToolSet
from beets_manager.tools import Tool

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence
    from pathlib import Path
    from typing import BinaryIO

    from beets_manager.checks.measurements import Measurement
    from beets_manager.config.model import CheckSettings
    from beets_manager.library.backend import FieldValue

TOOL_PATHS: Mapping[Tool, str] = {tool: f"/fake/bin/{tool}" for tool in Tool}


@dataclass(frozen=True, slots=True)
class Recording:
    returncode: int = 0
    stdout: bytes = b""
    stderr: bytes = b""
    seconds: float = 0


@dataclass(frozen=True, slots=True)
class RecordedRunner:
    """Answers each command with the first recording whose pattern it matches.

    A pattern is a sequence of globs that must match argv elements in order, not
    necessarily adjacent ones.
    """

    recordings: Sequence[tuple[tuple[str, ...], Recording]]

    def stream[T](
        self, argv: Sequence[str], consume: Callable[[BinaryIO], T]
    ) -> StreamedCommand[T]:
        command = tuple(argv)
        for pattern, recording in self.recordings:
            if _matches(pattern, command):
                time.sleep(recording.seconds)
                value = consume(BytesIO(recording.stdout))
                return StreamedCommand(
                    command, recording.returncode, recording.stderr, value
                )
        raise LookupError(command)


def _matches(pattern: Sequence[str], argv: Sequence[str]) -> bool:
    remaining = iter(argv)
    return all(any(fnmatchcase(arg, glob) for arg in remaining) for glob in pattern)


def version_recordings(
    ffmpeg: str = "ffmpeg version 8.0", clamav_date: str = "no date"
) -> list[tuple[tuple[str, ...], Recording]]:
    return [
        (
            ("*/beet", "version"),
            Recording(stdout=f"beets version {beets_version}\nPython\n".encode()),
        ),
        (("*/file", "--version"), Recording(stdout=b"file-5.46\nmagic\n")),
        (("*/ffprobe", "-version"), Recording(stdout=b"ffprobe version 8.0\n")),
        (("*/ffmpeg", "-version"), Recording(stdout=f"{ffmpeg}\nbuilt\n".encode())),
        (("*/flac", "--version"), Recording(stdout=b"flac 1.5.0\n")),
        (
            ("*/clamscan", "--version"),
            Recording(stdout=f"ClamAV 1.5.4/28194/{clamav_date}\n".encode()),
        ),
    ]


def check_settings() -> CheckSettings:
    return load_settings(None).check


def analyzer_context(
    runner: RecordedRunner,
    notices: list[str] | None = None,
    clock: Callable[[], float] | None = None,
    tools: Mapping[Tool, str] = TOOL_PATHS,
) -> AnalyzerContext:
    sink = notices if notices is not None else []
    if clock is None:
        return AnalyzerContext(runner, ToolSet(tools), check_settings(), sink.append)
    return AnalyzerContext(runner, ToolSet(tools), check_settings(), sink.append, clock)


@dataclass(frozen=True, slots=True)
class StaticFacts:
    """Serves fixed measurements, as a measured file would."""

    measurements: Sequence[Measurement]

    def get[M: Measurement](self, model: type[M]) -> M:
        for measurement in self.measurements:
            if isinstance(measurement, model):
                return measurement
        raise LookupError(model)


def album_record(
    album_id: int, albumartist: str, album: str, path: Path
) -> AlbumRecord:
    return AlbumRecord(
        id=album_id,
        albumartist=albumartist,
        album=album,
        year=2000,
        mb_albumid=f"rel-{album_id}",
        path=path,
        artpath=None,
        genres=(),
        category="",
        archive=False,
        missing=0,
        missing_note="",
    )


TEXT_FIELDS: Mapping[str, Callable[[AlbumRecord], str]] = {
    "albumartist": lambda album: album.albumartist,
    "album": lambda album: album.album,
    "mb_albumid": lambda album: album.mb_albumid,
}


@dataclass
class FakeLibrary:
    """An in-memory ``LibraryBackend``; a query is its text and the ids it selects."""

    directory: Path
    records: dict[int, AlbumRecord]
    items: dict[int, ItemRecord] = field(default_factory=dict[int, ItemRecord])
    queries: Mapping[str, frozenset[int]] = field(
        default_factory=dict[str, frozenset[int]]
    )

    @classmethod
    def of(cls, directory: Path, albums: Sequence[AlbumRecord]) -> FakeLibrary:
        items = {
            album.id: ItemRecord(
                id=album.id,
                album_id=album.id,
                path=album.path / "01.flac",
                title="One",
                disc=1,
                track=1,
            )
            for album in albums
            if album.path is not None
        }
        return cls(directory, {album.id: album for album in albums}, items)

    def albums(self, selector: Selector | None = None) -> list[AlbumRecord]:
        return [
            album
            for _, album in sorted(self.records.items())
            if selector is None or self._selects(selector, album)
        ]

    def album(self, album_id: int) -> AlbumRecord | None:
        return self.records.get(album_id)

    def album_items(self, album_id: int) -> list[ItemRecord]:
        return [item for item in self.items.values() if item.album_id == album_id]

    def items_under(self, path: Path) -> list[ItemRecord]:
        return [item for item in self.items.values() if item.path.is_relative_to(path)]

    def set_fields(self, album_id: int, fields: Mapping[str, FieldValue]) -> None:
        album = self.records[album_id]
        self.records[album_id] = AlbumRecord.model_validate(
            {**album.model_dump(), **fields}
        )

    def remove_album(self, album_id: int) -> None:
        _ = self.records.pop(album_id, None)
        for item in self.album_items(album_id):
            del self.items[item.id]

    def move_album(self, album_id: int) -> AlbumRecord:
        return self.records[album_id]

    def parse_query(self, text: str) -> QueryWords:
        if text not in self.queries:
            raise RuleError(text)
        return QueryWords((text,))

    def _selects(self, selector: Selector, album: AlbumRecord) -> bool:
        match selector:
            case FieldEquals(field=name, value=value):
                return TEXT_FIELDS[name](album) == value
            case AllOf(parts=parts):
                return all(self._selects(part, album) for part in parts)
            case ItemsUnder(path=path):
                return any(
                    item.path.is_relative_to(path)
                    for item in self.album_items(album.id)
                )
            case QueryWords(words=words):
                return album.id in self.queries[" ".join(words)]


def content_mime_type(path: Path) -> str:
    """Judge a file by its first bytes, as a fake of file --mime-type: jpeg or png."""
    head = path.read_bytes()[:4]
    return {b"jpeg": "image/jpeg", b"png ": "image/png"}.get(head, "text/plain")


@dataclass
class ScriptedPrompter:
    """Answers each question with the next scripted answer; then, as at EOF, none."""

    answers: list[str]
    prompts: list[str] = field(default_factory=list[str])

    def ask(self, prompt: str) -> str:
        self.prompts.append(prompt)
        if not self.answers:
            raise NoAnswerError(prompt)
        return self.answers.pop(0)
