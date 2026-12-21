import threading
import time
from typing import TYPE_CHECKING

from music_manager_runtime.metrics import TaskTiming

from beets_manager.core.cache.store import AnalyzerVersions, CacheRow
from beets_manager.core.checks.analyzers import ANALYZER_TYPES, Analyzer, BatchAnalyzer

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping, Sequence

    from beets_manager.common.tools import Tool
    from beets_manager.core.checks.analyzers import AnalyzerContext, FileSubject
    from beets_manager.core.checks.measurements import Measurement


def analyzer_types(
    models: Iterable[type[Measurement]],
    kinds: Iterable[type[Analyzer[Measurement]]] = ANALYZER_TYPES,
) -> tuple[type[Analyzer[Measurement]], ...]:
    # The analyzers of ``models`` and, transitively, of the measurements they read.
    by_model = {kind.model: kind for kind in kinds}
    selected: dict[type[Measurement], type[Analyzer[Measurement]]] = {}
    pending = list(models)
    while pending:
        model = pending.pop()
        if model not in selected:
            selected[model] = by_model[model]
            pending.extend(selected[model].depends_on)
    return tuple(selected.values())


def required_tools(kinds: Iterable[type[Analyzer[Measurement]]]) -> frozenset[Tool]:
    return frozenset(tool for kind in kinds for tool in kind.tools)


def optional_tools(kinds: Iterable[type[Analyzer[Measurement]]]) -> frozenset[Tool]:
    return frozenset(tool for kind in kinds for tool in kind.optional_tools)


def version_tools(kinds: Iterable[type[Analyzer[Measurement]]]) -> frozenset[Tool]:
    return frozenset(tool for kind in kinds for tool in kind.version_tools())


class AnalyzerRegistry:
    """One instance of each analyzer type, found by the model it measures."""

    def __init__(
        self, kinds: Iterable[type[Analyzer[Measurement]]], context: AnalyzerContext
    ) -> None:
        self._by_model: dict[type[Measurement], Analyzer[Measurement]] = {
            kind.model: kind(context) for kind in kinds
        }

    def analyzer(self, model: type[Measurement]) -> Analyzer[Measurement]:
        return self._by_model[model]

    def batch_analyzers(self) -> list[BatchAnalyzer[Measurement]]:
        return [a for a in self._by_model.values() if isinstance(a, BatchAnalyzer)]

    def versions(self) -> dict[str, str]:
        return {a.name: a.version() for a in self._by_model.values()}


def analyzer_versions(
    kinds: Sequence[type[Analyzer[Measurement]]], context: AnalyzerContext
) -> AnalyzerVersions:
    """Return the versions of ``kinds``; unknown where ``context`` lacks a tool."""
    known = [
        kind
        for kind in kinds
        if all(context.tools.has(tool) for tool in kind.version_tools())
    ]
    unknown = frozenset(kind.name for kind in kinds if kind not in known)
    return AnalyzerVersions(AnalyzerRegistry(known, context).versions(), unknown)


class Facts:
    """Resolves each measurement of one file once: from the cache, else by measuring."""

    def __init__(
        self,
        subject: FileSubject,
        registry: AnalyzerRegistry,
        cached: Mapping[str, str],
        *,
        submitted_ns: int,
        checkpoint: Callable[[], None],
    ) -> None:
        self.subject: FileSubject = subject
        self._registry: AnalyzerRegistry = registry
        self._cached: Mapping[str, str] = cached
        self._submitted_ns: int = submitted_ns
        self._checkpoint: Callable[[], None] = checkpoint
        self._memo: dict[type[Measurement], Measurement] = {}
        self.new_rows: list[CacheRow] = []
        self.timings: list[TaskTiming] = []

    def get[M: Measurement](self, model: type[M]) -> M:
        remembered = self._memo.get(model)
        if isinstance(remembered, model):
            return remembered
        analyzer = self._registry.analyzer(model)
        started_ns = time.perf_counter_ns()
        thread_started_ns = time.thread_time_ns()
        payload = self._cached.get(analyzer.name)
        if payload is not None:
            measurement = model.model_validate_json(payload)
        else:
            measured = analyzer.measure(self.subject, self)
            if not isinstance(measured, model):
                raise TypeError(model)
            measurement = measured
            self._checkpoint()
            self.new_rows.append(self._row(analyzer, measurement))
        self.timings.append(
            TaskTiming(
                category=analyzer.name,
                submitted_ns=self._submitted_ns,
                started_ns=started_ns,
                ended_ns=time.perf_counter_ns(),
                thread_ns=time.thread_time_ns() - thread_started_ns,
                size=self.subject.size,
                cache_hit=payload is not None,
                thread_id=threading.get_native_id(),
            )
        )
        self._memo[model] = measurement
        return measurement

    def resolved[M: Measurement](self, model: type[M]) -> M | None:
        """Return the measurement of ``model`` that a check resolved, measuring none."""
        remembered = self._memo.get(model)
        return remembered if isinstance(remembered, model) else None

    def _row(
        self, analyzer: Analyzer[Measurement], measurement: Measurement
    ) -> CacheRow:
        return CacheRow(
            self.subject.digest,
            analyzer.name,
            analyzer.version(),
            measurement.model_dump_json(),
        )
