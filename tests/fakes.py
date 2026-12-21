import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from beets import __version__ as beets_version
from music_manager_runtime.dependencies import inspect_programs
from music_manager_runtime.processes import FileSlice, StreamedCommand
from music_manager_runtime.testing import RecordedRunner, Recording, fake_tools

from beets_manager.common.errors import EditorError, NoAnswerError, RuleError
from beets_manager.common.tools import Tool, programs
from beets_manager.core.checks.analyzers import AnalyzerContext
from beets_manager.core.library.records import AlbumRecord, ItemRecord
from beets_manager.core.library.selectors import (
    AllOf,
    FieldEquals,
    ItemsUnder,
    QueryWords,
    Selector,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping, Sequence
    from typing import BinaryIO

    from music_manager_runtime.processes import CommandRunner

    from beets_manager.core.checks.measurements import Measurement
    from beets_manager.core.config.model import CheckSettings
    from beets_manager.core.library.backend import FieldValue

ALL_TOOLS = frozenset(Tool)

type Recordings = Sequence[tuple[tuple[str, ...], Recording]]


def piped(path: object, length: object = "*") -> str:
    """Return the argument that stands for a slice of ``path`` on standard input."""
    return f"<{path}:{length}"


@dataclass
class PipedRunner:
    """Answers as ``RecordedRunner`` does, matching standard input as well.

    A command with ``stdin`` matches as if ``piped(path, length)`` followed its
    last argument. ``commands`` records each command and its standard input.
    """

    recordings: Recordings
    commands: list[tuple[tuple[str, ...], FileSlice | None]] = field(
        default_factory=list[tuple[tuple[str, ...], FileSlice | None]]
    )

    def stream[T](
        self,
        argv: Sequence[str],
        consume: Callable[[BinaryIO], T],
        *,
        stdin: FileSlice | None = None,
    ) -> StreamedCommand[T]:
        command = tuple(argv)
        self.commands.append((command, stdin))
        matched = (
            command if stdin is None else (*command, piped(stdin.path, stdin.length))
        )
        answer = RecordedRunner(self.recordings).stream(matched, consume, stdin=stdin)
        return StreamedCommand(command, answer.returncode, answer.stderr, answer.value)


def version_recordings(
    ffmpeg: str = "ffmpeg version 8.0", clamav_date: str = "no date"
) -> list[tuple[tuple[str, ...], Recording]]:
    return [
        (
            ("*/adb", "version"),
            Recording(stdout=b"Android Debug Bridge version 1.0.41\nVersion 37.0.1\n"),
        ),
        (
            ("*/beet", "version"),
            Recording(stdout=f"beets version {beets_version}\nPython\n".encode()),
        ),
        (("*/file", "--version"), Recording(stdout=b"file-5.46\nmagic\n")),
        (("*/ffprobe", "-version"), Recording(stdout=b"ffprobe version 8.0\n")),
        (("*/ffmpeg", "-version"), Recording(stdout=f"{ffmpeg}\nbuilt\n".encode())),
        (("*/flac", "--version"), Recording(stdout=b"flac 1.5.0\n")),
        (
            ("*/clam*scan", "--version"),
            Recording(stdout=f"ClamAV 1.5.4/28194/{clamav_date}\n".encode()),
        ),
    ]


def analyzer_context(
    check: CheckSettings,
    runner: CommandRunner,
    notices: list[str] | None = None,
    clock: Callable[[], float] | None = None,
    tools: Iterable[Tool] = ALL_TOOLS,
) -> AnalyzerContext:
    wanted = tuple(tools)
    # The runner runs nothing, so the fake programs need to exist only to be found.
    with tempfile.TemporaryDirectory() as directory:
        search_path = fake_tools(Path(directory), wanted)
        report = inspect_programs(programs(wanted), runner, search_path)
    sink = notices if notices is not None else []
    if clock is None:
        return AnalyzerContext(runner, report, check, sink.append)
    return AnalyzerContext(runner, report, check, sink.append, clock)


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
        manual_id="",
        discogs_albumid=0,
        path=path,
        artpath=None,
        genres=(),
        category="",
        missing=0,
        missing_note="",
        check_overrides="",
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
                format="FLAC",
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


@dataclass
class ScriptedEditor:
    """Saves each scripted text in turn, None as the text it got; then, stops."""

    edits: list[str | None]
    seen: list[str] = field(default_factory=list[str])
    finished: bool = False

    def edit(self, text: str) -> str:
        self.seen.append(text)
        if not self.edits:
            raise EditorError(text)
        edit = self.edits.pop(0)
        return text if edit is None else edit

    def finish(self) -> None:
        self.finished = True
