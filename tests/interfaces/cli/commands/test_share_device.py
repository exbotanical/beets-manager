from typing import TYPE_CHECKING

import pytest
from music_manager_runtime.testing import Recording

from beets_manager.actions.share.symlinks import SymlinkTree
from beets_manager.common.errors import DeviceError
from beets_manager.interfaces.cli.commands.share import RuleOptions, SyncOptions, add
from beets_manager.workflows.codes import ExitCode
from tests.beets_env import AlbumSpec
from tests.interfaces.cli.harness import Harness

if TYPE_CHECKING:
    from pathlib import Path

    from tests.beets_env import BeetsEnv

TARGET = "m21"
NURSE = RuleOptions(artist="Nurse With Wound")
CARD = "/storage/external_sd/Music"
HEADER = b"List of devices attached\n"
ATTACHED = (
    ("*/adb", "devices", "-l"),
    Recording(stdout=HEADER + b"?  device usb:2-1 model:FiiO_M21 transport_id:4\n"),
)
DETACHED = (("*/adb", "devices", "-l"), Recording(stdout=HEADER + b"\n"))
CARD_FILES = (
    ("*/adb", "-t", "4", "shell", "find * -type f -printf *"),
    Recording(stdout=b"9\t1.0\tOld/x.sync-conflict-1.flac\0"),
)
CARD_FOLDERS = (
    ("*/adb", "-t", "4", "shell", "find * -mindepth 1 -type d *"),
    Recording(stdout=b"Old\0"),
)


def _harness(tmp_path: Path, env: BeetsEnv) -> Harness:
    folder = env.music / "Nurse With Wound" / "Chance"
    folder.mkdir(parents=True)
    _ = env.add_album(AlbumSpec("Nurse With Wound", "Chance", folder))
    config = tmp_path / "syncthing" / "config.xml"
    device = f"share.targets.{TARGET}.device"
    return Harness(
        tmp_path,
        f'beets.config_dir = "{env.root}"',
        f'share.targets.{TARGET}.links = "symlink"',
        f'share.targets.{TARGET}.root = "{tmp_path / "m21"}"',
        f'{device}.model = "FiiO_M21"',
        f'{device}.path = "{CARD}"',
        f'{device}.syncthing_folder = "m21"',
        f'{device}.syncthing_device = "DEVICE-ID"',
        f'{device}.syncthing_package = "com.github.catfriend1.syncthingandroid"',
        f'{device}.syncthing_config = "{config}"',
    )


def test_a_detached_device_leaves_the_links_shared(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    harness = _harness(tmp_path, beets_env)
    code = harness.run(lambda ctx: add(TARGET, rule=NURSE, ctx=ctx), [DETACHED])
    assert code is ExitCode.OK
    assert [str(name) for name in SymlinkTree(tmp_path / "m21").links()] == [
        "Nurse With Wound/Chance"
    ]


def test_a_dry_run_lists_the_device_changes(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    harness = _harness(tmp_path, beets_env)
    config = tmp_path / "syncthing" / "config.xml"
    config.parent.mkdir()
    gui = "<gui><address>127.0.0.1:8384</address><apikey>key</apikey></gui>"
    _ = config.write_text(f"<configuration>{gui}</configuration>")
    code = harness.run(
        lambda ctx: add(TARGET, rule=NURSE, options=SyncOptions(dry_run=True), ctx=ctx),
        [ATTACHED, CARD_FILES, CARD_FOLDERS],
    )
    assert code is ExitCode.OK
    assert harness.output_lines()[-2:] == [
        "device - Old/x.sync-conflict-1.flac",
        "device - Old/",
    ]


def test_an_attached_device_without_the_syncthing_configuration_fails(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    harness = _harness(tmp_path, beets_env)
    with pytest.raises(DeviceError):
        _ = harness.run(lambda ctx: add(TARGET, rule=NURSE, ctx=ctx), [ATTACHED])
