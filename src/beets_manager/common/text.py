import os
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import PurePath

# Each byte that surrogateescape decodes to a lone surrogate, and its cp1252
# character; the five bytes that cp1252 leaves undefined become U+FFFD.
_CP1252 = {
    0xDC00 + byte: bytes([byte]).decode("cp1252", errors="replace")
    for byte in range(0x80, 0x100)
}


def plural(count: int, noun: str, nouns: str | None = None) -> str:
    return f"{count} {noun}" if count == 1 else f"{count} {nouns or noun + 's'}"


def readable(raw: bytes) -> str:
    """Return ``raw`` as UTF-8 text, each byte that is not UTF-8 read as cp1252."""
    return raw.decode("utf-8", errors="surrogateescape").translate(_CP1252)


def label(path: PurePath) -> str:
    """Return ``path`` as text that ``readable`` reads from its bytes.

    A path whose bytes are UTF-8 is its own text.
    """
    return readable(os.fsencode(path))


def raw_text(raw: bytes) -> str:
    r"""Return ``raw`` as ASCII text, each other byte as a ``\x`` escape."""
    return raw.decode("ascii", "backslashreplace")
