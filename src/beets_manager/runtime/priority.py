import os
from typing import TYPE_CHECKING

import psutil

if TYPE_CHECKING:
    from collections.abc import Mapping

    from beets_manager.config.model import IoClass, ResourceSettings

IO_CLASSES: Mapping[IoClass, int] = {
    "none": psutil.IOPRIO_CLASS_NONE,
    "best-effort": psutil.IOPRIO_CLASS_BE,
    "idle": psutil.IOPRIO_CLASS_IDLE,
}


def lower_priority(resources: ResourceSettings) -> None:
    # Linux applies both to the calling thread only, and later threads and children
    # inherit them, so this runs before any thread exists.
    os.setpriority(os.PRIO_PROCESS, 0, resources.nice)
    _ = psutil.Process().ionice(IO_CLASSES[resources.io_class])


def worker_count(resources: ResourceSettings) -> int:
    if resources.workers:
        return resources.workers
    return psutil.cpu_count(logical=False) or os.process_cpu_count() or 1
