import os
from typing import TYPE_CHECKING

import pytest
from music_manager_runtime.processes import ChildRegistry, SubprocessRunner, capture

from beets_manager.cli.app import COMMANDS
from beets_manager.cli.codes import ExitCode
from beets_manager.cli.main import main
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


@pytest.mark.parametrize(
    ("words", "candidates"),
    [
        (("",), [name for name, _, _ in COMMANDS]),
        (("c",), ["check", "cache", "completion"]),
        (("cache", ""), ["stats", "prune", "clear"]),
        (("check", "--s"), ["--skip-check"]),
    ],
    ids=["commands", "prefix", "subcommands", "options"],
)
def test_the_completion_script_completes_commands_and_options(
    tmp_path: Path,
    capfd: pytest.CaptureFixture[str],
    words: tuple[str, ...],
    candidates: list[str],
) -> None:
    nice = os.getpriority(os.PRIO_PROCESS, 0)
    config = write_config(
        tmp_path, f"resources.nice = {nice}", 'resources.io_class = "none"'
    )
    with pytest.raises(SystemExit) as raised:
        main(["--config", str(config), "completion"])
    script = tmp_path / "beets-manager"
    _ = script.write_text(capfd.readouterr().out)
    argv = ["bash", "-c", COMPLETE, "bash", str(script), *words]
    completed = capture(SubprocessRunner(ChildRegistry()), argv)
    assert (raised.value.code, completed.stdout.decode().splitlines()) == (
        ExitCode.OK,
        candidates,
    )
