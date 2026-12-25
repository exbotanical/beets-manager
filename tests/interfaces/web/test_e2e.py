import asyncio
import signal
import sys
from pathlib import Path

import httpx2
from pydantic import TypeAdapter

from beets_manager.interfaces.web.models import EnqueueResult, FolderList

ROOT = Path(__file__).parents[3]
STOP_SECONDS = 60
_READY = TypeAdapter(dict[str, str])


def _queue_pending(origin: str) -> int:
    """Hold every job at its first file, queue each pending folder; count the jobs."""
    with httpx2.Client(
        base_url=origin, headers={"origin": origin}, timeout=STOP_SECONDS
    ) as client:
        gate = {"phase": "hashing", "closed": True}
        _ = client.put("/e2e/gates", json=gate).raise_for_status()
        listed = client.get("/api/folders").raise_for_status()
        rows = FolderList.model_validate_json(listed.content).rows
        folders = [row.id for row in rows if row.state == "pending"]
        queued = client.post("/api/queue", json={"folders": folders})
    return len(
        EnqueueResult.model_validate_json(queued.raise_for_status().content).jobs
    )


async def _stopped_while_planning(static: Path) -> tuple[int, int | None]:
    """Start the browser tests' server, queue jobs, and stop it with SIGTERM.

    Return the number of jobs queued and the server's exit code.
    """
    server = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "tests.interfaces.web.e2e",
        str(static),
        cwd=ROOT,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        if server.stdout is None:
            raise AssertionError(server)
        ready = await asyncio.wait_for(server.stdout.readline(), STOP_SECONDS)
        origin = _READY.validate_json(ready)["origin"]
        jobs = await asyncio.to_thread(_queue_pending, origin)
        server.send_signal(signal.SIGTERM)
        code = await asyncio.wait_for(server.wait(), STOP_SECONDS)
    finally:
        if server.returncode is None:
            server.kill()
            _ = await server.wait()
    return jobs, code


def test_the_server_exits_on_sigterm_while_its_jobs_still_plan(tmp_path: Path) -> None:
    static = tmp_path / "static"
    (static / "assets").mkdir(parents=True)
    _ = (static / "index.html").write_text("<!doctype html>\n", encoding="utf-8")
    jobs, code = asyncio.run(_stopped_while_planning(static))
    assert (jobs > 1, code) == (True, 0)
