import tempfile
from pathlib import Path
from typing import Annotated

from cyclopts import App, Parameter

from beets_manager.checks.suite import CheckSuite
from beets_manager.cli import render
from beets_manager.cli.context import AppContext
from beets_manager.cli.engines import check_engine
from beets_manager.cli.library import scratch_library
from beets_manager.importing.plan import PlanStore
from beets_manager.importing.propose import (
    FolderProposal,
    ProposeService,
    resolve_folders,
)
from beets_manager.runtime.errors import ExitCode, UsageError
from beets_manager.runtime.fs import PathPatterns

app = App(name="import")


@app.default
def propose(
    paths: list[Path] | None = None,
    /,
    *,
    release_id: Annotated[str | None, Parameter(name=["--id", "-i"])] = None,
    skip: Annotated[
        tuple[str, ...], Parameter(name=["--skip", "-s"], negative=())
    ] = (),
    ctx: Annotated[AppContext, Parameter(parse=False)],
) -> ExitCode:
    """Check and match each folder, print how it would be imported, and save a plan.

    Parameters
    ----------
    paths
        Album folders; without any, each folder in paths.downloads.
    release_id
        Match the one folder only against this MusicBrainz or Discogs release, at
        any similarity.
    skip
        Do not check files whose absolute path matches this glob; repeatable.
    ctx
        The services of this invocation.

    """
    folders = resolve_folders(paths or [], ctx.settings.paths)
    if release_id is not None and len(folders) != 1:
        message = "--id takes exactly one folder"
        raise UsageError(message)
    checker = check_engine(ctx, CheckSuite.from_settings(ctx.settings.check))
    files = checker.scan(folders, PathPatterns(()))
    ctx.notify(render.propose_start(folders, files))
    with tempfile.TemporaryDirectory(prefix="beets-manager-") as scratch_dir:
        library, matcher = scratch_library(ctx, Path(scratch_dir))
        service = ProposeService(
            library=library,
            matcher=matcher,
            plans=PlanStore(ctx.dirs.plans),
            progress=ctx.progress(),
            shutdown=ctx.shutdown,
            audio_extensions=ctx.settings.check.audio_extensions,
        )
        patterns = PathPatterns(skip)
        checked = [scanned for scanned in files if not patterns.matches(scanned.path)]
        ctx.notify(render.check_start(checked, checker.workers))
        check = checker.check(checked)
        for line in render.check_findings(check.findings):
            ctx.emit(line)
        ctx.notify(render.check_summary(check))
        proposals: list[FolderProposal] = []
        for proposal in service.propose(folders, files, check, release_id):
            proposals.append(proposal)
            for line in render.proposal(proposal):
                ctx.emit(line)
    failed = [proposal.folder for proposal in proposals if proposal.plan is None]
    ctx.notify(render.propose_summary(len(folders), len(proposals), failed))
    for folder in failed:
        ctx.notify_detail(f"  {folder}")
    if (signal_code := ctx.shutdown.exit_code()) is not None:
        return signal_code
    return ExitCode.FAILURE if failed else ExitCode.OK
