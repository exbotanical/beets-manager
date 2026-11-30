from typing import TYPE_CHECKING

from beets_manager.checks.analyzers import AnalyzerContext
from beets_manager.checks.engine import CheckEngine
from beets_manager.checks.facts import (
    AnalyzerRegistry,
    analyzer_types,
    optional_tools,
    required_tools,
)
from beets_manager.runtime.fs import FolderScanner, PathPatterns
from beets_manager.runtime.priority import worker_count
from beets_manager.runtime.processes import ToolSet

if TYPE_CHECKING:
    from beets_manager.checks.suite import CheckSuite
    from beets_manager.cli.context import AppContext


def check_engine(context: AppContext, suite: CheckSuite) -> CheckEngine:
    # Command modules import this one, after main has lowered the priority: numpy
    # starts its BLAS threads when it is imported.
    kinds = analyzer_types(suite.measurements())
    tools = ToolSet.resolve(
        required_tools(kinds), optional_tools(kinds), context.search_path
    )
    settings = context.settings
    analyzers = AnalyzerContext(context.runner, tools, settings.check, context.notify)
    return CheckEngine(
        suite=suite,
        registry=AnalyzerRegistry(kinds, analyzers),
        cache=context.cache,
        scanner=FolderScanner(PathPatterns(settings.paths.ignore)),
        shutdown=context.shutdown,
        progress=context.progress(),
        children=context.children,
        workers=worker_count(settings.resources),
    )
