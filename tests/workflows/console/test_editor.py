from typing import TYPE_CHECKING

import pytest
from music_manager_runtime.errors import UsageError

from beets_manager.common.errors import EditorError
from beets_manager.workflows.console.editor import FileEditor, ensure_terminal
from tests.editor import EditingPrompter, Pipe, Tty, sheet_path
from tests.fakes import ScriptedPrompter

if TYPE_CHECKING:
    from pathlib import Path


def _editor(
    tmp_path: Path, edits: list[str | None], *, keep: bool = False
) -> tuple[FileEditor, EditingPrompter, list[str]]:
    said: list[str] = []
    prompter = EditingPrompter([], edits)
    return (
        FileEditor(tmp_path / "import", prompter, said.append, keep=keep),
        prompter,
        said,
    )


def test_each_edit_rewrites_one_file_and_waits_for_enter(tmp_path: Path) -> None:
    editor, prompter, _ = _editor(tmp_path, ["first\n", None])
    edited = [editor.edit("proposed\n"), editor.edit("# ERROR: x\nfirst\n")]
    paths = {sheet_path(prompt) for prompt in prompter.prompts}
    (path,) = paths
    assert (
        edited,
        prompter.seen,
        path.parent == tmp_path / "import",
        path.suffix,
        prompter.prompts[0],
    ) == (
        ["first\n", "# ERROR: x\nfirst\n"],
        ["proposed\n", "# ERROR: x\nfirst\n"],
        True,
        ".toml",
        f"edit {path}, save it, then press Enter; q then Enter imports nothing: ",
    )


@pytest.mark.parametrize("answers", [["q"], [" Q "], []], ids=["q", "Q", "eof"])
def test_q_or_the_end_of_input_edits_nothing(
    tmp_path: Path, answers: list[str]
) -> None:
    editor = FileEditor(
        tmp_path / "import", ScriptedPrompter(answers), list[str]().append, keep=False
    )
    with pytest.raises(EditorError):
        _ = editor.edit("proposed\n")


@pytest.mark.parametrize(
    ("keep", "exists", "notice"),
    [
        (False, False, "removed the sheet {path}"),
        (True, True, "the sheet stays at {path}"),
    ],
    ids=["removed", "kept"],
)
def test_the_accepted_sheet_is_removed_unless_kept(
    tmp_path: Path, *, keep: bool, exists: bool, notice: str
) -> None:
    editor, prompter, said = _editor(tmp_path, [None], keep=keep)
    _ = editor.edit("proposed\n")
    editor.finish()
    path = sheet_path(prompter.prompts[0])
    assert (path.exists(), said) == (exists, [notice.format(path=path)])


def test_without_a_terminal_the_sheet_is_a_usage_error() -> None:
    ensure_terminal(Tty())
    with pytest.raises(UsageError):
        ensure_terminal(Pipe())
