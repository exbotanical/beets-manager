from typing import TYPE_CHECKING

import pytest
from beets import config
from music_manager_runtime.errors import UsageError

from beets_manager.cli.codes import ExitCode
from beets_manager.cli.commands.importing import (
    ApplyOptions,
    MatchOptions,
    import_folders,
)
from beets_manager.cli.identify import IDENTIFY_PROMPT
from beets_manager.importing.plan import PlanStore
from beets_manager.importing.unmatched import UnmatchedStore
from tests.cli.albums import AlbumFolder, release
from tests.cli.harness import Harness
from tests.plugins.fakesource import FakeCatalog

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from tests.beets_env import BeetsEnv
    from tests.cli.albums import Recordings

DRUMMING = release("rel-drumming", "Steve Reich", "Drumming", ["Part I", "Part II"])
EIGHTEEN = release("rel-18", "Steve Reich", "Music for 18 Musicians", ["Pulses"])
IDENTIFY = MatchOptions(identify=True)


class Unmatched:
    """Two download folders that import matched to no release, so both are recorded."""

    def __init__(self, env: BeetsEnv, root: Path, *config: str) -> None:
        self.env: BeetsEnv = env
        self.downloads: Path = root / "downloads"
        self.one: Path = self.downloads / "one"
        self.two: Path = self.downloads / "two"
        self.recordings: Recordings = [
            *AlbumFolder(self.one, DRUMMING).write(),
            *AlbumFolder(self.two, EIGHTEEN).write(),
        ]
        self.harness: Harness = Harness(
            root,
            f'beets.config_dir = "{env.root}"',
            f'paths.downloads = "{self.downloads}"',
            *config,
        )
        self.records: UnmatchedStore = UnmatchedStore(self.harness.dirs.unmatched)
        self.plans: PlanStore = PlanStore(self.harness.dirs.plans)
        env.write_releases(FakeCatalog())
        self.proposed: ExitCode = self.harness.run(
            lambda ctx: import_folders(ctx=ctx), self.recordings
        )
        # The releases exist, and only their IDs find them.
        env.write_releases(FakeCatalog(releases=[DRUMMING, EIGHTEEN]))

    def identify(
        self,
        answers: Sequence[str],
        paths: Sequence[Path] = (),
        matching: MatchOptions = IDENTIFY,
    ) -> ExitCode:
        self.harness.clear_output()
        return self.harness.run(
            lambda ctx: import_folders(list(paths), matching=matching, ctx=ctx),
            self.recordings,
            answers,
        )


