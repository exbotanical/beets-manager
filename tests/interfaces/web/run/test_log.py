import os

from beets_manager.interfaces.web.run.log import RunLog


def test_a_line_that_is_not_utf_8_reads_as_cp1252() -> None:
    log = RunLog()
    _ = log.write(os.fsdecode(b"caf\xe9\n"))
    assert log.lines_since(0) == (1, ["café"])
