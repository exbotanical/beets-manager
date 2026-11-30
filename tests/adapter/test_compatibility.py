import tomllib
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from beets import __version__ as beets_version
from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet
from pydantic import BaseModel

from beets_manager.adapter.beets.compatibility import (
    BeetsCompatibility,
    BeetsGuard,
    BeetsVersions,
    supported_beets,
)
from beets_manager.adapter.beets.runtime import BeetsRuntime
from beets_manager.config.model import BeetsSettings
from beets_manager.errors import BeetsVersionError, ToolError
from beets_manager.runtime.logs import RedactingFilter
from beets_manager.runtime.processes import ToolSet
from beets_manager.tools import Tool
from tests.fakes import TOOL_PATHS, RecordedRunner, Recording

if TYPE_CHECKING:
    from tests.beets_env import BeetsEnv

PYPROJECT = Path(__file__).parents[2] / "pyproject.toml"
RANGE = SpecifierSet(">=2.14.1,<2.15")
# A release after the bundled one that every lower bound at the bundled one admits.
BUNDLED_POST = f"{beets_version}.post1"


class Project(BaseModel):
    dependencies: tuple[str, ...]


class Pyproject(BaseModel):
    project: Project


def _guard(system: Recording | None, notices: list[str]) -> BeetsGuard:
    if system is None:
        compatibility = BeetsCompatibility(RecordedRunner(()), ToolSet[Tool]())
    else:
        runner = RecordedRunner([(("*/beet", "--library", "*", "version"), system)])
        tools = ToolSet({Tool.BEET: TOOL_PATHS[Tool.BEET]})
        compatibility = BeetsCompatibility(runner, tools)
    return BeetsGuard(compatibility, notices.append)


def _beet(version: str, returncode: int = 0) -> Recording:
    stdout = f"beets version {version}\nPython version 3.14.0\nno plugins loaded\n"
    return Recording(returncode=returncode, stdout=stdout.encode())


def test_the_supported_range_is_the_one_pyproject_declares() -> None:
    pyproject = Pyproject.model_validate(tomllib.loads(PYPROJECT.read_text()))
    requirements = map(Requirement, pyproject.project.dependencies)
    beets = next(r for r in requirements if r.name == "beets")
    assert supported_beets() == beets.specifier


@pytest.mark.parametrize(
    ("bundled", "system", "unsupported", "differ"),
    [
        ("2.14.1", None, [], False),
        ("2.14.1", "2.14.1", [], False),
        ("2.14.1", "2.14.9", [], True),
        ("2.15.0", None, ["the bundled beets 2.15.0"], False),
        ("2.14.1", "2.15.0", ["the system beets 2.15.0"], True),
        (
            "2.14.0",
            "2.15.0",
            ["the bundled beets 2.14.0", "the system beets 2.15.0"],
            True,
        ),
        ("2.14.1", "2.15.0rc1", ["the system beets 2.15.0rc1"], True),
        ("2.14.1", "not-a-version", ["the system beets not-a-version"], True),
    ],
)
def test_versions_outside_the_range_are_unsupported(
    bundled: str, system: str | None, unsupported: list[str], *, differ: bool
) -> None:
    versions = BeetsVersions(RANGE, bundled, system)
    assert (versions.unsupported(), versions.differ()) == (unsupported, differ)


@pytest.mark.parametrize(
    ("system", "error", "notices"),
    [
        (None, None, 0),
        (_beet(beets_version), None, 0),
        (_beet(BUNDLED_POST), None, 1),
        (_beet("99.0"), BeetsVersionError, 0),
        (_beet("0.1.0"), BeetsVersionError, 0),
        (_beet(beets_version, returncode=1), ToolError, 0),
        (Recording(stdout=b"usage: beet COMMAND\n"), ToolError, 0),
    ],
)
def test_guard_refuses_unsupported_and_warns_on_differing_versions(
    system: Recording | None, error: type[Exception] | None, notices: int
) -> None:
    emitted: list[str] = []
    raised: type[Exception] | None = None
    try:
        _guard(system, emitted).ensure()
    except (BeetsVersionError, ToolError) as caught:
        raised = type(caught)
    assert (raised, len(emitted)) == (error, notices)


def test_no_library_opens_while_the_system_beets_is_unsupported(
    beets_env: BeetsEnv,
) -> None:
    settings = BeetsSettings(config_dir=beets_env.root, disabled_plugins=())
    guard = _guard(_beet("99.0"), [])
    runtime = BeetsRuntime.start(settings, RedactingFilter(), guard)
    with pytest.raises(BeetsVersionError):
        _ = runtime.open_library()
