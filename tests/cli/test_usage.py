import json
import os
import sqlite3
import sys
from typing import TYPE_CHECKING

import pytest

from beets_manager.cli.main import main
from beets_manager.runtime.errors import ExitCode
from beets_manager.runtime.logs import REDACTED
from beets_manager.runtime.processes import ChildRegistry, SubprocessRunner, capture

if TYPE_CHECKING:
    from pathlib import Path

SENTINEL = "sentinel-discogs-5b9e"

PROBE = '{"streams": [{"codec_name": "mp3", "sample_rate": "44100"}]}'

# Each fake answers every invocation with fixed output, as a file of recorded data.
FAKE_TOOLS = {
    "file": "printf 'Audio file with ID3 version 2.4.0\\n'",
    "ffprobe": f"printf '{PROBE}'",
    "ffmpeg": "printf 'ffmpeg version 8.0\\n'",
    "flac": "printf 'flac 1.5.0\\n'",
    "clamscan": "printf 'ClamAV 1.5.4\\n'",
}


@pytest.fixture
def environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    tools = tmp_path / "bin"
    tools.mkdir()
    for name, body in FAKE_TOOLS.items():
        tool = tools / name
        _ = tool.write_text(f"#!/bin/sh\n{body}\n")
        tool.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tools}:/usr/bin:/bin")
    for variable in ("XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_STATE_HOME"):
        monkeypatch.setenv(variable, str(tmp_path / variable.lower()))
    return tmp_path


def _config(root: Path, *extra: str) -> Path:
    config = root / "config.toml"
    lines = [
        f'paths.legacy_check_cache = "{root / "check.tsv"}"',
        f"resources.nice = {os.getpriority(os.PRIO_PROCESS, 0)}",
        'resources.io_class = "none"',
        *extra,
    ]
    _ = config.write_text("\n".join(lines))
    return config


def _exit_code(arguments: list[str]) -> object:
    with pytest.raises(SystemExit) as raised:
        main(arguments)
    return raised.value.code


@pytest.mark.parametrize(
    "arguments",
    [
        ["check"],
        ["check", "-x", "."],
        ["check", "--skip"],
        ["--bogus", "check", "."],
        ["check", "absent"],
    ],
)
def test_usage_errors_exit_2(environment: Path, arguments: list[str]) -> None:
    config = str(_config(environment))
    os.chdir(environment)
    assert _exit_code(["--config", config, *arguments]) == ExitCode.USAGE


def test_invalid_config_exits_2(environment: Path) -> None:
    config = _config(environment, "check.unknown = 1")
    assert _exit_code(["--config", str(config), "check", "."]) == ExitCode.USAGE


def test_missing_tool_exits_2(environment: Path) -> None:
    (environment / "bin/flac").unlink()
    album = environment / "album"
    album.mkdir()
    config = str(_config(environment))
    assert _exit_code(["--config", config, "check", str(album)]) == ExitCode.USAGE


def test_no_config_value_reaches_the_log(environment: Path) -> None:
    beets = environment / f"beets-{SENTINEL}"
    beets.mkdir()
    _ = (beets / "config.yaml").write_text(f"discogs:\n  user_token: {SENTINEL}\n")
    config = _config(
        environment,
        'logging.level = "DEBUG"',
        f'beets.config_dir = "{beets}"',
        f'paths.share = "/srv/{SENTINEL}/share"',
    )
    album = environment / "album"
    album.mkdir()
    _ = (album / "01.mp3").write_text("ok\n")
    code = _exit_code(["--config", str(config), "-v", "check", str(album)])
    log = environment / "xdg_state_home/beets-manager/log/beets-manager.log"
    text = log.read_text()
    assert (code, "exit 0 after" in text, SENTINEL in text) == (
        ExitCode.OK,
        True,
        False,
    )


@pytest.mark.parametrize(
    "arguments",
    [
        ["share", "add", "-x"],
        ["share", "sync", "--skip"],
        ["share", "add"],
        ["share", "add", "--artist", "A", "--query", "q"],
        ["share", "add", "--path", "/a", "--album", "B"],
        ["share", "remove", "--artist", ""],
        ["share", "bogus"],
    ],
)
def test_share_usage_errors_exit_2(environment: Path, arguments: list[str]) -> None:
    config = str(_config(environment))
    assert _exit_code(["--config", config, *arguments]) == ExitCode.USAGE


def test_beets_secrets_never_reach_the_log(
    environment: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A subprocess, so that beets loads the discogs plugin and marks its token secret.
    monkeypatch.setenv("HOME", str(environment))
    monkeypatch.setenv("XDG_DATA_HOME", str(environment / "xdg_data_home"))
    beets = environment / "beets"
    music = environment / f"music-{SENTINEL}"
    beets.mkdir()
    music.mkdir()
    library = beets / "library.db"
    sqlite3.connect(library).close()
    beets_config = {
        "library": str(library),
        "directory": str(music),
        "plugins": ["discogs"],
        "discogs": {"user_token": SENTINEL},
    }
    _ = (beets / "config.yaml").write_text(json.dumps(beets_config))
    rules = environment / "xdg_data_home/beets-manager/share.toml"
    rules.parent.mkdir(parents=True)
    _ = rules.write_text('[[rule]]\nkind = "artist"\nartist = "A"\n')
    config = _config(
        environment,
        'logging.level = "DEBUG"',
        f'beets.config_dir = "{beets}"',
        f'paths.share = "{environment / "share"}"',
    )
    argv = [sys.executable, "-m", "beets_manager", "--config", str(config)]
    completed = capture(
        SubprocessRunner(ChildRegistry()), [*argv, "-v", "share", "list"]
    )
    text = (
        environment / "xdg_state_home/beets-manager/log/beets-manager.log"
    ).read_text()
    assert (completed.returncode, SENTINEL in text, REDACTED in text) == (
        0,
        False,
        True,
    )


@pytest.mark.parametrize(
    "arguments",
    [
        ["import", "--id", "x", "one", "two"],
        ["import", "-x", "one"],
        ["import", "--id"],
        ["import"],
        ["import", "absent"],
        ["import", "one/01.mp3"],
        ["import", "--apply", "--id", "x", "one"],
        ["import", "--replace", "one"],
        ["import", "--dry-run", "one"],
        ["import", "--apply", "--bogus"],
    ],
)
def test_import_usage_errors_exit_2(
    environment: Path, monkeypatch: pytest.MonkeyPatch, arguments: list[str]
) -> None:
    for name in ("one", "two"):
        (environment / name).mkdir()
    _ = (environment / "one/01.mp3").write_text("ok\n")
    config = str(_config(environment))
    monkeypatch.chdir(environment)
    assert _exit_code(["--config", config, *arguments]) == ExitCode.USAGE
