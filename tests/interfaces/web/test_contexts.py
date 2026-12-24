import threading
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import pytest
from music_manager_runtime.progress import ProgressState
from music_manager_runtime.signals import ShutdownController
from rich.text import Text

from beets_manager.common.errors import NoAnswerError
from beets_manager.interfaces.web.contexts import live_contexts
from beets_manager.interfaces.web.queue.io import ContextIO
from beets_manager.interfaces.web.queue.log import QueueLog
from beets_manager.workflows.codes import ExitCode
from tests.interfaces.cli.harness import Harness

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from beets_manager.interfaces.web.queue.io import ContextFactory
    from beets_manager.workflows.context import AppContext


def _live(harness: Harness, use: Callable[[ContextFactory], object]) -> None:
    def command(ctx: AppContext) -> ExitCode:
        _ = use(live_contexts(ctx))
        return ExitCode.OK

    _ = harness.run(command)


STARTED = datetime(2026, 12, 24, 9, 30, tzinfo=UTC)


def _io(harness: Harness) -> ContextIO:
    return ContextIO(
        harness.settings,
        ShutdownController(lambda _: None),
        QueueLog(),
        ProgressState(),
        STARTED,
        threading.BoundedSemaphore(1),
    )


def test_a_job_s_context_prints_to_the_log_and_reports_to_its_progress(
    tmp_path: Path,
) -> None:
    harness = Harness(tmp_path, quiet=True)
    io = _io(harness)
    seen: list[object] = []

    def use(contexts: ContextFactory) -> None:
        with contexts(io) as context:
            context.emit("PASS one")
            context.warn("stopping")
            context.progress().begin("checking", 2, 10)
            seen.extend(
                [context.dirs, context.config_file, context.started, context.file_slots]
            )

    _live(harness, use)
    assert (
        io.log.lines_since(0),
        io.progress.snapshot().phase,
        seen,
        harness.output_lines(),
    ) == (
        (2, ["PASS one", "beets-manager: stopping"]),
        "checking",
        [harness.dirs, harness.config_file, STARTED, io.file_slots],
        [],
    )


def test_a_job_s_context_answers_no_question(tmp_path: Path) -> None:
    harness = Harness(tmp_path)
    io = _io(harness)

    def use(contexts: ContextFactory) -> None:
        with contexts(io) as context:
            _ = context.prompter().ask("replace it? [y/N]")

    with pytest.raises(NoAnswerError):
        _live(harness, use)


def test_the_log_is_plain_text_when_the_environment_forces_colour(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FORCE_COLOR", "1")
    harness = Harness(tmp_path)
    io = _io(harness)

    def use(contexts: ContextFactory) -> None:
        with contexts(io) as context:
            context.output.print(Text("FAIL", style="bold red"))

    _live(harness, use)
    assert io.log.lines_since(0) == (1, ["FAIL"])
