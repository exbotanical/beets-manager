import logging
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from music_manager_runtime.fs import Digest

from beets_manager.cache.store import CacheRow
from beets_manager.checks.measurements import MALWARE_ANALYZER, MalwareMeasurement

if TYPE_CHECKING:
    from pathlib import Path

    from beets_manager.cache.store import MeasurementCache

log = logging.getLogger(__name__)

IMPORTED_KEY = "legacy_tsv_imported"
LEGACY_MALWARE_VERSION = "malware"
LEGACY_FINDING_PREFIX = "malware: "
SHA256_HEX = re.compile(r"[0-9a-f]{64}")
TSV_FIELDS = 3


@dataclass(frozen=True, slots=True)
class LegacyImport:
    imported: int
    skipped: int


@dataclass(frozen=True, slots=True)
class _LegacyRow:
    digest: Digest
    signature: str | None


class LegacyTsvImporter:
    """Copies the malware results of soulseek_check's check.tsv into the cache, once."""

    def __init__(self, cache: MeasurementCache, tsv: Path) -> None:
        self._cache: MeasurementCache = cache
        self._tsv: Path = tsv

    def import_once(self) -> LegacyImport | None:
        with self._cache.transaction() as connection:
            if self._cache.meta(connection, IMPORTED_KEY) is not None:
                return None
            lines = (
                self._tsv.read_text(errors="replace").splitlines()
                if self._tsv.is_file()
                else []
            )
            rows = [row for line in lines if (row := _parse(line)) is not None]
            imported = self._cache.insert_new(
                connection,
                (
                    CacheRow(
                        row.digest,
                        MALWARE_ANALYZER,
                        MALWARE_ANALYZER,
                        MalwareMeasurement(signature=row.signature).model_dump_json(),
                    )
                    for row in rows
                ),
            )
            self._cache.set_meta(connection, IMPORTED_KEY, "1")
        result = LegacyImport(imported=imported, skipped=len(lines) - len(rows))
        log.info(
            "imported %d legacy malware rows; skipped %d other rows",
            result.imported,
            result.skipped,
        )
        return result


def _parse(line: str) -> _LegacyRow | None:
    fields = line.split("\t")
    if len(fields) != TSV_FIELDS:
        return None
    digest, version, result = fields
    if version != LEGACY_MALWARE_VERSION and not version.startswith(
        f"{LEGACY_MALWARE_VERSION}:"
    ):
        return None
    if SHA256_HEX.fullmatch(digest) is None:
        return None
    if not result:
        return _LegacyRow(Digest(bytes.fromhex(digest)), None)
    if result.startswith(LEGACY_FINDING_PREFIX):
        return _LegacyRow(
            Digest(bytes.fromhex(digest)), result.removeprefix(LEGACY_FINDING_PREFIX)
        )
    return None
