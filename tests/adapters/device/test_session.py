import os
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING

import pytest
from music_manager_runtime.errors import AbortedError

from beets_manager.adapters.device.adb import SYNCTHING_PROCESS, ServiceControl
from beets_manager.adapters.device.listing import FileState, Listing, local_listing
from beets_manager.adapters.device.session import DeviceReport, DeviceSync
from beets_manager.adapters.device.syncthing import FolderCompletion
from beets_manager.common.errors import DeviceError
from beets_manager.core.config.model import DeviceSettings

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Sequence

CARD = PurePosixPath("/storage/external_sd/Music")
DONE = FolderCompletion(completion=100, needItems=0, needDeletes=0)
PENDING = FolderCompletion(completion=97.5, needItems=3, needDeletes=1)


@dataclass
class FakeDevice:
    """A device's folder in memory, and Syncthing-Fork's response to broadcasts.

    ``copies_land`` false makes each copy leave the device's file unchanged, as a
    copy that fails silently would. ``obeys`` false makes Syncthing ignore STOP.
    """

    files: dict[PurePosixPath, FileState] = field(
        default_factory=dict[PurePosixPath, FileState]
    )
    folders: set[PurePosixPath] = field(default_factory=set[PurePosixPath])
    syncthing_running: bool = True
    control: ServiceControl | None = None
    copies_land: bool = True
    # The files whose first copy does not land.
    lost_once: set[PurePosixPath] = field(default_factory=set[PurePosixPath])
    obeys: bool = True

    def listing(self, root: PurePosixPath) -> Listing:
        assert root == CARD
        return Listing(dict(self.files), frozenset(self.folders))

    def push(self, local: Path, remote: PurePosixPath) -> None:
        assert not self.syncthing_running
        name = remote.relative_to(CARD)
        if name in self.lost_once:
            self.lost_once.discard(name)
        elif self.copies_land:
            status = local.stat()
            self.files[name] = FileState(status.st_size, float(int(status.st_mtime)))
        self.folders.update(name.parents[:-1])

    def remove_files(self, paths: Sequence[PurePosixPath]) -> None:
        assert not self.syncthing_running
        for path in paths:
            _ = self.files.pop(path.relative_to(CARD), None)

    def remove_folders(self, paths: Sequence[PurePosixPath]) -> None:
        for path in paths:
            name = path.relative_to(CARD)
            assert not any(name in other.parents for other in self.files)
            self.folders.discard(name)

    def broadcast(self, package: str, control: ServiceControl) -> None:
        assert package == "org.example.syncthing"
        self.control = control
        if control is ServiceControl.FOLLOW:
            self.syncthing_running = True
        elif self.obeys:
            self.syncthing_running = False

    def running(self, process: str) -> bool:
        assert process == SYNCTHING_PROCESS
        return self.syncthing_running


@dataclass
class FakeSyncthing:
    """This computer's Syncthing; each completion request takes the next answer."""

    answers: Iterator[FolderCompletion]
    scanned: list[str] = field(default_factory=list[str])

    def scan(self, folder: str) -> None:
        self.scanned.append(folder)

    def completion(self, folder: str, device: str) -> FolderCompletion:
        assert (folder, device) == ("m21", "DEVICE-ID")
        return next(self.answers)


@dataclass
class Clock:
    now: float = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def _settings(tmp_path: Path) -> DeviceSettings:
    return DeviceSettings(
        model="FiiO_M21",
        path=CARD,
        syncthing_folder="m21",
        syncthing_device="DEVICE-ID",
        syncthing_package="org.example.syncthing",
        syncthing_config=tmp_path / "config.xml",
    )


def _share(tmp_path: Path) -> Path:
    root = tmp_path / "share"
    for name, data in (("A/1.flac", b"one"), ("A/2.flac", b"two!"), ("B/3.flac", b"3")):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        _ = path.write_bytes(data)
        os.utime(path, (1_700_000_000.4, 1_700_000_000.4))
    (root / ".stfolder").mkdir()
    return root


