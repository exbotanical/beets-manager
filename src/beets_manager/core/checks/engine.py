import os
import time
from concurrent.futures import CancelledError, Future, ThreadPoolExecutor, as_completed
from contextlib import ExitStack, nullcontext
from dataclasses import dataclass, field, replace
from functools import partial
from typing import TYPE_CHECKING

from music_manager_runtime.errors import AbortedError, AppError
from music_manager_runtime.fs import FileStamp, sha256_file
from music_manager_runtime.metrics import MetricsRecorder, PerfSummary

from beets_manager.core.cache.store import CacheRow
from beets_manager.core.checks.analyzers import BatchAnalyzer, FileSubject
from beets_manager.core.checks.checks import Finding, Severity
from beets_manager.core.checks.details import detail_text
from beets_manager.core.checks.facts import Facts
from beets_manager.core.checks.measurements import AudioMeasurement
from beets_manager.core.checks.overrides import override_key

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator, Mapping, Sequence
    from contextlib import AbstractContextManager
    from pathlib import Path

    from music_manager_runtime.fs import Digest
    from music_manager_runtime.processes import ChildRegistry
    from music_manager_runtime.progress import ProgressSink
    from music_manager_runtime.scan import FolderScanner, PathPatterns, ScannedFile
    from music_manager_runtime.signals import ShutdownController

    from beets_manager.core.cache.store import MeasurementCache
    from beets_manager.core.checks.facts import AnalyzerRegistry
    from beets_manager.core.checks.measurements import Measurement
    from beets_manager.core.checks.suite import CheckSuite

CACHE_BATCH_ROWS = 100
QUEUED_TASKS_PER_WORKER = 2
HASHING = "hashing"
CHECKING = "checking"
SCANNING = "scanning for malware"

type CachedPayloads = dict[Digest, dict[str, str]]


@dataclass(frozen=True, slots=True)
class CheckReport:
    findings: tuple[Finding, ...]
    # Every file hashed, which is every file given unless a signal stopped the run.
    subjects: tuple[FileSubject, ...]
    # The files that each check judged, by the check's name.
    measured: Mapping[str, frozenset[Path]]
    files: int
    total_bytes: int
    checked: int
    cache_hits: int
    cache_misses: int
    duration_seconds: float
    interrupted: bool
    perf: PerfSummary

    @property
    def failures(self) -> int:
        return sum(f.severity is Severity.FAILURE for f in self.findings)

    @property
    def warnings(self) -> int:
        return sum(f.severity is Severity.WARNING for f in self.findings)

    @property
    def overridden(self) -> int:
        return sum(f.severity is Severity.OVERRIDDEN for f in self.findings)


@dataclass(frozen=True, slots=True)
class _Task:
    subjects: tuple[FileSubject, ...]
    submitted_ns: int


@dataclass(frozen=True, slots=True)
class _GroupResult:
    subjects: tuple[FileSubject, ...]
    findings: tuple[Finding, ...]
    failed: dict[Path, set[str]]
    measured: dict[Path, set[str]]
    facts: Facts
    # The override key of the group's content, which each finding carries.
    key: str


# None stands for a chunk that a signal stopped before it started.
type _ChunkFuture = Future[Mapping[Digest, Measurement] | None]


@dataclass(slots=True)
class _Batch:
    analyzer: BatchAnalyzer[Measurement]
    subjects: tuple[FileSubject, ...]
    reserved_cores: int
    chunks: dict[_ChunkFuture, tuple[FileSubject, ...]]


@dataclass(slots=True)
class _Run:
    groups: dict[Digest, tuple[FileSubject, ...]]
    cached: CachedPayloads
    metrics: MetricsRecorder
    hits: int = 0
    misses: int = 0
    rows: list[CacheRow] = field(default_factory=list[CacheRow])


