import pytest

from beets_manager.runtime.metrics import DurationStats, MetricsRecorder, TaskTiming

MS = 1_000_000


def _timing(analyzer: str, duration_ms: int, *, cache_hit: bool) -> TaskTiming:
    return TaskTiming(
        analyzer=analyzer,
        submitted_ns=0,
        started_ns=2 * MS,
        ended_ns=(2 + duration_ms) * MS,
        thread_ns=duration_ms * MS // 2,
        size=1000,
        cache_hit=cache_hit,
        thread_id=1,
    )


@pytest.mark.parametrize(
    ("durations_ms", "expected"),
    [
        ((), (0, 0, 0, 0)),
        ((7,), (1, 7, 7, 7)),
        ((1, 2, 3, 4, 5, 6, 7, 8, 9, 10), (10, 5.5, 9.55, 10)),
    ],
)
def test_duration_stats(
    durations_ms: tuple[int, ...], expected: tuple[float, float, float, float]
) -> None:
    stats = DurationStats.of([duration * MS for duration in durations_ms])
    observed = (stats.count, stats.p50_ms, stats.p95_ms, stats.max_ms)
    assert observed == pytest.approx(expected)


def test_summary_counts_measurements_and_cache_hits() -> None:
    clock = iter([0, 4_000 * MS])
    recorder = MetricsRecorder(workers=2, clock=lambda: next(clock))
    recorder.record_task(_timing("audio", 100, cache_hit=False))
    recorder.record_task(_timing("audio", 300, cache_hit=False))
    recorder.record_task(_timing("audio", 0, cache_hit=True))
    recorder.record_span("sqlite_batch", 5 * MS)
    summary = recorder.summary()
    audio = summary.analyzers["audio"]
    observed = (
        summary.wall_ms,
        audio.measured.count,
        audio.measured.max_ms,
        audio.cache_hits,
        audio.bytes_measured,
        summary.queue_wait.p50_ms,
        summary.spans["sqlite_batch"].max_ms,
    )
    assert observed == (4000, 2, 300, 1, 2000, 2, 5)
