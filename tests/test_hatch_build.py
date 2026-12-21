from typing import TYPE_CHECKING

import pytest
from hatch_build import FrontendBuildHook, MissingNpmError
from hatchling.builders.config import BuilderConfig
from hatchling.builders.wheel import WheelBuilder
from hatchling.metadata.core import ProjectMetadata
from hatchling.plugin.manager import PluginManager

if TYPE_CHECKING:
    from pathlib import Path


def _hook(root: Path) -> FrontendBuildHook:
    config = BuilderConfig(WheelBuilder(str(root)), str(root), "wheel", {}, {})
    metadata = ProjectMetadata[PluginManager](str(root), PluginManager())
    return FrontendBuildHook(
        str(root), {}, config, metadata, str(root / "dist"), "wheel"
    )


@pytest.fixture
def without_npm(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    empty = tmp_path / "bin"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    return tmp_path


def test_a_wheel_build_needs_npm(without_npm: Path) -> None:
    with pytest.raises(MissingNpmError):
        _hook(without_npm).initialize("standard", {})


def test_an_editable_build_runs_no_npm(without_npm: Path) -> None:
    build_data: dict[str, object] = {}
    _hook(without_npm).initialize("editable", build_data)
    assert build_data == {}
