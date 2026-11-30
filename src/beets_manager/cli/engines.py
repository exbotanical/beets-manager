from typing import TYPE_CHECKING

from beets_manager.checks.analyzers import AnalyzerContext
from beets_manager.checks.engine import CheckEngine
from beets_manager.checks.facts import (
    AnalyzerRegistry,
    analyzer_types,
    optional_tools,
    required_tools,
)
from beets_manager.checks.suite import CheckSuite
from beets_manager.cli import render
from beets_manager.runtime.fs import FolderScanner, PathPatterns
from beets_manager.runtime.priority import worker_count
from beets_manager.runtime.processes import ToolSet

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from beets_manager.checks.checks import Finding
    from beets_manager.checks.engine import CheckReport
    from beets_manager.cli.context import AppContext
    from beets_manager.sharing.service import AlbumChecker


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


def run_checks(
    context: AppContext, paths: Sequence[Path], skip: PathPatterns
) -> CheckReport:
    """Check every file under ``paths`` and print the findings between notices."""
    engine = check_engine(context, CheckSuite.from_settings(context.settings.check))
    files = engine.scan(paths, skip)
    context.notify(render.check_start(files, engine.workers))
    report = engine.check(files)
    for line in render.check_findings(report.findings):
        context.emit(line)
    context.notify(render.check_summary(report))
    return report


def album_checker(context: AppContext) -> AlbumChecker:
    def check(paths: Sequence[Path], skip: PathPatterns) -> Sequence[Finding]:
        report = run_checks(context, paths, skip)
        # Albums whose files were not all checked must not count as passed.
        context.shutdown.stop_if_draining()
        return report.findings

    return check
