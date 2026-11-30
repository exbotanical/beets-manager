import os
import sys

import psutil
import pytest

from beets_manager.config.loader import load_settings
from beets_manager.runtime.priority import worker_count
from beets_manager.runtime.processes import ChildRegistry, SubprocessRunner, capture

LOWER = """
import os, psutil
from beets_manager.config.loader import load_settings
from beets_manager.runtime.priority import lower_priority

lower_priority(load_settings(None).resources)
print(os.getpriority(os.PRIO_PROCESS, 0), psutil.Process().ionice().ioclass)
"""


def test_lower_priority_sets_nice_19_and_the_idle_io_class() -> None:
    runner = SubprocessRunner(ChildRegistry())
    result = capture(runner, [sys.executable, "-c", LOWER])
    assert result.stdout.split() == [b"19", str(int(psutil.IOPRIO_CLASS_IDLE)).encode()]


@pytest.mark.parametrize(
    ("workers", "expected"),
    [(3, 3), (0, psutil.cpu_count(logical=False) or os.process_cpu_count())],
)
def test_worker_count(workers: int, expected: int) -> None:
    resources = load_settings(None).resources.model_copy(update={"workers": workers})
    assert worker_count(resources) == expected


IMPORT_MAIN = """
import os
import beets_manager.cli.main
print(len(os.listdir("/proc/self/task")))
"""


def test_importing_the_entry_point_starts_no_thread() -> None:
    runner = SubprocessRunner(ChildRegistry())
    result = capture(runner, [sys.executable, "-c", IMPORT_MAIN])
    assert result.stdout.split() == [b"1"]
