from typing import TYPE_CHECKING

import pytest
from beets.library import Library

from beets_manager.interfaces.cli.commands.import_ import import_releases
from beets_manager.interfaces.cli.commands.rematch import rematch
from beets_manager.workflows.codes import ExitCode
from tests.editor import sheet
from tests.interfaces.cli.albums import AlbumFolder
from tests.interfaces.cli.harness import Harness
from tests.plugins.fakesource import FakeCatalog, FakeRelease, FakeTrack

if TYPE_CHECKING:
    from pathlib import Path

    from tests.beets_env import BeetsEnv

# A release of no release group, issued only on cassette.
TAPE = FakeRelease(
    album_id="rel-tape",
    artist="Steve Reich",
    album="Drumming",
    year=1974,
    tracks=[
        FakeTrack(title="Part I", medium_index=1),
        FakeTrack(title="Part II", medium_index=2),
    ],
    extra={"media": "Cassette"},
)


def _imported_without_sides(env: BeetsEnv, root: Path) -> Harness:
    """Import the tape, then give it the sided value of an album without sides."""
    folder = root / "downloads/drumming"
    recordings = AlbumFolder(folder, TAPE).write()
    env.write_releases(FakeCatalog(releases=[TAPE]))
    harness = Harness(root, f'beets.config_dir = "{env.root}"')
    imported = harness.run(
        lambda ctx: import_releases([folder], ctx=ctx),
        recordings,
        ["y"],
        [sheet((folder, "noise", "-"))],
    )
    assert imported is ExitCode.OK
    library = Library(env.library_path, str(env.music))
    for album in library.albums():
        album.set_parse("sided", "False")
        album.store(inherit=True)
        for item in album.items():
            item.set_parse("sided", "False")
            item.store()
    harness.clear_output()
    return harness


DRY_RUN_SUMMARY = (
    "beets-manager: would rematch 0 albums; would set sided on 1 album;"
    " would move the files of 0 albums; 0 albums to review; 0 albums unchanged"
)
RUN_SUMMARY = (
    "beets-manager: rematched 0 albums; set sided on 1 album;"
    " moved the files of 0 albums; 0 albums to review; 0 albums unchanged"
)


@pytest.mark.parametrize(
    ("dry_run", "expected"),
    [
        (True, (ExitCode.OK, True, DRY_RUN_SUMMARY, 0)),
        (False, (ExitCode.OK, False, RUN_SUMMARY, 1)),
    ],
    ids=["dry-run", "run"],
)
def test_rematch_sets_sided_from_the_release_group(
    beets_env: BeetsEnv,
    tmp_path: Path,
    expected: tuple[ExitCode, bool, str, int],
    *,
    dry_run: bool,
) -> None:
    harness = _imported_without_sides(beets_env, tmp_path)
    code = harness.run(lambda ctx: rematch(dry_run=dry_run, ctx=ctx))
    library = Library(beets_env.library_path, str(beets_env.music))
    assert (
        code,
        "  set sided: False -> True" in harness.output_lines(),
        harness.notice_lines()[-1],
        len(library.albums("sided:True")),
    ) == expected
