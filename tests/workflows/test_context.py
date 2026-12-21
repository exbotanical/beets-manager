from typing import TYPE_CHECKING

import pytest
from music_manager_runtime.processes import ChildRegistry
from music_manager_runtime.progress import ProgressState
from music_manager_runtime.signals import ShutdownController
from music_manager_runtime.testing import RecordedRunner

from beets_manager.common.dirs import BeetsManagerDirs
from beets_manager.workflows.context import AppContext
from tests.core.discs.fakes import UnreachableDiscDatabases
from tests.settings import isolated_settings

if TYPE_CHECKING:
    from pathlib import Path


@pytest.mark.parametrize("quiet", [True, False], ids=["quiet", "not-quiet"])
def test_a_given_progress_state_receives_the_progress(
    tmp_path: Path, *, quiet: bool
) -> None:
    state = tmp_path / "state"
    progress = ProgressState()
    context = AppContext(
        settings=isolated_settings(tmp_path),
        dirs=BeetsManagerDirs(state, state, state, state, state),
        runner=RecordedRunner([]),
        children=ChildRegistry(),
        shutdown=ShutdownController(lambda _: None),
        disc_databases=UnreachableDiscDatabases(),
        config_file=tmp_path / "config.toml",
        quiet=quiet,
        progress_state=progress,
    )
    assert context.progress() is progress
