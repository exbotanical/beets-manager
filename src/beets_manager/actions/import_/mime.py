from functools import cache
from typing import TYPE_CHECKING

from music_manager_runtime.dependencies import ensure_programs
from music_manager_runtime.processes import capture

from beets_manager.common.errors import ToolError
from beets_manager.common.tools import Tool, programs

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from music_manager_runtime.processes import CommandRunner


def mime_type_reader(
    runner: CommandRunner, search_path: str | None = None
) -> Callable[[Path], str]:
    """Return a reader of each file's MIME type, by which an import judges images.

    It runs ``file --mime-type``, which it looks up and checks on the first read.
    """

    @cache
    def file_tool() -> str:
        tools = ensure_programs(programs([Tool.FILE]), runner, search_path)
        return tools.path(Tool.FILE)

    @cache
    def mime_type(path: Path) -> str:
        argv = [file_tool(), "--brief", "--mime-type", "--", str(path)]
        completed = capture(runner, argv)
        if completed.returncode != 0:
            message = f"file --mime-type failed on {path}"
            raise ToolError(message)
        return completed.stdout.decode(errors="replace").strip()

    return mime_type
