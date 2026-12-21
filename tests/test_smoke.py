import io
import os
import sys

import pytest

from beets_manager.interfaces.cli.main import main, write_raw_names


def test_help_exits_zero() -> None:
    with pytest.raises(SystemExit) as raised:
        main(["--help"])
    assert raised.value.code == 0


def test_a_name_that_is_not_utf_8_is_written_as_its_bytes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    buffer = io.BytesIO()
    stream = io.TextIOWrapper(buffer, encoding="utf-8", write_through=True)
    monkeypatch.setattr(sys, "stdout", stream)
    write_raw_names()
    _ = sys.stdout.write(os.fsdecode(b"caf\xe9\n"))
    assert buffer.getvalue() == b"caf\xe9\n"
