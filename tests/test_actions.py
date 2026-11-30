from dataclasses import dataclass

import pytest

from beets_manager.actions import ActionRunner

NOTHING: list[str] = []


@dataclass(frozen=True)
class AppendAction:
    target: list[str]
    value: str

    def describe(self) -> str:
        return f"append {self.value}"

    def perform(self) -> None:
        self.target.append(self.value)


@pytest.mark.parametrize(
    ("dry_run", "expected"),
    [
        (True, (NOTHING, ["append a", "append b"], 2)),
        (False, (["a", "b"], NOTHING, 2)),
    ],
)
def test_runner_performs_or_describes(
    *, dry_run: bool, expected: tuple[list[str], list[str], int]
) -> None:
    performed: list[str] = []
    emitted: list[str] = []
    runner = ActionRunner(dry_run=dry_run, emit=emitted.append)
    count = runner.run([AppendAction(performed, "a"), AppendAction(performed, "b")])
    assert (performed, emitted, count) == expected
