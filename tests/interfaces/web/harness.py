import glob
import os
import time
from contextlib import nullcontext
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, override

import pytest
from fastapi.testclient import TestClient
from music_manager_runtime.priority import worker_count
from music_manager_runtime.processes import ChildRegistry
from music_manager_runtime.progress import ProgressState
from music_manager_runtime.signals import ShutdownController
from music_manager_runtime.testing import Recording

from beets_manager.common.errors import EditorError
from beets_manager.core.config.store import SettingsStore
from beets_manager.interfaces.cli.commands.import_ import import_releases
from beets_manager.interfaces.web.app import create_app
from beets_manager.interfaces.web.appearance.selection import SelectionFile
from beets_manager.interfaces.web.contexts import Unanswered, log_console
from beets_manager.interfaces.web.labels import release_key
from beets_manager.interfaces.web.models import PLANNING_STATES
from beets_manager.interfaces.web.queue.io import ContextIO, QueueDependencies
from beets_manager.interfaces.web.queue.log import QueueLog
from beets_manager.interfaces.web.queue.manager import ImportQueue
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
    from pathlib import Path, PurePath

    from fastapi import FastAPI
    from music_manager_runtime.progress import ProgressSnapshot

    from beets_manager.core.config.model import Settings
    from beets_manager.interfaces.web.models import JobState, ReleaseView
    from beets_manager.interfaces.web.queue.io import ContextFactory
    from beets_manager.interfaces.web.queue.manager import Job
    from tests.beets_env import BeetsEnv
    from tests.interfaces.cli.albums import Recordings
    from tests.plugins.fakesource import FakeRelease

PORT = 8338
ORIGIN = f"http://127.0.0.1:{PORT}"
HOST = "beets-manager"
INDEX = (
    '<!doctype html><head><base href="/" /></head>'
    '<script type="module" src="/assets/app.js"></script>\n'
)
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
    """Hands each call to ``inner``, and the phase of each ``begin`` to ``hook``."""

    def __init__(self, inner: ProgressState, hook: Callable[[str], None]) -> None:
        super().__init__()
        self._inner: ProgressState = inner
        self._hook: Callable[[str], None] = hook

    @override
    def begin(
        self, phase: str, files: int, total_bytes: int, unit: str = "files"
    ) -> None:
        self._inner.begin(phase, files, total_bytes, unit)
        self._hook(phase)

    @override
    def started(self, path: PurePath) -> None:
        self._inner.started(path)

    @override
    def flushed(self, nbytes: int) -> None:
        self._inner.flushed(nbytes)

    @override
    def finished(self, path: PurePath) -> None:
        self._inner.finished(path)

    @override
    def end(self) -> None:
        self._inner.end()

    @override
    def snapshot(self) -> ProgressSnapshot:
        return self._inner.snapshot()


class WebHarness:
    """The web app on a beets library, release folders, and fake tools.

    Each context that the app builds writes to the queue's log and answers no
    question, as the server's do; the folders are in web.folder, ``downloads``.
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
        # Receives the phase of each progress that a job's context begins.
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
        name = glob.escape(str(path))
        self.recordings = [(("*/ffmpeg", name, "hash"), damaged), *self.recordings]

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

    def context(self, io: ContextIO) -> AppContext:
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
            started=io.started,
            progress_state=io.progress
            if self.on_begin is None
            else HookedProgress(io.progress, self.on_begin),
            file_slots=io.file_slots,
        )

    def enqueue(self, services: Services, folders: Sequence[Path]) -> list[Job]:
        """Queue a job for each release of ``folders``; return the jobs at once."""
        settings = services.settings.load()
        with self.context(_quiet_io(settings)) as context:
            releases = select_releases(context, folders, ()).releases
        return services.queue.enqueue(releases).jobs

    def start(self, services: Services, folders: Sequence[Path]) -> list[Job]:
        """Queue a job for each release of ``folders``; wait until each is planned."""
        jobs = self.enqueue(services, folders)
        wait_for(lambda: all(job.state not in PLANNING_STATES for job in jobs))
        return jobs

    def services(self, contexts: ContextFactory | None = None) -> Services:
        """Return the app's services; the queue's contexts come from ``contexts``.

        The environment's close closes the queue, and the libraries that it opened.
        """
        settings = SettingsStore(self.config_file)
        base = self.context(_quiet_io(settings.load()))
        runtime = beets_runtime(base, import_overlay(base))
        factory = self.context if contexts is None else contexts
        queue = ImportQueue(
            QueueDependencies(runtime, factory, settings),
            worker_count(settings.load().resources),
        )
        _ = self.env.resources.callback(queue.close)
        dirs = self.harness.dirs
        selection = SelectionFile(dirs.appearance_selection)
        return Services(
            runtime,
            factory,
            self.control,
            queue,
            settings,
            PORT,
            selection,
            dirs.themes,
        )

    def app(self, services: Services) -> FastAPI:
        return create_app(
            services, self.static, own_origins(PORT, HOST), own_hosts(HOST)
        )

    def client(self, services: Services) -> TestClient:
        return TestClient(
            self.app(services), base_url=ORIGIN, headers={"origin": ORIGIN}
        )


def _quiet_io(settings: Settings) -> ContextIO:
    return ContextIO(
        settings,
        ShutdownController(lambda _: None),
        QueueLog(),
        ProgressState(),
        datetime.now(UTC).astimezone(),
        nullcontext(),
    )


def job_of(services: Services, folder: Path) -> Job:
    """Return the latest job of the release in ``folder``."""
    jobs = services.queue.snapshot().jobs
    found = next(j for j in reversed(jobs) if j.folder == release_key(folder))
    return services.queue.job(found.id)


def view_of(services: Services, folder: Path) -> ReleaseView:
    """Return the published view of the latest job of the release in ``folder``."""
    return services.queue.detail(job_of(services, folder).id).release


def states(jobs: Sequence[Job]) -> list[JobState]:
    return [job.state for job in jobs]


def wait_for(condition: Callable[[], bool]) -> None:
    """Wait until ``condition`` is true, or fail after a while."""
    deadline = time.monotonic() + WAIT_SECONDS
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError(condition)
        time.sleep(0.02)


def key(path: Path) -> str:
    return release_key(path)
