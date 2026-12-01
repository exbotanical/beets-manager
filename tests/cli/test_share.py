import re
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from music_manager_runtime.testing import Recording

from beets_manager.cli.codes import ExitCode
from beets_manager.cli.commands.share import (
    RuleOptions,
    SyncOptions,
    add,
    list_rules,
    remove,
    sync_share,
)
from beets_manager.sharing.links import LinkTree
from beets_manager.sharing.rules import AlbumRule, ArtistRule, PathRule, QueryRule
from tests.beets_env import AlbumSpec
from tests.cli.harness import Harness

if TYPE_CHECKING:
    from beets_manager.sharing.rules import ShareRule
    from tests.beets_env import BeetsEnv

NURSE = RuleOptions(artist="Nurse With Wound")
DRY_RUN = SyncOptions(dry_run=True)


def _seed(env: BeetsEnv) -> None:
    for artist, album in (
        ("Nurse With Wound", "Chance"),
        ("Nurse With Wound", "Live"),
        ("The Godz", "Contact High"),
    ):
        folder = env.music / artist / album
        folder.mkdir(parents=True)
        _ = env.add_album(AlbumSpec(artist, album, folder))


def _harness(tmp_path: Path, env: BeetsEnv) -> Harness:
    return Harness(tmp_path, f'beets.config_dir = "{env.root}"')


def _links(tmp_path: Path) -> list[str]:
    return sorted(str(name) for name in LinkTree(tmp_path / "share").links())


def test_add_list_and_remove(beets_env: BeetsEnv, tmp_path: Path) -> None:
    _seed(beets_env)
    music = beets_env.music
    harness = _harness(tmp_path, beets_env)
    added = harness.run(lambda ctx: add(rule=NURSE, ctx=ctx))
    after_add = (_links(tmp_path), harness.output_lines())
    harness.clear_output()
    listed = harness.run(lambda ctx: list_rules(ctx=ctx))
    after_list = harness.output_lines()
    removed = harness.run(lambda ctx: remove(rule=NURSE, ctx=ctx))
    assert (added, after_add, listed, after_list, removed, _links(tmp_path)) == (
        ExitCode.OK,
        (
            ["Nurse With Wound/Chance", "Nurse With Wound/Live"],
            [
                "--artist 'Nurse With Wound'",
                f"  {music}/Nurse With Wound/Chance",
                f"  {music}/Nurse With Wound/Live",
                "+ Nurse With Wound/Chance",
                "+ Nurse With Wound/Live",
            ],
        ),
        ExitCode.OK,
        [
            "--artist 'Nurse With Wound'",
            f"  {music}/Nurse With Wound/Chance",
            f"  {music}/Nurse With Wound/Live",
        ],
        ExitCode.OK,
        [],
    )


def test_add_prints_start_and_summary_lines(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    _seed(beets_env)
    harness = _harness(tmp_path, beets_env)
    _ = harness.run(lambda ctx: add(rule=NURSE, ctx=ctx))
    lines = [
        re.sub(r" in \d+\.\d s", " in T s", line) for line in harness.notice_lines()
    ]
    assert lines == [
        "beets-manager: 1 rule select 2 albums; 2 albums not yet shared",
        "beets-manager: checking 0 files (0 bytes) with 2 workers",
        (
            "beets-manager: checked 0 files in T s; 0 failures, 0 warnings;"
            " cache 0 hits, 0 misses"
        ),
        "beets-manager: 2 albums shared; 2 links changed; checked 2 albums",
    ]


def test_dry_run_add_changes_nothing(beets_env: BeetsEnv, tmp_path: Path) -> None:
    _seed(beets_env)
    harness = _harness(tmp_path, beets_env)
    code = harness.run(lambda ctx: add(rule=NURSE, options=DRY_RUN, ctx=ctx))
    assert (
        code,
        harness.output_lines()[-2:],
        harness.notice_lines()[-1],
        harness.dirs.share_rules.exists(),
        (tmp_path / "share").exists(),
    ) == (
        ExitCode.OK,
        ["+ Nurse With Wound/Chance", "+ Nurse With Wound/Live"],
        (
            "beets-manager: 2 albums would be shared; 2 links would change;"
            " checked 0 albums"
        ),
        False,
        False,
    )


def test_add_without_sync_only_stores_the_rule(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    _seed(beets_env)
    harness = _harness(tmp_path, beets_env)
    code = harness.run(lambda ctx: add(rule=NURSE, sync=False, ctx=ctx))
    assert (code, harness.dirs.share_rules.exists(), _links(tmp_path)) == (
        ExitCode.OK,
        True,
        [],
    )


def test_sync_reports_a_rule_that_stopped_matching(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    _seed(beets_env)
    harness = _harness(tmp_path, beets_env)
    _ = harness.run(lambda ctx: add(rule=RuleOptions(artist="The Godz"), ctx=ctx))
    _ = harness.dirs.share_rules.write_text(
        harness.dirs.share_rules.read_text()
        + '\n[[rule]]\nkind = "artist"\nartist = "Nobody"\n'
    )
    code = harness.run(lambda ctx: sync_share(ctx=ctx))
    assert (code, "beets-manager: the rule --artist Nobody matches no album") == (
        ExitCode.OK,
        harness.notice_lines()[-2],
    )


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        (
            "setup.exe",
            (
                ExitCode.OK,
                ["+ The Godz/Contact High"],
                "0 failures, 0 warnings, 1 file neither audio nor artwork",
                ["The Godz/Contact High"],
            ),
        ),
        (
            "01.mp3",
            (
                ExitCode.FAILURE,
                ["{album}/01.mp3: content: data"],
                "1 failure, 0 warnings",
                list[str](),
            ),
        ),
    ],
    ids=["no-media", "failing"],
)
def test_only_a_failing_file_blocks_the_sync(
    beets_env: BeetsEnv,
    tmp_path: Path,
    name: str,
    expected: tuple[ExitCode, list[str], str, list[str]],
) -> None:
    _seed(beets_env)
    album = beets_env.music / "The Godz/Contact High"
    (album / name).touch()
    harness = _harness(tmp_path, beets_env)
    clamd = [
        (("*/clamdscan", "--ping"), Recording()),
        (("*/clamdscan", "--file-list=*"), Recording(returncode=0)),
        (("*/file", f"*{name}"), Recording(stdout=b"data\n")),
    ]
    code = harness.run(
        lambda ctx: add(rule=RuleOptions(artist="The Godz"), ctx=ctx), clamd
    )
    expected_code, lines, counts, links = expected
    summary = next(line for line in harness.notice_lines() if " checked " in line)
    # The first two lines name the rule and its album.
    assert (
        code,
        harness.output_lines()[2:],
        summary.split("; ")[1],
        _links(tmp_path),
    ) == (expected_code, [line.format(album=album) for line in lines], counts, links)


@pytest.mark.parametrize(
    ("options", "expected"),
    [
        (RuleOptions(artist="A"), ArtistRule(artist="A")),
        (RuleOptions(album="B"), AlbumRule(album="B")),
        (RuleOptions(artist="A", album="B"), AlbumRule(album="B", artist="A")),
        (
            RuleOptions(path=Path("/lib/A"), exclude=True),
            PathRule(path=Path("/lib/A"), exclude=True),
        ),
        (RuleOptions(query="year:1970"), QueryRule(query="year:1970")),
    ],
)
def test_rule_options_build_one_rule(options: RuleOptions, expected: ShareRule) -> None:
    assert options.rule() == expected


def test_a_relative_path_option_becomes_absolute(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    assert RuleOptions(path=Path("A")).rule() == PathRule(path=tmp_path / "A")
