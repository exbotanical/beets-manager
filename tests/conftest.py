from contextlib import ExitStack
from typing import TYPE_CHECKING

import pytest
from music_manager_runtime.testing import isolate_environment

from tests.beets_env import BeetsEnv
from tests.settings import isolated_settings

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from beets_manager.core.config.model import Settings


@pytest.fixture(scope="session", autouse=True)
def isolated_session(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    with pytest.MonkeyPatch.context() as patch:
        isolate_environment(patch, tmp_path_factory.mktemp("session"))
        yield


@pytest.fixture(autouse=True)
def isolated_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    isolate_environment(monkeypatch, tmp_path)


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return isolated_settings(tmp_path)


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
) -> Iterator[BeetsEnv]:
    env = BeetsEnv.create(tmp_path, monkeypatch, empty_library)
    yield env
    env.close()
