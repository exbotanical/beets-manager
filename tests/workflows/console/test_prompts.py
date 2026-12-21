import io

import pytest
from rich.console import Console

from beets_manager.common.errors import NoAnswerError
from beets_manager.workflows.console.prompts import ConsolePrompter


def test_the_prompt_goes_to_the_console_and_the_answer_comes_from_stdin(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO("noise\n"))
    shown = io.StringIO()
    answer = ConsolePrompter(Console(file=shown)).ask("  category [x]: ")
    assert (answer, shown.getvalue()) == ("noise", "  category [x]: ")


@pytest.mark.parametrize(
    "prompt",
    [
        "  category [none]: ",
        "  genres [rock, 2024]: ",
        "Import 'Live [bold]1999[/bold] :fire:' as it is? [y/N]: ",
    ],
)
def test_a_terminal_shows_the_prompt_as_written(
    monkeypatch: pytest.MonkeyPatch, prompt: str
) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO("\n"))
    shown = io.StringIO()
    terminal = Console(file=shown, force_terminal=True, color_system="truecolor")
    _ = ConsolePrompter(terminal).ask(prompt)
    assert shown.getvalue() == prompt


def test_the_end_of_stdin_is_no_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    with pytest.raises(NoAnswerError):
        _ = ConsolePrompter(Console(file=io.StringIO())).ask("  replace it? [y/N]: ")
