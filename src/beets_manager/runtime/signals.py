import faulthandler
import signal
from contextlib import contextmanager
from typing import TYPE_CHECKING

from beets_manager.runtime.errors import AbortedError, ExitCode, TerminatedError

if TYPE_CHECKING:
    from collections.abc import Callable, Generator
    from types import FrameType

SHUTDOWN_SIGNALS = (signal.SIGINT, signal.SIGTERM)
DEFAULT_DRAIN_NOTICE = "finishing the work in progress; press Ctrl+C again to abort"
ABORT_NOTICE = "aborting"
WAIT_NOTICE = "aborting; wait"
SIGNALS_TO_ABORT = 2
STOPPED_MESSAGE = "stopped by a signal"


class ShutdownController:
    """Two-stage SIGINT and SIGTERM handling: the first drains, the second aborts."""

    def __init__(self, notify: Callable[[str], None]) -> None:
        self._notify: Callable[[str], None] = notify
        self._received: list[signal.Signals] = []
        self._abort_callbacks: list[Callable[[], None]] = []
        self.drain_notice: str = DEFAULT_DRAIN_NOTICE

    @contextmanager
    def installed(self) -> Generator[None]:
        previous = {signum: signal.getsignal(signum) for signum in SHUTDOWN_SIGNALS}
        for signum in SHUTDOWN_SIGNALS:
            _ = signal.signal(signum, self._handle)
        try:
            yield
        finally:
            for signum, handler in previous.items():
                _ = signal.signal(signum, handler)

    def receive(self, signum: signal.Signals) -> None:
        self._received.append(signum)
        count = len(self._received)
        if count < SIGNALS_TO_ABORT:
            self._notify(self.drain_notice)
        elif count == SIGNALS_TO_ABORT:
            self._notify(ABORT_NOTICE)
            for callback in self._abort_callbacks:
                callback()
        else:
            self._notify(WAIT_NOTICE)

    def on_abort(self, callback: Callable[[], None]) -> None:
        self._abort_callbacks.append(callback)
        if self.aborting:
            callback()

    @property
    def draining(self) -> bool:
        return bool(self._received)

    @property
    def aborting(self) -> bool:
        return len(self._received) >= SIGNALS_TO_ABORT

    def checkpoint(self) -> None:
        if self.aborting:
            self._stop()

    def stop_if_draining(self) -> None:
        if self.draining:
            self._stop()

    def exit_code(self) -> ExitCode | None:
        if not self._received:
            return None
        if self._received[0] == signal.SIGTERM:
            return ExitCode.TERMINATED
        return ExitCode.INTERRUPTED

    def _handle(self, signum: int, _frame: FrameType | None) -> None:
        self.receive(signal.Signals(signum))

    def _stop(self) -> None:
        if self._received[0] == signal.SIGTERM:
            raise TerminatedError(STOPPED_MESSAGE)
        raise AbortedError(STOPPED_MESSAGE)


def register_stack_dump() -> None:
    faulthandler.register(signal.SIGUSR1, all_threads=True)
