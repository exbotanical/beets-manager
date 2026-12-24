import io
import threading
from typing import override

from beets_manager.interfaces.web.labels import text_label


class QueueLog(io.StringIO):
    """The text that the queue's jobs print, by line, which the events read as it grows.

    It keeps the lines only; the buffer of ``io.StringIO`` stays empty.
    """

    def __init__(self) -> None:
        super().__init__()
        self._lock: threading.Lock = threading.Lock()
        self._lines: list[str] = []
        self._partial: str = ""

    @override
    def write(self, s: str, /) -> int:
        with self._lock:
            *complete, self._partial = (self._partial + s).split("\n")
            self._lines.extend(text_label(line) for line in complete)
        return len(s)

    def lines_since(self, index: int) -> tuple[int, list[str]]:
        """Return the number of complete lines, and those from line ``index`` on."""
        with self._lock:
            return len(self._lines), self._lines[index:]
