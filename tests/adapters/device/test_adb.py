import shlex
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING

import pytest
from music_manager_runtime.testing import RecordedRunner, Recording

from beets_manager.adapters.device.adb import (
    REMOVE_BATCH_CHARACTERS,
    AdbDevice,
    ServiceControl,
    attached_device,
)
from beets_manager.adapters.device.listing import FileState, Listing
from beets_manager.common.errors import DeviceError
from tests.fakes import PipedRunner

if TYPE_CHECKING:
    from collections.abc import Callable

ADB = "/usr/bin/adb"
MODEL = "FiiO_M21"
ROOT = PurePosixPath("/storage/external_sd/Music")
M21_LINE = (
    b"?   device usb:2-1 product:bengal_515 model:FiiO_M21 device:bengal_515"
    b" transport_id:7\n"
)
HEADER = b"List of devices attached\n"


def _devices(stdout: bytes, returncode: int = 0) -> RecordedRunner:
    return RecordedRunner(
        [((ADB, "devices", "-l"), Recording(returncode=returncode, stdout=stdout))]
    )


@pytest.mark.parametrize(
    ("stdout", "expected"),
    [
        (HEADER + M21_LINE + b"\n", "7"),
        (
            HEADER + b"emulator-5554  device product:sdk model:Pixel transport_id:3\n",
            None,
        ),
        (HEADER + b"\n", None),
    ],
    ids=["attached", "another model", "none"],
)
def test_attached_device(stdout: bytes, expected: str | None) -> None:
    device = attached_device(_devices(stdout), ADB, MODEL)
    assert (None if device is None else device.transport) == expected


@pytest.mark.parametrize(
    "runner",
    [
        _devices(HEADER + b"?  unauthorized usb:2-1 model:FiiO_M21 transport_id:7\n"),
        _devices(b"", returncode=1),
    ],
    ids=["unauthorized", "adb fails"],
)
def test_attached_device_fails(runner: RecordedRunner) -> None:
    with pytest.raises(DeviceError):
        _ = attached_device(runner, ADB, MODEL)


def test_listing_parses_the_files_and_folders_below_the_root() -> None:
    runner = RecordedRunner(
        [
            (
                (ADB, "-t", "7", "shell", "find * -type f -printf *"),
                Recording(stdout=b"3\t10.5\tA/x.flac\0"),
            ),
            (
                (ADB, "-t", "7", "shell", "find * -mindepth 1 -type d *"),
                Recording(stdout=b"A\0"),
            ),
        ]
    )
    assert AdbDevice(runner, ADB, "7").listing(ROOT) == Listing(
        {PurePosixPath("A/x.flac"): FileState(3, 10.5)}, frozenset({PurePosixPath("A")})
    )


@pytest.mark.parametrize(("returncode", "expected"), [(0, True), (1, False)])
def test_running(*, returncode: int, expected: bool) -> None:
    runner = RecordedRunner(
        [((ADB, "shell", "pidof *"), Recording(returncode=returncode))]
    )
    assert AdbDevice(runner, ADB, "7").running("libsyncthingnative.so") is expected


def test_remove_files_passes_every_path_once_in_batches_within_the_limit() -> None:
    runner = PipedRunner([((ADB, "shell", "rm -f -- *"), Recording())])
    paths = [
        ROOT / f"Artist {index:04d}" / ("x" * 200 + ".flac") for index in range(400)
    ]
    AdbDevice(runner, ADB, "7").remove_files(paths)
    commands = [argv[-1] for argv, _ in runner.commands]
    removed = [word for command in commands for word in shlex.split(command)[3:]]
    assert removed == [str(path) for path in paths]
    assert len(commands) > 1
    assert all(len(command) <= REMOVE_BATCH_CHARACTERS + 100 for command in commands)


def _push(device: AdbDevice) -> None:
    device.push(Path("a.flac"), ROOT / "a.flac")


def _remove_folders(device: AdbDevice) -> None:
    device.remove_folders([ROOT / "A"])


def _broadcast(device: AdbDevice) -> None:
    device.broadcast("org.example", ServiceControl.STOP)


def _listing(device: AdbDevice) -> Listing:
    return device.listing(ROOT)


@pytest.mark.parametrize(
    "call",
    [_push, _remove_folders, _broadcast, _listing],
    ids=["push", "remove folders", "broadcast", "listing"],
)
def test_a_failing_adb_command_raises(call: Callable[[AdbDevice], object]) -> None:
    runner = RecordedRunner(
        [((ADB,), Recording(returncode=1, stderr=b"error: closed"))]
    )
    with pytest.raises(DeviceError):
        _ = call(AdbDevice(runner, ADB, "7"))
