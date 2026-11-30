import sys
import threading
from typing import TYPE_CHECKING

import pytest

from beets_manager.runtime.errors import LockHeldError
from beets_manager.runtime.lock import MutationLock
from beets_manager.runtime.processes import ChildRegistry, SubprocessRunner, capture

if TYPE_CHECKING:
    from pathlib import Path

HOLDER = """
import sys, time
from pathlib import Path
from beets_manager.runtime.lock import MutationLock

with MutationLock(Path(sys.argv[1])):
    Path(sys.argv[2]).touch()
    time.sleep(60)
"""


def _hold(lock_file: Path, held: Path) -> tuple[ChildRegistry, threading.Thread]:
    children = ChildRegistry()
    argv = [sys.executable, "-c", HOLDER, str(lock_file), str(held)]
    holder = threading.Thread(target=capture, args=(SubprocessRunner(children), argv))
    holder.start()
    while not held.exists():
        _ = threading.Event().wait(0.01)
    return children, holder


def test_second_process_cannot_take_a_held_lock(tmp_path: Path) -> None:
    lock_file = tmp_path / "state/mutate.lock"
    children, holder = _hold(lock_file, tmp_path / "held")
    try:
        with pytest.raises(LockHeldError), MutationLock(lock_file):
            pass
    finally:
        children.terminate_all(grace_seconds=0.1)
        holder.join()


def test_lock_is_free_after_its_holder_is_killed(tmp_path: Path) -> None:
    lock_file = tmp_path / "mutate.lock"
    children, holder = _hold(lock_file, tmp_path / "held")
    children.terminate_all(grace_seconds=0.1)
    holder.join()
    with MutationLock(lock_file) as lock:
        assert isinstance(lock, MutationLock)
