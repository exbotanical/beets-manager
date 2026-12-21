import time
from functools import partial
from typing import Annotated

from cyclopts import App, Parameter
from music_manager_runtime.dependencies import inspect_programs

from beets_manager.actions.doctor.probes import (
    PROBES,
    DoctorServices,
    Status,
    doctor_programs,
    passing_runs,
)
from beets_manager.interfaces.cli.commands.share import share_service
from beets_manager.workflows.codes import ExitCode
from beets_manager.workflows.console import render
from beets_manager.workflows.context import AppContext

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
        programs=inspect_programs(doctor_programs(), ctx.runner, ctx.search_path),
        tested=passing_runs(),
        share=partial(share_service, ctx, dry_run=True),
        clock=time.time,
    )
    results = [result for probe in PROBES for result in probe.run(services)]
    for result in results:
        ctx.emit(result.render())
    ctx.notify(render.doctor_summary(results))
    failed = any(result.status is Status.FAILURE for result in results)
    return ExitCode.FAILURE if failed else ExitCode.OK
