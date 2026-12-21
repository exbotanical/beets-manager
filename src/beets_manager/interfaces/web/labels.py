import os
from dataclasses import dataclass
from typing import TYPE_CHECKING

from beets_manager.common.text import raw_text, readable
from beets_manager.core.plan.store import path_key

if TYPE_CHECKING:
    from pathlib import Path, PurePath


# The pattern of the ID by which the web app names a release folder.
RELEASE_ID = r"^[0-9a-f]{64}$"


@dataclass(frozen=True, slots=True)
class NameLabel:
    """A name as text, and its bytes, each non-ASCII byte escaped, if not UTF-8."""

    text: str
    not_utf8: bool
    raw: str | None


def text_label(text: str) -> str:
    """Return ``text``, which may contain paths, as ``readable`` reads its bytes."""
    return readable(os.fsencode(text))


def name_label(path: PurePath) -> NameLabel:
    raw = os.fsencode(path.name)
    try:
        return NameLabel(raw.decode("utf-8"), not_utf8=False, raw=None)
    except UnicodeDecodeError:
        return NameLabel(readable(raw), not_utf8=True, raw=raw_text(raw))


def release_key(path: Path) -> str:
    """Return the ID by which the web app names the release folder ``path``."""
    return path_key(path)
