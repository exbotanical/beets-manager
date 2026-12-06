from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path


def file_extension(path: Path) -> str:
    # The text after the last dot of a name that contains one, so that ".hidden"
    # has the extension "hidden".
    name = path.name
    return name.rpartition(".")[2].lower() if "." in name else ""
