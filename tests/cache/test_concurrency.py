import sys
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from typing import TYPE_CHECKING

from music_manager_runtime.processes import ChildRegistry, SubprocessRunner, capture

from beets_manager.cache.store import MeasurementCache
from beets_manager.checks.measurements import MalwareMeasurement
from beets_manager.runtime.fs import Digest

if TYPE_CHECKING:
    from pathlib import Path

ROWS = 1000

WRITER = """
import sys
from functools import partial
from pathlib import Path
from beets_manager.cache.legacy import LegacyTsvImporter
from beets_manager.cache.store import CacheRow, MeasurementCache
from beets_manager.runtime.fs import Digest

cache = MeasurementCache.open(Path(sys.argv[1]))
importer = LegacyTsvImporter(cache, Path(sys.argv[2]))
result = importer.import_once()
def row(index):
    return CacheRow(Digest(index.to_bytes(32)), "audio", "1:v", f"payload-{index}")

rows = [row(index) for index in range(1000)]
for start in range(0, len(rows), 100):
    cache.put_many(rows[start : start + 100])
print(0 if result is None else result.imported)
"""


def test_two_processes_write_the_same_rows_and_import_once(tmp_path: Path) -> None:
    database = tmp_path / "checks.sqlite3"
    tsv = tmp_path / "check.tsv"
    _ = tsv.write_text(f"{'ab' * 32}\tmalware\t\n")
    argv = [sys.executable, "-c", WRITER, str(database), str(tsv)]
    runner = SubprocessRunner(ChildRegistry())
    with ThreadPoolExecutor(2) as pool:
        futures = [pool.submit(capture, runner, argv) for _ in range(2)]
        results = [future.result() for future in futures]
    statuses = [result.returncode for result in results]
    imported = sorted(int(result.stdout) for result in results)
    digests = [Digest(index.to_bytes(32)) for index in range(ROWS)]
    legacy_digest = Digest(bytes.fromhex("ab" * 32))
    with MeasurementCache.open(database) as cache:
        rows = cache.get_many(digests, {"audio": "1:v"})
        legacy = cache.get_many([legacy_digest], {"malware": "malware"})
    expected = {(digest, "audio"): f"payload-{i}" for i, digest in enumerate(digests)}
    signatures = [
        MalwareMeasurement.model_validate_json(payload).signature
        for payload in legacy.values()
    ]
    assert (statuses, rows == expected, imported, signatures) == (
        [0, 0],
        True,
        [0, 1],
        [None],
    )


OPENER = """
import sys
from functools import partial
from pathlib import Path
from beets_manager.cache.store import MeasurementCache

MeasurementCache.open(Path(sys.argv[1])).close()
"""
# Before first-open was made safe, about one pair in five failed.
NEW_CACHES = 20


def test_concurrent_first_opens_of_new_caches_all_succeed(tmp_path: Path) -> None:
    runner = SubprocessRunner(ChildRegistry())
    argvs = [
        [sys.executable, "-c", OPENER, str(tmp_path / f"{index}/checks.sqlite3")]
        for index in range(NEW_CACHES)
        for _ in range(2)
    ]
    with ThreadPoolExecutor(2) as pool:
        statuses = [r.returncode for r in pool.map(partial(capture, runner), argvs)]
    assert statuses == [0] * len(argvs)