def test_propose_records_each_folder_without_a_fitting_release(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    unmatched = Unmatched(beets_env, tmp_path)
    records = [
        (record.folder, record.reason, record.best)
        for record in map(unmatched.records.load, unmatched.records.folders())
    ]
    assert (unmatched.proposed, records) == (
        ExitCode.FAILURE,
        [
            (unmatched.one, "no candidates", None),
            (unmatched.two, "no candidates", None),
        ],
    )


def test_an_id_that_passes_plans_the_folder_and_enter_skips_the_next(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    unmatched = Unmatched(beets_env, tmp_path)
    code = unmatched.identify(
        ["rel-unknown", "rel-drumming", ""], [unmatched.downloads]
    )
    output = unmatched.harness.output_lines()
    assert (
        code,
        unmatched.harness.prompter.prompts,
        unmatched.plans.load(unmatched.one).release_id,
        unmatched.records.folders(),
        output[:2],
        f"FAIL {unmatched.one}" in output,
        f"PASS {unmatched.one}" in output,
        unmatched.harness.notice_lines()[-1],
    ) == (
        ExitCode.OK,
        [IDENTIFY_PROMPT] * 3,
        "rel-drumming",
        [unmatched.two],
        [str(unmatched.one), "  reason    no candidates"],
        True,
        True,
        "beets-manager: planned 1 folder; skipped 1; 1 still unmatched",
    )


def test_a_failing_id_records_its_reason_and_asks_again(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    unmatched = Unmatched(beets_env, tmp_path)
    code = unmatched.identify(["rel-18", ""], [unmatched.one])
    record = unmatched.records.load(unmatched.one)
    best = None if record.best is None else record.best.release_id
    assert (code, len(unmatched.harness.prompter.prompts), record.reason, best) == (
        ExitCode.OK,
        2,
        "1 files match no track of the release",
        "rel-18",
    )


@pytest.mark.parametrize("answers", [["q"], []], ids=["q", "end-of-input"])
def test_q_stops_and_keeps_every_record(
    beets_env: BeetsEnv, tmp_path: Path, answers: list[str]
) -> None:
    unmatched = Unmatched(beets_env, tmp_path)
    code = unmatched.identify(answers)
    assert (
        code,
        len(unmatched.harness.prompter.prompts),
        unmatched.records.folders(),
        unmatched.harness.notice_lines()[-1],
    ) == (
        ExitCode.OK,
        1,
        [unmatched.one, unmatched.two],
        "beets-manager: planned 0 folders; skipped 0; 2 still unmatched",
    )


def test_identify_honours_no_musicbrainz(beets_env: BeetsEnv, tmp_path: Path) -> None:
    unmatched = Unmatched(beets_env, tmp_path, 'beets.disabled_plugins = ["chroma"]')
    matching = MatchOptions(identify=True, no_musicbrainz=True)
    code = unmatched.identify(["rel-drumming", "q"], [unmatched.one], matching)
    disabled = config["disabled_plugins"].as_str_seq()
    assert (code, disabled, unmatched.records.folders()) == (
        ExitCode.OK,
        ["chroma", "musicbrainz"],
        [unmatched.two],
    )


def test_import_and_identify_remove_the_records_of_folders_that_no_longer_exist(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    unmatched = Unmatched(beets_env, tmp_path)
    for folder in (unmatched.one, unmatched.two):
        for path in folder.iterdir():
            path.unlink()
        folder.rmdir()
    (unmatched.downloads / "three").mkdir()
    with pytest.raises(UsageError):
        _ = unmatched.identify([], [unmatched.downloads])
    assert (unmatched.harness.notice_lines()[-4:], unmatched.records.folders()) == (
        [
            (
                "beets-manager: removed the saved unmatched record of each folder"
                " that no longer exists:"
            ),
            f"  {unmatched.one}",
            f"  {unmatched.two}",
            (
                f"beets-manager: skipped {unmatched.downloads}: neither it nor a"
                " folder directly in it has a saved unmatched record"
            ),
        ],
        [],
    )


@pytest.mark.parametrize(
    ("options", "matching", "terminal"),
    [
        (ApplyOptions(apply=True), IDENTIFY, True),
        (ApplyOptions(dry_run=True), IDENTIFY, True),
        (ApplyOptions(), MatchOptions(identify=True, release_id="rel-18"), True),
        (ApplyOptions(), IDENTIFY, False),
    ],
    ids=["apply", "dry-run", "id", "no-terminal"],
)
def test_identify_usage_errors(
    beets_env: BeetsEnv,
    tmp_path: Path,
    options: ApplyOptions,
    matching: MatchOptions,
    *,
    terminal: bool,
) -> None:
    unmatched = Unmatched(beets_env, tmp_path)
    with pytest.raises(UsageError):
        _ = unmatched.harness.run(
            lambda ctx: import_folders(options=options, matching=matching, ctx=ctx),
            unmatched.recordings,
            terminal=terminal,
        )
    assert unmatched.records.folders() == [unmatched.one, unmatched.two]


def test_identify_without_records_is_a_usage_error(tmp_path: Path) -> None:
    (tmp_path / "downloads").mkdir()
    harness = Harness(tmp_path, f'paths.downloads = "{tmp_path / "downloads"}"')
    with pytest.raises(UsageError):
        _ = harness.run(lambda ctx: import_folders(matching=IDENTIFY, ctx=ctx))
