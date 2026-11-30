import os
import signal
import sys
import threading
from pathlib import Path

import pytest

from beets_manager.runtime.errors import AbortedError, ExitCode, TerminatedError
from beets_manager.runtime.processes import (
    ChildRegistry,
    CompletedCommand,
    SubprocessRunner,
    capture,
)
from beets_manager.runtime.signals import (
    ABORT_NOTICE,
    DEFAULT_DRAIN_NOTICE,
    WAIT_NOTICE,
    ShutdownController,
)

SIGINT = signal.SIGINT
SIGTERM = signal.SIGTERM
NO_NOTICES: list[str] = []


@pytest.mark.parametrize(
    ("received", "expected"),
    [
        ((), (False, False, None, NO_NOTICES)),
        ((SIGINT,), (True, False, ExitCode.INTERRUPTED, [DEFAULT_DRAIN_NOTICE])),
        ((SIGTERM,), (True, False, ExitCode.TERMINATED, [DEFAULT_DRAIN_NOTICE])),
        (
            (SIGINT, SIGINT),
            (True, True, ExitCode.INTERRUPTED, [DEFAULT_DRAIN_NOTICE, ABORT_NOTICE]),
        ),
        (
            (SIGTERM, SIGINT, SIGINT),
            (
                True,
                True,
                ExitCode.TERMINATED,
                [DEFAULT_DRAIN_NOTICE, ABORT_NOTICE, WAIT_NOTICE],
            ),
        ),
    ],
)
def test_state_transitions(
    received: tuple[signal.Signals, ...],
    expected: tuple[bool, bool, ExitCode | None, list[str]],
) -> None:
    notices: list[str] = []
    controller = ShutdownController(notices.append)
    for signum in received:
        controller.receive(signum)
    observed = (controller.draining, controller.aborting, controller.exit_code())
    assert (*observed, notices) == expected


@pytest.mark.parametrize(
    ("first", "error"), [(SIGINT, AbortedError), (SIGTERM, TerminatedError)]
)
def test_checkpoint_raises_once_aborting(
    first: signal.Signals, error: type[AbortedError]
) -> None:
    controller = ShutdownController(lambda _: None)
    controller.receive(first)
    controller.checkpoint()
    controller.receive(SIGINT)
    with pytest.raises(error):
        controller.checkpoint()


def test_abort_callbacks_run_on_the_second_signal_and_after() -> None:
    controller = ShutdownController(lambda _: None)
    calls: list[str] = []
    controller.on_abort(lambda: calls.append("early"))
    controller.receive(SIGINT)
    controller.receive(SIGINT)
    controller.on_abort(lambda: calls.append("late"))
    assert calls == ["early", "late"]


def test_installed_routes_signals_and_restores_handlers() -> None:
    controller = ShutdownController(lambda _: None)
    previous = signal.getsignal(SIGINT)
    with controller.installed():
        os.kill(os.getpid(), SIGINT)
    assert (controller.draining, signal.getsignal(SIGINT)) == (True, previous)


PARENT = """
import os, sys
from pathlib import Path
from beets_manager.runtime.processes import ChildRegistry, SubprocessRunner, capture
from beets_manager.runtime.signals import ShutdownController

controller = ShutdownController(lambda _: None)
with controller.installed():
    Path(sys.argv[1]).write_text(str(os.getpid()))
    argv = ["sh", "-c", 'echo $$ > "$0"; exec sleep 30', sys.argv[2]]
    capture(SubprocessRunner(ChildRegistry()), argv)
"""


def _read_pid(path: Path) -> int:
    while not path.exists() or not path.read_text().strip():
        _ = threading.Event().wait(0.01)
    return int(path.read_text())


def test_child_in_its_own_group_survives_sigint_to_the_parent_group(
    tmp_path: Path,
) -> None:
    children = ChildRegistry()
    argv = [
        sys.executable,
        "-c",
        PARENT,
        str(tmp_path / "parent"),
        str(tmp_path / "child"),
    ]
    results: list[CompletedCommand] = []
    parent = threading.Thread(
        target=lambda: results.append(capture(SubprocessRunner(children), argv))
    )
    parent.start()
    parent_pid = _read_pid(tmp_path / "parent")
    child_pid = _read_pid(tmp_path / "child")
    os.killpg(parent_pid, SIGINT)
    _ = threading.Event().wait(0.2)
    child_state = Path(f"/proc/{child_pid}/stat").read_text().split()[2]
    os.killpg(child_pid, signal.SIGKILL)
    parent.join(timeout=10)
    assert (child_state, [result.returncode for result in results]) == ("S", [0])
