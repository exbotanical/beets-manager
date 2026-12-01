import hashlib
from typing import TYPE_CHECKING

from music_manager_runtime.fs import Digest, sha256_file

from beets_manager.cache.store import CacheRow
from tests.journal.scenario import FIELDS, TAGGED, FaultAt, Scenario

if TYPE_CHECKING:
    from contextlib import ExitStack
    from pathlib import Path

ANALYZERS = ("audio", "content", "flac", "malware", "stream")
VERSIONS: dict[str, str] = dict.fromkeys(ANALYZERS, "1")


def test_an_import_carries_the_audio_measurements_to_the_tagged_files(
    tmp_path: Path, resources: ExitStack
) -> None:
    scenario = Scenario.fake(tmp_path, resources)
    plan = scenario.plan()
    sources = [sha256_file(scenario.folder / f"0{n}.flac") for n in (1, 2)]
    one, two = (
        Digest(hashlib.sha256(content + TAGGED).digest())
        for content in (b"one", b"two")
    )
    scenario.cache.put_many(
        [
            *(
                CacheRow(digest, analyzer, "1", f"{analyzer} {number}")
                for number, digest in enumerate(sources, start=1)
                for analyzer in ANALYZERS
            ),
            CacheRow(two, "audio", "1", "audio of the tagged file"),
        ]
    )
    _ = scenario.transaction([], FaultAt(None)).run(plan, FIELDS)
    assert scenario.cache.get_many([one, two], VERSIONS) == {
        (one, "audio"): "audio 1",
        (one, "flac"): "flac 1",
        (one, "stream"): "stream 1",
        (two, "audio"): "audio of the tagged file",
        (two, "flac"): "flac 2",
        (two, "stream"): "stream 2",
    }
