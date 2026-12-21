from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from beets_manager.actions.import_.manual import ManualDescriber
from beets_manager.actions.import_.sheet import ERROR_PREFIX
from beets_manager.common.errors import EditorError
from tests.fakes import ScriptedEditor

if TYPE_CHECKING:
    from collections.abc import Sequence

VALID = "valid\n"
FILES = ("01.flac", "02.flac")


@dataclass
class FakeSheets:
    """Sheets in memory; a sheet is valid when its lines but comments are VALID."""

    stored: dict[str, str] = field(default_factory=dict[str, str])

    def release_id(self, files: Sequence[Path]) -> str:
        return f"manual-{len(files)}"

    def draft(self, release_id: str, files: Sequence[Path]) -> str:
        return self.stored.get(release_id, f"draft of {len(files)} files\n")

    def problems(self, text: str, tracks: int) -> tuple[str, ...]:
        lines = [line for line in text.splitlines(keepends=True) if line[:1] != "#"]
        valid = "".join(lines) == VALID and tracks == len(FILES)
        return () if valid else ("invalid",)

    def store(self, release_id: str, text: str) -> None:
        self.stored[release_id] = text


def _describe(
    sheets: FakeSheets, edits: list[str | None]
) -> tuple[str, ScriptedEditor]:
    editor = ScriptedEditor(edits)
    release_id = ManualDescriber(sheets, editor).describe([Path(f) for f in FILES])
    return release_id, editor


def test_an_invalid_sheet_is_edited_again_with_its_errors_first() -> None:
    sheets = FakeSheets()
    release_id, editor = _describe(sheets, ["broken\n", f"{ERROR_PREFIX}x\n{VALID}"])
    assert (
        release_id,
        editor.seen,
        sheets.stored,
        editor.finished,
    ) == (
        "manual-2",
        ["draft of 2 files\n", f"{ERROR_PREFIX}invalid\nbroken\n"],
        {"manual-2": VALID},
        True,
    )


def test_a_described_release_starts_from_its_stored_sheet() -> None:
    sheets = FakeSheets({"manual-2": "earlier\n"})
    _, editor = _describe(sheets, [VALID])
    assert editor.seen == ["earlier\n"]


def test_quitting_the_sheet_stores_nothing() -> None:
    sheets = FakeSheets()
    with pytest.raises(EditorError):
        _ = _describe(sheets, [])
    assert sheets.stored == {}
