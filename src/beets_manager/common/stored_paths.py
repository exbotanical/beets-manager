"""Paths as the JSON documents of beets-manager store them, whatever their bytes.

A path whose bytes are UTF-8 is stored as its text, as pydantic stores a ``Path``.
A path that is not UTF-8 holds lone surrogates, which JSON cannot carry, so it is
stored as ``{"bytes": "<hex>"}``, the hex of its bytes, and read back as the same
path.
"""

import os
from pathlib import Path
from typing import Annotated

from pydantic import BeforeValidator, PlainSerializer

BYTES_KEY = "bytes"


def stored_form(path: Path) -> str | dict[str, str]:
    raw = os.fsencode(path)
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return {BYTES_KEY: raw.hex()}


def read_form(value: object) -> object:
    """Return the path text that a ``{"bytes": "<hex>"}`` value stores, else ``value``.

    The text holds a lone surrogate for each byte that is not UTF-8, as
    ``os.fsdecode`` gives it.
    """
    match value:
        case {"bytes": str(text)}:
            return os.fsdecode(bytes.fromhex(text))
        case _:
            return value


type StoredPath = Annotated[
    Path, BeforeValidator(read_form), PlainSerializer(stored_form, when_used="json")
]
