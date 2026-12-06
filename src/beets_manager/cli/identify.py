from enum import Enum, auto
from typing import TYPE_CHECKING

from music_manager_runtime.errors import UsageError

from beets_manager.cli import render
from beets_manager.cli.codes import ExitCode, stopped_code
from beets_manager.cli.editor import ensure_terminal
from beets_manager.cli.selection import select_folders
from beets_manager.errors import NoAnswerError
from beets_manager.importing.unmatched import UnmatchedStore

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path

    from beets_manager.cli.context import AppContext
    from beets_manager.importing.questions import Prompter
    from beets_manager.importing.unmatched import UnmatchedFolder

UNMATCHED = "unmatched record"
NO_UNMATCHED = (
    "no saved unmatched records; run beets-manager import on the folders first"
)
IDENTIFY_PROMPT = "MusicBrainz or Discogs release ID (Enter skips, q quits): "
QUIT = "q"
DRAIN_NOTICE = "stopping after the folder in progress; at a prompt, press Enter"

# Proposes one folder with the release that the ID names, as import FOLDER --id ID.
type ProposeOne = Callable[[Path, str], ExitCode]


class _Outcome(Enum):
    PLANNED = auto()
    SKIPPED = auto()
    QUIT = auto()


def identify_folders(
    ctx: AppContext, paths: Sequence[Path], propose: ProposeOne
) -> ExitCode:
    """Ask for the release of each recorded unmatched folder that ``paths`` select."""
    store = UnmatchedStore(ctx.dirs.unmatched)
    folders = sorted(select_folders(ctx, paths, store, UNMATCHED, dry_run=False))
    if not folders:
        raise UsageError(NO_UNMATCHED)
    ensure_terminal(ctx.stdin)
    ctx.shutdown.drain_notice = DRAIN_NOTICE
    prompter = ctx.prompter()
    outcomes: list[_Outcome] = []
    for folder in folders:
        outcome = _identify(ctx, prompter, store.load(folder), propose)
        if outcome is _Outcome.QUIT:
            break
        outcomes.append(outcome)
    unmatched = sum(store.path(folder).is_file() for folder in folders)
    summary = render.identify_summary(
        planned=outcomes.count(_Outcome.PLANNED),
        skipped=outcomes.count(_Outcome.SKIPPED),
        unmatched=unmatched,
    )
    ctx.notify(summary)
    signal_code = stopped_code(ctx.shutdown)
    return ExitCode.OK if signal_code is None else signal_code


def _identify(
    ctx: AppContext, prompter: Prompter, record: UnmatchedFolder, propose: ProposeOne
) -> _Outcome:
    """Propose the folder with each ID given until one passes, Enter, or q."""
    for line in render.unmatched_folder(record):
        ctx.emit(line)
    while not ctx.shutdown.draining:
        try:
            answer = prompter.ask(IDENTIFY_PROMPT).strip()
        except NoAnswerError:
            return _Outcome.QUIT
        if ctx.shutdown.draining or answer.lower() == QUIT:
            return _Outcome.QUIT
        if not answer:
            return _Outcome.SKIPPED
        if propose(record.folder, answer) is ExitCode.OK:
            return _Outcome.PLANNED
    return _Outcome.QUIT
