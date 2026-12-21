from collections import defaultdict
from dataclasses import dataclass
from typing import TYPE_CHECKING

from beets_manager.common.errors import DeviceError

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import PurePosixPath

    from beets_manager.adapters.device.listing import FileState, Listing

# adb push sets a copy's modification time to the whole second of the original's,
# and Syncthing on Android accepts a difference of up to 2 seconds.
MODIFIED_TOLERANCE_SECONDS = 1.0


@dataclass(frozen=True, slots=True)
class MirrorPlan:
    """The changes that make a device's folder equal a local folder.

    The device removes ``deletions``, then ``folders`` deepest first, then
    receives ``copies``, so that a path that differs from a device path only in
    case replaces it on a case-insensitive file system.
    """

    deletions: tuple[PurePosixPath, ...]
    folders: tuple[PurePosixPath, ...]
    copies: tuple[PurePosixPath, ...]

    @property
    def empty(self) -> bool:
        return not (self.deletions or self.folders or self.copies)


def plan_mirror(local: Listing, device: Listing) -> MirrorPlan:
    """Return the changes that make ``device`` equal ``local``.

    A device file is kept when a local file of the same path has its size and,
    within MODIFIED_TOLERANCE_SECONDS, its modification time.
    """
    _refuse_case_collisions((*local.files, *local.folders))
    deletions = sorted(name for name in device.files if name not in local.files)
    copies = sorted(
        name
        for name, state in local.files.items()
        if not _same(state, device.files.get(name))
    )
    stale = device.folders - local.folders
    folders = sorted(stale, key=lambda name: (-len(name.parts), name))
    return MirrorPlan(tuple(deletions), tuple(folders), tuple(copies))


def _same(local: FileState, device: FileState | None) -> bool:
    return (
        device is not None
        and device.size == local.size
        and abs(device.modified - local.modified) < MODIFIED_TOLERANCE_SECONDS
    )


def _refuse_case_collisions(names: Iterable[PurePosixPath]) -> None:
    by_folded: defaultdict[str, set[PurePosixPath]] = defaultdict(set)
    for name in names:
        by_folded[str(name).casefold()].add(name)
    if collisions := sorted(
        sorted(group) for group in by_folded.values() if len(group) > 1
    ):
        listed = "; ".join(" and ".join(map(str, group)) for group in collisions)
        message = (
            "the share has paths that differ only in case, which the device's file"
            f" system stores as one path: {listed}"
        )
        raise DeviceError(message)
