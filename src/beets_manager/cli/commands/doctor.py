import time
from functools import partial
from typing import Annotated

from cyclopts import App, Parameter
from music_manager_runtime.actions import ActionRunner
from music_manager_runtime.processes import ToolSet

from beets_manager.adapter.beets.compatibility import COMPATIBILITY_TOOLS
from beets_manager.cli import render
from beets_manager.cli.codes import ExitCode
from beets_manager.cli.context import AppContext
from beets_manager.cli.engines import album_checker
from beets_manager.cli.library import live_library
from beets_manager.doctor.probes import (
    PROBES,
    VERSION_QUERIES,
    DoctorServices,
    Status,
    passing_runs,
)
from beets_manager.sharing.links import LinkTree
from beets_manager.sharing.service import ShareService, ShareSettings
from beets_manager.sharing.store import RuleStore
from beets_manager.tools import Tool

app = App(name="doctor")


@app.default
def doctor(*, ctx: Annotated[AppContext, Parameter(parse=False)]) -> ExitCode:
    """Report tool and beets versions, signatures, folders, lock, journals, share drift.

    Parameters
    ----------
    ctx
        The services of this invocation.

    """
    services = DoctorServices(
        settings=ctx.settings,
        dirs=ctx.dirs,
        runner=ctx.runner,
        tools=ToolSet[Tool].resolve(
            (), (*VERSION_QUERIES, *COMPATIBILITY_TOOLS), ctx.search_path
        ),
        tested=passing_runs(),
        share=partial(_share, ctx),
        clock=time.time,
    )
    results = [result for probe in PROBES for result in probe.run(services)]
    for result in results:
        ctx.emit(result.render())
    ctx.notify(render.doctor_summary(results))
    failed = any(result.status is Status.FAILURE for result in results)
    return ExitCode.FAILURE if failed else ExitCode.OK


def _share(context: AppContext) -> ShareService:
    settings = context.settings.paths
    return ShareService(
        library=live_library(context),
        store=RuleStore(context.dirs.share_rules),
        links=LinkTree(settings.share),
        checker=album_checker(context),
        runner=ActionRunner(dry_run=True, emit=context.emit),
        settings=ShareSettings(settings.archive_subfolder, dry_run=True),
    )
