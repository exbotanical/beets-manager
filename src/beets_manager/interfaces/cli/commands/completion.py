from typing import Annotated

from cyclopts import App, Parameter

from beets_manager.interfaces.cli.app import app as root
from beets_manager.workflows.codes import ExitCode
from beets_manager.workflows.context import AppContext

app = App(name="completion")


@app.default
def completion(*, ctx: Annotated[AppContext, Parameter(parse=False)]) -> ExitCode:
    """Print the bash completion script of the commands and their options.

    Parameters
    ----------
    ctx
        The services of this invocation.

    """
    # S604 flags every call with a shell keyword; this one names the target shell,
    # and no subprocess runs.
    ctx.emit(root.generate_completion(shell="bash"))  # noqa: S604
    return ExitCode.OK
