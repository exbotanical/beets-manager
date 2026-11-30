from contextlib import ExitStack
from typing import TYPE_CHECKING

import pytest

from tests.beets_env import BeetsEnv

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path


@pytest.fixture
def resources() -> Iterator[ExitStack]:
    with ExitStack() as stack:
        yield stack


@pytest.fixture(scope="session")
def empty_library(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("template") / "library.db"


@pytest.fixture
def beets_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, empty_library: Path
) -> BeetsEnv:
    return BeetsEnv.create(tmp_path, monkeypatch, empty_library)
