from dataclasses import replace
from typing import TYPE_CHECKING

from music_manager_runtime.dependencies import inspect_programs
from music_manager_runtime.priority import worker_count
from music_manager_runtime.scan import FolderScanner, PathPatterns

from beets_manager.actions.share.override import CheckedFiles
from beets_manager.common.tools import programs
from beets_manager.core.checks.analyzers import AnalyzerContext
from beets_manager.core.checks.checks import Severity, TypeCheck, overridable
from beets_manager.core.checks.engine import CheckEngine
from beets_manager.core.checks.facts import (
    AnalyzerRegistry,
    analyzer_types,
    optional_tools,
    required_tools,
)
from beets_manager.core.checks.suite import CheckSuite
from beets_manager.core.checks.transcodes import within_transcode_share
from beets_manager.workflows.console import render

if TYPE_CHECKING:
    from collections.abc import Collection, Sequence
    from pathlib import Path

    from beets_manager.actions.share.service import AlbumChecker
    from beets_manager.core.checks.engine import CheckReport
    from beets_manager.core.checks.overrides import Overrides
    from beets_manager.workflows.context import AppContext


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
        file_slots=context.file_slots,
    )


def run_checks(
    context: AppContext,
    paths: Sequence[Path],
    skip_check: PathPatterns,
    checks: Collection[str] | None = None,
    overridden: Overrides | None = None,
) -> CheckReport:
    """Check every file under ``paths`` and print the findings between notices.

    ``checks`` names the checks to run; None runs every check. The cutoffs under
    each of ``paths`` within ``check.transcode_max_share`` of the lossless files
    that the transcode check measured there are warnings. Each failure that
    ``overridden`` accepts, of a check that an override may accept, is reported
    as overridden. The files of no media are only counted, unless ``verbose``.
    """
    settings = context.settings.check
    suite = CheckSuite.from_settings(settings)
    engine = check_engine(context, suite if checks is None else suite.select(checks))
    files = engine.scan(paths, skip_check)
    context.notify(render.check_start(files, engine.workers))
    report = within_transcode_share(
        engine.check(files), paths, settings.transcode_max_share
    )
    if overridden is not None:
        report = _with_overrides(report, overridden)
    findings = report.findings
    context.emit_condensed(
        render.check_findings(f for f in findings if f.check != TypeCheck.name),
        render.check_findings(findings),
    )
    context.notify(render.check_summary(report))
    return report


def album_checker(context: AppContext) -> AlbumChecker:
    def check(paths: Sequence[Path], overridden: Overrides) -> CheckedFiles:
        report = run_checks(context, paths, PathPatterns(()), overridden=overridden)
        # Albums whose files were not all checked must not count as passed.
        context.shutdown.stop_if_draining()
        files = tuple(subject.path for subject in report.subjects)
        return CheckedFiles(report.findings, files)

    return check


def _with_overrides(report: CheckReport, overridden: Overrides) -> CheckReport:
    findings = tuple(
        replace(finding, severity=Severity.OVERRIDDEN)
        if finding.severity is Severity.FAILURE
        and overridable(finding.check)
        and overridden(finding)
        else finding
        for finding in report.findings
    )
    return replace(report, findings=findings)
