import os
from pathlib import Path

import pytest

from beets_manager.actions.import_.questions import (
    Decision,
    Incomplete,
    InUse,
    NotReplacing,
    Questions,
    ReplacedAlbum,
    Skipped,
    UnknownAlbum,
    replaced_album,
    replaced_text,
)
from beets_manager.actions.import_.sheet import ERROR_PREFIX
from beets_manager.common.errors import EditorError, NoAnswerError
from beets_manager.core.albums.album import AlbumImport, Proposed, Replacement
from beets_manager.core.library.backend import Candidate, PlannedFile, PlannedTags
from tests.editor import sheet
from tests.fakes import FakeLibrary, ScriptedEditor, ScriptedPrompter, album_record

IN_USE = InUse(
    categories=frozenset({"noise", "other"}),
    genres=frozenset({"Classical", "Drone", "Minimalism"}),
    listed_genres=frozenset({"Classical", "Drone", "Minimalism"}),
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


def _album(
    *,
    folder: Path = ONE,
    missing: int = 0,
    category: str = "other",
    genres: tuple[str, ...] = PROPOSED,
    replacement: Replacement | None = None,
) -> AlbumImport:
    return AlbumImport(
        import_id="p",
        folder=folder,
        release_id="rel-one",
        match=MATCH,
        manifest=(),
        files=(
            PlannedFile(
                source=folder / "01.flac",
                destination=Path("A/one/01.flac"),
                fields={},
                tags=PlannedTags(normalized=(), raw=(), genres=()),
            ),
        ),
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
    albums: list[AlbumImport], answers: list[str], edits: list[str | None]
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
    for decision in questions.decide(albums):
        match decision:
            case Skipped(reason=reason):
                outcomes.append(reason)
            case Decision(album=album, category=category, genres=genres):
                outcomes.append((category, genres, album.replacement is not None))
    return outcomes


def _with(text: str, extra: str) -> str:
    return text.replace('category = "noise"', f'category = "noise"\n{extra}')


NOISE = sheet((ONE, "noise", ["Drone"]))


@pytest.mark.parametrize(
    ("albums", "answers", "edits", "expected"),
    [
        # A file saved unchanged accepts every proposal.
        ([_album()], [], [None], [("other", PROPOSED, False)]),
        ([_album()], [], [NOISE], [("noise", ("Drone",), False)]),
        ([_album()], [], [sheet((ONE, "noise", "-"))], [("noise", (), False)]),
        ([_album()], [], [sheet((ONE, "noise", []))], [("noise", (), False)]),
        (
            [_album()],
            [],
            [sheet((ONE, "noise", [" Drone ", "", "Drone", "Classical"]))],
            [("noise", ("Drone", "Classical"), False)],
        ),
        # New values are confirmed once for the whole file; case counts.
        (
            [_album(), _album(folder=TWO)],
            ["y"],
            [sheet((ONE, "Noise", ["Kosmische"]), (TWO, "Noise", ["Kosmische"]))],
            [("Noise", ("Kosmische",), False), ("Noise", ("Kosmische",), False)],
        ),
        # A refusal opens the editor again.
        (
            [_album()],
            ["n"],
            [sheet((ONE, "Noise", [])), NOISE],
            [("noise", ("Drone",), False)],
        ),
        # Values stay literal.
        (
            [_album()],
            ["y"],
            [sheet((ONE, "50% $x {y}", ["100% $5 }"]))],
            [("50% $x {y}", ("100% $5 }",), False)],
        ),
        # Errors open the editor again.
        ([_album()], [], ["album = [", NOISE], [("noise", ("Drone",), False)]),
        ([_album(category="")], [], [None, NOISE], [("noise", ("Drone",), False)]),
        (
            [_album()],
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
            [_album(missing=1), _album(folder=TWO)],
            ["n"],
            [sheet((TWO, "noise", []))],
            [Incomplete(), ("noise", (), False)],
        ),
        ([_album(missing=1, genres=())], ["y"], [None], [("other", (), False)]),
        ([_album(replacement=OLD)], [""], [], [NotReplacing(OLD_FOLDER)]),
        ([_album(replacement=OLD)], ["n"], [], [NotReplacing(OLD_FOLDER)]),
        ([_album(replacement=OLD)], ["yes"], [None], [("other", PROPOSED, True)]),
        ([_album(missing=1, replacement=OLD)], ["n"], [], [Incomplete()]),
    ],
)
def test_answers_and_the_file_decide_the_import(
    albums: list[AlbumImport],
    answers: list[str],
    edits: list[str | None],
    expected: list[object],
) -> None:
    assert _decide(albums, answers, edits) == expected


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
    decisions = questions.decide([_album()])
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
        [Decision(_album(), "noise", ("Drone",))],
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
    _ = questions.decide([_album(missing=1), _album(folder=TWO)])
    assert (prompter.prompts, said, asides) == (
        [
            "  missing 1 of 3: #3 100% $5 {x}; import it incomplete? [y/N]: ",
            "use them? [y/N]: ",
        ],
        [
            "\n/downloads/one\n  -> A/one",
            (
                "no library album has these values yet: category Noise;"
                " genre Kosmische; genre Krautrock"
            ),
        ],
        ["\n/downloads/two\n  -> A/one"],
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
    decisions = questions.decide([_album(missing=1)])
    assert (decisions, editor.seen, editor.finished) == (
        [Skipped(_album(missing=1), Incomplete())],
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
        _ = _decide([_album()], answers, edits)


def test_fields_are_literal() -> None:
    decision = Decision(_album(missing=1), "50% off", ())
    assert decision.fields() == {
        "category": "50% off",
        "missing": 1,
        "sided": False,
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
    _ = questions.decide([_album(replacement=OLD)])
    assert (prompter.prompts, said[1:]) == (
        ["  replace it? [y/N]: "],
        [f"  WARNING: this replaces {notice}"],
    )


@pytest.mark.parametrize(
    ("library", "replaced"),
    [
        (
            LIBRARY,
            ReplacedAlbum(OLD_FOLDER, "Old Artist", "replacing", 2000, ("FLAC",)),
        ),
        (_gone(OLD_FOLDER), UnknownAlbum(OLD_FOLDER)),
    ],
    ids=["dated-with-formats", "gone"],
)
def test_the_replaced_album_is_named_or_only_its_folder(
    library: FakeLibrary, replaced: ReplacedAlbum | UnknownAlbum
) -> None:
    assert replaced_album(library, OLD) == replaced


@pytest.mark.parametrize(
    ("replaced", "described"),
    [
        (
            ReplacedAlbum(OLD_FOLDER, "Old Artist", "replacing", 2000, ("FLAC",)),
            f"Old Artist - replacing (2000, FLAC) in {OLD_FOLDER}",
        ),
        (
            ReplacedAlbum(OLD_FOLDER, "A", "B", 0, ("FLAC", "MP3")),
            f"A - B (FLAC/MP3) in {OLD_FOLDER}",
        ),
        (ReplacedAlbum(OLD_FOLDER, "A", "B", 0, ()), f"A - B in {OLD_FOLDER}"),
        (UnknownAlbum(OLD_FOLDER), f"the library album in {OLD_FOLDER}"),
    ],
    ids=["dated-with-formats", "formats", "undated", "gone"],
)
def test_replaced_text(replaced: ReplacedAlbum | UnknownAlbum, described: str) -> None:
    assert replaced_text(replaced) == described


def test_two_folders_of_one_label_open_the_file_again_with_an_error() -> None:
    albums = [
        _album(folder=Path(os.fsdecode(b"/downloads/caf\xe9"))),
        _album(folder=Path("/downloads/café")),
    ]
    editor = ScriptedEditor([None])
    questions = Questions(
        ScriptedPrompter([]),
        editor,
        list[str]().append,
        IN_USE,
        LIBRARY,
        list[str]().append,
    )
    with pytest.raises(EditorError):
        _ = questions.decide(albums)
    folders = r"/downloads/caf\xe9 and /downloads/caf\xc3\xa9"
    error = f"import.toml: {folders}: read as one name, /downloads/café"
    assert editor.seen[1].splitlines()[0] == (
        f"{ERROR_PREFIX}{error}; import them in separate runs"
    )
