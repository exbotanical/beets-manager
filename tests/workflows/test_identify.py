import shutil
from typing import TYPE_CHECKING

import pytest
from music_manager_runtime.errors import UsageError

from beets_manager.core.library.selectors import FieldEquals
from beets_manager.core.lookup.sources import Discogs, Sources
from beets_manager.interfaces.cli.commands.import_ import (
    ImportOptions,
    LookupOptions,
    import_releases,
)
from beets_manager.workflows.codes import ExitCode
from beets_manager.workflows.identify import names_release
from tests.audio import vorbis_comments
from tests.editor import SHEET_PROMPT, sheet
from tests.interfaces.cli.albums import AlbumFolder, release
from tests.interfaces.cli.harness import Harness
from tests.plugins.fakesource import FakeCatalog

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

    from tests.beets_env import BeetsEnv
    from tests.interfaces.cli.albums import Recordings

DRUMMING = release("rel-drumming", "Steve Reich", "Drumming", ["Part I", "Part II"])
EIGHTEEN = release("rel-18", "Steve Reich", "Music for 18 Musicians", ["Pulses"])
IDENTIFY = LookupOptions(identify=True)
# The test registry's one source that beets loads.
PROMPT = "FakeSource release ID, or m to describe it (Enter skips, q quits): "
NEW_VALUES = "use them? [y/N]: "


class Unmatched:
    """Two release folders that no release fitted when they were first planned."""

    def __init__(
        self, env: BeetsEnv, root: Path, tags: Mapping[str, str] | None = None
    ) -> None:
        self.env: BeetsEnv = env
        self.downloads: Path = root / "downloads"
        self.one: Path = self.downloads / "one"
        self.two: Path = self.downloads / "two"
        self.recordings: Recordings = [
            *AlbumFolder(self.one, DRUMMING, tags=tags or {}).write(),
            *AlbumFolder(self.two, EIGHTEEN).write(),
        ]
        self.harness: Harness = Harness(root, f'beets.config_dir = "{env.root}"')
        env.write_releases(FakeCatalog())
        self.planned: ExitCode = self.harness.run(
            lambda ctx: import_releases([self.downloads], ctx=ctx), self.recordings
        )
        # The releases exist, and only their IDs find them.
        env.write_releases(FakeCatalog(releases=[DRUMMING, EIGHTEEN]))

    def identify(
        self,
        answers: Sequence[str],
        edits: Sequence[str | None] = (),
        lookup: LookupOptions = IDENTIFY,
        options: ImportOptions | None = None,
    ) -> ExitCode:
        self.harness.clear_output()
        chosen = options or ImportOptions()
        return self.harness.run(
            lambda ctx: import_releases(
                [self.downloads], options=chosen, lookup=lookup, ctx=ctx
            ),
            self.recordings,
            answers,
            edits,
        )

    def albums(self) -> list[str]:
        return [album.album for album in self.env.open().albums()]

    def prompts(self) -> list[str]:
        return [
            SHEET_PROMPT if prompt.startswith(SHEET_PROMPT) else prompt
            for prompt in self.harness.prompter.prompts
        ]


