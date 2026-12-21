import hashlib
import re
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from music_manager_runtime.errors import UsageError
from music_manager_runtime.testing import Recording

from beets_manager.actions.share.rules import AlbumRule, ArtistRule, PathRule, QueryRule
from beets_manager.actions.share.store import RuleStore
from beets_manager.actions.share.symlinks import SymlinkTree
from beets_manager.core.checks.overrides import DAY_LENGTH
from beets_manager.interfaces.cli.commands.share import (
    RuleOptions,
    SyncOptions,
    add,
    list_rules,
    remove,
    sync_share,
)
from beets_manager.workflows.codes import ExitCode
from tests.beets_env import AlbumSpec
from tests.interfaces.cli.harness import Harness
from tests.transcodes import SHARE_CASES, SHARE_IDS, Verdict, lossless_files

if TYPE_CHECKING:
    from beets_manager.actions.share.rules import ShareRule
    from tests.beets_env import BeetsEnv
    from tests.transcodes import ShareCase

TARGET = "soulseek"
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
    return sorted(str(name) for name in SymlinkTree(tmp_path / "share").links())


def test_add_list_and_remove(beets_env: BeetsEnv, tmp_path: Path) -> None:
    _seed(beets_env)
    music = beets_env.music
    harness = _harness(tmp_path, beets_env)
    added = harness.run(lambda ctx: add(TARGET, rule=NURSE, ctx=ctx))
    after_add = (_links(tmp_path), harness.output_lines())
    harness.clear_output()
    listed = harness.run(lambda ctx: list_rules(TARGET, ctx=ctx))
    after_list = harness.output_lines()
    removed = harness.run(lambda ctx: remove(TARGET, rule=NURSE, ctx=ctx))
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
    _ = harness.run(lambda ctx: add(TARGET, rule=NURSE, ctx=ctx))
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
    code = harness.run(lambda ctx: add(TARGET, rule=NURSE, options=DRY_RUN, ctx=ctx))
    assert (
        code,
        harness.output_lines()[-2:],
        harness.notice_lines()[-1],
        harness.dirs.share_rules(TARGET).exists(),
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
    code = harness.run(lambda ctx: add(TARGET, rule=NURSE, sync=False, ctx=ctx))
    assert (code, harness.dirs.share_rules(TARGET).exists(), _links(tmp_path)) == (
        ExitCode.OK,
        True,
        [],
    )


def test_sync_reports_a_rule_that_stopped_matching(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    _seed(beets_env)
    harness = _harness(tmp_path, beets_env)
    _ = harness.run(
        lambda ctx: add(TARGET, rule=RuleOptions(artist="The Godz"), ctx=ctx)
    )
    _ = harness.dirs.share_rules(TARGET).write_text(
        harness.dirs.share_rules(TARGET).read_text()
        + '\n[[rule]]\nkind = "artist"\nartist = "Nobody"\n'
    )
    code = harness.run(lambda ctx: sync_share(TARGET, ctx=ctx))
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
def test_only_a_failing_file_keeps_its_album_out_of_the_share(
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
        lambda ctx: add(TARGET, rule=RuleOptions(artist="The Godz"), ctx=ctx),
        clamd,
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


CLAMD = [
    (("*/clamdscan", "--ping"), Recording()),
    (("*/clamdscan", "--file-list=*"), Recording(returncode=0)),
]


def test_a_sync_skips_only_the_album_that_fails(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    _seed(beets_env)
    album = beets_env.music / "The Godz/Contact High"
    (album / "01.mp3").touch()
    harness = _harness(tmp_path, beets_env)
    rules = RuleStore(harness.dirs.share_rules(TARGET))
    rules.add(ArtistRule(artist="Nurse With Wound"))
    rules.add(ArtistRule(artist="The Godz"))
    failing = (("*/file", "*01.mp3"), Recording(stdout=b"data\n"))
    code = harness.run(lambda ctx: sync_share(TARGET, ctx=ctx), [*CLAMD, failing])
    assert (code, _links(tmp_path), harness.notice_lines()[-3:]) == (
        ExitCode.FAILURE,
        ["Nurse With Wound/Chance", "Nurse With Wound/Live"],
        [
            (
                f"beets-manager: skipped {album}: a file failed a check, so it is"
                " not shared"
            ),
            (
                "beets-manager: fix the files above, or run beets-manager share sync"
                f" {TARGET} --skip-check GLOB to share them as they are"
            ),
            (
                "beets-manager: 2 albums shared; 2 links changed; checked 3 albums;"
                " skipped 1"
            ),
        ],
    )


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


def test_an_unknown_target_is_a_usage_error(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    harness = _harness(tmp_path, beets_env)
    with pytest.raises(UsageError):
        _ = harness.run(lambda ctx: sync_share("absent", ctx=ctx))


def test_each_target_shares_by_its_own_rules_and_link_kind(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    _seed(beets_env)
    _ = (beets_env.music / "The Godz/Contact High/setup.exe").write_bytes(b"data")
    mirror = tmp_path / "mirror"
    harness = Harness(
        tmp_path,
        f'beets.config_dir = "{beets_env.root}"',
        f'share.targets.mirror = {{ links = "hardlink", root = "{mirror}" }}',
    )
    godz = RuleOptions(artist="The Godz")
    clamd = [
        (("*/clamdscan", "--ping"), Recording()),
        (("*/clamdscan", "--file-list=*"), Recording(returncode=0)),
        (("*/file", "*setup.exe"), Recording(stdout=b"data\n")),
    ]
    codes = (
        harness.run(lambda ctx: add("mirror", rule=godz, ctx=ctx), clamd),
        harness.run(lambda ctx: add(TARGET, rule=NURSE, ctx=ctx)),
    )
    link = (mirror / "The Godz/Contact High/setup.exe").stat()
    file = (beets_env.music / "The Godz/Contact High/setup.exe").stat()
    assert (
        codes,
        _links(tmp_path),
        link.st_ino == file.st_ino,
        RuleStore(harness.dirs.share_rules("mirror")).load(),
    ) == (
        (ExitCode.OK, ExitCode.OK),
        ["Nurse With Wound/Chance", "Nurse With Wound/Live"],
        True,
        (ArtistRule(artist="The Godz"),),
    )


GODZ = RuleOptions(artist="The Godz")
FAILING_MP3 = (("*/file", "*01.mp3"), Recording(stdout=b"data\n"))


@pytest.mark.parametrize(
    ("reason", "terminal"),
    [(None, False), ("  ", True)],
    ids=["no-terminal", "blank-reason"],
)
def test_an_override_without_a_reason_is_a_usage_error(
    beets_env: BeetsEnv, tmp_path: Path, reason: str | None, *, terminal: bool
) -> None:
    _seed(beets_env)
    harness = _harness(tmp_path, beets_env)
    options = SyncOptions(skip_check=("*/01.mp3",), reason=reason)
    with pytest.raises(UsageError):
        _ = harness.run(
            lambda ctx: add(TARGET, rule=GODZ, options=options, ctx=ctx),
            terminal=terminal,
        )
    assert harness.dirs.share_rules(TARGET).exists() is False


def _override_mp3(harness: Harness) -> ExitCode:
    """Share The Godz with its failing 01.mp3 overridden, then remove the link."""
    options = SyncOptions(skip_check=("*/01.mp3",), reason="a spoken word track")
    code = harness.run(
        lambda ctx: add(TARGET, rule=GODZ, options=options, ctx=ctx),
        [*CLAMD, FAILING_MP3],
        terminal=False,
    )
    (harness.settings.share.targets[TARGET].root / "The Godz/Contact High").unlink()
    return code


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        (
            b"",
            (
                ExitCode.OK,
                ["The Godz/Contact High"],
                "0 failures, 0 warnings, 1 overridden",
            ),
        ),
        (b"changed", (ExitCode.FAILURE, list[str](), "1 failure, 0 warnings")),
    ],
    ids=["unchanged", "changed"],
)
def test_a_recorded_override_holds_until_the_file_changes(
    beets_env: BeetsEnv,
    tmp_path: Path,
    content: bytes,
    expected: tuple[ExitCode, list[str], str],
) -> None:
    _seed(beets_env)
    mp3 = beets_env.music / "The Godz/Contact High/01.mp3"
    _ = mp3.write_bytes(b"")
    harness = _harness(tmp_path, beets_env)
    first = _override_mp3(harness)
    (album,) = [a for a in beets_env.open().albums() if a.check_overrides]
    _ = mp3.write_bytes(content)
    code = harness.run(lambda ctx: sync_share(TARGET, ctx=ctx), [*CLAMD, FAILING_MP3])
    summary = [line for line in harness.notice_lines() if "; cache " in line][-1]
    assert (
        first,
        album.check_overrides.split(" [sha256 ")[0][DAY_LENGTH:],
        (code, _links(tmp_path), summary.split("; ")[1]),
    ) == (
        ExitCode.OK,
        " content 01.mp3: data. Justification: a spoken word track",
        expected,
    )


EMPTY_KEY = f"sha256 {hashlib.sha256(b'').hexdigest()}"
SIGNATURE = "Eicar-Test-Signature"


def _infected(path: Path) -> list[tuple[tuple[str, ...], Recording]]:
    found = f"{path}: {SIGNATURE} FOUND\n".encode()
    return [
        (("*/clamdscan", "--ping"), Recording()),
        (("*/clamdscan", "--file-list=*"), Recording(returncode=1, stdout=found)),
    ]


def _godz(env: BeetsEnv, name: str, overrides: str = "") -> Path:
    """Add The Godz with one empty file ``name``, and return the file."""
    folder = env.music / "The Godz/Contact High"
    folder.mkdir(parents=True)
    flexible = {"check_overrides": overrides} if overrides else {}
    _ = env.add_album(AlbumSpec("The Godz", "Contact High", folder, flexible=flexible))
    path = folder / name
    path.touch()
    return path


@pytest.mark.parametrize(
    ("recorded", "infected", "expected"),
    [
        (
            (
                "01.mp3",
                (
                    "2026-12-09 content 01.mp3: data. Justification: a spoken word"
                    f" track [{EMPTY_KEY}]"
                ),
            ),
            False,
            (ExitCode.OK, ["The Godz/Contact High"]),
        ),
        (
            (
                "setup.exe",
                (
                    f"2026-12-09 malware setup.exe: {SIGNATURE}. Justification: a"
                    f" false positive [{EMPTY_KEY}]"
                ),
            ),
            True,
            (ExitCode.FAILURE, list[str]()),
        ),
    ],
    ids=["content", "malware"],
)
def test_a_recorded_override_of_malware_never_matches(
    beets_env: BeetsEnv,
    tmp_path: Path,
    recorded: tuple[str, str],
    *,
    infected: bool,
    expected: tuple[ExitCode, list[str]],
) -> None:
    """``recorded`` is the album's one file and the line that overrides its failure."""
    path = _godz(beets_env, *recorded)
    recordings = _infected(path) if infected else [*CLAMD, FAILING_MP3]
    harness = _harness(tmp_path, beets_env)
    RuleStore(harness.dirs.share_rules(TARGET)).add(ArtistRule(artist="The Godz"))
    code = harness.run(lambda ctx: sync_share(TARGET, ctx=ctx), recordings)
    assert (code, _links(tmp_path)) == expected


def test_a_glob_overrides_content_but_never_malware(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    mp3 = _godz(beets_env, "01.mp3")
    harness = _harness(tmp_path, beets_env)
    RuleStore(harness.dirs.share_rules(TARGET)).add(ArtistRule(artist="The Godz"))
    options = SyncOptions(skip_check=("*/01.mp3",), reason="a spoken word track")
    code = harness.run(
        lambda ctx: sync_share(TARGET, options=options, ctx=ctx),
        [*_infected(mp3), FAILING_MP3],
        terminal=False,
    )
    summary = [line for line in harness.notice_lines() if "; cache " in line][-1]
    (album,) = beets_env.open().albums()
    assert (
        code,
        _links(tmp_path),
        summary.split("; ")[1],
        album.check_overrides,
        f"{mp3}: malware: {SIGNATURE} (cannot be overridden)" in harness.output_lines(),
    ) == (ExitCode.FAILURE, [], "1 failure, 0 warnings, 1 overridden", "", True)


@pytest.mark.parametrize(
    ("name", "hint"),
    [
        (
            "setup.exe",
            "fix or replace the files above; a failure of malware cannot be overridden",
        ),
        (
            "01.mp3",
            (
                "fix the files above, or run beets-manager share sync"
                f" {TARGET} --skip-check GLOB to share them as they are; --skip-check"
                " cannot override a failure of malware"
            ),
        ),
    ],
    ids=["malware-only", "malware-and-content"],
)
def test_the_skip_hint_names_the_failures_that_cannot_be_overridden(
    beets_env: BeetsEnv, tmp_path: Path, name: str, hint: str
) -> None:
    infected = _godz(beets_env, name)
    harness = _harness(tmp_path, beets_env)
    RuleStore(harness.dirs.share_rules(TARGET)).add(ArtistRule(artist="The Godz"))
    code = harness.run(
        lambda ctx: sync_share(TARGET, ctx=ctx), [*_infected(infected), FAILING_MP3]
    )
    assert (code, harness.notice_lines()[-2]) == (
        ExitCode.FAILURE,
        f"beets-manager: {hint}",
    )


def test_a_glob_that_matches_only_malware_is_a_usage_error(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    infected = _godz(beets_env, "setup.exe")
    harness = _harness(tmp_path, beets_env)
    RuleStore(harness.dirs.share_rules(TARGET)).add(ArtistRule(artist="The Godz"))
    options = SyncOptions(skip_check=("*/setup.exe",), reason="a false positive")
    with pytest.raises(UsageError):
        _ = harness.run(
            lambda ctx: sync_share(TARGET, options=options, ctx=ctx),
            _infected(infected),
            terminal=False,
        )
    assert (_links(tmp_path), beets_env.open().albums()[0].check_overrides) == (
        [],
        "",
    )


SYNC_OUTCOMES = {
    Verdict.PASSED: (ExitCode.OK, ["The Godz/Contact High"], 0, 0),
    Verdict.WARNED: (ExitCode.OK, ["The Godz/Contact High"], 1, 0),
    Verdict.FAILED: (ExitCode.FAILURE, list[str](), 0, 1),
}


@pytest.mark.parametrize("case", SHARE_CASES, ids=SHARE_IDS)
def test_a_sync_links_an_album_whose_cutoffs_are_within_its_share(
    beets_env: BeetsEnv,
    tmp_path: Path,
    case: ShareCase,
) -> None:
    ratio, files, cutoffs, verdict = case
    _seed(beets_env)
    album = beets_env.music / "The Godz/Contact High"
    recordings = lossless_files(album, files, cutoffs)
    harness = Harness(
        tmp_path,
        f'beets.config_dir = "{beets_env.root}"',
        f"check.transcode_max_share = {ratio}",
    )
    RuleStore(harness.dirs.share_rules(TARGET)).add(ArtistRule(artist="The Godz"))
    code = harness.run(lambda ctx: sync_share(TARGET, ctx=ctx), [*CLAMD, *recordings])
    transcodes = [line for line in harness.output_lines() if ": transcode: " in line]
    warned = [line for line in transcodes if line.endswith(" (warning)")]
    expected_code, links, warned_files, failed_files = SYNC_OUTCOMES[verdict]
    assert (code, _links(tmp_path), len(warned), len(transcodes) - len(warned)) == (
        expected_code,
        links,
        warned_files * cutoffs,
        failed_files * cutoffs,
    )
