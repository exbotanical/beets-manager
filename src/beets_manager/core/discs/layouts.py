import codecs
import re
from itertools import pairwise
from pathlib import PureWindowsPath
from typing import TYPE_CHECKING

from beets_manager.common.files import file_extension
from beets_manager.core.discs.toc import DiscToc, FileToc, Toc, toc_problem

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence
    from pathlib import Path

LOG_EXTENSION = "log"
CUE_EXTENSION = "cue"
# A row of the "TOC of the extracted CD" table of an EAC or XLD log: the track, its
# start and length as times, and its start and end sectors.
TOC_ROW = re.compile(
    r"^\s*(\d+)\s*\|\s*[\d:.]+\s*\|\s*[\d:.]+\s*\|\s*(\d+)\s*\|\s*(\d+)\s*$",
    re.MULTILINE,
)
CUE_FILE = re.compile(r'^\s*FILE\s+(?:"([^"]*)"|(\S+))\s+\S+\s*$', re.IGNORECASE)
CUE_TRACK = re.compile(r"^\s*TRACK\s+(\d+)\s+(\S+)\s*$", re.IGNORECASE)
CUE_INDEX_01 = re.compile(r"^\s*INDEX\s+0?1\s+(\d+):(\d\d):(\d\d)\s*$", re.IGNORECASE)
AUDIO_TRACK = "AUDIO"
SECONDS_PER_MINUTE = 60
SECTORS_PER_SECOND = 75
BOMS = (
    (codecs.BOM_UTF8, "utf-8-sig"),
    (codecs.BOM_UTF16_LE, "utf-16"),
    (codecs.BOM_UTF16_BE, "utf-16"),
)


def disc_layout(files: Sequence[Path], audio: Sequence[Path]) -> DiscToc | FileToc:
    """Return where the tracks of the disc in ``audio`` start.

    ``files`` are the files of the disc's folder. The TOC table of the folder's
    rip logs comes first, then its cue sheet, then the audio files as one track
    each, in order. Logs or cue sheets that disagree give no layout.
    """
    logs = [path for path in files if file_extension(path) == LOG_EXTENSION]
    tocs = {(path.name, toc) for path in logs if (toc := log_toc(_text(path)))}
    if len({toc for _, toc in tocs}) == 1:
        name, toc = min(tocs, key=lambda found: found[0])
        return DiscToc(name, tuple(audio), toc)
    cues = [path for path in files if file_extension(path) == CUE_EXTENSION]
    sheets = {layout for path in cues if (layout := cue_layout(path, audio))}
    if len({(sheet.files, sheet.offsets) for sheet in sheets}) == 1:
        return min(sheets, key=lambda sheet: sheet.source)
    return FileToc("", tuple(audio), tuple((0,) for _ in audio))


def log_toc(text: str) -> Toc | None:
    """Return the TOC of the first "TOC of the extracted CD" table in a rip log.

    The table's tracks are numbered from 1, and each ends just before the next
    starts; the lead-out follows the end of the last.
    """
    rows = [(int(row[1]), int(row[2]), int(row[3])) for row in TOC_ROW.finditer(text)]
    table: list[tuple[int, int, int]] = []
    for row in rows:
        if row[0] != len(table) + 1:
            if table:
                break
            continue
        table.append(row)
    if not table:
        return None
    if any(earlier[2] + 1 != later[1] for earlier, later in pairwise(table)):
        return None
    toc = Toc(tuple(row[1] for row in table), table[-1][2] + 1)
    return toc if toc_problem(toc) is None else None


def cue_layout(path: Path, audio: Sequence[Path]) -> FileToc | None:
    """Return the layout of the cue sheet at ``path`` over the files ``audio``.

    Each FILE of the sheet is the audio file of the same name without its
    extension, and the sheet names each audio file once. Each track is AUDIO,
    numbered from 1, and starts at its INDEX 01, in the FILE before that index;
    the first starts at the first sector of the first FILE.
    """
    parsed = _cue_offsets(_text(path).splitlines())
    if parsed is None:
        return None
    names, offsets = parsed
    files = _matched(names, audio)
    if files is None or not offsets or offsets[0][:1] != (0,):
        return None
    return FileToc(path.name, files, offsets)


def _cue_offsets(
    lines: Iterable[str],
) -> tuple[tuple[str, ...], tuple[tuple[int, ...], ...]] | None:
    names: list[str] = []
    offsets: list[list[int]] = []
    tracks = 0
    awaiting_index = False
    for line in lines:
        if found := CUE_FILE.match(line):
            names.append(found[1] if found[1] is not None else found[2])
            offsets.append([])
        elif found := CUE_TRACK.match(line):
            number, kind = int(found[1]), found[2].upper()
            if awaiting_index or kind != AUDIO_TRACK or number != tracks + 1:
                return None
            tracks, awaiting_index = number, True
        elif found := CUE_INDEX_01.match(line):
            sector = _sectors(int(found[1]), int(found[2]), int(found[3]))
            if not awaiting_index or not offsets or sector is None:
                return None
            offsets[-1].append(sector)
            awaiting_index = False
    if awaiting_index or not tracks:
        return None
    return tuple(names), tuple(tuple(file) for file in offsets)


def _sectors(minutes: int, seconds: int, frames: int) -> int | None:
    if seconds >= SECONDS_PER_MINUTE or frames >= SECTORS_PER_SECOND:
        return None
    return (minutes * SECONDS_PER_MINUTE + seconds) * SECTORS_PER_SECOND + frames


def _matched(names: Sequence[str], audio: Sequence[Path]) -> tuple[Path, ...] | None:
    """Return the audio file of each name, or None unless they pair one to one."""
    by_stem: dict[str, list[Path]] = {}
    for path in audio:
        by_stem.setdefault(path.stem, []).append(path)
    found = [by_stem.get(PureWindowsPath(name).stem, []) for name in names]
    if any(len(paths) != 1 for paths in found):
        return None
    files = tuple(paths[0] for paths in found)
    return files if sorted(files) == sorted(audio) else None


def _text(path: Path) -> str:
    """Return the text of a log or cue sheet: UTF-16 or UTF-8 by its BOM, else UTF-8.

    Bytes that are not UTF-8 read as Latin-1, as Windows rippers write them; a
    file that cannot be read has no text.
    """
    try:
        data = path.read_bytes()
    except OSError:
        return ""
    for bom, encoding in BOMS:
        if data.startswith(bom):
            return data.decode(encoding, errors="replace")
    try:
        return data.decode()
    except UnicodeDecodeError:
        return data.decode("latin-1")
