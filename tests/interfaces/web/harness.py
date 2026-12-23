import os
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, override

import pytest
from fastapi.testclient import TestClient
from music_manager_runtime.processes import ChildRegistry
from music_manager_runtime.progress import ProgressState
from music_manager_runtime.signals import ShutdownController
from music_manager_runtime.testing import Recording

from beets_manager.common.errors import EditorError
from beets_manager.core.config.store import SettingsStore
from beets_manager.interfaces.cli.commands.import_ import import_releases
from beets_manager.interfaces.web.app import create_app
from beets_manager.interfaces.web.contexts import Unanswered, log_console
from beets_manager.interfaces.web.labels import release_key
from beets_manager.interfaces.web.models import Phase
from beets_manager.interfaces.web.run.io import RunIO
from beets_manager.interfaces.web.run.log import RunLog
from beets_manager.interfaces.web.run.manager import RunManager
from beets_manager.interfaces.web.security import own_hosts, own_origins
from beets_manager.interfaces.web.services import Services
from beets_manager.workflows.context import AppContext
from beets_manager.workflows.library import beets_runtime
from beets_manager.workflows.plan import select_releases
from beets_manager.workflows.session import import_overlay
from tests.editor import Tty
from tests.fakes import PipedRunner, version_recordings
from tests.interfaces.cli.albums import AlbumFolder
from tests.interfaces.cli.harness import Harness
from tests.plugins.fakesource import FakeCatalog

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path

    from fastapi import FastAPI

    from beets_manager.core.config.model import Settings
    from beets_manager.interfaces.web.models import ReleaseView
    from beets_manager.interfaces.web.run.manager import Run
    from tests.beets_env import BeetsEnv
    from tests.interfaces.cli.albums import Recordings
    from tests.plugins.fakesource import FakeRelease

PORT = 8338
ORIGIN = f"http://127.0.0.1:{PORT}"
HOST = "beets-manager"
INDEX = '<!doctype html><script type="module" src="/assets/app.js"></script>\n'
WAIT_SECONDS = 20
DAMAGED_FRAME = (
    b"[aist#0:0/mp3 @ 0x5555] Error submitting packet to decoder: Invalid data\n"
)
INFECTED = b": Eicar-Test-Signature FOUND\n"


@dataclass
class FakeControl:
    stopped: bool = False
    restarted: bool = False

    def stopping(self) -> bool:
        return self.stopped

    def restart(self) -> None:
        self.restarted = True


class HookedProgress(ProgressState):
    """A progress state that hands the phase of each ``begin`` to ``hook``."""

    def __init__(self, hook: Callable[[str], None]) -> None:
        super().__init__()
        self.hook: Callable[[str], None] = hook

    @override
    def begin(
        self, phase: str, files: int, total_bytes: int, unit: str = "files"
    ) -> None:
        super().begin(phase, files, total_bytes, unit)
        self.hook(phase)


