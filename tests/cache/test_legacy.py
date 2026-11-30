import hashlib
from typing import TYPE_CHECKING

import pytest
from music_manager_runtime.fs import Digest

from beets_manager.cache.legacy import LegacyImport, LegacyTsvImporter
from beets_manager.cache.store import MeasurementCache
from beets_manager.checks.measurements import MalwareMeasurement

if TYPE_CHECKING:
    from contextlib import ExitStack
    from pathlib import Path

HASH = hashlib.sha256(b"ok\n").hexdigest()
OTHER = hashlib.sha256(b"other\n").hexdigest()
VERSIONS = {"malware": "malware"}
CLAMAV_VERSION = "malware:ClamAV 1.5.4/28100/Mon Nov 23 10:00:00 2026"


def _import(
    tmp_path: Path, resources: ExitStack, lines: list[str]
) -> tuple[LegacyImport | None, MeasurementCache]:
    tsv = tmp_path / "check.tsv"
    _ = tsv.write_text("".join(f"{line}\n" for line in lines))
    cache = resources.enter_context(MeasurementCache.open(tmp_path / "checks.sqlite3"))
    result = LegacyTsvImporter(cache, tsv).import_once()
    return result, cache


def _signature(cache: MeasurementCache, digest_hex: str) -> str | None:
    digest = Digest(bytes.fromhex(digest_hex))
    payload = cache.get_many([digest], VERSIONS)[digest, "malware"]
    return MalwareMeasurement.model_validate_json(payload).signature


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        (f"{HASH}\t{CLAMAV_VERSION}\tmalware: Old-Signature", "Old-Signature"),
        (f"{HASH}\tmalware\tmalware: Eicar-Test-Signature", "Eicar-Test-Signature"),
        (f"{HASH}\tmalware\t", None),
    ],
)
def test_imports_legacy_malware_row(
    tmp_path: Path, resources: ExitStack, line: str, expected: str | None
) -> None:
    result, cache = _import(tmp_path, resources, [line])
    assert (result, _signature(cache, HASH)) == (LegacyImport(1, 0), expected)


def test_skips_rows_of_other_checks_and_invalid_rows(
    tmp_path: Path, resources: ExitStack
) -> None:
    lines = [
        f"{HASH}\tfiles:abc\tdecode: ffmpeg cannot decode the file",
        f"{OTHER[:-1]}x\tmalware\t",
        f"{OTHER}\tmalware\tdecode: unexpected",
        "not a row",
        f"{OTHER}\tmalware\t",
        f"{OTHER}\tmalware\t",
    ]
    result, cache = _import(tmp_path, resources, lines)
    found = cache.get_many([Digest(bytes.fromhex(HASH))], VERSIONS)
    assert (result, found, _signature(cache, OTHER)) == (LegacyImport(1, 4), {}, None)


def test_imports_once(tmp_path: Path, resources: ExitStack) -> None:
    _, cache = _import(tmp_path, resources, [f"{HASH}\tmalware\t"])
    again = LegacyTsvImporter(cache, tmp_path / "check.tsv")
    assert again.import_once() is None


def test_missing_tsv_imports_nothing(tmp_path: Path, resources: ExitStack) -> None:
    cache = resources.enter_context(MeasurementCache.open(tmp_path / "checks.sqlite3"))
    importer = LegacyTsvImporter(cache, tmp_path / "absent.tsv")
    assert (importer.import_once(), importer.import_once()) == (
        LegacyImport(0, 0),
        None,
    )
