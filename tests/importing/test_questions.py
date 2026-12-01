from pathlib import Path

import pytest

from beets_manager.errors import NoAnswerError
from beets_manager.importing.plan import ImportPlan, Proposed, Replacement
from beets_manager.importing.questions import Decision, InUse, Questions, Skipped
from tests.fakes import FakeLibrary, ScriptedPrompter, album_record

IN_USE = InUse(
    categories=frozenset({"noise", "other"}),
    genres=frozenset({"Classical", "Drone", "Minimalism"}),
)
PROPOSED = ("Minimalism", "Classical")
OLD_FOLDER = Path("/music/Old Artist/replacing")
OLD = Replacement(album_id=7, folder=OLD_FOLDER)
LIBRARY = FakeLibrary.of(
    Path("/music"), [album_record(7, "Old Artist", "replacing", OLD_FOLDER)]
)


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
        category=Proposed(value=category, source="albums by A"),
        genres=tuple(Proposed(value=genre, source="tags") for genre in genres),
        missing=missing,
        missing_note="missing 1 of 3: #3 100% $5 {x}" if missing else "",
        replacement=replacement,
    )


def _ask(plan: ImportPlan, answers: list[str]) -> object:
    said: list[str] = []
    questions = Questions(ScriptedPrompter(answers), said.append, IN_USE, LIBRARY)
    match questions.ask(plan):
        case Skipped(reason=reason):
            return reason
        case Decision(category=category, genres=genres, replace=replacing):
            return category, genres, replacing


@pytest.mark.parametrize(
    ("plan", "answers", "expected"),
    [
        # Empty answers accept the proposals.
        (_plan(), ["", ""], ("other", ("Minimalism", "Classical"), False)),
        (_plan(missing=1), ["n"], "it is incomplete"),
        (_plan(missing=1, genres=()), ["y", "", ""], ("other", (), False)),
        # A category no album has is asked again unless confirmed; case counts.
        (_plan(), ["Noise", "n", "noise", ""], ("noise", PROPOSED, False)),
        (
            _plan(),
            ["", " Drone ,, Kosmische,Drone ", "n", "Drone, Kosmische", "y"],
            ("other", ("Drone", "Kosmische"), False),
        ),
        (_plan(), ["50% off", "y", "-"], ("50% off", (), False)),
        (_plan(category=""), ["", "", "noise", ""], ("noise", PROPOSED, False)),
        # An unanswered replacement question refuses the replacement.
        (_plan(replacement=OLD), [""], f"not replacing {OLD_FOLDER}"),
        (_plan(replacement=OLD), ["n"], f"not replacing {OLD_FOLDER}"),
        (_plan(replacement=OLD), ["yes", "", ""], ("other", PROPOSED, True)),
        (_plan(missing=1, replacement=OLD), ["n"], "it is incomplete"),
    ],
)
def test_answers_decide_the_import(
    plan: ImportPlan, answers: list[str], expected: object
) -> None:
    assert _ask(plan, answers) == expected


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
    _ = Questions(prompter, said.append, IN_USE, LIBRARY).ask(_plan(missing=1))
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


def _gone(folder: Path) -> FakeLibrary:
    return FakeLibrary(folder.parent, {})


def _undated(folder: Path) -> FakeLibrary:
    album = album_record(7, "Old Artist", "replacing", folder)
    undated = album.model_copy(update={"year": 0})
    return FakeLibrary(folder.parent, {7: undated})


def _mixed(folder: Path) -> FakeLibrary:
    library = FakeLibrary.of(
        folder.parent, [album_record(7, "Old Artist", "replacing", folder)]
    )
    item = library.items[7]
    library.items[8] = item.model_copy(update={"id": 8, "path": folder / "02.mp3"})
    library.items[9] = item.model_copy(update={"id": 9, "path": folder / "cover"})
    return library


@pytest.mark.parametrize(
    ("library", "notice"),
    [
        (LIBRARY, "Old Artist - replacing (2000, FLAC) in /music/Old Artist/replacing"),
        (
            _mixed(OLD_FOLDER),
            "Old Artist - replacing (2000, FLAC/MP3) in /music/Old Artist/replacing",
        ),
        (_undated(OLD_FOLDER), "Old Artist - replacing in /music/Old Artist/replacing"),
        (_gone(OLD_FOLDER), "the library album in /music/Old Artist/replacing"),
    ],
    ids=["one-format", "two-formats", "no-year-or-files", "gone"],
)
def test_the_replacement_question_names_the_library_album(
    library: FakeLibrary, notice: str
) -> None:
    prompter = ScriptedPrompter(["n"])
    said: list[str] = []
    _ = Questions(prompter, said.append, IN_USE, library).ask(_plan(replacement=OLD))
    assert (prompter.prompts, said[1:]) == (
        ["  replace it? [y/N]: "],
        [f"  WARNING: this replaces {notice}"],
    )


def test_an_album_without_a_replacement_is_not_asked_to_replace() -> None:
    prompter = ScriptedPrompter(["", ""])
    said: list[str] = []
    _ = Questions(prompter, said.append, IN_USE, LIBRARY).ask(_plan())
    assert prompter.prompts == [
        "  category [other]: ",
        "  genres [Minimalism, Classical]: ",
    ]