class WebHarness:
    """The web app on a beets library, release folders, and fake tools.

    Each context that the app builds writes to its run and answers no question, as
    the server's do; the folders are in web.folder, ``downloads``.
    """

    def __init__(self, env: BeetsEnv, root: Path, *config: str) -> None:
        self.env: BeetsEnv = env
        self.root: Path = root
        self.downloads: Path = root / "downloads"
        self.downloads.mkdir()
        self.harness: Harness = Harness(
            root,
            f'beets.config_dir = "{env.root}"',
            f'web.folder = "{self.downloads}"',
            *config,
        )
        self.recordings: Recordings = []
        self.releases: list[FakeRelease] = []
        self.control: FakeControl = FakeControl()
        # Receives the phase of each progress that a run's context begins.
        self.on_begin: Callable[[str], None] | None = None
        # How long each recorded tool that checks a folder takes to answer.
        self.tool_seconds: float = 0
        self.static: Path = root / "static"
        (self.static / "assets").mkdir(parents=True)
        _ = (self.static / "index.html").write_text(INDEX, encoding="utf-8")
        _ = (self.static / "assets" / "app.js").write_text("", encoding="utf-8")

    @property
    def config_file(self) -> Path:
        return self.harness.config_file

    def folder(self, name: str, album: FakeRelease) -> Path:
        """Write a release folder of ``album``, which the catalog then has."""
        folder = AlbumFolder(self.downloads / name, album, seconds=self.tool_seconds)
        return self.write(folder)

    def write(self, folder: AlbumFolder) -> Path:
        """Write ``folder``, whose release the catalog then has; return its path."""
        self.recordings = [*folder.write(), *self.recordings]
        self.releases.append(folder.release)
        self.env.write_releases(FakeCatalog(releases=self.releases))
        return folder.folder

    def damage(self, path: Path, frames: int) -> None:
        """Have the decode check find ``frames`` damaged frames in the file ``path``.

        It applies to a folder that is already written.
        """
        damaged = Recording(stderr=DAMAGED_FRAME * frames, seconds=self.tool_seconds)
        self.recordings = [(("*/ffmpeg", str(path), "hash"), damaged), *self.recordings]

    def infect(self, path: Path) -> None:
        """Have the malware check find a signature in the file ``path``.

        It applies once every folder is written: each folder answers the scan.
        """
        found = Recording(
            returncode=1,
            stdout=os.fsencode(path) + INFECTED,
            seconds=self.tool_seconds,
        )
        self.recordings = [(("*/clamdscan", "--file-list=*"), found), *self.recordings]

    def plan(self, folders: Sequence[Path]) -> None:
        """Plan ``folders`` from the command line and import nothing."""
        with pytest.raises(EditorError):
            _ = self.harness.run(
                lambda ctx: import_releases(list(folders), ctx=ctx),
                self.recordings,
                ["y"],
            )

    def context(self, io: RunIO) -> AppContext:
        harness = self.harness
        console = log_console(io)
        return AppContext(
            settings=io.settings,
            dirs=harness.dirs,
            runner=PipedRunner([*self.recordings, *version_recordings()]),
            children=ChildRegistry(),
            shutdown=io.shutdown,
            disc_databases=harness.disc_databases,
            config_file=harness.config_file,
            search_path=harness.search_path,
            sources=harness.sources,
            output=console,
            notices=console,
            answers=Unanswered(),
            stdin=Tty(),
            progress_state=io.progress
            if self.on_begin is None
            else HookedProgress(self.on_begin),
        )

    def start(self, services: Services, folders: Sequence[Path]) -> Run:
        """Start a run of the releases of ``folders`` and wait for its review."""
        settings = services.settings.load()
        with self.context(_quiet_io(settings)) as context:
            releases = select_releases(context, folders, ()).releases
        run = services.runs.start(releases, settings, services.run_dependencies)
        wait_for(run, lambda r: r.phase is not Phase.PLANNING)
        return run

    def services(self) -> Services:
        settings = SettingsStore(self.config_file)
        base = self.context(_quiet_io(settings.load()))
        runtime = beets_runtime(base, import_overlay(base))
        return Services(
            runtime, self.context, self.control, RunManager(), settings, PORT
        )

    def app(self, services: Services) -> FastAPI:
        return create_app(
            services, self.static, own_origins(PORT, HOST), own_hosts(HOST)
        )

    def client(self, services: Services) -> TestClient:
        return TestClient(
            self.app(services), base_url=ORIGIN, headers={"origin": ORIGIN}
        )


def _quiet_io(settings: Settings) -> RunIO:
    return RunIO(
        settings, ShutdownController(lambda _: None), RunLog(), ProgressState()
    )


def view_of(run: Run, folder: Path) -> ReleaseView:
    """Return the latest view of the release in ``folder``."""
    views = run.state.snapshot()[1].releases
    return next(view for view in views if view.id == release_key(folder))


def run_of(services: Services) -> Run:
    run = services.runs.current()
    if run is None:
        raise AssertionError(run)
    return run


def wait_for(run: Run, condition: Callable[[Run], bool]) -> None:
    """Wait until ``condition`` is true of ``run``, or fail after a while."""
    deadline = time.monotonic() + WAIT_SECONDS
    while not condition(run):
        if time.monotonic() > deadline:
            raise AssertionError(run.state.snapshot())
        time.sleep(0.02)


def key(path: Path) -> str:
    return release_key(path)
