from typing import TYPE_CHECKING

from music_manager_runtime.dependencies import inspect_programs
from music_manager_runtime.priority import worker_count
from music_manager_runtime.scan import FolderScanner, PathPatterns

from beets_manager.checks.analyzers import AnalyzerContext
from beets_manager.checks.checks import TypeCheck
from beets_manager.checks.engine import CheckEngine
from beets_manager.checks.facts import (
    AnalyzerRegistry,
    analyzer_types,
    optional_tools,
    required_tools,
)
from beets_manager.checks.suite import CheckSuite
from beets_manager.cli import render
from beets_manager.importing.propose import blocks_import
from beets_manager.tools import programs

if TYPE_CHECKING:
    from collections.abc import Collection, Sequence
    from pathlib import Path

    from music_manager_runtime.scan import ScannedFile

    from beets_manager.checks.checks import Finding
    from beets_manager.checks.engine import CheckReport
    from beets_manager.cli.context import AppContext
    from beets_manager.sharing.service import AlbumChecker


def check_engine(context: AppContext, suite: CheckSuite) -> CheckEngine:
    # Command modules import this one, after main has lowered the priority: numpy
    # starts its BLAS threads when it is imported.
    kinds = analyzer_types(suite.measurements())
    report = inspect_programs(
        programs(required_tools(kinds), optional_tools(kinds)),
        context.runner,
        context.search_path,
    )
    _ = report.ensure()
    settings = context.settings
    # The analyzers report only warnings: an old signature set, the clamscan fallback.
    analyzers = AnalyzerContext(context.runner, report, settings.check, context.warn)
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
    context: AppContext,
    paths: Sequence[Path],
    skip_check: PathPatterns,
    checks: Collection[str] | None = None,
    *,
    deleted_on_import: bool = False,
) -> CheckReport:
    """Check every file under ``paths`` and print the findings between notices.

    ``checks`` names the checks to run; None runs every check. The files of no
    media are only counted, unless ``verbose``; ``deleted_on_import`` tells that an
    import deletes them.
    """
    suite = CheckSuite.from_settings(context.settings.check)
    engine = check_engine(context, suite if checks is None else suite.select(checks))
    files = engine.scan(paths, skip_check)
    context.notify(render.check_start(files, engine.workers))
    report = engine.check(files)
    findings = report.findings
    context.emit_condensed(
        render.check_findings(f for f in findings if f.check != TypeCheck.name),
        render.check_findings(findings),
    )
    summary = render.check_summary(report, deleted_on_import=deleted_on_import)
    context.notify(summary)
    return report


def scan_folders(
    context: AppContext, folders: Sequence[Path]
) -> tuple[CheckEngine, list[ScannedFile]]:
    """Scan every file of ``folders``, which a plan's manifest covers in full."""
    engine = check_engine(context, CheckSuite.from_settings(context.settings.check))
    return engine, engine.scan(folders, PathPatterns(()))


def check_scanned(
    context: AppContext,
    engine: CheckEngine,
    files: Sequence[ScannedFile],
    skip_check: Sequence[str],
) -> CheckReport:
    """Check the files that no ``skip_check`` glob matches, for an import.

    Only the findings that stop an import are printed, unless ``verbose``.
    """
    patterns = PathPatterns(skip_check)
    checked = [scanned for scanned in files if not patterns.matches(scanned.path)]
    context.notify(render.check_start(checked, engine.workers))
    report = engine.check(checked)
    findings = report.findings
    context.emit_condensed(
        render.check_findings(f for f in findings if blocks_import(f)),
        render.check_findings(findings),
    )
    context.notify(render.check_summary(report, deleted_on_import=True))
    return report


def album_checker(context: AppContext) -> AlbumChecker:
    def check(paths: Sequence[Path], skip: PathPatterns) -> Sequence[Finding]:
        report = run_checks(context, paths, skip)
        # Albums whose files were not all checked must not count as passed.
        context.shutdown.stop_if_draining()
        return report.findings

    return check
