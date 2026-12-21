from typing import TYPE_CHECKING

from music_manager_runtime.processes import capture
from music_manager_runtime.testing import RecordedRunner

from tests.interfaces.cli.albums import PNG, AlbumFolder, release

if TYPE_CHECKING:
    from pathlib import Path

DRUMMING = release("rel-drumming", "Steve Reich", "Drumming", ["Part I"])


def test_a_folder_s_mime_types_answer_only_for_its_own_files(tmp_path: Path) -> None:
    one = AlbumFolder(tmp_path / "one", DRUMMING, images={"back.png": PNG})
    two = AlbumFolder(tmp_path / "two", DRUMMING)
    runner = RecordedRunner([*two.write(), *one.write()])
    argv = [
        "/usr/bin/file",
        "--brief",
        "--mime-type",
        "--",
        str(one.folder / "back.png"),
    ]
    assert capture(runner, argv).stdout == b"image/png\n"
