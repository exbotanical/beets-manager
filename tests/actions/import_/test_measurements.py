import hashlib
from typing import TYPE_CHECKING

from music_manager_runtime.fs import Digest, sha256_file
from music_manager_runtime.testing import Recording, fake_tools

from beets_manager.actions.import_.strip import flac_stripper
from beets_manager.common.tools import Tool
from beets_manager.core.cache.store import CacheRow
from tests.actions.import_.journal.scenario import FIELDS, TAGGED, FaultAt, Scenario
from tests.audio import id3v1, write_flac
from tests.fakes import PipedRunner, version_recordings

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


def test_a_stripped_file_gets_only_the_stream_measurement_of_its_source(
    tmp_path: Path, resources: ExitStack
) -> None:
    scenario = Scenario.fake(tmp_path, resources)
    first = scenario.folder / "01.flac"
    write_flac(first, {"TITLE": "One"}, md5=bytes(range(16)))
    stream = first.read_bytes()
    _ = first.write_bytes(stream + id3v1())
    plan = scenario.plan()
    sources = [sha256_file(scenario.folder / f"0{n}.flac") for n in (1, 2)]
    one, two = (
        Digest(hashlib.sha256(content + TAGGED).digest())
        for content in (stream, b"two")
    )
    scenario.cache.put_many(
        [
            CacheRow(digest, analyzer, "1", f"{analyzer} {number}")
            for number, digest in enumerate(sources, start=1)
            for analyzer in ANALYZERS
        ]
    )
    runner = PipedRunner([(("*/flac", "-t"), Recording()), *version_recordings()])
    search_path = fake_tools(tmp_path / "bin", list(Tool))
    stripper = flac_stripper(runner, search_path)
    _ = scenario.transaction([], FaultAt(None), stripper=stripper).run(plan, FIELDS)
    assert scenario.cache.get_many([one, two], VERSIONS) == {
        (one, "stream"): "stream 1",
        (two, "audio"): "audio 2",
        (two, "flac"): "flac 2",
        (two, "stream"): "stream 2",
    }
