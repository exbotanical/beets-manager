import shlex
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

from music_manager_runtime.processes import capture

from beets_manager.adapters.device.listing import (
    FIND_FORMAT,
    Listing,
    parse_files,
    parse_folders,
)
from beets_manager.common.errors import DeviceError

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence
    from pathlib import Path, PurePosixPath

    from music_manager_runtime.processes import CommandRunner, CompletedCommand

# Syncthing-Fork runs Syncthing in a process of this name.
SYNCTHING_PROCESS = "libsyncthingnative.so"
# The receiver of Syncthing-Fork's service control broadcasts, which Android
# delivers only when the broadcast names it.
SYNCTHING_RECEIVER = "com.nutomic.syncthingandroid.receiver.AppConfigReceiver"
# The longest list of paths that one adb shell command removes.
REMOVE_BATCH_CHARACTERS = 32_768
ATTACHED_STATE = "device"
# A device line starts with the serial and the state.
DEVICE_LINE_WORDS = 2
STDERR_TAIL_CHARACTERS = 500


class ServiceControl(StrEnum):
    """The service control broadcasts of Syncthing-Fork.

    STOP keeps Syncthing stopped until another broadcast; FOLLOW lets it run when
    its run conditions are met.
    """

    STOP = "STOP"
    FOLLOW = "FOLLOW"


@dataclass(frozen=True, slots=True)
class AdbDevice:
    """One attached device, which adb addresses by its transport ID."""

    runner: CommandRunner
    adb: str
    transport: str

    def listing(self, root: PurePosixPath) -> Listing:
        """Return the files and folders below ``root`` on the device."""
        quoted = shlex.quote(str(root))
        files = self._shell(
            f"find {quoted} -type f -printf {shlex.quote(FIND_FORMAT)}", "listing"
        )
        folders = self._shell(
            f"find {quoted} -mindepth 1 -type d -printf '%P\\0'", "listing"
        )
        return Listing(parse_files(files.stdout), parse_folders(folders.stdout))

    def push(self, local: Path, remote: PurePosixPath) -> None:
        """Copy ``local`` to ``remote``; adb keeps its modification time."""
        _ = self._check(self._adb("push", str(local), str(remote)), f"copying {remote}")

    def remove_files(self, paths: Sequence[PurePosixPath]) -> None:
        for batch in _batches(paths):
            _ = self._shell(f"rm -f -- {batch}", "removing files")

    def remove_folders(self, paths: Sequence[PurePosixPath]) -> None:
        """Remove the empty folders ``paths``, in their order."""
        for batch in _batches(paths):
            _ = self._shell(f"rmdir -- {batch}", "removing folders")

    def broadcast(self, package: str, control: ServiceControl) -> None:
        action = shlex.quote(f"{package}.action.{control}")
        component = shlex.quote(f"{package}/{SYNCTHING_RECEIVER}")
        _ = self._shell(
            f"am broadcast -a {action} -n {component}", f"sending {control}"
        )

    def running(self, process: str) -> bool:
        result = self._adb("shell", f"pidof {shlex.quote(process)}")
        return result.returncode == 0

    def _shell(self, command: str, what: str) -> CompletedCommand:
        return self._check(self._adb("shell", command), what)

    def _adb(self, *arguments: str) -> CompletedCommand:
        return capture(self.runner, (self.adb, "-t", self.transport, *arguments))

    @staticmethod
    def _check(result: CompletedCommand, what: str) -> CompletedCommand:
        if result.returncode != 0:
            stderr = result.stderr.decode(errors="replace").strip()
            message = f"adb: {what} failed: {stderr[-STDERR_TAIL_CHARACTERS:]}"
            raise DeviceError(message)
        return result


def attached_device(runner: CommandRunner, adb: str, model: str) -> AdbDevice | None:
    """Return the attached device of ``model``, or None when none is attached.

    A device of ``model`` that adb lists in another state, such as unauthorized,
    fails, because only the device's screen can authorize USB debugging.
    """
    result = capture(runner, (adb, "devices", "-l"))
    if result.returncode != 0:
        stderr = result.stderr.decode(errors="replace").strip()
        message = f"adb: listing the devices failed: {stderr[-STDERR_TAIL_CHARACTERS:]}"
        raise DeviceError(message)
    for state, fields in _devices(result.stdout.decode(errors="replace")):
        if fields.get("model") != model:
            continue
        if state != ATTACHED_STATE or "transport_id" not in fields:
            message = (
                f"adb lists the {model} as {state}; unlock it and allow USB"
                " debugging from this computer"
            )
            raise DeviceError(message)
        return AdbDevice(runner, adb, fields["transport_id"])
    return None


def _devices(text: str) -> Iterator[tuple[str, dict[str, str]]]:
    """Yield the state and the key:value fields of each device that adb lists."""
    for line in text.splitlines()[1:]:
        words = line.split()
        if len(words) < DEVICE_LINE_WORDS:
            continue
        fields = dict(word.split(":", 1) for word in words[2:] if ":" in word)
        yield words[1], fields


def _batches(paths: Sequence[PurePosixPath]) -> Iterator[str]:
    """Yield the quoted ``paths`` as space-separated batches, in their order."""
    batch: list[str] = []
    length = 0
    for path in paths:
        quoted = shlex.quote(str(path))
        if batch and length + len(quoted) > REMOVE_BATCH_CHARACTERS:
            yield " ".join(batch)
            batch, length = [], 0
        batch.append(quoted)
        length += len(quoted) + 1
    if batch:
        yield " ".join(batch)
