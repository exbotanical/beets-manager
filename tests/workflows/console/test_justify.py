from pathlib import Path

import pytest

from beets_manager.workflows.console.justify import Justifier
from tests.fakes import ScriptedPrompter

SUGGESTED = "transcode: 37 dB drop at 18 kHz on 6 of 8 files"
FOLDER = Path("/downloads/album")


@pytest.mark.parametrize(
    ("answers", "expected", "asked"),
    [
        ([""], SUGGESTED, 1),
        (["exact CD rip;  checksums match "], "exact CD rip; checksums match", 1),
        (["   ", "\t", "exact CD rip"], "exact CD rip", 3),
    ],
    ids=["enter-accepts-the-suggestion", "typed-text-replaces-it", "blank-asks-again"],
)
def test_a_justification_is_the_suggestion_or_the_typed_text(
    answers: list[str], expected: str, asked: int
) -> None:
    prompter = ScriptedPrompter(list(answers))
    justifier = Justifier(prompter, lambda _: None)
    justified = justifier.justify(FOLDER, "transcode", SUGGESTED)
    assert (justified, len(prompter.prompts)) == (expected, asked)


def test_a_given_reason_asks_nothing() -> None:
    prompter = ScriptedPrompter([])
    justifier = Justifier(prompter, lambda _: None, "exact CD rip")
    justified = justifier.justify(FOLDER, "transcode", SUGGESTED)
    assert (justified, prompter.prompts) == ("exact CD rip", [])
