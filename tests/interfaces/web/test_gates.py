import signal
import threading
from pathlib import PurePath
from typing import TYPE_CHECKING

import pytest
from music_manager_runtime.progress import ProgressState
from music_manager_runtime.signals import ShutdownController

from tests.interfaces.web.gates import GatedProgress, Gates
from tests.interfaces.web.harness import WAIT_SECONDS

if TYPE_CHECKING:
    from collections.abc import Callable

FILE = PurePath("a.flac")


def test_an_open_gate_hands_each_call_to_the_inner_progress() -> None:
    inner = ProgressState()
    shutdown = ShutdownController(lambda _: None)
    progress = GatedProgress(inner, Gates(lambda: False), shutdown)
    progress.begin("hashing", 2, 20)
    progress.started(FILE)
    progress.flushed(10)
    progress.finished(FILE)
    snapshot = inner.snapshot()
    assert (
        snapshot.phase,
        snapshot.files_done,
        snapshot.files_total,
        snapshot.bytes_done,
    ) == ("hashing", 1, 2, 10)


def _open(gates: Gates, _shutdown: ShutdownController, _stop: threading.Event) -> None:
    gates.set("hashing", closed=False)


def _abort(_gates: Gates, shutdown: ShutdownController, _stop: threading.Event) -> None:
    shutdown.receive(signal.SIGINT)
    shutdown.receive(signal.SIGINT)


def _stop_server(
    _gates: Gates, _shutdown: ShutdownController, stop: threading.Event
) -> None:
    stop.set()


@pytest.mark.parametrize(
    "release",
    [_open, _abort, _stop_server],
    ids=["opened", "aborted", "server-stopping"],
)
def test_a_closed_gate_lets_the_file_go_when(
    release: Callable[[Gates, ShutdownController, threading.Event], None],
) -> None:
    stop = threading.Event()
    gates = Gates(stop.is_set)
    gates.set("hashing", closed=True)
    shutdown = ShutdownController(lambda _: None)
    progress = GatedProgress(ProgressState(), gates, shutdown)

    def hash_one() -> None:
        progress.begin("hashing", 1, 1)
        progress.started(FILE)

    thread = threading.Thread(target=hash_one)
    thread.start()
    release(gates, shutdown, stop)
    thread.join(WAIT_SECONDS)
    assert not thread.is_alive()
