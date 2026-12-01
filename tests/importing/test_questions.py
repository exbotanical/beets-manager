from pathlib import Path

import pytest

from beets_manager.errors import EditorError, NoAnswerError
from beets_manager.importing.plan import ImportPlan, Proposed, Replacement
from beets_manager.importing.questions import Decision, InUse, Questions, Skipped
from beets_manager.importing.sheet import ERROR_PREFIX
from beets_manager.library.backend import Candidate
from tests.editor import sheet
from tests.fakes import FakeLibrary, ScriptedEditor, ScriptedPrompter, album_record

IN_USE = InUse(
    categories=frozenset({"noise", "other"}),
    genres=frozenset({"Classical", "Drone", "Minimalism"}),
)
PROPOSED = ("Minimalism", "Classical")
ONE = Path("/downloads/one")
TWO = Path("/downloads/two")
OLD_FOLDER = Path("/music/Old Artist/replacing")
OLD = Replacement(album_id=7, folder=OLD_FOLDER)
LIBRARY = FakeLibrary.of(
    Path("/music"), [album_record(7, "Old Artist", "replacing", OLD_FOLDER)]
)
MATCH = Candidate(
    release_id="rel-one",
    artist="Steve Reich",
    album="Drumming",
    year=1974,
    source="Discogs",
    tracks=2,
    similarity=0.975,
)


def _plan(
    *,
    folder: Path = ONE,
    missing: int = 0,
    category: str = "other",
    genres: tuple[str, ...] = PROPOSED,
    replacement: Replacement | None = None,
) -> ImportPlan:
    return ImportPlan(
        plan_id="p",
        folder=folder,
        release_id="rel-one",
        match=MATCH,
        manifest=(),
        tracks=2,
        destination=Path("music_archive/A/one"),
        files=(),
        category=Proposed(value=category, source="albums by Steve Reich"),
        genres=(
            Proposed(value=genres[0], source="Discogs release"),
            *(Proposed(value=genre, source="the files' tags") for genre in genres[1:]),
        )
        if genres
        else (),
        missing=missing,
        missing_note="missing 1 of 3: #3 100% $5 {x}" if missing else "",
        replacement=replacement,
    )


def _decide(
    plans: list[ImportPlan], answers: list[str], edits: list[str | None]
) -> list[object]:
    questions = Questions(
        ScriptedPrompter(answers),
        ScriptedEditor(edits),
        list[str]().append,
        IN_USE,
        LIBRARY,
        list[str]().append,
    )
    outcomes: list[object] = []
    for decision in questions.decide(plans):
        match decision:
            case Skipped(reason=reason):
                outcomes.append(reason)
            case Decision(plan=plan, category=category, genres=genres):
                outcomes.append((category, genres, plan.replacement is not None))
    return outcomes


def _with(text: str, extra: str) -> str:
    return text.replace('category = "noise"', f'category = "noise"\n{extra}')


NOISE = sheet((ONE, "noise", ["Drone"]))


@pytest.mark.parametrize(
    ("plans", "answers", "edits", "expected"),
    [
        # A file saved unchanged accepts every proposal.
        ([_plan()], [], [None], [("other", PROPOSED, False)]),
        ([_plan()], [], [NOISE], [("noise", ("Drone",), False)]),
        ([_plan()], [], [sheet((ONE, "noise", "-"))], [("noise", (), False)]),
        ([_plan()], [], [sheet((ONE, "noise", []))], [("noise", (), False)]),
        (
            [_plan()],
            [],
            [sheet((ONE, "noise", [" Drone ", "", "Drone", "Classical"]))],
            [("noise", ("Drone", "Classical"), False)],
        ),
        # New values are confirmed once for the whole file; case counts.
        (
            [_plan(), _plan(folder=TWO)],
            ["y"],
            [sheet((ONE, "Noise", ["Kosmische"]), (TWO, "Noise", ["Kosmische"]))],
            [("Noise", ("Kosmische",), False), ("Noise", ("Kosmische",), False)],
        ),
        # A refusal opens the editor again.
        (
            [_plan()],
            ["n"],
            [sheet((ONE, "Noise", [])), NOISE],
            [("noise", ("Drone",), False)],
        ),
        # Values stay literal.
        (
            [_plan()],
            ["y"],
            [sheet((ONE, "50% $x {y}", ["100% $5 }"]))],
            [("50% $x {y}", ("100% $5 }",), False)],
        ),
        # Errors open the editor again.
        ([_plan()], [], ["album = [", NOISE], [("noise", ("Drone",), False)]),
        ([_plan(category="")], [], [None, NOISE], [("noise", ("Drone",), False)]),
        (
            [_plan()],
            [],
            [
                _with(NOISE, 'colour = "red"'),
                NOISE.replace('genres = ["Drone"]', "genres = 5"),
                NOISE,
            ],
            [("noise", ("Drone",), False)],
        ),
        # The y/N questions come first; a skipped album is not in the file.
        (
            [_plan(missing=1), _plan(folder=TWO)],
            ["n"],
            [sheet((TWO, "noise", []))],
            ["it is incomplete", ("noise", (), False)],
        ),
        ([_plan(missing=1, genres=())], ["y"], [None], [("other", (), False)]),
        ([_plan(replacement=OLD)], [""], [], [f"not replacing {OLD_FOLDER}"]),
        ([_plan(replacement=OLD)], ["n"], [], [f"not replacing {OLD_FOLDER}"]),
        ([_plan(replacement=OLD)], ["yes"], [None], [("other", PROPOSED, True)]),
        ([_plan(missing=1, replacement=OLD)], ["n"], [], ["it is incomplete"]),
    ],
)
def test_answers_and_the_file_decide_the_import(
    plans: list[ImportPlan],
    answers: list[str],
    edits: list[str | None],
    expected: list[object],
) -> None:
    assert _decide(plans, answers, edits) == expected


