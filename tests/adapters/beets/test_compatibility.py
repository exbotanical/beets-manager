import os
import tomllib
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from beets import __version__ as beets_version
from music_manager_runtime.dependencies import ProgramStatus
from music_manager_runtime.errors import DependencyError
from music_manager_runtime.logs import RedactingFilter
from music_manager_runtime.testing import RecordedRunner, Recording, fake_tools
from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet
from packaging.version import Version
from pydantic import BaseModel

from beets_manager.adapters.beets import compatibility
from beets_manager.adapters.beets.compatibility import BeetsGuard, BeetsVersions
from beets_manager.adapters.beets.runtime import BeetsRuntime
from beets_manager.common.errors import BeetsVersionError
from beets_manager.common.tools import Tool, program_table
from beets_manager.core.config.model import BeetsSettings

if TYPE_CHECKING:
    from tests.beets_env import BeetsEnv

PYPROJECT = Path(__file__).parents[3] / "pyproject.toml"
RANGE = SpecifierSet(">=2.14.1,<2.15")
# A release after the bundled one that every lower bound at the bundled one admits.
BUNDLED_POST = f"{beets_version}.post1"


class Project(BaseModel):
    dependencies: tuple[str, ...]


class Pyproject(BaseModel):
    project: Project


def _guard(tmp_path: Path, system: Recording | None, notices: list[str]) -> BeetsGuard:
    if system is None:
        return BeetsGuard(RecordedRunner(()), os.devnull, notices.append)
    runner = RecordedRunner([(("*/beet", "--library", "*", "version"), system)])
    return BeetsGuard(runner, fake_tools(tmp_path / "bin", ["beet"]), notices.append)


def _beet(version: str, returncode: int = 0) -> Recording:
    stdout = f"beets version {version}\nPython version 3.14.0\nno plugins loaded\n"
    return Recording(returncode=returncode, stdout=stdout.encode())


def test_the_supported_range_is_the_one_pyproject_declares() -> None:
    pyproject = Pyproject.model_validate(tomllib.loads(PYPROJECT.read_text()))
    requirements = map(Requirement, pyproject.project.dependencies)
    beets = next(r for r in requirements if r.name == "beets")
    assert program_table()[Tool.BEET].supported == beets.specifier


def _status(system: str | None) -> ProgramStatus[Tool]:
    program = program_table()[Tool.BEET]
    if system is None:
        return ProgramStatus(program, None, None, "not installed")
    return ProgramStatus(program, "/bin/beet", Version(system), None)


@pytest.mark.parametrize(
    ("bundled", "system", "expected"),
    [
        ("2.14.1", None, (True, False, "system beets absent")),
        ("2.14.1", "2.14.1", (True, False, "system beets 2.14.1")),
        ("2.14.1", "2.14.9", (True, True, "system beets 2.14.9")),
        ("2.15.0", None, (False, False, "system beets absent")),
        ("2.14.0", "2.14.1", (False, True, "system beets 2.14.1")),
    ],
)
def test_the_bundled_beets_is_judged_by_the_range(
    bundled: str, system: str | None, expected: tuple[bool, bool, str]
) -> None:
    versions = BeetsVersions(RANGE, bundled, _status(system))
    observed = (versions.bundled_supported(), versions.differ(), versions.describe())
    assert observed == (
        *expected[:2],
        f"bundled beets {bundled}, {expected[2]}, supported {RANGE}",
    )


@pytest.mark.parametrize(
    ("system", "error", "notices"),
    [
        (None, None, 0),
        (_beet(beets_version), None, 0),
        (_beet(BUNDLED_POST), None, 1),
        (_beet("99.0"), DependencyError, 0),
        (_beet("0.1.0"), DependencyError, 0),
        (_beet("2.15.0rc1"), DependencyError, 0),
        (_beet("not-a-version"), DependencyError, 0),
        (_beet(beets_version, returncode=1), DependencyError, 0),
        (Recording(stdout=b"usage: beet COMMAND\n"), DependencyError, 0),
    ],
)
def test_guard_refuses_unsupported_and_warns_on_differing_versions(
    tmp_path: Path,
    system: Recording | None,
    error: type[Exception] | None,
    notices: int,
) -> None:
    emitted: list[str] = []
    raised: type[Exception] | None = None
    try:
        _guard(tmp_path, system, emitted).ensure()
    except (BeetsVersionError, DependencyError) as caught:
        raised = type(caught)
    assert (raised, len(emitted)) == (error, notices)


def test_guard_refuses_a_bundled_beets_outside_the_range(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(compatibility, "beets_version", "99.0")
    with pytest.raises(BeetsVersionError):
        _guard(tmp_path, None, []).ensure()


def test_no_library_opens_while_the_system_beets_is_unsupported(
    tmp_path: Path, beets_env: BeetsEnv
) -> None:
    settings = BeetsSettings(config_dir=beets_env.root, disabled_plugins=())
    guard = _guard(tmp_path, _beet("99.0"), [])
    runtime = BeetsRuntime.start(settings, RedactingFilter(), guard)
    with pytest.raises(DependencyError):
        runtime.open_library().close()
