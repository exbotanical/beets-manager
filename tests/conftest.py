from contextlib import ExitStack
from typing import TYPE_CHECKING

import pytest

from tests.beets_env import BeetsEnv
from tests.settings import isolated_settings

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from beets_manager.config.model import Settings


@pytest.fixture(scope="session", autouse=True)
def isolated_session(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    with pytest.MonkeyPatch.context() as patch:
        _isolate(patch, tmp_path_factory.mktemp("session"))
        yield


@pytest.fixture(autouse=True)
def isolated_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _isolate(monkeypatch, tmp_path)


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
) -> BeetsEnv:
    return BeetsEnv.create(tmp_path, monkeypatch, empty_library)


def _isolate(patch: pytest.MonkeyPatch, root: Path) -> None:
    # The directories are not created, so that a test sees its tmp_path empty.
    home = root / "home"
    patch.setenv("HOME", str(home))
    patch.setenv("XDG_CONFIG_HOME", str(home / ".config"))
    patch.setenv("XDG_CACHE_HOME", str(home / ".cache"))
    patch.setenv("XDG_STATE_HOME", str(home / ".local/state"))
    patch.setenv("XDG_DATA_HOME", str(home / ".local/share"))
    patch.setenv("XDG_RUNTIME_DIR", str(root / "runtime"))
