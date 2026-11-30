import logging
from collections.abc import Callable
from typing import TYPE_CHECKING

import pytest

from beets_manager.config.loader import load_settings
from beets_manager.runtime.logs import REDACTED, LoggingSession, RedactingFilter

if TYPE_CHECKING:
    from pathlib import Path

SENTINEL = "sentinel-user-token-5f1c"

type Emit = Callable[[logging.Logger], None]


def _log_and_read(tmp_path: Path, emit: Emit) -> str:
    log_file = tmp_path / "log/beets-manager.log"
    settings = load_settings(None).logging
    with LoggingSession(settings, log_file, RedactingFilter([SENTINEL])):
        emit(logging.getLogger("beets.test"))
    return log_file.read_text()


def _as_argument(logger: logging.Logger) -> None:
    logger.warning("token %s rejected", SENTINEL)


def _in_message(logger: logging.Logger) -> None:
    message = f"token {SENTINEL} rejected"
    logger.warning(message)


def _fail() -> None:
    raise ValueError(SENTINEL)


def _in_exception(logger: logging.Logger) -> None:
    try:
        _fail()
    except ValueError:
        logger.exception("lookup failed")


@pytest.mark.parametrize("emit", [_as_argument, _in_message, _in_exception])
def test_secrets_never_reach_the_log_file(tmp_path: Path, emit: Emit) -> None:
    text = _log_and_read(tmp_path, emit)
    assert (SENTINEL in text, REDACTED in text) == (False, True)


def _debug_and_info(logger: logging.Logger) -> None:
    logger.debug("debug line")
    logger.info("info line")


def test_records_below_the_configured_level_are_dropped(tmp_path: Path) -> None:
    text = _log_and_read(tmp_path, _debug_and_info)
    assert ("debug line" in text, "info line" in text) == (False, True)
