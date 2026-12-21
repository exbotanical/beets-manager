from typing import TYPE_CHECKING

import pytest

from tests.interfaces.web.fixtures import Environment, environment

if TYPE_CHECKING:
    from pathlib import Path

    from tests.beets_env import BeetsEnv


@pytest.fixture
def seeded(beets_env: BeetsEnv, tmp_path: Path) -> Environment:
    """Return the web app on the environment of dev mode, in ``tmp_path``."""
    return environment(beets_env, tmp_path)
