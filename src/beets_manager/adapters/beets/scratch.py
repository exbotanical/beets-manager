import sqlite3
from contextlib import closing
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path


def copy_library(live: Path, scratch: Path) -> None:
    """Copy the live database into ``scratch`` through SQLite's online backup.

    The live database is opened read-only, so a concurrent writer is never blocked
    for longer than one page step.
    """
    with (
        closing(sqlite3.connect(f"{live.as_uri()}?mode=ro", uri=True)) as source,
        closing(sqlite3.connect(scratch)) as target,
    ):
        source.backup(target)
