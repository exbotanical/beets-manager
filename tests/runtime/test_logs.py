import logging
from collections.abc import Callable
from io import StringIO
from pathlib import Path

import pytest
from rich.console import Console

from beets_manager.runtime.logs import REDACTED, LoggingSession, RedactingFilter
from beets_manager.runtime.progress import RichProgress
from tests.settings import isolated_settings
from tests.terminal import Screen

SENTINEL = "sentinel-user-token-5f1c"

type Emit = Callable[[logging.Logger], None]


def _log_and_read(tmp_path: Path, emit: Emit) -> str:
    log_file = tmp_path / "log/beets-manager.log"
    settings = isolated_settings(tmp_path).logging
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


def _outage() -> None:
    logging.getLogger("urllib3.connectionpool").warning(
        "Retrying (total=4) after a refused connection: /ws/2/release/%s", SENTINEL
    )
    try:
        _fail()
    except ValueError:
        logging.getLogger("beets.musicbrainz").exception("lookup failed")


def _outage_during_a_phase(tmp_path: Path, *, echo: bool) -> tuple[list[str], str]:
    log_file = tmp_path / "log/beets-manager.log"
    stream = StringIO()
    console = Console(file=stream, force_terminal=True, width=120)
    progress = RichProgress(console, prefix="app", verbose=False)
    settings = isolated_settings(tmp_path).logging
    redactor = RedactingFilter([SENTINEL])

    def notice(line: str) -> None:
        console.out(f"app: {line}")

    with LoggingSession(settings, log_file, redactor, notice if echo else None):
        progress.begin("looking up releases", 1, 10, unit="folders")
        progress.started(Path("/downloads/a"))
        _outage()
        progress.end()
    return Screen(stream.getvalue()).lines(), log_file.read_text()


def test_records_during_a_phase_reach_only_the_log_file(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    screen, text = _outage_during_a_phase(tmp_path, echo=False)
    stderr = capfd.readouterr().err
    logged = ("Retrying" in text, "Traceback" in text)
    assert (screen, stderr, logged) == ([], "", (True, True))


def test_echo_gives_each_record_one_line_without_its_traceback(
    tmp_path: Path,
) -> None:
    screen, _ = _outage_during_a_phase(tmp_path, echo=True)
    log_file = tmp_path / "log/beets-manager.log"
    assert screen == [
        (
            "app: warning from urllib3.connectionpool: Retrying (total=4) after a"
            f" refused connection: /ws/2/release/{REDACTED}"
        ),
        f"app: error from beets.musicbrainz: lookup failed; the rest is in {log_file}",
    ]
