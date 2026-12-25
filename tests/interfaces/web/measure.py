"""Measures the home view's API responses on a queue as large as a real one.

``python -m tests.interfaces.web.measure`` writes FOLDERS release folders of TRACKS
tracks each in a new temporary directory, which it deletes when it stops: one in
FAILED_EVERY has damaged frames, and one in UNIDENTIFIED_EVERY is in no catalog. It
queues the first JOBS of them, waits until each is planned, and prints, for each
endpoint, the median time of RUNS calls and the size of its body in bytes.
"""

import json
import statistics
import sys
import tempfile
import time
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from music_manager_runtime.testing import isolate_environment

from beets_manager.interfaces.web.models import PLANNING_STATES
from tests.beets_env import BeetsEnv
from tests.interfaces.cli.albums import AlbumFolder, release
from tests.interfaces.web.fixtures import FAILED_FRAMES
from tests.interfaces.web.harness import WebHarness

if TYPE_CHECKING:
    from collections.abc import Callable

    from fastapi.testclient import TestClient
    from httpx2 import Response

FOLDERS = 93
JOBS = 82
TRACKS = 10
FAILED_EVERY = 8
UNIDENTIFIED_EVERY = 14
RUNS = 5
PLAN_SECONDS = 600


def main() -> int:
    with (
        tempfile.TemporaryDirectory(prefix="beets-manager-measure-") as directory,
        pytest.MonkeyPatch.context() as patch,
    ):
        root = Path(directory)
        isolate_environment(patch, root)
        env = BeetsEnv.create(root, patch, root / "template.db")
        web = WebHarness(env, root)
        folders = [_folder(web, number) for number in range(1, FOLDERS + 1)]
        services = web.services()
        jobs = web.enqueue(services, folders[:JOBS])
        _wait(lambda: all(job.state not in PLANNING_STATES for job in jobs))
        with web.client(services) as client:
            for line in _report(client, jobs[0].id):
                _ = sys.stdout.write(line + "\n")
        env.close()
    return 0


def _folder(web: WebHarness, number: int) -> Path:
    titles = [f"Track {track} of album {number}" for track in range(1, TRACKS + 1)]
    album = release(f"rel-{number}", f"Artist {number}", f"Album {number}", titles)
    name = f"Artist {number} - Album {number}"
    if number % UNIDENTIFIED_EVERY == 0:
        folder = AlbumFolder(web.downloads / name, album)
        web.recordings = [*folder.write(), *web.recordings]
        return folder.folder
    path = web.folder(name, album)
    if number % FAILED_EVERY == 0:
        web.damage(path / "01.flac", FAILED_FRAMES)
    return path


def _report(client: TestClient, job: str) -> list[str]:
    folders = _timed(lambda: client.get("/api/folders"))
    lines = [_line("GET /api/folders, first call", *folders)]
    endpoints = {
        "GET /api/folders": "/api/folders",
        "GET /api/queue": "/api/queue",
        f"GET /api/jobs/{job}": f"/api/jobs/{job}",
    }
    for label, path in endpoints.items():
        lines.append(_line(label, *_median(lambda path=path: client.get(path))))
        response = client.get(path)
        tag = response.headers.get("etag")
        if tag is not None:
            revalidated = _median(
                lambda path=path, tag=tag: client.get(
                    path, headers={"if-none-match": tag}
                )
            )
            lines.append(_line(f"{label}, If-None-Match", *revalidated))
    return lines


def _median(call: Callable[[], Response]) -> tuple[float, Response]:
    timings = [_timed(call) for _ in range(RUNS)]
    seconds = statistics.median(seconds for seconds, _ in timings)
    return seconds, timings[-1][1]


def _timed(call: Callable[[], Response]) -> tuple[float, Response]:
    start = time.perf_counter()
    response = call()
    return time.perf_counter() - start, response


def _line(label: str, seconds: float, response: Response) -> str:
    return json.dumps(
        {
            "endpoint": label,
            "status": response.status_code,
            "milliseconds": round(seconds * 1000, 1),
            "bytes": len(response.content),
        }
    )


def _wait(condition: Callable[[], bool]) -> None:
    deadline = time.monotonic() + PLAN_SECONDS
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError(condition)
        time.sleep(0.1)


if __name__ == "__main__":
    sys.exit(main())
