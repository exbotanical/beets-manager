import logging
from typing import TYPE_CHECKING, Self

from filelock import FileLock, Timeout

from beets_manager.runtime.errors import LockHeldError

if TYPE_CHECKING:
    from pathlib import Path
    from types import TracebackType

log = logging.getLogger(__name__)


class MutationLock:
    """An flock on the lock file; the kernel releases it when the process exits."""

    def __init__(self, path: Path) -> None:
        self._path: Path = path
        self._lock: FileLock = FileLock(path, timeout=0)

    def __enter__(self) -> Self:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        try:
            _ = self._lock.acquire()
        except Timeout:
            log.warning("lock %s is held by another process", self._path)
            message = f"another beets-manager process holds {self._path}"
            raise LockHeldError(message) from None
        return self

    def __exit__(
        self,
        _exc_type: type[BaseException] | None,
        _exc: BaseException | None,
        _traceback: TracebackType | None,
    ) -> None:
        self._lock.release()