def test_an_id_that_passes_imports_the_release_and_enter_skips_the_next(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    unmatched = Unmatched(beets_env, tmp_path)
    code = unmatched.identify(
        ["rel-unknown", "rel-drumming", "", "y"],
        [sheet((unmatched.one, "noise", "-"))],
    )
    output = unmatched.harness.output_lines()
    assert (
        unmatched.planned,
        code,
        unmatched.prompts(),
        unmatched.albums(),
        output.count(f"FAIL {unmatched.one}"),
        f"PASS {unmatched.one}" in output,
        "beets-manager: identified 1 release; skipped 1; 1 still unmatched"
        in unmatched.harness.notice_lines(),
    ) == (
        ExitCode.FAILURE,
        ExitCode.FAILURE,
        [PROMPT, PROMPT, PROMPT, SHEET_PROMPT, NEW_VALUES],
        ["Drumming"],
        2,
        True,
        True,
    )


def test_an_id_whose_plan_still_fails_asks_again(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    unmatched = Unmatched(beets_env, tmp_path)
    code = unmatched.identify(["rel-18", "", "q"])
    completeness = [
        line
        for line in unmatched.harness.output_lines()
        if line.startswith("  completeness  fail")
    ]
    assert (code, unmatched.prompts(), completeness) == (
        ExitCode.FAILURE,
        [PROMPT, PROMPT, PROMPT],
        [
            (
                "  completeness  fail: 1 file matches no track of the release"
                " (--skip-check skips it)"
            )
        ],
    )


def test_a_release_whose_forced_match_failed_is_asked_about_again(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    unmatched = Unmatched(beets_env, tmp_path)
    _ = unmatched.identify(["rel-18", "", "q"])
    # No search finds a release again, as when the releases were first planned.
    beets_env.write_releases(FakeCatalog())
    code = unmatched.identify(["", "q"])
    assert (code, unmatched.prompts()) == (ExitCode.FAILURE, [PROMPT, PROMPT])


@pytest.mark.parametrize("answers", [["q"], []], ids=["q", "end-of-input"])
def test_q_stops_asking_and_imports_nothing_unmatched(
    beets_env: BeetsEnv, tmp_path: Path, answers: list[str]
) -> None:
    unmatched = Unmatched(beets_env, tmp_path)
    code = unmatched.identify(answers)
    assert (code, unmatched.prompts(), unmatched.albums()) == (
        ExitCode.FAILURE,
        [PROMPT],
        [],
    )


def test_a_match_that_a_source_error_failed_is_not_asked_about(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    unmatched = Unmatched(beets_env, tmp_path)
    shutil.rmtree(unmatched.harness.dirs.lookup_results)
    beets_env.write_releases(FakeCatalog(unreachable=True))
    code = unmatched.identify(["rel-drumming"])
    assert (code, unmatched.prompts()) == (ExitCode.FAILURE, [])


def test_identify_with_a_dry_run_is_a_usage_error(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    unmatched = Unmatched(beets_env, tmp_path)
    with pytest.raises(UsageError):
        _ = unmatched.identify([], options=ImportOptions(dry_run=True))


# Tags that an earlier tagger wrote, which the manual release replaces.
EARLIER_IDS = {
    "MUSICBRAINZ_ALBUMID": "00000000-0000-0000-0000-000000000001",
    "MUSICBRAINZ_TRACKID": "00000000-0000-0000-0000-000000000002",
    "MUSICBRAINZ_ARTISTID": "00000000-0000-0000-0000-000000000003",
}


def manual_sheet(source: str) -> str:
    return f"""albumartist = "Steve Reich"
album = "Drumming"
year = 1987
original_year = 1971
label = "Nonesuch"
catalognum = "79170-2"
albumtype = "album"
media = "CD"
source = "{source}"

[[tracks]]
disc = 1
number = 1
title = "Part I"

[[tracks]]
disc = 1
number = 2
title = "Part II"
artist = "Steve Reich and Musicians"
"""


@pytest.mark.parametrize(
    ("source", "url"),
    [
        ("https://example.org/drumming", ["https://example.org/drumming"]),
        ("bought on cassette", None),
    ],
    ids=["link", "note"],
)
def test_m_describes_the_release_in_a_sheet_and_imports_that_description(
    beets_env: BeetsEnv, tmp_path: Path, source: str, url: list[str] | None
) -> None:
    unmatched = Unmatched(beets_env, tmp_path, EARLIER_IDS)
    code = unmatched.identify(
        ["m", "", "y"],
        [manual_sheet(source), sheet((unmatched.one, "noise", "-"))],
    )
    library = beets_env.open()
    album = library.albums()[0]
    stored = list((unmatched.harness.dirs.manual_releases).iterdir())
    files = [vorbis_comments(item.path) for item in library.album_items(album.id)]
    assert (
        code,
        unmatched.prompts()[:2],
        (album.album, album.year, album.mb_albumid),
        album.manual_id.startswith("manual-"),
        [path.name for path in stored] == [f"{album.manual_id}.toml"],
        [[key for key in tags if key.startswith("musicbrainz_")] for tags in files],
        [tags["releasetype"] for tags in files],
        [(tags["source"], tags.get("url"), tags["title"]) for tags in files],
        [tags["artist"] for tags in files],
    ) == (
        ExitCode.FAILURE,
        [PROMPT, SHEET_PROMPT],
        ("Drumming", 1987, ""),
        True,
        True,
        [[], []],
        [["album"], ["album"]],
        [([source], url, ["Part I"]), ([source], url, ["Part II"])],
        [["Steve Reich"], ["Steve Reich and Musicians"]],
    )


REQUIRED_ONLY = """albumartist = "Steve Reich"
album = "Drumming"
year = 1987

[[tracks]]
disc = 1
number = 1
title = "Part I"

[[tracks]]
disc = 1
number = 2
title = "Part II"
"""
# Tags that the files had before the import, of each optional key.
EARLIER_TAGS = {
    "LABEL": "Old Label",
    "CATALOGNUMBER": "OLD-1",
    "MEDIA": "Vinyl",
    "RELEASETYPE": "ep",
    "ORIGINALDATE": "1960",
    "SOURCE": "an old note",
}
OPTIONAL_TAGS = (
    "label",
    "catalognumber",
    "media",
    "releasetype",
    "originaldate",
    "source",
)


@pytest.mark.parametrize(
    ("text", "fields", "tags"),
    [
        (
            REQUIRED_ONLY,
            dict.fromkeys(("label", "catalognum", "albumtype", "media"), "")
            | {"original_year": "0"},
            {},
        ),
        (
            manual_sheet("bought on cassette"),
            {
                "label": "Nonesuch",
                "catalognum": "79170-2",
                "albumtype": "album",
                "media": "CD",
                "original_year": "1971",
            },
            {
                "label": ["Nonesuch"],
                "catalognumber": ["79170-2"],
                "media": ["CD"],
                "releasetype": ["album"],
                "originaldate": ["1971"],
                "source": ["bought on cassette"],
            },
        ),
    ],
    ids=["required-only", "every-key"],
)
def test_the_optional_keys_of_a_sheet_set_their_fields_and_tags_or_none(
    beets_env: BeetsEnv,
    tmp_path: Path,
    text: str,
    fields: dict[str, str],
    tags: dict[str, list[str]],
) -> None:
    unmatched = Unmatched(beets_env, tmp_path, EARLIER_TAGS)
    code = unmatched.identify(
        ["m", "", "y"], [text, sheet((unmatched.one, "noise", "-"))]
    )
    library = beets_env.open()
    album = library.albums()[0]
    selected = {
        field: [a.id for a in library.albums(FieldEquals(field, value))]
        for field, value in fields.items()
    }
    files = [vorbis_comments(item.path) for item in library.album_items(album.id)]
    assert (
        code,
        selected,
        [
            {key: values for key, values in f.items() if key in OPTIONAL_TAGS}
            for f in files
        ],
    ) == (
        ExitCode.FAILURE,
        {field: [album.id] for field in fields},
        [tags, tags],
    )


@pytest.mark.parametrize(
    ("answer", "expected"),
    [("r123", True), ("https://www.discogs.com/master/45", True), ("Drumming", False)],
    ids=["release-id", "group-url", "text"],
)
def test_names_release_takes_a_release_or_group_of_a_searched_source(
    answer: str, *, expected: bool
) -> None:
    sources = Sources.of((Discogs(),))
    assert names_release(sources, answer) is expected
