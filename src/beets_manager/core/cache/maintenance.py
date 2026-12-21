from dataclasses import dataclass
from typing import TYPE_CHECKING

from beets_manager.core.checks.measurements import MALWARE_ANALYZER

if TYPE_CHECKING:
    from beets_manager.core.cache.store import (
        AnalyzerVersions,
        CacheStats,
        MeasurementCache,
    )

# The analyzers whose results stay whatever the tool versions.
PERMANENT_ANALYZERS = frozenset({MALWARE_ANALYZER})


def stale_rows(stats: CacheStats) -> int:
    return sum(
        rows.stale
        for rows in stats.analyzers
        if rows.analyzer not in PERMANENT_ANALYZERS
    )


def clearable_rows(stats: CacheStats) -> int:
    return sum(
        rows.current + rows.stale + rows.unknown
        for rows in stats.analyzers
        if rows.analyzer not in PERMANENT_ANALYZERS
    )


@dataclass(frozen=True, slots=True)
class PruneStale:
    """Deletes the rows that no current analyzer version reads, and compacts.

    The rows of analyzers whose version is unknown stay.
    """

    cache: MeasurementCache
    versions: AnalyzerVersions
    rows: int

    def describe(self) -> str:
        pruned = f"delete {self.rows} stale rows and compact the cache"
        if not self.versions.unknown:
            return pruned
        kept = ", ".join(sorted(self.versions.unknown))
        return f"{pruned}; keep the rows of {kept}, whose versions are unknown"

    def perform(self) -> None:
        _ = self.cache.prune(self.versions, PERMANENT_ANALYZERS)


@dataclass(frozen=True, slots=True)
class ClearRows:
    """Deletes every row except the permanent malware results."""

    cache: MeasurementCache
    rows: int

    def describe(self) -> str:
        return f"delete {self.rows} rows and keep the malware results"

    def perform(self) -> None:
        _ = self.cache.clear(PERMANENT_ANALYZERS)
