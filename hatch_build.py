import shutil
import subprocess
from pathlib import Path
from typing import override

from hatchling.builders.config import BuilderConfig
from hatchling.builders.hooks.plugin.interface import BuildHookInterface

STANDARD = "standard"
NO_NPM = (
    "building the beets-manager wheel needs npm on PATH to build the web app in web/"
)


class MissingNpmError(RuntimeError):
    pass


class FrontendBuildHook(BuildHookInterface[BuilderConfig]):
    """Builds the web app into the package before a wheel is built.

    An editable install builds nothing: its web app is built by hand.
    """

    @override
    def initialize(self, version: str, build_data: dict[str, object]) -> None:
        if version != STANDARD:
            return
        npm = shutil.which("npm")
        if npm is None:
            raise MissingNpmError(NO_NPM)
        web = Path(self.root) / "web"
        _ = subprocess.run([npm, "ci"], cwd=web, check=True)  # noqa: S603
        _ = subprocess.run([npm, "run", "build"], cwd=web, check=True)  # noqa: S603
