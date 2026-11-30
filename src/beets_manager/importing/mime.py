from functools import cache
from typing import TYPE_CHECKING

from music_manager_runtime.processes import ToolSet, capture

from beets_manager.errors import ToolError
from beets_manager.tools import Tool

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from music_manager_runtime.processes import CommandRunner


def mime_type_reader(
    runner: CommandRunner, search_path: str | None = None
) -> Callable[[Path], str]:
    """Return a reader of each file's MIME type, as soulseek_import judged images.

    It runs ``file --mime-type``, which it looks up on the first read.
    """

    @cache
    def file_tool() -> str:
        return (
            ToolSet[Tool].resolve([Tool.FILE], search_path=search_path).path(Tool.FILE)
        )

    @cache
    def mime_type(path: Path) -> str:
        argv = [file_tool(), "--brief", "--mime-type", "--", str(path)]
        completed = capture(runner, argv)
        if completed.returncode != 0:
            message = f"file --mime-type failed on {path}"
            raise ToolError(message)
        return completed.stdout.decode(errors="replace").strip()

    return mime_type
