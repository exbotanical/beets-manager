import sys
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING

from beets_manager.cache.store import MeasurementCache
from beets_manager.checks.measurements import MalwareMeasurement
from beets_manager.runtime.fs import Digest
from beets_manager.runtime.processes import ChildRegistry, SubprocessRunner, capture

if TYPE_CHECKING:
    from pathlib import Path

ROWS = 1000

WRITER = """
import sys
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
