import json
import os
import sqlite3
import sys
from pathlib import Path

import pytest
from music_manager_runtime.logs import REDACTED
from music_manager_runtime.processes import ChildRegistry, SubprocessRunner, capture

from beets_manager.cli.codes import ExitCode
from beets_manager.cli.main import main
from tests.beets_env import AlbumSpec, BeetsEnv

SENTINEL = "sentinel-discogs-5b9e"

PROBE = '{"streams": [{"codec_name": "mp3", "sample_rate": "44100"}]}'


def _versioned(version: str, output: str) -> str:
    """Return a fake that prints ``version`` for its version option, else ``output``."""
    on_version = f"-version|--version) printf '{version}\\n';;"
    return f"case $1 in {on_version} *) printf '{output}';; esac"


# Each fake answers with fixed output, as a file of recorded data.
FAKE_TOOLS = {
    "file": _versioned("file-5.45", "Audio file with ID3 version 2.4.0\\n"),
    "ffprobe": _versioned("ffprobe version 8.0", PROBE),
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
    # The fakes use only the printf builtin; another directory would expose real tools.
    monkeypatch.setenv("PATH", str(tools))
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


def _xdg(variable: str) -> Path:
    return Path(os.environ[variable])


def _log_text() -> str:
    return (_xdg("XDG_STATE_HOME") / "beets-manager/log/beets-manager.log").read_text()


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
    text = _log_text()
    assert (code, "exit 0 after" in text, SENTINEL in text) == (
        ExitCode.OK,
        True,
        False,
    )


def test_an_unexpected_error_is_logged_with_its_traceback(
    environment: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    # SQLite raises DatabaseError, which no handler expects, on a corrupt cache.
    cache = _xdg("XDG_CACHE_HOME") / "beets-manager/checks.sqlite3"
    cache.parent.mkdir(parents=True)
    _ = cache.write_bytes(b"not a database\n" * 8)
    config = str(_config(environment))
    code = _exit_code(["--config", config, "cache", "stats"])
    log_file = _xdg("XDG_STATE_HOME") / "beets-manager/log/beets-manager.log"
    text = _log_text()
    assert (
        code,
        "Traceback (most recent call last):" in text,
        "sqlite3.DatabaseError" in text,
        "exit 1 after" in text,
        capfd.readouterr().err.splitlines(),
    ) == (
        ExitCode.FAILURE,
        True,
        True,
        True,
        [f"beets-manager: unexpected DatabaseError; its traceback is in {log_file}"],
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


def test_beets_secrets_never_reach_the_log(environment: Path) -> None:
    # A subprocess, so that beets loads the discogs plugin and marks its token secret.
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
    rules = _xdg("XDG_DATA_HOME") / "beets-manager/share.toml"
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
    text = _log_text()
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


# Folder names that start with, or contain, JSON brackets; "Album" is the control.
FOLDER_NAMES = [
    "Album",
    "{Artist} - Album",
    "[2001] Album",
    "{}",
    "[]",
    '{"a": 1}',
    "a {b} c",
]
WRITTEN_AS = pytest.mark.parametrize(
    "absolute", [False, True], ids=["relative", "absolute"]
)


@pytest.fixture
def working_directory(environment: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(environment)
    return environment


def _album(root: Path, name: str) -> Path:
    folder = root / name
    folder.mkdir()
    _ = (folder / "01.mp3").write_text("ok\n")
    return folder


def _argument(path: Path, *, absolute: bool) -> str:
    return str(path) if absolute else path.name


@WRITTEN_AS
@pytest.mark.parametrize("name", FOLDER_NAMES)
def test_check_takes_the_folder_as_written(
    working_directory: Path,
    capfd: pytest.CaptureFixture[str],
    name: str,
    *,
    absolute: bool,
) -> None:
    folder = _album(working_directory, name)
    config = str(_config(working_directory))
    argument = _argument(folder, absolute=absolute)
    code = _exit_code(["--config", config, "-v", "check", argument])
    lines = capfd.readouterr().err.splitlines()
    assert (code, f"beets-manager: done {folder / '01.mp3'}" in lines) == (
        ExitCode.OK,
        True,
    )


@WRITTEN_AS
@pytest.mark.parametrize("name", FOLDER_NAMES)
def test_config_is_read_from_the_folder_as_written(
    working_directory: Path,
    capfd: pytest.CaptureFixture[str],
    name: str,
    *,
    absolute: bool,
) -> None:
    folder = working_directory / name
    folder.mkdir()
    # _config writes its root unescaped into TOML strings, which quotes would end.
    config = _config(working_directory, "resources.workers = 3").rename(
        folder / "config.toml"
    )
    album = _album(working_directory, "tracks")
    argument = f"{_argument(folder, absolute=absolute)}/{config.name}"
    code = _exit_code(["--config", argument, "check", str(album)])
    lines = capfd.readouterr().err.splitlines()
    assert (
        code,
        "beets-manager: checking 1 file (3 bytes) with 3 workers" in lines,
    ) == (
        ExitCode.OK,
        True,
    )


@WRITTEN_AS
@pytest.mark.parametrize("name", FOLDER_NAMES)
def test_import_proposes_the_folder_as_written(
    working_directory: Path,
    beets_env: BeetsEnv,
    capfd: pytest.CaptureFixture[str],
    name: str,
    *,
    absolute: bool,
) -> None:
    # The fake ffprobe passes the check; beets cannot read the tags of "ok".
    folder = _album(working_directory, name)
    beets = f'beets.config_dir = "{beets_env.root}"'
    config = str(_config(working_directory, beets))
    argument = _argument(folder, absolute=absolute)
    code = _exit_code(["--config", config, "import", argument])
    lines = capfd.readouterr().out.splitlines()
    assert (code, f"FAIL {folder}" in lines) == (ExitCode.FAILURE, True)


@WRITTEN_AS
@pytest.mark.parametrize("name", FOLDER_NAMES)
def test_import_apply_looks_up_the_plan_of_the_folder_as_written(
    working_directory: Path,
    beets_env: BeetsEnv,
    capfd: pytest.CaptureFixture[str],
    name: str,
    *,
    absolute: bool,
) -> None:
    folder = _album(working_directory, name)
    beets = f'beets.config_dir = "{beets_env.root}"'
    config = str(_config(working_directory, beets))
    argument = _argument(folder, absolute=absolute)
    code = _exit_code(["--config", config, "import", "--apply", argument])
    notices = capfd.readouterr().err
    assert (code, str(folder) in notices) == (ExitCode.FAILURE, True)


@WRITTEN_AS
@pytest.mark.parametrize("name", FOLDER_NAMES)
def test_share_add_selects_the_path_as_written(
    working_directory: Path,
    beets_env: BeetsEnv,
    capfd: pytest.CaptureFixture[str],
    name: str,
    *,
    absolute: bool,
) -> None:
    folder = working_directory / name / "Album"
    folder.mkdir(parents=True)
    _ = beets_env.add_album(AlbumSpec("Artist", "Album", folder))
    beets = f'beets.config_dir = "{beets_env.root}"'
    config = str(_config(working_directory, beets))
    argument = _argument(folder.parent, absolute=absolute)
    code = _exit_code(
        ["--config", config, "share", "add", "--no-sync", "--path", argument]
    )
    lines = capfd.readouterr().out.splitlines()
    assert (code, f"  {folder}" in lines) == (ExitCode.OK, True)