def _stale_device() -> FakeDevice:
    """A device with one current file, one stale copy, and leftovers to remove."""
    return FakeDevice(
        files={
            PurePosixPath("A/1.flac"): FileState(3, 1_700_000_000.0),
            PurePosixPath("A/2.flac"): FileState(2, 1_600_000_000.0),
            PurePosixPath(
                "Old/x.sync-conflict-20261215-140147-TB2LLHU.flac"
            ): FileState(9, 1.0),
            PurePosixPath("A/.syncthing.2.flac.tmp"): FileState(1, 1.0),
        },
        folders={PurePosixPath("A"), PurePosixPath("Old")},
    )


def _session(
    tmp_path: Path,
    device: FakeDevice,
    answers: Sequence[FolderCompletion],
    stop_if_draining: Callable[[], None] = lambda: None,
) -> tuple[DeviceSync, FakeSyncthing, list[str]]:
    clock = Clock()
    syncthing = FakeSyncthing(iter(answers))
    lines: list[str] = []
    session = DeviceSync(
        settings=_settings(tmp_path),
        root=_share(tmp_path),
        device=device,
        syncthing=syncthing,
        emit=lines.append,
        notify=lines.append,
        stop_if_draining=stop_if_draining,
        sleep=clock.sleep,
        clock=clock,
    )
    return session, syncthing, lines


def _matches_share(device: FakeDevice, root: Path) -> bool:
    local = local_listing(root)
    return device.files.keys() == local.files.keys() and device.folders == set(
        local.folders
    )


def test_run_makes_the_device_equal_the_share_and_lets_syncthing_run(
    tmp_path: Path,
) -> None:
    device = _stale_device()
    session, syncthing, _ = _session(tmp_path, device, [PENDING, PENDING, DONE])
    report = session.run()
    assert report == DeviceReport(copied=2, removed=3)
    assert _matches_share(device, session.root)
    assert device.control is ServiceControl.FOLLOW
    assert syncthing.scanned == ["m21"]
    assert next(syncthing.answers, None) is None


def test_run_on_a_device_equal_to_the_share_changes_nothing(tmp_path: Path) -> None:
    device = FakeDevice()
    session, _, _ = _session(tmp_path, device, [DONE])
    for name, state in local_listing(session.root).files.items():
        device.files[name] = FileState(state.size, float(int(state.modified)))
    device.folders.update(local_listing(session.root).folders)
    assert session.run() == DeviceReport(copied=0, removed=0)
    assert device.control is ServiceControl.FOLLOW


def test_run_copies_again_the_files_whose_first_copy_did_not_land(
    tmp_path: Path,
) -> None:
    device = FakeDevice(lost_once={PurePosixPath("A/2.flac")})
    session, _, _ = _session(tmp_path, device, [DONE])
    assert session.run() == DeviceReport(copied=3, removed=0)
    assert _matches_share(device, session.root)
    assert device.control is ServiceControl.FOLLOW


@pytest.mark.parametrize(
    "device",
    [FakeDevice(obeys=False), FakeDevice(copies_land=False)],
    ids=["syncthing ignores STOP", "copies do not land"],
)
def test_a_failed_run_leaves_syncthing_on_the_device_stopped(
    tmp_path: Path, device: FakeDevice
) -> None:
    session, _, _ = _session(tmp_path, device, [DONE])
    with pytest.raises(DeviceError):
        _ = session.run()
    assert device.control is ServiceControl.STOP


def test_a_signal_while_waiting_stops_syncthing_on_the_device(tmp_path: Path) -> None:
    device = FakeDevice()

    def signal_once_syncthing_runs() -> None:
        if device.control is ServiceControl.FOLLOW:
            raise AbortedError

    session, _, _ = _session(
        tmp_path, device, [PENDING], stop_if_draining=signal_once_syncthing_runs
    )
    with pytest.raises(AbortedError):
        _ = session.run()
    assert device.control is ServiceControl.STOP
    assert _matches_share(device, session.root)


def test_preview_changes_nothing(tmp_path: Path) -> None:
    device = _stale_device()
    before = dict(device.files)
    session, syncthing, lines = _session(tmp_path, device, [])
    plan = session.preview()
    assert (len(plan.copies), len(plan.deletions), len(plan.folders)) == (2, 2, 1)
    assert len(lines) == 5
    assert device.files == before
    assert device.control is None
    assert syncthing.scanned == []
