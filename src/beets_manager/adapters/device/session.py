import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

from music_manager_runtime.errors import AbortedError

from beets_manager.adapters.device.adb import SYNCTHING_PROCESS, ServiceControl
from beets_manager.adapters.device.listing import local_listing
from beets_manager.adapters.device.mirror import plan_mirror
from beets_manager.common.errors import DeviceError

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path, PurePosixPath

    from beets_manager.adapters.device.listing import Listing
    from beets_manager.adapters.device.mirror import MirrorPlan
    from beets_manager.adapters.device.syncthing import FolderCompletion
    from beets_manager.core.config.model import DeviceSettings

# Syncthing-Fork stops Syncthing within seconds of a STOP broadcast; one that
# keeps running ignores broadcasts.
STOP_TIMEOUT_SECONDS = 30.0
POLL_SECONDS = 2.0
# The mirror copies the differing files at most this many times before the
# device must equal the share.
MIRROR_ATTEMPTS = 2
BROADCAST_SETTING = "Settings > Behaviour > Service Control by Broadcast"


class DeviceClient(Protocol):
    def listing(self, root: PurePosixPath) -> Listing: ...

    def push(self, local: Path, remote: PurePosixPath) -> None: ...

    def remove_files(self, paths: Sequence[PurePosixPath]) -> None: ...

    def remove_folders(self, paths: Sequence[PurePosixPath]) -> None: ...

    def broadcast(self, package: str, control: ServiceControl) -> None: ...

    def running(self, process: str) -> bool: ...


class SyncthingClient(Protocol):
    def scan(self, folder: str) -> None: ...

    def completion(self, folder: str, device: str) -> FolderCompletion: ...


@dataclass(frozen=True, slots=True)
class DeviceReport:
    copied: int
    removed: int


@dataclass(frozen=True, slots=True)
class DeviceSync:
    """Makes a device's folder equal a share root, in step with its Syncthing.

    The run scans the root in this computer's Syncthing, stops Syncthing on the
    device, makes the device's folder equal the root, and lets Syncthing on the
    device run again. It returns when this computer's Syncthing reports that the
    device has every file and deletion of the folder, so the device holds no
    local change that a later change of the root could turn into a conflict
    copy. A run that fails or is stopped after the stop leaves Syncthing on the
    device stopped.
    """

    settings: DeviceSettings
    root: Path
    device: DeviceClient
    syncthing: SyncthingClient
    emit: Callable[[str], None]
    notify: Callable[[str], None]
    stop_if_draining: Callable[[], None]
    sleep: Callable[[float], None] = time.sleep
    clock: Callable[[], float] = time.monotonic

    def preview(self) -> MirrorPlan:
        """Print the changes that would make the device's folder equal the root."""
        plan = self._plan()
        for line in _describe(plan):
            self.emit(line)
        return plan

    def run(self) -> DeviceReport:
        self.syncthing.scan(self.settings.syncthing_folder)
        self._stop()
        report = self._mirror()
        self.device.broadcast(self.settings.syncthing_package, ServiceControl.FOLLOW)
        try:
            self._confirm()
        except AbortedError:
            self.device.broadcast(self.settings.syncthing_package, ServiceControl.STOP)
            raise
        return report

    def _stop(self) -> None:
        self.device.broadcast(self.settings.syncthing_package, ServiceControl.STOP)
        deadline = self.clock() + STOP_TIMEOUT_SECONDS
        while self.device.running(SYNCTHING_PROCESS):
            if self.clock() >= deadline:
                message = (
                    f"Syncthing on the {self.settings.model} kept running after the"
                    f" STOP broadcast; turn on {BROADCAST_SETTING} in Syncthing-Fork"
                )
                raise DeviceError(message)
            self.sleep(POLL_SECONDS)

    def _mirror(self) -> DeviceReport:
        copied: set[PurePosixPath] = set()
        removed: set[PurePosixPath] = set()
        for _ in range(MIRROR_ATTEMPTS):
            plan = self._plan()
            if plan.empty:
                return DeviceReport(len(copied), len(removed))
            self._apply(plan)
            copied.update(plan.copies)
            removed.update(plan.deletions, plan.folders)
        if not (plan := self._plan()).empty:
            differing = len(plan.deletions) + len(plan.folders) + len(plan.copies)
            message = (
                f"the {self.settings.model} still differs from the share in"
                f" {differing} paths after {MIRROR_ATTEMPTS} copies, such as"
                f" {_first(plan)}; Syncthing on it stays stopped"
            )
            raise DeviceError(message)
        return DeviceReport(len(copied), len(removed))

    def _apply(self, plan: MirrorPlan) -> None:
        target = self.settings.path
        self.device.remove_files([target / name for name in plan.deletions])
        self.device.remove_folders([target / name for name in plan.folders])
        for line in _describe_removals(plan):
            self.emit(line)
        for name in plan.copies:
            self.stop_if_draining()
            self.device.push(self.root / name, target / name)
            self.emit(f"device + {name}")

    def _confirm(self) -> None:
        folder = self.settings.syncthing_folder
        last: FolderCompletion | None = None
        while not (
            state := self.syncthing.completion(folder, self.settings.syncthing_device)
        ).complete:
            if state != last:
                message = (
                    f"waiting for Syncthing on the {self.settings.model} to confirm the"
                    f" copy: {state.completion:.1f}%, {state.need_items} files and"
                    f" {state.need_deletes} deletions to go"
                )
                self.notify(message)
                last = state
            self.stop_if_draining()
            self.sleep(POLL_SECONDS)

    def _plan(self) -> MirrorPlan:
        return plan_mirror(
            local_listing(self.root), self.device.listing(self.settings.path)
        )


def _describe(plan: MirrorPlan) -> list[str]:
    return [*_describe_removals(plan), *(f"device + {name}" for name in plan.copies)]


def _describe_removals(plan: MirrorPlan) -> list[str]:
    return [
        *(f"device - {name}" for name in plan.deletions),
        *(f"device - {name}/" for name in plan.folders),
    ]


def _first(plan: MirrorPlan) -> PurePosixPath:
    return (*plan.deletions, *plan.folders, *plan.copies)[0]
