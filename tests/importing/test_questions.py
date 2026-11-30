from pathlib import Path

import pytest

from beets_manager.importing.plan import ImportPlan, Replacement
from beets_manager.importing.questions import Decision, InUse, Questions, Skipped
from beets_manager.runtime.errors import NoAnswerError
from tests.fakes import ScriptedPrompter

IN_USE = InUse(
    categories=frozenset({"noise", "other"}),
    genres=frozenset({"Classical", "Drone", "Minimalism"}),
)
PROPOSED = ("Minimalism", "Classical")
OLD = Replacement(album_id=7, folder=Path("/music/Old Artist/replacing"))


def _plan(
    *,
    missing: int = 0,
    category: str = "other",
    genres: tuple[str, ...] = ("Minimalism", "Classical"),
    replacement: Replacement | None = None,
) -> ImportPlan:
    return ImportPlan(
        plan_id="p",
        folder=Path("/downloads/one"),
        release_id="rel-one",
        manifest=(),
        tracks=2,
        destination=Path("music_archive/A/one"),
        files=(),
        category=category,
        genres=genres,
        missing=missing,
        missing_note="missing 1 of 3: #3 100% $5 {x}" if missing else "",
        replacement=replacement,
    )


def _ask(plan: ImportPlan, answers: list[str], *, replace: bool = False) -> object:
    said: list[str] = []
    questions = Questions(ScriptedPrompter(answers), said.append, IN_USE, replace)
    match questions.ask(plan):
        case Skipped(reason=reason):
            return reason
        case Decision(category=category, genres=genres, replace=replacing):
            return category, genres, replacing


@pytest.mark.parametrize(
    ("plan", "answers", "replace", "expected"),
    [
        # Empty answers accept the proposals.
        (_plan(), ["", ""], False, ("other", ("Minimalism", "Classical"), False)),
        (_plan(missing=1), ["n"], False, "it is incomplete"),
        (_plan(missing=1, genres=()), ["y", "", ""], False, ("other", (), False)),
        # A category no album has is asked again unless confirmed; case counts.
        (_plan(), ["Noise", "n", "noise", ""], False, ("noise", PROPOSED, False)),
        (
            _plan(),
            ["", " Drone ,, Kosmische,Drone ", "n", "Drone, Kosmische", "y"],
            False,
            ("other", ("Drone", "Kosmische"), False),
        ),
        (_plan(), ["50% off", "y", "-"], False, ("50% off", (), False)),
        (_plan(category=""), ["", "", "noise", ""], False, ("noise", PROPOSED, False)),
        (
            _plan(replacement=OLD),
            [],
            False,
            "it replaces an album; rerun with --replace",
        ),
        (_plan(replacement=OLD), ["n"], True, "the replacement was refused"),
        (_plan(replacement=OLD), ["yes", "", ""], True, ("other", PROPOSED, True)),
    ],
)
def test_answers_decide_the_import(
    plan: ImportPlan, answers: list[str], *, replace: bool, expected: object
) -> None:
    assert _ask(plan, answers, replace=replace) == expected


def test_no_answer_raises() -> None:
    with pytest.raises(NoAnswerError):
        _ = _ask(_plan(), [])


def test_fields_are_literal() -> None:
    decision = Decision(_plan(missing=1), "50% off", (), replace=False)
    assert decision.fields() == {
        "archive": 1,
        "category": "50% off",
        "missing": 1,
        "genres": (),
        "missing_note": "missing 1 of 3: #3 100% $5 {x}",
    }


def test_prompts_and_notices_read_as_soulseek_import() -> None:
    prompter = ScriptedPrompter(["y", "Noise", "y", "Kosmische", "y"])
    said: list[str] = []
    _ = Questions(prompter, said.append, IN_USE, replace_allowed=False).ask(
        _plan(missing=1)
    )
    assert (prompter.prompts, said) == (
        [
            "  missing 1 of 3: #3 100% $5 {x}; import it incomplete? [y/N]: ",
            "  category [other]: ",
            "  use Noise anyway? [y/N]: ",
            "  genres [Minimalism, Classical]: ",
            "  use Kosmische anyway? [y/N]: ",
        ],
        [
            "\n/downloads/one\n  -> music_archive/A/one",
            "  no album has category Noise; in use: noise, other",
            "  no album has the genre Kosmische",
        ],
    )