@pytest.mark.parametrize(
    "edited",
    [
        sheet((ONE, "noise", []), (ONE, "noise", [])),
        sheet((ONE, "noise", []), (TWO, "noise", [])),
        sheet((TWO, "noise", [])),
        sheet(),
        'album = [{ folder = "/downloads/one", category = "", genres = [] }]',
        "[album]\nfolder = 1",
    ],
    ids=[
        "twice",
        "unknown-folder",
        "missing-folder",
        "empty",
        "empty-category",
        "table",
    ],
)
def test_an_invalid_file_opens_again_with_its_errors_on_top(edited: str) -> None:
    # The second run saves the file unchanged, with the errors of the first.
    editor = ScriptedEditor([edited, None, NOISE])
    questions = Questions(
        ScriptedPrompter([]),
        editor,
        list[str]().append,
        IN_USE,
        LIBRARY,
        list[str]().append,
    )
    decisions = questions.decide([_plan()])
    errors = [
        [line for line in text.splitlines() if line.startswith(ERROR_PREFIX)]
        for text in editor.seen
    ]
    assert (
        decisions,
        errors[0],
        bool(errors[1]),
        errors[2] == errors[1],
        editor.seen[1].startswith(ERROR_PREFIX),
        editor.finished,
    ) == (
        [Decision(_plan(), "noise", ("Drone",))],
        [],
        True,
        True,
        True,
        True,
    )


def test_only_an_album_with_a_question_is_named_before_the_new_values() -> None:
    prompter = ScriptedPrompter(["y", "y"])
    said: list[str] = []
    asides: list[str] = []
    edited = sheet(
        (ONE, "Noise", ["Kosmische", "Drone"]), (TWO, "Noise", ["Krautrock"])
    )
    questions = Questions(
        prompter, ScriptedEditor([edited]), said.append, IN_USE, LIBRARY, asides.append
    )
    _ = questions.decide([_plan(missing=1), _plan(folder=TWO)])
    assert (prompter.prompts, said, asides) == (
        [
            "  missing 1 of 3: #3 100% $5 {x}; import it incomplete? [y/N]: ",
            "use them? [y/N]: ",
        ],
        [
            "\n/downloads/one\n  -> music_archive/A/one",
            (
                "no library album has these values yet: category Noise;"
                " genre Kosmische; genre Krautrock"
            ),
        ],
        ["\n/downloads/two\n  -> music_archive/A/one"],
    )


def test_no_editor_opens_when_every_album_is_skipped() -> None:
    editor = ScriptedEditor([])
    questions = Questions(
        ScriptedPrompter(["n"]),
        editor,
        list[str]().append,
        IN_USE,
        LIBRARY,
        list[str]().append,
    )
    decisions = questions.decide([_plan(missing=1)])
    assert (decisions, editor.seen, editor.finished) == (
        [Skipped(_plan(missing=1), "it is incomplete")],
        [],
        False,
    )


@pytest.mark.parametrize(
    ("answers", "edits", "error"),
    [([], [sheet((ONE, "Noise", []))], NoAnswerError), ([], [], EditorError)],
    ids=["no-answer", "editor-failed"],
)
def test_a_missing_answer_or_a_failed_editor_decides_nothing(
    answers: list[str], edits: list[str | None], error: type[Exception]
) -> None:
    with pytest.raises(error):
        _ = _decide([_plan()], answers, edits)


def test_fields_are_literal() -> None:
    decision = Decision(_plan(missing=1), "50% off", ())
    assert decision.fields() == {
        "archive": 1,
        "category": "50% off",
        "missing": 1,
        "genres": (),
        "missing_note": "missing 1 of 3: #3 100% $5 {x}",
    }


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
    library.items[8] = item.model_copy(
        update={"id": 8, "path": folder / "02.mp3", "format": "MP3"}
    )
    library.items[9] = item.model_copy(
        update={"id": 9, "path": folder / "03.m4a", "format": "AAC"}
    )
    library.items[10] = item.model_copy(
        update={"id": 10, "path": folder / "04.m4a", "format": "ALAC"}
    )
    library.items[11] = item.model_copy(
        update={"id": 11, "path": folder / "cover", "format": ""}
    )
    return library


@pytest.mark.parametrize(
    ("library", "notice"),
    [
        (LIBRARY, "Old Artist - replacing (2000, FLAC) in /music/Old Artist/replacing"),
        (
            _mixed(OLD_FOLDER),
            f"Old Artist - replacing (2000, AAC/ALAC/FLAC/MP3) in {OLD_FOLDER}",
        ),
        (_undated(OLD_FOLDER), "Old Artist - replacing in /music/Old Artist/replacing"),
        (_gone(OLD_FOLDER), "the library album in /music/Old Artist/replacing"),
    ],
    ids=["one-format", "beets-formats", "no-year-or-files", "gone"],
)
def test_the_replacement_question_names_the_library_album(
    library: FakeLibrary, notice: str
) -> None:
    prompter = ScriptedPrompter(["n"])
    said: list[str] = []
    questions = Questions(
        prompter, ScriptedEditor([]), said.append, IN_USE, library, said.append
    )
    _ = questions.decide([_plan(replacement=OLD)])
    assert (prompter.prompts, said[1:]) == (
        ["  replace it? [y/N]: "],
        [f"  WARNING: this replaces {notice}"],
    )
