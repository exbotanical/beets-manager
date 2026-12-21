from typing import TYPE_CHECKING, ClassVar, override

from music_manager_runtime.fs import Digest, sha256_file
from music_manager_runtime.transaction import Phase, PhaseKind

from beets_manager.actions.import_.journal.events import StripReplaced
from beets_manager.actions.import_.phase import AlbumRun, AlbumState
from beets_manager.core.checks.analyzers import (
    AudioAnalyzer,
    FlacAnalyzer,
    StreamAnalyzer,
)
from beets_manager.core.library.backend import AlbumAdded

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

    from beets_manager.actions.import_.journal.events import Begin

# New tags leave the audio stream as it was. The content analyzer's description
# can name the ID3 version, and no malware scan has read the new bytes.
CARRIED_ANALYZERS = frozenset(
    {StreamAnalyzer.name, AudioAnalyzer.name, FlacAnalyzer.name}
)
# The bytes that stripping removed can change what the decode and flac -t report.
CARRIED_WHEN_STRIPPED = frozenset({StreamAnalyzer.name})


class MeasurementsPhase(Phase[AlbumRun, AlbumState]):
    """Copies the measurements of each source file to its imported file's digest.

    The next check then measures only what the new tags, and the removal of the
    tags outside a FLAC stream, may change.
    """

    name: ClassVar[str] = "measurements"
    kind: ClassVar[PhaseKind] = "roll_forward"

    @override
    def run(self, unit: AlbumRun) -> None:
        self.recover(unit.state)

    @override
    def recover(self, state: AlbumState) -> None:
        services = state.services
        before = _manifest_digests(state.begin)
        sources = item_sources(state.journal.of_kind(AlbumAdded))
        stripped = {event.item_id for event in state.journal.of_kind(StripReplaced)}
        tagged: list[tuple[Digest, Digest]] = []
        tagged_and_stripped: list[tuple[Digest, Digest]] = []
        for item in services.library.album_items(state.album_id):
            if (source := sources.get(item.id)) is not None and source in before:
                copies = tagged_and_stripped if item.id in stripped else tagged
                copies.append((before[source], sha256_file(item.path)))
        _ = services.measurements.copy_rows(tagged, CARRIED_ANALYZERS)
        _ = services.measurements.copy_rows(tagged_and_stripped, CARRIED_WHEN_STRIPPED)


def _manifest_digests(begin: Begin) -> dict[Path, Digest]:
    return {
        begin.folder / entry.path: Digest(bytes.fromhex(entry.sha256))
        for entry in begin.manifest
    }


def item_sources(added: Iterable[AlbumAdded]) -> dict[int, Path]:
    """Map the id of each item that the import added to its source file."""
    return {
        item_id: source
        for event in added
        for item_id, source in zip(event.item_ids, event.sources, strict=True)
    }
