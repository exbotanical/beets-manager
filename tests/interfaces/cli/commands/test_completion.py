import os
import sys
from typing import TYPE_CHECKING

import pytest
from music_manager_runtime.processes import ChildRegistry, SubprocessRunner, capture

from beets_manager.common.dirs import APP_NAME, BeetsManagerDirs
from beets_manager.interfaces.cli.app import COMMANDS
from beets_manager.interfaces.cli.main import main
from beets_manager.workflows.codes import ExitCode
from tests.settings import write_config

if TYPE_CHECKING:
    from pathlib import Path

# Prints the candidates that the completion script in $1 offers for the words after it.
COMPLETE = """
source "$1"
COMP_WORDS=(beets-manager "${@:2}")
COMP_CWORD=$(($# - 1))
_beets_manager
printf '%s\\n' "${COMPREPLY[@]}"
"""
MIRROR = 'share.targets.mirror = { links = "hardlink", root = "/srv/mirror" }'


def _candidates(
    tmp_path: Path,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    words: tuple[str, ...],
) -> tuple[object, list[str]]:
    nice = os.getpriority(os.PRIO_PROCESS, 0)
    config = write_config(
        tmp_path, f"resources.nice = {nice}", 'resources.io_class = "none"'
    )
    with pytest.raises(SystemExit) as raised:
        main(["--config", str(config), "completion"])
    script = tmp_path / "beets-manager"
    _ = script.write_text(capfd.readouterr().out)
    # The script asks the beets-manager on PATH for the candidates of a target.
    program = tmp_path / "bin" / APP_NAME
    program.parent.mkdir()
    _ = program.write_text(
        f'#!/bin/sh\nexec "{sys.executable}" -m beets_manager "$@"\n'
    )
    program.chmod(0o755)
    monkeypatch.setenv("PATH", f"{program.parent}{os.pathsep}{os.environ['PATH']}")
    argv = ["bash", "-c", COMPLETE, "bash", str(script), *words]
    completed = capture(SubprocessRunner(ChildRegistry()), argv)
    return raised.value.code, completed.stdout.decode().splitlines()


@pytest.mark.parametrize(
    ("words", "candidates"),
    [
        (("",), [name for name, _, _ in COMMANDS]),
        (("c",), ["check", "cache", "completion"]),
        (("cache", ""), ["stats", "prune", "clear"]),
        (("check", "--s"), ["--skip-check"]),
        (("share", ""), ["add", "remove", "list", "sync"]),
        (("share", "sync", ""), ["soulseek"]),
    ],
    ids=["commands", "prefix", "subcommands", "options", "share", "targets"],
)
def test_the_completion_script_completes_commands_and_options(
    tmp_path: Path,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    words: tuple[str, ...],
    candidates: list[str],
) -> None:
    assert _candidates(tmp_path, capfd, monkeypatch, words) == (
        ExitCode.OK,
        candidates,
    )


@pytest.mark.parametrize("chosen", [False, True], ids=["default", "config-option"])
def test_targets_complete_from_the_configuration_the_command_reads(
    tmp_path: Path,
    capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    *,
    chosen: bool,
) -> None:
    folder = tmp_path / "chosen"
    if not chosen:
        folder = BeetsManagerDirs.for_app(APP_NAME).config_file.parent
    folder.mkdir(parents=True)
    config = write_config(folder, MIRROR)
    options = ("--config", str(config)) if chosen else ()
    words = (*options, "share", "add", "m")
    assert _candidates(tmp_path, capfd, monkeypatch, words) == (
        ExitCode.OK,
        ["mirror"],
    )
