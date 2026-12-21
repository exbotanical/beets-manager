from typing import TYPE_CHECKING

import pytest

from beets_manager.common.dirs import APP_NAME, BeetsManagerDirs
from beets_manager.core.config.loader import load_settings

if TYPE_CHECKING:
    from pathlib import Path


def _default_paths() -> list[Path]:
    dirs = BeetsManagerDirs.for_app(APP_NAME)
    targets = load_settings(None).share.targets
    return [
        dirs.config,
        dirs.data,
        dirs.cache,
        dirs.state,
        dirs.log,
        *(target.root for target in targets.values()),
    ]


@pytest.fixture(scope="session")
def session_default_paths() -> list[Path]:
    return _default_paths()


def test_default_paths_lie_in_the_test_directory(tmp_path: Path) -> None:
    assert [
        path for path in _default_paths() if not path.is_relative_to(tmp_path)
    ] == []


def test_session_default_paths_lie_in_the_session_directory(
    tmp_path_factory: pytest.TempPathFactory, session_default_paths: list[Path]
) -> None:
    root = tmp_path_factory.getbasetemp()
    outside = [path for path in session_default_paths if not path.is_relative_to(root)]
    assert outside == []