@dataclass(frozen=True, slots=True)
class CheckEngine:
    """Hashes, measures, and checks files on ``workers`` threads.

    Each file task holds ``file_slots`` while it runs, so that engines that share
    a semaphore share its slots.
    """

    suite: CheckSuite
    registry: AnalyzerRegistry
    cache: MeasurementCache
    scanner: FolderScanner
    shutdown: ShutdownController
    progress: ProgressSink
    children: ChildRegistry
    workers: int
    file_slots: AbstractContextManager[object] = field(default_factory=nullcontext)

    def scan(self, roots: Sequence[Path], skip: PathPatterns) -> list[ScannedFile]:
        return self.scanner.scan(roots, skip)

    def check(self, files: Sequence[ScannedFile]) -> CheckReport:
        started = time.perf_counter()
        metrics = MetricsRecorder(self.workers)
        self.shutdown.on_abort(self.children.terminate_all)
        versions = self.registry.versions()
        subjects = self._hash(files)
        groups = _group(subjects)
        run = _Run(groups, self._load_cached(groups, versions), metrics)
        now, later = self.suite.partition(self._is_batch)
        with ExitStack() as batch_pools:
            batches = self._start_batches(batch_pools, run)
            reserved = sum(batch.reserved_cores for batch in batches)
            results = self._analyze(now, max(1, self.workers - reserved), run)
            self._finish_batches(batches, run)
        findings = [finding for result in results for finding in result.findings]
        findings.extend(self._evaluate_later(later, results, run.cached))
        self._flush(run)
        return CheckReport(
            findings=tuple(sorted(findings, key=_finding_order)),
            subjects=tuple(subjects),
            measured=_measured(results),
            files=len(files),
            total_bytes=sum(scanned.stamp.size for scanned in files),
            checked=sum(len(result.subjects) for result in results),
            cache_hits=run.hits,
            cache_misses=run.misses,
            duration_seconds=time.perf_counter() - started,
            interrupted=self.shutdown.draining,
            perf=metrics.log_summary(),
        )

    def _hash(self, files: Sequence[ScannedFile]) -> list[FileSubject]:
        self.progress.begin(HASHING, len(files), sum(f.stamp.size for f in files))
        try:
            with ThreadPoolExecutor(self.workers, thread_name_prefix="hash") as pool:
                return list(
                    pool.map(
                        self._hash_one,
                        self._until_draining(files),
                        buffersize=QUEUED_TASKS_PER_WORKER * self.workers,
                    )
                )
        finally:
            self.progress.end()

    def _hash_one(self, scanned: ScannedFile) -> FileSubject:
        self.progress.started(scanned.path)
        with self.file_slots:
            digest = sha256_file(scanned.path)
        subject = FileSubject(scanned.path, digest, scanned.stamp)
        self.progress.flushed(scanned.stamp.size)
        self.progress.finished(scanned.path)
        return subject

    def _load_cached(
        self,
        groups: Mapping[Digest, tuple[FileSubject, ...]],
        versions: Mapping[str, str],
    ) -> CachedPayloads:
        cached: CachedPayloads = {digest: {} for digest in groups}
        for (digest, analyzer), payload in self.cache.get_many(
            groups, versions
        ).items():
            cached[digest][analyzer] = payload
        return cached

    def _is_batch(self, model: type[Measurement]) -> bool:
        return isinstance(self.registry.analyzer(model), BatchAnalyzer)

    def _start_batches(self, pools: ExitStack, run: _Run) -> list[_Batch]:
        batches: list[_Batch] = []
        for analyzer in self.registry.batch_analyzers():
            subjects = tuple(
                subjects[0]
                for digest, subjects in run.groups.items()
                if analyzer.name not in run.cached[digest]
            )
            run.hits += len(run.groups) - len(subjects)
            if subjects:
                batches.append(self._start_batch(pools, analyzer, subjects))
        return batches

    def _start_batch(
        self,
        pools: ExitStack,
        analyzer: BatchAnalyzer[Measurement],
        subjects: tuple[FileSubject, ...],
    ) -> _Batch:
        # Resolved here, before the batch threads start, so that only this thread
        # chooses the scanner.
        reserved = analyzer.reserved_cores()
        plan = analyzer.plan(subjects, self.workers)
        pool = ThreadPoolExecutor(plan.concurrency, thread_name_prefix="batch")
        _ = pools.callback(pool.shutdown, cancel_futures=True)
        chunks = {
            pool.submit(self._measure_chunk, analyzer, chunk): chunk
            for chunk in plan.chunks
        }
        return _Batch(analyzer, subjects, reserved, chunks)

    def _measure_chunk(
        self, analyzer: BatchAnalyzer[Measurement], chunk: tuple[FileSubject, ...]
    ) -> Mapping[Digest, Measurement] | None:
        if self.shutdown.draining:
            return None
        with self.file_slots:
            return analyzer.measure_many(chunk)

    def _analyze(
        self, suite: CheckSuite, workers: int, run: _Run
    ) -> list[_GroupResult]:
        subjects = [subject for group in run.groups.values() for subject in group]
        self.progress.begin(CHECKING, len(subjects), sum(s.size for s in subjects))
        results: list[_GroupResult] = []
        with ThreadPoolExecutor(workers, thread_name_prefix="check") as pool:
            self.shutdown.on_abort(
                lambda: pool.shutdown(wait=False, cancel_futures=True)
            )
            tasks = (
                _Task(group, time.perf_counter_ns())
                for group in self._until_draining(run.groups.values())
            )
            try:
                for result in pool.map(
                    partial(self._analyze_group, suite, run.cached),
                    tasks,
                    buffersize=QUEUED_TASKS_PER_WORKER * workers,
                ):
                    results.append(result)
                    self._record(result, run)
            except CancelledError, AbortedError:
                pass
            except BaseException:
                pool.shutdown(wait=False, cancel_futures=True)
                raise
            finally:
                self.progress.end()
        return results

    def _analyze_group(
        self, suite: CheckSuite, cached: CachedPayloads, task: _Task
    ) -> _GroupResult:
        first = task.subjects[0]
        self.progress.started(first.path)
        with self.file_slots:
            return self._evaluate_group(suite, cached, task)

    def _evaluate_group(
        self, suite: CheckSuite, cached: CachedPayloads, task: _Task
    ) -> _GroupResult:
        first = task.subjects[0]
        facts = Facts(
            first,
            self.registry,
            cached[first.digest],
            submitted_ns=task.submitted_ns,
            checkpoint=self.shutdown.checkpoint,
        )
        failed: dict[Path, set[str]] = {}
        measured: dict[Path, set[str]] = {}
        findings: list[Finding] = []
        for subject in task.subjects:
            failed[subject.path] = set()
            measured[subject.path] = set()
            findings.extend(
                suite.evaluate(
                    subject, facts, failed[subject.path], measured[subject.path]
                )
            )
        key = override_key(first.digest, facts.resolved(AudioMeasurement))
        keyed = tuple(replace(finding, key=key) for finding in findings)
        return _GroupResult(task.subjects, keyed, failed, measured, facts, key)

    def _record(self, result: _GroupResult, run: _Run) -> None:
        for subject in result.subjects:
            self.progress.flushed(subject.size)
            self.progress.finished(subject.path)
        for timing in result.facts.timings:
            run.metrics.record_task(timing)
            run.hits += timing.cache_hit
            run.misses += not timing.cache_hit
        if _unchanged(result.subjects):
            run.rows.extend(result.facts.new_rows)
        if len(run.rows) >= CACHE_BATCH_ROWS:
            self._flush(run)

    def _flush(self, run: _Run) -> None:
        started_ns = time.perf_counter_ns()
        self.cache.put_many(run.rows)
        run.metrics.record_span("sqlite_batch", time.perf_counter_ns() - started_ns)
        run.rows.clear()

    def _finish_batches(self, batches: Iterable[_Batch], run: _Run) -> None:
        for batch in batches:
            subjects = batch.subjects
            self.progress.begin(SCANNING, len(subjects), sum(s.size for s in subjects))
            try:
                for future in as_completed(batch.chunks):
                    measurements = self._chunk_result(future)
                    if measurements is not None:
                        chunk = batch.chunks[future]
                        self._record_chunk(batch.analyzer, chunk, measurements, run)
            finally:
                self.progress.end()

    def _chunk_result(
        self, future: _ChunkFuture
    ) -> Mapping[Digest, Measurement] | None:
        try:
            return future.result()
        except AppError:
            if self.shutdown.aborting:
                return None
            raise

    def _record_chunk(
        self,
        analyzer: BatchAnalyzer[Measurement],
        chunk: Iterable[FileSubject],
        measurements: Mapping[Digest, Measurement],
        run: _Run,
    ) -> None:
        for subject in chunk:
            payload = measurements[subject.digest].model_dump_json()
            run.cached[subject.digest][analyzer.name] = payload
            run.misses += 1
            if _unchanged((subject,)):
                run.rows.append(
                    CacheRow(subject.digest, analyzer.name, analyzer.version(), payload)
                )
            self.progress.flushed(subject.size)
            self.progress.finished(subject.path)
        self._flush(run)

    def _evaluate_later(
        self,
        suite: CheckSuite,
        results: Iterable[_GroupResult],
        cached: CachedPayloads,
    ) -> list[Finding]:
        names = {self.registry.analyzer(model).name for model in suite.measurements()}
        findings: list[Finding] = []
        for result in results:
            payloads = cached[result.subjects[0].digest]
            if not names <= payloads.keys():
                continue
            for subject in result.subjects:
                facts = Facts(
                    subject,
                    self.registry,
                    payloads,
                    submitted_ns=time.perf_counter_ns(),
                    checkpoint=self.shutdown.checkpoint,
                )
                findings.extend(
                    replace(finding, key=result.key)
                    for finding in suite.evaluate(
                        subject,
                        facts,
                        result.failed[subject.path],
                        result.measured[subject.path],
                    )
                )
        return findings

    def _until_draining[T](self, items: Iterable[T]) -> Iterator[T]:
        for item in items:
            if self.shutdown.draining:
                return
            yield item


def _group(subjects: Iterable[FileSubject]) -> dict[Digest, tuple[FileSubject, ...]]:
    groups: dict[Digest, list[FileSubject]] = {}
    for subject in subjects:
        groups.setdefault(subject.digest, []).append(subject)
    return {digest: tuple(group) for digest, group in groups.items()}


def _measured(results: Iterable[_GroupResult]) -> dict[str, frozenset[Path]]:
    by_check: dict[str, set[Path]] = {}
    for result in results:
        for path, names in result.measured.items():
            for name in names:
                by_check.setdefault(name, set()).add(path)
    return {name: frozenset(paths) for name, paths in by_check.items()}


def _unchanged(subjects: Iterable[FileSubject]) -> bool:
    try:
        return all(FileStamp.of(subject.path) == subject.stamp for subject in subjects)
    except OSError:
        return False


def _finding_order(finding: Finding) -> bytes:
    """Return the bytes by which findings sort: by path, then check, then detail."""
    return os.fsencode(
        f"{finding.path}: {finding.check}: {detail_text(finding.detail)}"
    )
