# Mirrors pytest-benchmark 5.3.1 pytest_benchmark/fixture.py for what the benchmarks
# use; the package ships py.typed, but BenchmarkFixture.pedantic has no parameter or
# return annotations (fixture.py:200) and extra_info starts as an empty dict
# (fixture.py:98), which type checkers read as unknown types.

from collections.abc import Callable, Mapping, Sequence

class BenchmarkFixture:
    extra_info: dict[str, object]
    def pedantic[T](
        self,
        target: Callable[..., T],
        *,
        args: Sequence[object] = ...,
        kwargs: Mapping[str, object] | None = ...,
        setup: Callable[[], tuple[Sequence[object], Mapping[str, object]] | None]
        | None = ...,
        rounds: int = ...,
        warmup_rounds: int = ...,
        iterations: int = ...,
    ) -> T: ...
