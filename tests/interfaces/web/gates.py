"""The endpoints of the browser tests' server that only the tests use.

A gate pauses each job at the first file of a phase; the job goes on when the
test opens the phase's gate, or once it is cancelled. The albums endpoint lists
the library's albums, which the pages do not show, and adds an album to it.
"""

import dataclasses
import threading
from typing import TYPE_CHECKING, override

from fastapi import APIRouter
from music_manager_runtime.progress import ProgressState
from pydantic import BaseModel

from tests.beets_env import AlbumSpec

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import PurePath

    from music_manager_runtime.progress import ProgressSnapshot
    from music_manager_runtime.signals import ShutdownController

    from beets_manager.interfaces.web.queue.io import ContextFactory
    from tests.beets_env import BeetsEnv

POLL_SECONDS = 0.05


class Gates:
    """The gate of each phase; a phase that has none is open."""

    def __init__(self, stopping: Callable[[], bool]) -> None:
        self._stopping: Callable[[], bool] = stopping
        self._lock: threading.Lock = threading.Lock()
        # An event that is set is an open gate.
        self._gates: dict[str, threading.Event] = {}

    def set(self, phase: str, *, closed: bool) -> None:
        with self._lock:
            gate = self._gates.setdefault(phase, threading.Event())
        if closed:
            gate.clear()
        else:
            gate.set()

    def wait(self, phase: str | None, shutdown: ShutdownController) -> None:
        """Wait while the gate of ``phase`` is closed and the job and server go on."""
        if phase is None:
            return
        with self._lock:
            gate = self._gates.get(phase)
        if gate is None:
            return
        while not gate.wait(POLL_SECONDS):
            if shutdown.draining or self._stopping():
                return


class GatedProgress(ProgressState):
    """Hands each call to ``inner``; waits at each file while its gate is closed."""

    def __init__(
        self, inner: ProgressState, gates: Gates, shutdown: ShutdownController
    ) -> None:
        super().__init__()
        self._inner: ProgressState = inner
        self._gates: Gates = gates
        self._shutdown: ShutdownController = shutdown
        self._gated_phase: str | None = None

    @override
    def begin(
        self, phase: str, files: int, total_bytes: int, unit: str = "files"
    ) -> None:
        self._inner.begin(phase, files, total_bytes, unit)
        self._gated_phase = phase

    @override
    def started(self, path: PurePath) -> None:
        self._inner.started(path)
        self._gates.wait(self._gated_phase, self._shutdown)

    @override
    def flushed(self, nbytes: int) -> None:
        self._inner.flushed(nbytes)

    @override
    def finished(self, path: PurePath) -> None:
        self._inner.finished(path)
        self._gates.wait(self._gated_phase, self._shutdown)

    @override
    def end(self) -> None:
        self._inner.end()
        self._gated_phase = None

    @override
    def snapshot(self) -> ProgressSnapshot:
        return self._inner.snapshot()


def gated_contexts(contexts: ContextFactory, gates: Gates) -> ContextFactory:
    """Return ``contexts`` with each job's progress behind ``gates``."""
    return lambda io: contexts(
        dataclasses.replace(io, progress=GatedProgress(io.progress, gates, io.shutdown))
    )


class GateChange(BaseModel):
    phase: str
    closed: bool


def gates_router(gates: Gates) -> APIRouter:
    router = APIRouter()

    @router.put("/e2e/gates", status_code=204)
    def put_gate(change: GateChange) -> None:
        gates.set(change.phase, closed=change.closed)

    return router


class LibraryAlbum(BaseModel):
    album: str
    genres: list[str]


class AddedAlbum(BaseModel):
    """An album that enters the library apart from the queue, as another import's."""

    albumartist: str
    album: str
    year: int


def library_router(env: BeetsEnv) -> APIRouter:
    router = APIRouter()

    @router.get("/e2e/albums")
    def get_albums() -> list[LibraryAlbum]:
        """Return each album of the library and its genres, in their order."""
        return [
            LibraryAlbum(album=album.album, genres=list(album.genres))
            for album in env.open().albums()
        ]

    @router.post("/e2e/albums")
    def post_album(added: AddedAlbum) -> int:
        """Add an album without files to the library, and return its ID."""
        folder = env.music / added.albumartist / added.album
        spec = AlbumSpec(added.albumartist, added.album, folder, year=added.year)
        return env.add_album(spec)

    return router
